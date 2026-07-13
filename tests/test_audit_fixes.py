"""Regression tests for the full-OS audit findings (engine, dashboard, ops)."""

import json
from datetime import datetime, timezone

import pandas as pd
import pytest

from fleetvault.accounts import AccountStore
from fleetvault.audit_trail import AuditTrail
from fleetvault.config import load_client_config


def _ts(y, m, d):
    return int(datetime(y, m, d, tzinfo=timezone.utc).timestamp())


# --- engine ---------------------------------------------------------------

def test_one_unparseable_in_network_row_does_not_crash_the_fee_audit(tmp_path, monkeypatch):
    """Under-gate bad boolean rows must leave a REAL boolean dtype behind —
    object dtype turns ~mask into int invert and KeyErrors the fee audit."""
    import shutil, os
    from fleetvault.ingest.loaders import load_feed
    from fleetvault.pipeline import ensure_sample_data
    cfg = load_client_config("sample")
    ensure_sample_data(cfg)
    src_dir = cfg.raw_dir
    work = tmp_path / "raw"
    shutil.copytree(src_dir, work)
    fuel_csv = work / "fuel.csv"
    df = pd.read_csv(fuel_csv, dtype=str)
    df.loc[0, "in_network"] = "maybe"          # one bad row, well under the 5% gate
    df.to_csv(fuel_csv, index=False)
    monkeypatch.setattr(cfg, "raw_dir", str(work))

    fuel = load_feed(cfg, "fuel")
    assert str(fuel["in_network"].dtype) == "boolean"
    oon = fuel[~fuel["in_network"].fillna(True)]           # the fee_audit mask
    assert len(oon) >= 0                                    # no KeyError


def test_blank_required_boolean_fails_the_row_not_defaults_to_false():
    from fleetvault.ingest.loaders import _to_bool
    assert _to_bool("") is None                             # missing, not "out-of-network"
    assert _to_bool("0") is False and _to_bool("yes") is True


def test_pinned_date_format_does_not_brick_timestamp_columns(tmp_path):
    """A client's date-only pinned format must not hard-fail ELD timestamps."""
    import os
    from fleetvault.ingest.loaders import load_feed
    cfg = load_client_config("sample")
    raw = tmp_path / "raw"; raw.mkdir()
    (raw / "eld_dwell.csv").write_text(
        "load_id,unit,stop,arrive,depart\n"
        "L1,U01,DALLAS,03/15/2026 09:30,03/15/2026 14:45\n"
        "L2,U01,HOUSTON,03/16/2026 08:00,03/16/2026 10:30\n")
    object.__setattr__(cfg, "raw_dir", str(raw)) if hasattr(cfg, "__dataclass_fields__") else None
    cfg.raw_dir = str(raw)
    cfg.data.setdefault("parsing", {})["date_format"] = "%m/%d/%Y"   # date-only pin
    eld = load_feed(cfg, "eld_dwell")
    assert len(eld) == 2                                     # gate passed
    assert eld["arrive"].dt.hour.tolist() == [9, 8]          # times survived


def test_breakeven_trail_inputs_reconstruct_with_zero_loaded_miles_row():
    from fleetvault.analysis.true_cpm import compute_true_cpm
    cfg = load_client_config("sample")
    settlements = pd.DataFrame({
        "date": pd.to_datetime(["2026-03-01", "2026-03-30"]),
        "origin": ["A", "B"], "dest": ["B", "A"], "customer": ["X", "X"],
        "rate": [1000.0, 0.0],
        "loaded_miles": [500.0, 0.0],           # second row: paid repositioning
        "total_miles": [550.0, 400.0],
        "driver_pay": [300.0, 200.0],
    })
    fuel = pd.DataFrame({"date": pd.to_datetime(["2026-03-05"]), "unit": ["U01"],
                         "gallons": [100.0], "price": [4.0], "in_network": [True]})
    trail = AuditTrail()
    compute_true_cpm(cfg, settlements, fuel, trail)
    row = next(r for r in trail.rows if "breakeven" in r["finding"].lower())
    inputs = json.loads(row["inputs"])
    rebuilt = inputs["breakeven_true_cost"] / inputs["breakeven_loaded_miles"]
    assert abs(rebuilt - row["value"]) < 0.01                # trail reconstructs


def test_trail_json_never_contains_bare_nan():
    trail = AuditTrail()
    trail.record("s", "f", "x/y", {"a": float("nan"), "b": [1.0, float("inf")]}, 1.0)
    parsed = json.loads(trail.rows[0]["inputs"])             # must be valid JSON
    assert parsed["a"] is None and parsed["b"][1] is None


def test_cashflow_trail_silent_when_direct_bill_saving_is_zero():
    from fleetvault.analysis.cashflow import compute_cashflow
    from fleetvault.analysis.true_cpm import compute_true_cpm
    from fleetvault.analysis.fee_audit import compute_fee_audit
    cfg = load_client_config("sample")
    settlements = pd.DataFrame({
        "date": pd.to_datetime(["2026-03-01", "2026-03-15", "2026-03-30"]),
        "origin": ["A"] * 3, "dest": ["B"] * 3,
        "customer": ["FASTPAY", "FASTPAY", "OTHER"],
        "rate": [5000.0, 5000.0, 1000.0],
        "loaded_miles": [500.0] * 3, "total_miles": [550.0] * 3,
        "driver_pay": [300.0] * 3,
        "days_to_pay": [10.0, 12.0, 50.0],       # FASTPAY qualifies as candidate
    })
    fuel = pd.DataFrame({"date": pd.to_datetime(["2026-03-05"]), "unit": ["U01"],
                         "gallons": [100.0], "price": [4.0], "in_network": [True]})
    factoring = pd.DataFrame({                    # FASTPAY never factored -> saving 0
        "date": pd.to_datetime(["2026-03-10"]), "customer": ["OTHER"],
        "invoice_amt": [1000.0], "fee": [30.0], "wire_fees": [15.0],
        "days_to_pay": [50.0],
    })
    trail = AuditTrail()
    tcpm = compute_true_cpm(cfg, settlements, fuel, trail)
    fees = compute_fee_audit(cfg, factoring, fuel, tcpm, trail)
    result = compute_cashflow(cfg, settlements, factoring, tcpm, fees, trail)
    direct_bill_rows = [r for r in trail.rows if "Direct-bill" in r["finding"]]
    if result.direct_bill_candidate is None:
        assert direct_bill_rows == []            # trail never names a dropped finding
    else:
        assert len(direct_bill_rows) == 1


# --- dashboard ---------------------------------------------------------------

def test_same_month_signup_and_cancel_does_not_tank_retention(tmp_path):
    from fleetvault.dashboard import net_retention
    store = AccountStore(str(tmp_path / "a.db"))
    store.upsert("steady@x.example", "command", subscription_id="s1", now=_ts(2026, 5, 1))
    store.upsert("flash@x.example", "command", subscription_id="s2", now=_ts(2026, 6, 5))
    store.set_status_by_subscription("s2", "canceled", now=_ts(2026, 6, 20))
    june = next(r for r in net_retention(months=2, store=store, now=_ts(2026, 6, 30))
                if r["month"] == "2026-06")
    # Starting cohort = 1 (steady), same-month flash signup/cancel is not its churn
    assert june["clients_start"] == 1 and june["clients_lost"] == 0
    assert june["net_retention_pct"] == 100.0


def test_mrr_follows_the_accounts_store_once_it_has_accounts(tmp_path, monkeypatch):
    monkeypatch.setenv("FLEETVAULT_DB", str(tmp_path / "a.db"))
    store = AccountStore()
    store.upsert("a@x.example", "command", subscription_id="s1", now=_ts(2026, 6, 1))
    store.upsert("b@x.example", "command", subscription_id="s2", now=_ts(2026, 6, 1))
    from fleetvault import dashboard
    assert dashboard.collect_overview()["kpis"]["mrr"] == 20000.0
    store.set_status_by_subscription("s2", "canceled", now=_ts(2026, 7, 1))
    assert dashboard.collect_overview()["kpis"]["mrr"] == 10000.0   # churn drops MRR


# --- ops layer ---------------------------------------------------------------

def test_unknown_only_agent_name_is_an_error(tmp_path):
    from fleetvault.agents import OpsContext, run_operations
    ctx = OpsContext(client="sample", as_of="2026-07-13", ops_dir=str(tmp_path / "ops"))
    with pytest.raises(ValueError, match="unknown agent"):
        run_operations(client="sample", only=["Prospecter"], ctx=ctx)


def test_marketing_rotation_survives_53_week_iso_years():
    from fleetvault.marketing import plan_for
    # 2026 has 53 ISO weeks; consecutive Mondays across the boundary must alternate
    a = plan_for("2026-12-28")
    b = plan_for("2027-01-04")
    assert a["slot"] != b["slot"]


def test_ics_lines_fold_within_75_octets():
    from fleetvault.assistant import build_assistant_ics
    meetings = [{"start": datetime(2026, 7, 15, 13, 0, tzinfo=timezone.utc),
                 "end": datetime(2026, 7, 15, 14, 0, tzinfo=timezone.utc),
                 "client": "🤝 Very Long Client Name With Émøjí And Accents",
                 "topic": "An extremely long topic line meant to force folding",
                 "location": "Zoom", "notes": "x" * 300}]
    ics = build_assistant_ics(meetings, [])
    for line in ics.split("\r\n"):
        assert len(line.encode("utf-8")) <= 75


def test_prospector_defuses_formula_cells(tmp_path):
    import fmcsa_prospector as fp
    carriers = [{"legal_name": "=CMD()", "dba_name": "@BAD", "dot_number": "1",
                 "_power_units": 40, "phy_state": "TX"}]
    p1, p2 = tmp_path / "p.csv", tmp_path / "e.csv"
    fp.write_outputs(carriers, str(p1), str(p2))
    import csv as _csv
    row = next(_csv.DictReader(open(p1)))
    assert not row["legal_name"].startswith("=")
    assert not row["dba_name"].startswith("@")


def test_prospector_detects_columns_beyond_the_first_row():
    import fmcsa_prospector as fp
    rows = [
        {"dot_number": "1", "legal_name": "A", "nbr_power_unit": "50",
         "phy_state": "TX", "phy_country": "US"},                       # no status key
        {"dot_number": "2", "legal_name": "B", "nbr_power_unit": "60",
         "phy_state": "TX", "phy_country": "US", "status_code": "I"},   # inactive
    ]
    kept = fp.filter_carriers(rows, 20, 150, None)
    # status filtering must be ON (row 2 has the column) and drop the inactive carrier
    assert [r["dot_number"] for r in kept] == ["1"]
