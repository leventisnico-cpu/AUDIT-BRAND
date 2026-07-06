"""Audit trail traceability + report artifact generation."""

import csv
import json
import os


def test_audit_trail_has_total_matching_categories(audit):
    _, _, res = audit
    frame = res.trail.to_frame()
    total_rows = frame[frame["finding"] == "Total recoverable margin"]
    assert len(total_rows) == 1
    trail_total = float(total_rows.iloc[0]["value"])
    assert abs(trail_total - res.total_monthly) < 1.0


def test_audit_trail_rows_are_self_describing(audit):
    _, _, res = audit
    frame = res.trail.to_frame()
    assert len(frame) > 8
    for _, row in frame.iterrows():
        assert row["section"] and row["finding"] and row["formula"]
        inputs = json.loads(row["inputs"])  # must be valid JSON
        assert isinstance(inputs, dict)


def test_pipeline_writes_all_artifacts(tmp_path):
    from sample_data.generator import generate_sample_data
    from fleetvault.pipeline import run_analyze
    from .conftest import make_cfg

    cfg = make_cfg(tmp_path)
    generate_sample_data(cfg.raw_dir)
    run_analyze(cfg)
    for name in [
        "audit_trail.csv", "findings_summary.csv", "lane_pnl.csv",
        "customer_pnl.csv", "cash_forecast_13wk.csv",
        "customer_payment_behavior.csv", "unbilled_detention.csv",
    ]:
        p = os.path.join(cfg.output_dir, name)
        assert os.path.isfile(p) and os.path.getsize(p) > 0, name


def test_findings_summary_total_row(tmp_path):
    from sample_data.generator import generate_sample_data
    from fleetvault.pipeline import run_analyze
    from .conftest import make_cfg

    cfg = make_cfg(tmp_path)
    generate_sample_data(cfg.raw_dir)
    res = run_analyze(cfg)
    with open(os.path.join(cfg.output_dir, "findings_summary.csv")) as fh:
        rows = list(csv.DictReader(fh))
    total = [r for r in rows if r["category"] == "total"][0]
    assert abs(float(total["monthly_impact"]) - res.total_monthly) < 1.0


def test_forecast_is_13_weeks(audit):
    _, _, res = audit
    assert len(res.cashflow.forecast) == 13
    assert list(res.cashflow.forecast["week"]) == list(range(1, 14))


def test_build_report_produces_docx(tmp_path):
    from sample_data.generator import generate_sample_data
    from fleetvault.pipeline import run_analyze
    from fleetvault.report import build_report
    from .conftest import make_cfg

    cfg = make_cfg(tmp_path)
    generate_sample_data(cfg.raw_dir)
    res = run_analyze(cfg)
    out = build_report(res, cfg.output_dir, make_pdf=True)
    assert os.path.isfile(out["docx"]) and os.path.getsize(out["docx"]) > 5000
    # a PDF should be produced by one of the engines
    assert out.get("pdf") and os.path.isfile(out["pdf"]), out.get("pdf_error")
