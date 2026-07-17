"""Tests for the FleetVault sender — ramp, timezone window, cadence, suppression,
SAMPLE guard, and dry-run safety. No network: `run` stays in dry-run so nothing
sends, and the planning logic is exercised directly.
"""

from __future__ import annotations

import csv
import os
from datetime import date, datetime
from zoneinfo import ZoneInfo

from fleetvault import sender
from fleetvault.sender import SenderState, daily_ceiling, plan_run, run, load_suppression


COLS = ["company", "contact", "dot_number", "timezone", "touch", "send_day", "subject", "body"]


def _write_csv(path, rows):
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=COLS)
        w.writeheader()
        for r in rows:
            w.writerow(r)


def _row(company="Acme Freight", email="ops@acme.com", tz="America/New_York",
         touch=1, day=0, dot="123"):
    return {"company": company, "contact": email, "dot_number": dot, "timezone": tz,
            "touch": touch, "send_day": day, "subject": "hi", "body": "body {opt}"}


# 9:30 AM Eastern on a Wednesday, in UTC (ET = UTC-4 in July -> 13:30 UTC)
WED_930_ET = datetime(2026, 7, 15, 13, 30, tzinfo=ZoneInfo("UTC"))


def test_ramp_starts_at_five_and_climbs():
    st = SenderState(campaign_start="2026-07-15")
    assert daily_ceiling(st, date(2026, 7, 15)) == 5      # day 1
    assert daily_ceiling(st, date(2026, 7, 16)) == 10     # day 2
    assert daily_ceiling(st, date(2026, 7, 20)) == 30     # capped
    assert daily_ceiling(st, date(2026, 8, 20)) == 30     # never exceeds max


def test_ramp_cap_limits_eligible(tmp_path):
    csv_path = tmp_path / "seq.csv"
    _write_csv(csv_path, [_row(company=f"F{i}", email=f"o{i}@x.com", dot=str(i))
                          for i in range(20)])
    st = SenderState(campaign_start="2026-07-15")
    plans = plan_run(str(csv_path), now_utc=WED_930_ET, state=st,
                     suppression=set(), remaining_today=5)
    assert sum(p.would_send for p in plans) == 5           # only 5 on day one


def test_timezone_window_blocks_outside_hours(tmp_path):
    csv_path = tmp_path / "seq.csv"
    _write_csv(csv_path, [_row(tz="America/Los_Angeles")])   # 9:30 ET = 6:30 PT
    st = SenderState(campaign_start="2026-07-15")
    plans = plan_run(str(csv_path), now_utc=WED_930_ET, state=st,
                     suppression=set(), remaining_today=30)
    assert plans[0].would_send is False
    assert "window" in plans[0].reason


def test_cadence_blocks_early_touches(tmp_path):
    csv_path = tmp_path / "seq.csv"
    _write_csv(csv_path, [_row(touch=2, day=4)])
    st = SenderState(campaign_start="2026-07-15")          # day 0
    plans = plan_run(str(csv_path), now_utc=WED_930_ET, state=st,
                     suppression=set(), remaining_today=30)
    assert plans[0].would_send is False
    assert "cadence" in plans[0].reason


def test_suppression_blocks_send(tmp_path):
    csv_path = tmp_path / "seq.csv"
    _write_csv(csv_path, [_row(email="ops@acme.com")])
    st = SenderState(campaign_start="2026-07-15")
    plans = plan_run(str(csv_path), now_utc=WED_930_ET, state=st,
                     suppression={"ops@acme.com"}, remaining_today=30)
    assert plans[0].would_send is False
    assert "suppress" in plans[0].reason


def test_suppression_matches_domain(tmp_path):
    csv_path = tmp_path / "seq.csv"
    _write_csv(csv_path, [_row(email="ceo@acme.com")])
    st = SenderState(campaign_start="2026-07-15")
    plans = plan_run(str(csv_path), now_utc=WED_930_ET, state=st,
                     suppression={"acme.com"}, remaining_today=30)
    assert plans[0].would_send is False


def test_sample_rows_never_send(tmp_path):
    csv_path = tmp_path / "seq.csv"
    _write_csv(csv_path, [_row(company="SAMPLE Freight Co", email="x@sample.com")])
    st = SenderState(campaign_start="2026-07-15")
    plans = plan_run(str(csv_path), now_utc=WED_930_ET, state=st,
                     suppression=set(), remaining_today=30)
    assert plans[0].would_send is False
    assert "SAMPLE" in plans[0].reason


def test_already_sent_not_resent(tmp_path):
    csv_path = tmp_path / "seq.csv"
    _write_csv(csv_path, [_row(dot="123", touch=1)])
    st = SenderState(campaign_start="2026-07-15", sent={"123|1": "2026-07-15T13:30:00+00:00"})
    plans = plan_run(str(csv_path), now_utc=WED_930_ET, state=st,
                     suppression=set(), remaining_today=30)
    assert plans[0].would_send is False
    assert "already sent" in plans[0].reason


def test_run_defaults_to_dry_run(tmp_path, monkeypatch):
    csv_path = tmp_path / "seq.csv"
    _write_csv(csv_path, [_row()])
    monkeypatch.delenv("FLEETVAULT_SEND_LIVE", raising=False)
    summary = run(str(csv_path), out_dir=str(tmp_path), live=True, now_utc=WED_930_ET)
    assert summary["mode"] == "DRY-RUN"       # env opt-in absent -> never live
    assert summary["sent"] == 0
    assert os.path.isfile(tmp_path / "sender_log.json")


def test_eligible_row_would_send_in_dry_run(tmp_path):
    csv_path = tmp_path / "seq.csv"
    _write_csv(csv_path, [_row()])
    summary = run(str(csv_path), out_dir=str(tmp_path), live=False, now_utc=WED_930_ET)
    assert summary["eligible_now"] == 1
    assert summary["daily_ceiling"] == 5


def test_load_suppression_ignores_comments(tmp_path):
    p = tmp_path / "supp.txt"
    p.write_text("# header\nops@acme.com\n\nACME2.com\n")
    s = load_suppression(str(p))
    assert "ops@acme.com" in s and "acme2.com" in s and "# header" not in s


# --- coverage for the non-sending plumbing (state, window, message build) ------

def test_state_round_trips_through_disk(tmp_path):
    path = str(tmp_path / "ops" / "sender_state.json")
    state = SenderState(campaign_start="2026-07-10",
                        sent={"123|1": "2026-07-10T13:00:00+00:00"},
                        per_day={"2026-07-10": 5})
    state.save(path)
    loaded = SenderState.load(path, today="2026-07-16")
    assert loaded.campaign_start == "2026-07-10"       # not reset to today
    assert loaded.sent == state.sent and loaded.per_day == state.per_day


def test_window_blocks_weekends_and_survives_bad_timezone(tmp_path):
    csv_path = str(tmp_path / "seq.csv")
    _write_csv(csv_path, [_row()])
    sat_930_et = datetime(2026, 7, 18, 13, 30, tzinfo=ZoneInfo("UTC"))  # Saturday
    plans = plan_run(csv_path, now_utc=sat_930_et,
                     state=SenderState(campaign_start="2026-07-18"),
                     suppression=set(), remaining_today=5)
    assert not plans[0].would_send and "window" in plans[0].reason

    _write_csv(csv_path, [_row(tz="Not/AZone")])        # falls back to Eastern
    plans = plan_run(csv_path, now_utc=WED_930_ET,
                     state=SenderState(campaign_start="2026-07-15"),
                     suppression=set(), remaining_today=5)
    assert plans[0].would_send                           # bad tz never crashes


def test_blank_email_is_treated_as_suppressed(tmp_path):
    csv_path = str(tmp_path / "seq.csv")
    _write_csv(csv_path, [_row(email="")])
    plans = plan_run(csv_path, now_utc=WED_930_ET,
                     state=SenderState(campaign_start="2026-07-15"),
                     suppression=set(), remaining_today=5)
    assert not plans[0].would_send and "suppressed" in plans[0].reason


def test_build_message_carries_compliance_headers():
    plan = sender.SendPlan(company="Acme", to_email="ops@acme.com", touch=1,
                           subject="hello", body="text", timezone="America/New_York")
    msg = sender._build_message(plan, "nico@getfleetvault.com", "nico@getfleetvault.com")
    assert msg["To"] == "ops@acme.com" and msg["Subject"] == "hello"
    assert "getfleetvault.com" in msg["Message-ID"]
    assert msg["Reply-To"] == "nico@getfleetvault.com"
    assert "FleetVault" in msg["From"]


def test_live_flag_without_smtp_creds_errors_without_sending(tmp_path, monkeypatch):
    """live=True + env opt-in but no credentials: an error is recorded and no
    SMTP connection is ever attempted (nothing to send with)."""
    csv_path = str(tmp_path / "seq.csv")
    _write_csv(csv_path, [_row()])
    monkeypatch.setenv("FLEETVAULT_SEND_LIVE", "1")
    monkeypatch.delenv("FLEETVAULT_SMTP_USER", raising=False)
    monkeypatch.delenv("FLEETVAULT_SMTP_PASSWORD", raising=False)

    import smtplib
    def boom(*a, **k):
        raise AssertionError("SMTP must not be constructed without creds")
    monkeypatch.setattr(smtplib, "SMTP", boom)

    summary = run(csv_path, out_dir=str(tmp_path / "ops"), live=True, now_utc=WED_930_ET)
    assert summary["mode"] == "LIVE"
    assert summary["sent"] == 0
    assert any("SMTP_USER/PASSWORD" in e for e in summary["errors"])


def test_live_send_records_the_key_plan_run_dedupes_on(tmp_path, monkeypatch):
    """Regression: a second live run must NOT re-send — the sent-state key must
    match plan_run's dot|touch dedupe key. SMTP is fully mocked; nothing sends."""
    csv_path = str(tmp_path / "seq.csv")
    _write_csv(csv_path, [_row(dot="777")])
    ops = str(tmp_path / "ops")
    monkeypatch.setenv("FLEETVAULT_SEND_LIVE", "1")
    monkeypatch.setenv("FLEETVAULT_SMTP_USER", "nico@getfleetvault.com")
    monkeypatch.setenv("FLEETVAULT_SMTP_PASSWORD", "x" * 16)

    sent_messages = []

    class FakeSMTP:
        def __init__(self, *a, **k): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def starttls(self, **k): pass
        def login(self, *a): pass
        def send_message(self, msg): sent_messages.append(msg["To"])

    import smtplib
    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)

    first = run(csv_path, out_dir=ops, live=True, now_utc=WED_930_ET)
    assert first["sent"] == 1 and sent_messages == ["ops@acme.com"]

    # State must be keyed by dot|touch (what plan_run checks)
    state = SenderState.load(os.path.join(ops, "sender_state.json"), "2026-07-15")
    assert "777|1" in state.sent

    second = run(csv_path, out_dir=ops, live=True, now_utc=WED_930_ET)
    assert second["sent"] == 0                      # no re-send
    assert sent_messages == ["ops@acme.com"]        # SMTP called exactly once
    assert second["skips"].get("already sent") == 1


def test_officer_name_without_address_never_sends(tmp_path):
    """A row whose contact is a NAME (no email column, no @) must be suppressed,
    never attempted as an SMTP recipient."""
    csv_path = str(tmp_path / "seq.csv")
    row = _row(); row["contact"] = "Maria Gonzalez"       # name, not an address
    _write_csv(csv_path, [row])
    plans = plan_run(csv_path, now_utc=WED_930_ET,
                     state=SenderState(campaign_start="2026-07-15"),
                     suppression=set(), remaining_today=5)
    assert not plans[0].would_send and "suppressed" in plans[0].reason


def test_email_column_preferred_over_contact(tmp_path):
    csv_path = str(tmp_path / "seq.csv")
    row = _row(); row["contact"] = "Maria Gonzalez"
    cols = COLS + ["email"]
    with open(csv_path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader(); w.writerow({**row, "email": "MARIA@acmefreight.com"})
    plans = plan_run(csv_path, now_utc=WED_930_ET,
                     state=SenderState(campaign_start="2026-07-15"),
                     suppression=set(), remaining_today=5)
    assert plans[0].would_send and plans[0].to_email == "maria@acmefreight.com"
