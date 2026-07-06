"""Robustness: a real client's export may omit every optional column, span a
short period, or have no losing lanes. The pipeline must still run and report.
"""

import datetime
import os

from fleetvault.analysis import run_analysis
from fleetvault.ingest import ingest_all
from fleetvault.report import build_report
from .conftest import make_cfg


def _minimal_client(root, losing=False):
    """Build a client whose settlements carry ONLY the required columns."""
    cfg = make_cfg(root)
    for opt in ("load_id", "unit", "detention_billed", "days_to_pay"):
        cfg.data["column_maps"]["settlements"].pop(opt, None)
    cfg.data["column_maps"]["factoring"].pop("customer", None)
    cfg.data["column_maps"]["factoring"].pop("date", None)
    cfg.data["column_maps"]["fuel"].pop("location", None)
    raw = cfg.raw_dir

    rate = 900 if losing else 1400  # 900/500mi = $1.80/mi -> below breakeven
    base = datetime.date(2026, 3, 1)
    with open(os.path.join(raw, "settlements.csv"), "w") as f:
        f.write("date,origin,dest,customer,rate,loaded_miles,total_miles,driver_pay\n")
        for i in range(300):
            dt = base + datetime.timedelta(days=i % 80)
            f.write(f"{dt},Dallas,Memphis,Cust{i % 3},{rate},500,540,250\n")
    with open(os.path.join(raw, "fuel.csv"), "w") as f:
        f.write("date,unit,gallons,price,in_network\n")
        for i in range(180):
            f.write(f"2026-03-10,U{i % 12:02d},120,4.05,{'Y' if i % 20 else 'N'}\n")
    with open(os.path.join(raw, "factoring.csv"), "w") as f:
        f.write("invoice_amt,fee,wire_fees,days_to_pay\n")
        for i in range(60):
            f.write("1400,48,5,35\n")
    with open(os.path.join(raw, "eld_dwell.csv"), "w") as f:
        f.write("load_id,stop,arrive,depart\n")
        for i in range(40):
            f.write(f"L{i},Memphis DC,2026-03-10 08:00,2026-03-10 11:30\n")
    return cfg


def test_minimal_client_runs_without_optional_columns(tmp_path):
    cfg = _minimal_client(tmp_path / "min")
    feeds = ingest_all(cfg)
    res = run_analysis(cfg, feeds)
    # must not crash and must produce a finite total
    assert res.total_monthly >= 0
    # no unit column -> high-burn detection falls back and flags nothing spurious
    assert list(res.fees.high_burn_units["unit"]) == []
    # no fast payer (all 35 days) -> no direct-bill candidate
    assert res.cashflow.direct_bill_candidate is None
    # detention still works purely off the ELD feed
    assert res.detention.flagged_loads == 40


def test_report_builds_on_minimal_client(tmp_path):
    cfg = _minimal_client(tmp_path / "min2")
    res = run_analysis(cfg, ingest_all(cfg))
    out = build_report(res, cfg.output_dir, make_pdf=True)
    assert os.path.isfile(out["docx"])
    assert out.get("pdf") and os.path.isfile(out["pdf"]), out.get("pdf_error")


def test_report_builds_with_no_losing_lanes(tmp_path):
    cfg = _minimal_client(tmp_path / "prof", losing=False)
    res = run_analysis(cfg, ingest_all(cfg))
    # single well-priced lane; the report must render even if nothing loses
    out = build_report(res, cfg.output_dir, make_pdf=False)
    assert os.path.isfile(out["docx"])


def test_direct_bill_saving_uses_actual_factored_fees(tmp_path):
    """A fast payer who is never factored should yield no direct-bill saving."""
    cfg = make_cfg(tmp_path / "db")
    for opt in ("load_id", "unit", "detention_billed"):
        cfg.data["column_maps"]["settlements"].pop(opt, None)
    cfg.data["column_maps"]["fuel"].pop("location", None)
    raw = cfg.raw_dir
    base = datetime.date(2026, 3, 1)
    with open(os.path.join(raw, "settlements.csv"), "w") as f:
        f.write("date,origin,dest,customer,rate,loaded_miles,total_miles,driver_pay,days_to_pay\n")
        for i in range(200):
            dt = base + datetime.timedelta(days=i % 80)
            # FastCo pays in 20 days and is a big share, but is never factored below
            cust = "FastCo" if i % 2 == 0 else "SlowCo"
            dtp = 20 if cust == "FastCo" else 46
            f.write(f"{dt},Dallas,Memphis,{cust},1400,500,540,250,{dtp}\n")
    with open(os.path.join(raw, "fuel.csv"), "w") as f:
        f.write("date,unit,gallons,price,in_network\n")
        for i in range(80):
            f.write(f"2026-03-10,U{i % 8:02d},120,4.05,Y\n")
    with open(os.path.join(raw, "factoring.csv"), "w") as f:
        f.write("date,customer,invoice_amt,fee,wire_fees,days_to_pay\n")
        for i in range(60):  # only SlowCo is factored
            f.write("2026-03-10,SlowCo,1400,48,5,46\n")
    with open(os.path.join(raw, "eld_dwell.csv"), "w") as f:
        f.write("load_id,stop,arrive,depart\n")
        f.write("L0,Memphis DC,2026-03-10 08:00,2026-03-10 11:30\n")
    res = run_analysis(cfg, ingest_all(cfg))
    # FastCo qualifies on speed+share but has zero factored fees -> no saving claimed
    assert res.cashflow.direct_bill_candidate is None
    assert res.cashflow.direct_bill_saving_monthly == 0.0


def test_short_period_warning(tmp_path):
    """A very short audit window must surface a warning, not silently extrapolate."""
    cfg = make_cfg(tmp_path / "short")
    for opt in ("load_id", "unit", "detention_billed", "days_to_pay"):
        cfg.data["column_maps"]["settlements"].pop(opt, None)
    cfg.data["column_maps"]["factoring"].pop("customer", None)
    cfg.data["column_maps"]["fuel"].pop("location", None)
    raw = cfg.raw_dir
    with open(os.path.join(raw, "settlements.csv"), "w") as f:
        f.write("date,origin,dest,customer,rate,loaded_miles,total_miles,driver_pay\n")
        for i in range(40):  # all within a 5-day window
            dt = datetime.date(2026, 3, 1) + datetime.timedelta(days=i % 5)
            f.write(f"{dt},Dallas,Memphis,Cust{i % 3},1400,500,540,250\n")
    with open(os.path.join(raw, "fuel.csv"), "w") as f:
        f.write("date,unit,gallons,price,in_network\n")
        for i in range(20):
            f.write(f"2026-03-02,U{i % 4:02d},120,4.05,Y\n")
    with open(os.path.join(raw, "factoring.csv"), "w") as f:
        f.write("invoice_amt,fee,wire_fees,days_to_pay\n")
        for i in range(10):
            f.write("1400,48,5,35\n")
    with open(os.path.join(raw, "eld_dwell.csv"), "w") as f:
        f.write("load_id,stop,arrive,depart\n")
        f.write("L0,Memphis DC,2026-03-02 08:00,2026-03-02 11:30\n")
    res = run_analysis(cfg, ingest_all(cfg))
    assert res.tcpm.period_warning, "expected a short-period warning"
    assert "day" in res.tcpm.period_warning
