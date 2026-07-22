"""Digital Twin Phase-1 acceptance (§12): correct leak math, zero
duplicate/suppressed sends, warm-up cap respected, reply stops sequence,
unsubscribe -> suppression, demo firms quarantined, send-time re-checks."""

import datetime as dt
import os

import pytest

from fleetvault_agents import db
from fleetvault_agents.agents import digital_twin as dt_mod
from fleetvault_agents.agents.digital_twin import DigitalTwin, classify_reply
from fleetvault_agents.framework import approvals
from fleetvault_agents.services import brand

SAMPLE_CENSUS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                             "sample_data", "sample_census.csv")


@pytest.fixture(autouse=True)
def agents_env(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "sqlite:///%s" % (tmp_path / "agents.db"))
    for var in ("AGENTS_ENABLED", "DIGITAL_TWIN_ENABLED", "DIGITAL_TWIN_DRY_RUN",
                "ANTHROPIC_API_KEY", "AGENTS_NOTIFY_EMAIL", "DAILY_CAP",
                "WARMUP_SCHEDULE", "WARMUP_START", "FLEETVAULT_CENSUS_FILE"):
        monkeypatch.delenv(var, raising=False)
    db.reset_engine_cache()
    db.init_db()
    yield
    db.reset_engine_cache()


def add_prospect(dot="1000001", name="BLUEBONNET CARRIERS LLC", trucks=100,
                 email="ops@bluebonnetcarriers.com", status="new", **kw):
    with db.session_scope() as s:
        s.add(db.Prospect(dot_number=dot, legal_name=name, officer="Dana Reyes",
                          email=email, city="Dallas", state="TX",
                          power_units=trucks, status=status, **kw))
    return dot


def add_outbound(dot, days_ago, touch=1):
    with db.session_scope() as s:
        s.add(db.Message(prospect_id=dot, agent="digital_twin", direction="out",
                         sent_at=db.utcnow() - dt.timedelta(days=days_ago),
                         dedupe_key="%s:touch%d" % (dot, touch)))


def pending_payloads():
    import json
    return [json.loads(a.payload_json) for a in approvals.pending("digital_twin")]


# --- Drafting + leak math ----------------------------------------------------

def test_dry_run_produces_reviewable_draft_with_traceable_leak_math():
    add_prospect(trucks=100)                        # 100 x $540 = $54,000/mo
    report = DigitalTwin().run()
    assert report.status == "ok" and len(report.enqueued) == 1
    (payload,) = pending_payloads()
    assert payload["to"] == "ops@bluebonnetcarriers.com"
    assert "$54,000" in payload["body"]             # engine rate, not invented
    assert "unsubscribe" in payload["body"].lower() # CAN-SPAM opt-out present
    assert "Bluebonnet Carriers Llc" in payload["subject"]


def test_pledge_gate_follows_engine_math():
    assert not brand.qualifies_for_pledge(92)       # 92 x 540 = $49,680 < 5x
    assert brand.qualifies_for_pledge(93)           # 93 x 540 = $50,220 >= 5x
    add_prospect(dot="200", name="BIG FLEET", trucks=93, email="a@bigfleet.com")
    add_prospect(dot="201", name="SMALL FLEET", trucks=40, email="b@smallfleet.com")
    DigitalTwin().run()
    bodies = {p["prospect_id"]: p["body"] for p in pending_payloads()}
    assert "5x Pledge" in bodies["200"]
    assert "5x Pledge" not in bodies["201"]


def test_rerun_never_duplicates_a_draft():
    add_prospect()
    DigitalTwin().run()
    report = DigitalTwin().run()
    assert report.enqueued == []
    assert len(approvals.pending("digital_twin")) == 1


def test_suppressed_and_do_not_contact_are_never_drafted():
    add_prospect(dot="300", email="opted-out@x.com")
    add_prospect(dot="301", email="dnc@x.com", do_not_contact=True)
    with db.session_scope() as s:
        s.add(db.Suppression(email="opted-out@x.com", reason="unsubscribe"))
    assert DigitalTwin().run().enqueued == []


def test_demo_sample_firms_are_quarantined():
    add_prospect(dot="400", name="SAMPLE LONE STAR FREIGHT LLC",
                 email="dispatch@lonestarexample.com")
    assert DigitalTwin().run().enqueued == []       # guardrail 3


def test_warmup_cap_limits_daily_queue(monkeypatch):
    monkeypatch.setenv("WARMUP_SCHEDULE", "2")
    for i in range(5):
        add_prospect(dot=str(500 + i), email="p%d@fleet%d.com" % (i, i))
    report = DigitalTwin().run()
    assert len(report.enqueued) == 2
    assert DigitalTwin().run().enqueued == []       # cap counts queued today too


# --- Sequence cadence + replies ----------------------------------------------

def test_followup_cadence_waits_the_full_gap():
    dot = add_prospect(status="sent")
    add_outbound(dot, days_ago=1)
    assert DigitalTwin().run().enqueued == []       # touch 2 due at +4d
    with db.session_scope() as s:
        s.query(db.Message).delete()
    add_outbound(dot, days_ago=4)
    report = DigitalTwin().run()
    assert len(report.enqueued) == 1
    assert pending_payloads()[0]["touch"] == 2


def test_reply_stops_the_sequence():
    dot = add_prospect(status="replied")
    add_outbound(dot, days_ago=10)
    assert DigitalTwin().run().enqueued == []


def test_unsubscribe_reply_writes_suppression(monkeypatch):
    dot = add_prospect(status="sent", email="owner@carrier.com")
    add_outbound(dot, days_ago=1)
    monkeypatch.setenv("DIGITAL_TWIN_DRY_RUN", "false")   # reversible executes
    monkeypatch.setattr(dt_mod.gmail, "list_replies", lambda **kw: [
        {"gmail_id": "g1", "from_email": "owner@carrier.com",
         "subject": "re: your note", "body": "Please unsubscribe me."}])
    DigitalTwin().run()
    with db.session_scope() as s:
        assert s.get(db.Suppression, "owner@carrier.com") is not None
        p = s.get(db.Prospect, dot)
        assert p.status == "dead" and p.do_not_contact


def test_interested_reply_marks_replied_and_is_not_reprocessed(monkeypatch):
    dot = add_prospect(status="sent")
    add_outbound(dot, days_ago=1)
    monkeypatch.setenv("DIGITAL_TWIN_DRY_RUN", "false")
    reply = [{"gmail_id": "g2", "from_email": "ops@bluebonnetcarriers.com",
              "subject": "re:", "body": "Sure, send the sample report."}]
    monkeypatch.setattr(dt_mod.gmail, "list_replies", lambda **kw: reply)
    DigitalTwin().run()
    with db.session_scope() as s:
        assert s.get(db.Prospect, dot).status == "replied"
        assert s.query(db.Message).filter(db.Message.direction == "in").count() == 1
    DigitalTwin().run()                             # same gmail_id: idempotent
    with db.session_scope() as s:
        assert s.query(db.Message).filter(db.Message.direction == "in").count() == 1


def test_classify_reply_keywords():
    assert classify_reply("re:", "take me off your list") == "unsubscribe"
    assert classify_reply("Automatic reply", "I am out of office") == "ooo"
    assert classify_reply("re:", "Thanks but not interested.") == "not_interested"
    assert classify_reply("re:", "What would you need from us?") == "interested"


# --- Execution (approved -> send) --------------------------------------------

def test_approved_send_executes_once_with_status_update(monkeypatch):
    monkeypatch.setenv("DIGITAL_TWIN_DRY_RUN", "false")
    add_prospect()
    DigitalTwin().run()
    approvals.approve_all("digital_twin")
    delivered = []
    monkeypatch.setattr(dt_mod.gmail, "deliver",
                        lambda **kw: delivered.append(kw) or "gm-1")
    results = approvals.execute_approved()
    assert results[0]["status"] == "ok" and len(delivered) == 1
    with db.session_scope() as s:
        assert s.get(db.Prospect, "1000001").status == "sent"
        msg = s.query(db.Message).filter(db.Message.direction == "out").one()
        assert msg.gmail_id == "gm-1" and msg.dedupe_key == "1000001:touch1"
    assert approvals.execute_approved() == []       # no double execution
    assert DigitalTwin().run().enqueued == []       # touch1 never re-queued


def test_send_time_recheck_blocks_late_suppression(monkeypatch):
    monkeypatch.setenv("DIGITAL_TWIN_DRY_RUN", "false")
    add_prospect()
    DigitalTwin().run()
    approvals.approve_all("digital_twin")
    with db.session_scope() as s:                   # opt-out lands AFTER approval
        s.add(db.Suppression(email="ops@bluebonnetcarriers.com", reason="unsub"))
    delivered = []
    monkeypatch.setattr(dt_mod.gmail, "deliver",
                        lambda **kw: delivered.append(kw) or "gm-X")
    results = approvals.execute_approved()
    assert delivered == []
    assert "suppressed" in results[0]["outcome"]


def test_dry_run_execution_sends_nothing(monkeypatch):
    add_prospect()
    DigitalTwin().run()
    approvals.approve_all("digital_twin")
    monkeypatch.setattr(dt_mod.gmail, "deliver",
                        lambda **kw: pytest.fail("dry-run must not send"))
    results = approvals.execute_approved()
    assert results[0]["status"] == "skipped"


# --- Prospecting -------------------------------------------------------------

def test_census_import_dedupes_and_quarantines_demo_firms():
    twin = DigitalTwin()
    first = twin.prospect(census_file=SAMPLE_CENSUS)
    assert first["inserted"] > 0
    again = twin.prospect(census_file=SAMPLE_CENSUS)
    assert again["inserted"] == 0                   # DOT-level dedupe
    with db.session_scope() as s:
        prospects = s.query(db.Prospect).all()
        assert all(p.do_not_contact for p in prospects
                   if p.legal_name.upper().startswith("SAMPLE"))
        assert all("@" in p.email for p in prospects)
    assert DigitalTwin().run().enqueued == []       # demo census -> zero drafts


def test_prospecting_respects_kill_switch(monkeypatch):
    monkeypatch.setenv("DIGITAL_TWIN_ENABLED", "false")
    result = DigitalTwin().prospect(census_file=SAMPLE_CENSUS)
    assert result == {"inserted": 0, "skipped": 0, "status": "disabled"}
