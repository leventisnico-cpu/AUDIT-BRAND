"""Pipeline orchestration shared by the CLI: ingest -> analyze -> report.

Each stage persists its artifacts into the client's ``output/`` directory so a
run is fully reproducible and auditable from disk.
"""

from __future__ import annotations

import glob
import os
from typing import Optional

from .analysis import AuditResult, run_analysis
from .config import ClientConfig, load_client_config
from .ingest import IngestResult, ingest_all
from .report import build_report


def ensure_sample_data(cfg: ClientConfig) -> Optional[dict]:
    """For demo clients, generate raw data if it's missing.

    Any client whose config carries a ``sample_data:`` block (e.g.
    ``sample_data: {trucks: 240}``) gets a generated fleet of that size, so demo
    profiles at any scale need no committed CSVs."""
    has_csv = glob.glob(os.path.join(cfg.raw_dir, "*.csv"))
    if has_csv:
        return None
    gen = cfg.data.get("sample_data")
    if isinstance(gen, dict):
        from sample_data.generator import generate_sample_data
        return generate_sample_data(cfg.raw_dir, trucks=int(gen.get("trucks", 46)))
    # Only the literal clients/sample directory auto-generates demo data — a
    # REAL client whose display name happens to start with "Sample..." must
    # never get fake CSVs injected into a real audit.
    if os.path.basename(cfg.root) == "sample":
        from sample_data.generator import generate_sample_data
        return generate_sample_data(cfg.raw_dir)
    return None


def run_ingest(cfg: ClientConfig) -> IngestResult:
    ensure_sample_data(cfg)
    return ingest_all(cfg)


def run_analyze(cfg: ClientConfig, feeds: Optional[IngestResult] = None) -> AuditResult:
    if feeds is None:
        feeds = run_ingest(cfg)
    res = run_analysis(cfg, feeds)
    _write_analysis_artifacts(cfg, res)
    return res


def run_report(cfg: ClientConfig, res: Optional[AuditResult] = None, make_pdf: bool = True) -> dict:
    if res is None:
        res = run_analyze(cfg)
    return build_report(res, cfg.output_dir, make_pdf=make_pdf)


def _write_analysis_artifacts(cfg: ClientConfig, res: AuditResult) -> dict:
    out = cfg.output_dir
    paths = {}
    paths["audit_trail"] = res.trail.write_csv(os.path.join(out, "audit_trail.csv"))

    res.lanes.lanes.to_csv(os.path.join(out, "lane_pnl.csv"), index=False)
    res.lanes.customers.to_csv(os.path.join(out, "customer_pnl.csv"), index=False)
    res.cashflow.forecast.to_csv(os.path.join(out, "cash_forecast_13wk.csv"), index=False)
    res.cashflow.by_customer.to_csv(os.path.join(out, "customer_payment_behavior.csv"), index=False)
    res.detention.unbilled_stops.to_csv(os.path.join(out, "unbilled_detention.csv"), index=False)
    # Always write (even if empty) so the documented artifact is never silently absent.
    res.fees.unit_burn.to_csv(os.path.join(out, "fuel_unit_burn.csv"), index=False)

    import csv
    with open(os.path.join(out, "findings_summary.csv"), "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["category", "label", "monthly_impact", "annual_impact", "recoverability"])
        for c in res.recovery_plan:
            w.writerow([c.key, c.label, round(c.monthly, 2), round(c.monthly * 12, 2), c.recoverability])
        w.writerow(["total", "Total recoverable margin", round(res.total_monthly, 2),
                    round(res.total_annual, 2), ""])
    return paths


def load_config(client: str) -> ClientConfig:
    return load_client_config(client)
