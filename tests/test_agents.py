"""Autonomous worker-agent operations loop."""

from fleetvault.agents import (
    CREW, CFOAgent, OpsContext, load_latest_operations, run_operations,
)


def _ctx(tmp_path, client="sample"):
    return OpsContext(client=client, as_of="2026-07-07", ops_dir=str(tmp_path / "ops"))


def test_crew_is_the_expected_roster():
    names = [c.name for c in CREW]
    assert names == ["Prospector", "Analyst", "CommandOfficer", "Postmaster", "Outreach",
                     "CFO", "Marketer", "Assistant"]


def test_run_operations_full_loop(tmp_path):
    digest = run_operations(client="sample", ctx=_ctx(tmp_path))
    assert digest["ok"] is True
    agents = {a["agent"]: a for a in digest["agents"]}
    assert set(agents) == {"Prospector", "Analyst", "CommandOfficer", "Postmaster", "Outreach",
                           "CFO", "Marketer", "Assistant"}
    # Analyst surfaced the recoverable total
    assert 20000 <= agents["Analyst"]["metrics"]["total_monthly"] <= 30000
    # CommandOfficer produced alerts
    assert agents["CommandOfficer"]["metrics"]["alerts"] >= 1
    # CFO rolled up MRR (sample became a Command client via the ledger)
    assert agents["CFO"]["metrics"]["mrr"] >= 0


def test_only_filter_runs_subset(tmp_path):
    digest = run_operations(client="sample", only=["CFO"], ctx=_ctx(tmp_path))
    assert [a["agent"] for a in digest["agents"]] == ["CFO"]


def test_digest_is_persisted_and_loadable(tmp_path):
    ctx = _ctx(tmp_path)
    run_operations(client="sample", only=["CFO"], ctx=ctx)
    latest = load_latest_operations(ops_dir=ctx.ops_dir)
    assert latest and latest["as_of"] == "2026-07-07"
    assert latest["agents"][0]["agent"] == "CFO"


def test_agent_failure_is_isolated(tmp_path):
    # An agent that raises must not stop the crew; it's recorded as not-ok.
    ctx = _ctx(tmp_path, client="does-not-exist")
    digest = run_operations(client="does-not-exist", only=["Analyst", "CFO"], ctx=ctx)
    agents = {a["agent"]: a for a in digest["agents"]}
    assert agents["Analyst"]["ok"] is False           # bad client -> analyst fails
    assert "CFO" in agents                             # crew still ran the rest
    assert digest["ok"] is False


def test_cfo_agent_metrics(tmp_path):
    ctx = _ctx(tmp_path)
    r = CFOAgent().run(ctx)
    assert r.ok and "mrr" in r.metrics and "pipeline_leads" in r.metrics


def test_outreach_limit_env_override(tmp_path, monkeypatch):
    """FLEETVAULT_OUTREACH_LIMIT turns the firms-per-run dial; junk values
    fall back to the default 25."""
    from fleetvault.agents import OutreachAgent
    captured = {}

    def fake_build(prospects_csv, limit=25, **kw):
        captured["limit"] = limit
        return []

    monkeypatch.setattr("fleetvault.outreach.build_sequences", fake_build)
    agent, ctx = OutreachAgent(), _ctx(tmp_path)

    monkeypatch.setenv("FLEETVAULT_OUTREACH_LIMIT", "60")
    agent.run(ctx)
    assert captured["limit"] == 60

    for junk in ("not-a-number", "0", "-5"):
        monkeypatch.setenv("FLEETVAULT_OUTREACH_LIMIT", junk)
        agent.run(ctx)
        assert captured["limit"] == 25

    monkeypatch.delenv("FLEETVAULT_OUTREACH_LIMIT")
    agent.run(ctx)
    assert captured["limit"] == 25


def test_prospector_live_mode_omits_file_flag(tmp_path, monkeypatch):
    """census_file=LIVE must run the prospector without --file (real download)."""
    import subprocess as sp
    from fleetvault.agents import ProspectorAgent, OpsContext
    captured = {}

    def fake_run(cmd, **kw):
        captured["cmd"] = cmd
        class R: returncode = 0; stdout = ""; stderr = ""
        return R()

    monkeypatch.setattr(sp, "run", fake_run)
    ctx = OpsContext(client="sample", as_of="2026-07-08",
                     ops_dir=str(tmp_path / "ops"), census_file="LIVE")
    ProspectorAgent().run(ctx)
    assert "--file" not in captured["cmd"]

    ctx2 = OpsContext(client="sample", as_of="2026-07-08", ops_dir=str(tmp_path / "ops2"))
    ProspectorAgent().run(ctx2)
    assert "--file" in captured["cmd"]          # default sample path still passed
