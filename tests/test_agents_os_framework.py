"""Agents OS Phase-0 acceptance: approval routing, audit completeness,
dry-run isolation, kill switches, idempotency (§12 of the build brief)."""

import pytest

from fleetvault_agents import db
from fleetvault_agents.framework import approvals, audit, llm, notifier, tools
from fleetvault_agents.framework.base_agent import Action, BaseAgent


@pytest.fixture(autouse=True)
def agents_env(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "sqlite:///%s" % (tmp_path / "agents.db"))
    for var in ("AGENTS_ENABLED", "PROBE_ENABLED", "PROBE_DRY_RUN",
                "ANTHROPIC_API_KEY", "AGENTS_NOTIFY_EMAIL",
                "DAILY_TOKEN_BUDGET", "DAILY_CAP"):
        monkeypatch.delenv(var, raising=False)
    db.reset_engine_cache()
    db.init_db()
    yield
    db.reset_engine_cache()


@pytest.fixture()
def probe_tools():
    """Register scratch tools; track every real execution."""
    calls = []
    tools.register("probe_send", lambda **kw: calls.append(("send", kw)) or "sent",
                   "irreversible")
    tools.register("probe_note", lambda **kw: calls.append(("note", kw)) or "noted",
                   "reversible")
    yield calls
    tools.unregister("probe_send")
    tools.unregister("probe_note")


class Probe(BaseAgent):
    name = "probe"

    def __init__(self, actions):
        self._actions = actions
        self.perceived = 0

    def perceive(self):
        self.perceived += 1
        return {"n": len(self._actions)}

    def decide(self, ctx):
        return list(self._actions)


def test_tool_registry_rejects_bad_side_effect():
    with pytest.raises(ValueError):
        tools.register("bad", lambda: None, "explosive")
    with pytest.raises(KeyError):
        tools.get("never_registered")


def test_irreversible_routes_to_approval_queue_never_executes(probe_tools, monkeypatch):
    monkeypatch.setenv("PROBE_DRY_RUN", "false")   # even live: gate still applies
    report = Probe([Action("probe_send", {"to": "x@y.com"}, rationale="r")]).run()
    assert report.status == "ok"
    assert probe_tools == []                       # nothing executed
    assert len(report.enqueued) == 1
    rows = approvals.pending("probe")
    assert len(rows) == 1 and rows[0].action_type == "probe_send"


def test_reversible_executes_live_but_not_in_dry_run(probe_tools, monkeypatch):
    report = Probe([Action("probe_note", {"k": 1})]).run()   # DRY_RUN default true
    assert probe_tools == [] and report.skipped
    monkeypatch.setenv("PROBE_DRY_RUN", "false")
    report = Probe([Action("probe_note", {"k": 1})]).run()
    assert probe_tools == [("note", {"k": 1})]
    assert report.executed[0]["result"] == "noted"


def test_global_kill_switch_stops_everything(probe_tools, monkeypatch):
    monkeypatch.setenv("AGENTS_ENABLED", "false")
    agent = Probe([Action("probe_note", {})])
    report = agent.run()
    assert report.status == "disabled"
    assert agent.perceived == 0                    # perceive never ran
    assert probe_tools == []


def test_per_agent_kill_switch(probe_tools, monkeypatch):
    monkeypatch.setenv("PROBE_ENABLED", "false")
    assert Probe([Action("probe_note", {})]).run().status == "disabled"


def test_every_run_phase_is_audited(probe_tools):
    Probe([Action("probe_note", {})]).run()
    phases = {r["phase"] for r in audit.recent("probe")}
    assert {"perceive", "decide", "run"} <= phases


def test_agent_error_is_captured_and_audited(probe_tools):
    class Broken(Probe):
        def decide(self, ctx):
            raise RuntimeError("boom")
    report = Broken([]).run()
    assert report.status == "error" and "boom" in report.error
    errors = [r for r in audit.recent("probe") if r["status"] == "error"]
    assert errors and "boom" in errors[0]["error"]


def test_approve_then_execute_runs_once(probe_tools, monkeypatch):
    monkeypatch.setenv("PROBE_DRY_RUN", "false")
    aid = approvals.enqueue("probe", "probe_send", {"to": "a@b.c"}, "send it")
    assert approvals.approve(aid)
    results = approvals.execute_approved()
    assert results[0]["status"] == "ok"
    assert probe_tools == [("send", {"to": "a@b.c"})]
    assert approvals.execute_approved() == []      # done rows never re-run
    assert not approvals.approve(aid)              # can't re-decide


def test_rejected_actions_are_archived_not_executed(probe_tools, monkeypatch):
    monkeypatch.setenv("PROBE_DRY_RUN", "false")
    aid = approvals.enqueue("probe", "probe_send", {"to": "a@b.c"}, "send it")
    assert approvals.reject(aid, reason="not today")
    assert approvals.execute_approved() == []
    assert probe_tools == []
    with db.session_scope() as s:
        row = s.get(db.Approval, aid)
        assert row.status == "rejected" and "not today" in row.outcome


def test_dry_run_agent_approvals_execute_nothing(probe_tools):
    aid = approvals.enqueue("probe", "probe_send", {"to": "a@b.c"}, "send it")
    approvals.approve(aid)
    results = approvals.execute_approved()         # PROBE_DRY_RUN defaults true
    assert results[0]["status"] == "skipped"
    assert "dry-run" in results[0]["outcome"]
    assert probe_tools == []
    with db.session_scope() as s:
        assert s.get(db.Approval, aid).status == "done"   # never a latent send


def test_failed_execution_marks_done_and_notifies(monkeypatch):
    def explode(**kw):
        raise RuntimeError("smtp down")
    tools.register("probe_boom", explode, "irreversible")
    try:
        monkeypatch.setenv("PROBE_DRY_RUN", "false")
        aid = approvals.enqueue("probe", "probe_boom", {}, "will fail")
        approvals.approve(aid)
        results = approvals.execute_approved()
        assert results[0]["status"] == "error" and "smtp down" in results[0]["outcome"]
        assert approvals.execute_approved() == []  # no retry loop
        notes = [r for r in audit.recent() if r["phase"] == "notify"]
        assert any("FAILED" in r["summary"] for r in notes)
    finally:
        tools.unregister("probe_boom")


def test_enqueue_dedupe_key_is_idempotent(probe_tools):
    first = approvals.enqueue("probe", "probe_send", {}, "t1", dedupe_key="dot1:touch1")
    dup = approvals.enqueue("probe", "probe_send", {}, "t1", dedupe_key="dot1:touch1")
    assert first is not None and dup is None
    assert len(approvals.pending("probe")) == 1


def test_approve_all_respects_cap(probe_tools, monkeypatch):
    for i in range(5):
        approvals.enqueue("probe", "probe_send", {"i": i}, "t%d" % i)
    assert approvals.approve_all("probe", cap=3) == 3
    assert len(approvals.pending("probe")) == 2


def test_owner_reply_mutates_queue(probe_tools):
    a = approvals.enqueue("probe", "probe_send", {}, "a")
    b = approvals.enqueue("probe", "probe_send", {}, "b")
    applied = approvals.apply_owner_reply("APPROVE %d\nsome chatter\nREJECT #%d" % (a, b))
    assert applied == 2
    with db.session_scope() as s:
        assert s.get(db.Approval, a).status == "approved"
        assert s.get(db.Approval, b).status == "rejected"


def test_llm_unavailable_without_key():
    with pytest.raises(llm.LLMUnavailable):
        llm.complete("sys", [{"role": "user", "content": "hi"}])


def test_llm_token_budget_enforced(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test-not-real")
    monkeypatch.setenv("DAILY_TOKEN_BUDGET", "100")
    audit.record("llm", "llm", "prior spend", tokens=150)
    with pytest.raises(llm.TokenBudgetExceeded):
        llm.complete("sys", [{"role": "user", "content": "hi"}])


def test_notifier_always_audits_and_digest_lists_pending(probe_tools):
    notifier.notify("hello owner", level="info", agent="probe")
    assert any("hello owner" in r["summary"] for r in audit.recent("probe"))
    approvals.enqueue("probe", "probe_send", {}, "the big send")
    digest = notifier.daily_digest()
    assert "PENDING APPROVALS" in digest and "the big send" in digest
