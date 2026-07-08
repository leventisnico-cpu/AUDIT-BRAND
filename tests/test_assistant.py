"""Digital assistant — calendar feed, briefing, agent, portal route."""

import os

import pytest

from fleetvault.accounts import AccountStore
from fleetvault.assistant import (
    build_assistant_ics, build_briefing, deal_events, load_meetings, write_assistant,
)


def _meetings_csv(tmp_path, rows):
    path = tmp_path / "meetings.csv"
    header = "date,time,timezone,duration_min,client,topic,location,notes\n"
    path.write_text(header + "".join(rows), encoding="utf-8")
    return str(path)


def _store(tmp_path):
    store = AccountStore(str(tmp_path / "accounts.db"))
    store.upsert("cfo@lonestar.example", "command",
                 customer_id="cus_1", subscription_id="sub_1", now=1783500000)
    store.upsert("ops@peachstate.example", "audit", now=1783510000)
    return store


def test_meetings_parse_in_their_own_timezone(tmp_path):
    path = _meetings_csv(tmp_path, [
        "2026-07-15,09:00,America/Chicago,45,Lone Star Express,Audit kickoff,Zoom,bring the sample report\n",
        "not-a-date,09:00,America/Chicago,30,Bad Row,skipped,,\n",
    ])
    meetings = load_meetings(path)
    assert len(meetings) == 1                       # bad row skipped, not fatal
    m = meetings[0]
    assert m["client"] == "Lone Star Express"
    # 9:00 CDT (UTC-5 in July) == 14:00 UTC
    assert m["start"].utcoffset().total_seconds() == -5 * 3600
    ics = build_assistant_ics(meetings, [])
    assert "DTSTART:20260715T140000Z" in ics
    assert "Lone Star Express — Audit kickoff" in ics.replace("\r\n ", "")
    assert "TRIGGER:-PT30M" in ics                  # 30-min reminder


def test_deals_closed_become_calendar_events(tmp_path):
    deals = deal_events(_store(tmp_path).all_accounts())
    ics = build_assistant_ics([], deals)
    flat = ics.replace("\r\n ", "")
    assert "Deal closed — cfo@lonestar.example" in flat
    assert "$10\\,000/mo" in flat                   # comma escaped per RFC 5545
    assert "DTSTART;VALUE=DATE:" in ics


def test_troubled_account_is_flagged(tmp_path):
    store = _store(tmp_path)
    store.set_status_by_subscription("sub_1", "past_due", now=1783600000)
    flat = build_assistant_ics([], deal_events(store.all_accounts())).replace("\r\n ", "")
    assert "Account past_due — cfo@lonestar.example" in flat


def test_briefing_lists_today_and_deals(tmp_path):
    path = _meetings_csv(tmp_path, [
        "2026-07-15,10:30,America/Toronto,30,Peach State,Q3 review,,\n",
        "2026-07-20,09:00,America/Toronto,30,Lone Star,Close call,,\n",
    ])
    md = build_briefing("2026-07-15", load_meetings(path),
                        _store(tmp_path).counts(), overview={"mrr": 10000, "pipeline_leads": 42})
    assert "Peach State" in md.split("## Next meetings")[0]     # today section
    assert "Lone Star" in md.split("## Next meetings")[1]       # upcoming section
    assert "$10,000" in md and "42" in md


def test_write_assistant_outputs_feed_and_briefing(tmp_path, monkeypatch):
    monkeypatch.setenv("FLEETVAULT_DB", str(tmp_path / "accounts.db"))
    out = write_assistant(str(tmp_path / "ops"), "2026-07-15", repo_root=str(tmp_path))
    assert os.path.isfile(out["ics"]) and os.path.isfile(out["briefing"])
    assert out["meetings_total"] == 0 and out["deals_active"] == 0


def test_assistant_agent_runs_in_the_crew(tmp_path, monkeypatch):
    monkeypatch.setenv("FLEETVAULT_DB", str(tmp_path / "accounts.db"))
    from fleetvault.agents import AssistantAgent, OpsContext
    ctx = OpsContext(client="sample", as_of="2026-07-15", ops_dir=str(tmp_path / "ops"))
    r = AssistantAgent().run(ctx)
    assert r.ok and "meetings_today" in r.metrics


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("FLEETVAULT_DB", str(tmp_path / "accounts.db"))
    from fastapi.testclient import TestClient
    from webapp.app import app
    return TestClient(app)


def test_feed_locked_without_token_config(client, monkeypatch):
    monkeypatch.delenv("FLEETVAULT_ASSISTANT_TOKEN", raising=False)
    assert client.get("/assistant.ics").status_code == 503


def test_feed_rejects_bad_token(client, monkeypatch):
    monkeypatch.setenv("FLEETVAULT_ASSISTANT_TOKEN", "s3cret")
    assert client.get("/assistant.ics").status_code == 403
    assert client.get("/assistant.ics?token=wrong").status_code == 403


def test_feed_serves_calendar_with_token(client, monkeypatch):
    monkeypatch.setenv("FLEETVAULT_ASSISTANT_TOKEN", "s3cret")
    resp = client.get("/assistant.ics?token=s3cret")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/calendar")
    assert resp.text.startswith("BEGIN:VCALENDAR")
    assert "X-WR-CALNAME:FleetVault Assistant" in resp.text
