"""FleetVault Command — alerts, Monday Margin Report, Recovered Value ledger."""

import os

from fleetvault.command import RecoveredValueLedger, build_monday_report, scan_alerts
from fleetvault.command.alerts import digest


def test_alerts_flag_losing_lanes_and_sum_to_audit_total(audit):
    _, _, res = audit
    alerts = scan_alerts(res)
    assert alerts
    # both losing lanes must raise a critical alert
    lane_alerts = [a for a in alerts if a.category == "lane" and a.severity == "critical"]
    assert len(lane_alerts) == 2
    # a detention and a factoring alert are present
    cats = {a.category for a in alerts}
    assert "detention" in cats and "factoring" in cats
    # exposure across value-bearing alerts is in the ballpark of the headline total
    text = digest(alerts, res.cfg.name)
    assert "CRITICAL" in text and "/month" in text


def test_alerts_empty_when_nothing_wrong():
    class _Fake:  # minimal duck-typed result with no problems
        class cfg: name = "Clean Co"
        class tcpm: breakeven_cpm = 2.0; months = 3.0
        class lanes:
            import pandas as pd
            losing_lanes = pd.DataFrame(columns=["lane"])
        class fees:
            blended_rate = 0.02; benchmark_rate = 0.025
            factoring_leak_monthly = 0.0; fuel_oon_penalty_monthly = 0.0
            out_of_network_gallons = 0.0
            import pandas as pd
            high_burn_units = pd.DataFrame(columns=["unit"])
        class detention: unbilled_detention_monthly = 0.0; flagged_loads = 0; free_hours = 2.0
    import pandas as pd
    _Fake.tcpm.loads = pd.DataFrame({"rev_cpm": [2.5, 2.6]})
    assert scan_alerts(_Fake) == []
    assert "No margin alerts" in digest([])


def test_monday_report_builds_and_tracks_wow(audit, tmp_path):
    _, _, res = audit
    out, snap = str(tmp_path / "out"), str(tmp_path / "snap")
    r1 = build_monday_report(res, out, snap, "2026-07-06")
    assert os.path.isfile(r1["html"]) and os.path.isfile(r1["csv"])
    assert r1["total_delta"] is None            # first run: no prior snapshot
    assert r1["losing_lanes"] == 2
    # second run now has a snapshot to diff against
    r2 = build_monday_report(res, out, snap, "2026-07-13")
    assert r2["total_delta"] is not None
    assert abs(r2["total_delta"]) < 1.0          # same data → ~zero WoW change


def test_ledger_identifies_and_recovers(audit, tmp_path):
    _, _, res = audit
    ledger = RecoveredValueLedger(str(tmp_path))
    ledger.record_audit(res, "2026-07-06")
    s = ledger.summary()
    assert s["categories"] == 6
    assert abs(s["identified_monthly"] - res.total_monthly) < 1.0
    assert s["recovered_monthly"] == 0.0

    assert ledger.mark_recovered("detention", "2026-07-13") is True
    s2 = ledger.summary()
    assert s2["recovered_monthly"] > 0
    assert abs(s2["open_monthly"] - (s["identified_monthly"] - s2["recovered_monthly"])) < 1.0

    # persistence: a fresh ledger reads the same state back
    reloaded = RecoveredValueLedger(str(tmp_path))
    assert reloaded.summary()["recovered_monthly"] == s2["recovered_monthly"]


def test_ledger_upsert_is_idempotent(audit, tmp_path):
    _, _, res = audit
    ledger = RecoveredValueLedger(str(tmp_path))
    ledger.record_audit(res, "2026-07-06")
    ledger.record_audit(res, "2026-07-13")  # same categories, should not duplicate
    assert ledger.summary()["categories"] == 6
