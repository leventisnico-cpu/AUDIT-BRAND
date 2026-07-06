"""Executive overview — aggregate the whole brand's live state into the numbers
a CEO watches: recoverable value found and recovered, client roster and stage,
recurring revenue, the lead pipeline, and recent activity.

Everything here is read from real on-disk state (client configs, generated
findings, Recovered Value ledgers, portal runs, and the fmcsa prospect list), so
the deck reflects operations as they actually happen — nothing is hard-coded.
"""

from __future__ import annotations

import csv
import glob
import json
import os
from datetime import datetime, timezone
from typing import Optional

import yaml

from .config import CLIENTS_DIR, REPO_ROOT

# Commercial model (mirrors billing / the pricing page).
COMMAND_MRR = 10000.0     # $/month per Command subscriber
AUDIT_FEE = 1500.0        # one-time audit fee


def _read_csv(path: str) -> list:
    if not os.path.isfile(path):
        return []
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def _mtime(path: str) -> Optional[float]:
    try:
        return os.path.getmtime(path)
    except OSError:
        return None


def _fmt_ts(ts: Optional[float]) -> str:
    if not ts:
        return "—"
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d %H:%M")


def _f(v) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def _client_record(cdir: str) -> Optional[dict]:
    cfg_path = os.path.join(cdir, "config.yaml")
    if not os.path.isfile(cfg_path):
        return None
    try:
        with open(cfg_path, encoding="utf-8") as fh:
            data = yaml.safe_load(fh) or {}
    except Exception:
        data = {}
    name = (data.get("client", {}) or {}).get("name") or os.path.basename(cdir)

    out = os.path.join(cdir, "output")
    findings = {r["category"]: r for r in _read_csv(os.path.join(out, "findings_summary.csv"))}
    ledger = _read_csv(os.path.join(cdir, "command", "recovered_value_ledger.csv"))

    on_command = bool(ledger)
    has_findings = bool(findings)
    stage = "command" if on_command else ("audited" if has_findings else "prospect")

    if ledger:
        identified = sum(_f(r.get("monthly_impact")) for r in ledger)
        recovered = sum(_f(r.get("recovered_monthly")) for r in ledger if r.get("status") == "recovered")
    else:
        total = findings.get("total")
        identified = _f(total.get("monthly_impact")) if total else 0.0
        recovered = 0.0

    losing = 0
    for r in _read_csv(os.path.join(out, "lane_pnl.csv")):
        if _f(r.get("net_margin_monthly")) < 0:
            losing += 1

    # last activity = newest artifact touched for this client
    times = [_mtime(p) for p in glob.glob(os.path.join(out, "*")) + glob.glob(os.path.join(cdir, "command", "*"))]
    times = [t for t in times if t]
    last = max(times) if times else _mtime(cfg_path)

    return {
        "name": name, "dir": os.path.basename(cdir), "stage": stage,
        "identified_monthly": round(identified, 2), "recovered_monthly": round(recovered, 2),
        "losing_lanes": losing, "last_updated": last,
    }


def _recent_runs(runs_dir: Optional[str], limit: int = 8) -> list:
    if not runs_dir or not os.path.isdir(runs_dir):
        return []
    runs = []
    for rj in glob.glob(os.path.join(runs_dir, "*", "output", "run.json")):
        try:
            with open(rj, encoding="utf-8") as fh:
                s = json.load(fh)
        except Exception:
            continue
        runs.append({"client": s.get("client", "—"), "total_monthly": _f(s.get("total_monthly")),
                     "run_id": s.get("run_id", ""), "ts": _mtime(rj)})
    runs.sort(key=lambda r: r["ts"] or 0, reverse=True)
    return runs[:limit]


def _pipeline_leads(repo_root: str) -> int:
    path = os.path.join(repo_root, "prospects.csv")
    rows = _read_csv(path)
    return len(rows)


def collect_overview(clients_dir: str = CLIENTS_DIR, runs_dir: Optional[str] = None,
                     repo_root: str = REPO_ROOT) -> dict:
    clients = []
    for cdir in sorted(glob.glob(os.path.join(clients_dir, "*"))):
        if os.path.isdir(cdir):
            rec = _client_record(cdir)
            if rec:
                clients.append(rec)
    clients.sort(key=lambda c: c["identified_monthly"], reverse=True)

    audited = [c for c in clients if c["stage"] in ("audited", "command")]
    on_command = [c for c in clients if c["stage"] == "command"]
    prospects = [c for c in clients if c["stage"] == "prospect"]

    identified_monthly = sum(c["identified_monthly"] for c in clients)
    recovered_monthly = sum(c["recovered_monthly"] for c in clients)
    mrr = len(on_command) * COMMAND_MRR
    audit_revenue = len(audited) * AUDIT_FEE
    runs = _recent_runs(runs_dir)

    kpis = {
        "mrr": mrr,
        "arr": mrr * 12,
        "audit_revenue_booked": audit_revenue,
        "recovered_for_clients_monthly": round(recovered_monthly, 2),
        "identified_for_clients_monthly": round(identified_monthly, 2),
        "clients_total": len(clients),
        "clients_on_command": len(on_command),
        "clients_audited": len(audited),
        "clients_prospect": len(prospects),
        "pipeline_leads": _pipeline_leads(repo_root),
        "open_losing_lanes": sum(c["losing_lanes"] for c in clients),
        "audits_delivered": len(audited),
    }
    # recovery progress (banked vs found)
    kpis["recovery_pct"] = round(100 * recovered_monthly / identified_monthly, 1) if identified_monthly else 0.0

    return {"generated_at": None, "kpis": kpis, "clients": clients, "recent_runs": runs,
            "fmt_ts": _fmt_ts}
