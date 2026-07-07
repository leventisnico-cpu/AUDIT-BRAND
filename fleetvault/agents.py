"""Autonomous worker agents that operate FleetVault's daily tasks.

Each agent owns one job in the operating loop and runs unattended on a schedule:

    Prospector      → refresh the lead pipeline (fmcsa carrier census)
    Analyst         → run the Margin Leak Audit on each client with data
    CommandOfficer  → weekly Monday report, alerts digest, recovered-value ledger
    Outreach        → draft first-touch outreach for the top fresh prospects
    CFO             → roll the whole brand up into an operations digest

`run_operations()` runs the crew in order, tolerates any single agent failing,
and writes a dated + `latest` ops digest (JSON) the CEO deck reads back. It's
deterministic and offline-friendly (Prospector can use a local census file), so
it runs the same in CI as in production; wire it to real client data + a real
census download and it runs the business day to day.
"""

from __future__ import annotations

import csv
import json
import os
import subprocess
import sys
from dataclasses import dataclass, field
from typing import List, Optional

from .config import CLIENTS_DIR, REPO_ROOT


@dataclass
class OpsContext:
    client: str
    as_of: str
    repo_root: str = REPO_ROOT
    clients_dir: str = CLIENTS_DIR
    runs_dir: Optional[str] = None
    census_file: Optional[str] = None
    ops_dir: Optional[str] = None
    cache: dict = field(default_factory=dict)

    def __post_init__(self):
        if self.ops_dir is None:
            self.ops_dir = os.path.join(self.repo_root, "operations")
        if self.census_file is None:
            self.census_file = os.path.join(self.repo_root, "sample_data", "sample_census.csv")
        os.makedirs(self.ops_dir, exist_ok=True)


@dataclass
class AgentResult:
    agent: str
    role: str
    ok: bool
    summary: str
    metrics: dict = field(default_factory=dict)


class WorkerAgent:
    name = "agent"
    role = ""

    def run(self, ctx: OpsContext) -> AgentResult:  # pragma: no cover - overridden
        raise NotImplementedError

    def _fail(self, msg: str) -> AgentResult:
        return AgentResult(self.name, self.role, False, msg)


class ProspectorAgent(WorkerAgent):
    name = "Prospector"
    role = "Refresh the lead pipeline"

    def run(self, ctx: OpsContext) -> AgentResult:
        out = os.path.join(ctx.repo_root, "prospects.csv")
        script = os.path.join(ctx.repo_root, "fmcsa_prospector.py")
        cmd = [sys.executable, script, "--file", ctx.census_file, "--output", out,
               "--email-finder-output", os.path.join(ctx.ops_dir, "email_finder_upload.csv")]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        if proc.returncode != 0:
            return self._fail(f"prospector failed: {(proc.stderr or proc.stdout)[:200]}")
        n = max(0, sum(1 for _ in open(out, encoding="utf-8")) - 1) if os.path.isfile(out) else 0
        return AgentResult(self.name, self.role, True,
                           f"{n} carrier prospects in the pipeline", {"leads": n})


class AnalystAgent(WorkerAgent):
    name = "Analyst"
    role = "Run the Margin Leak Audit"

    def run(self, ctx: OpsContext) -> AgentResult:
        from .config import load_client_config
        from .pipeline import run_analyze, run_report
        cfg = load_client_config(ctx.client)
        res = run_analyze(cfg)
        run_report(cfg, res, make_pdf=True)
        ctx.cache["res"] = res
        ctx.cache["cfg"] = cfg
        return AgentResult(self.name, self.role, True,
                           f"{ctx.client}: ${res.total_monthly:,.0f}/mo recoverable across "
                           f"{len(res.categories)} categories",
                           {"client": cfg.name, "total_monthly": round(res.total_monthly, 2)})


class CommandOfficerAgent(WorkerAgent):
    name = "CommandOfficer"
    role = "Weekly report, alerts & recovered-value ledger"

    def run(self, ctx: OpsContext) -> AgentResult:
        from .command import build_monday_report, scan_alerts, RecoveredValueLedger
        res = ctx.cache.get("res")
        cfg = ctx.cache.get("cfg")
        if res is None or cfg is None:
            from .config import load_client_config
            from .pipeline import run_analyze
            cfg = load_client_config(ctx.client)
            res = run_analyze(cfg)
        alerts = scan_alerts(res)
        report = build_monday_report(res, cfg.output_dir, os.path.join(cfg.root, "command"), ctx.as_of)
        ledger = RecoveredValueLedger(cfg.root)
        ledger.record_audit(res, ctx.as_of)
        crit = sum(1 for a in alerts if a.severity == "critical")
        return AgentResult(self.name, self.role, True,
                           f"{len(alerts)} alerts ({crit} critical); Monday report refreshed",
                           {"alerts": len(alerts), "critical": crit,
                            "monday_report": report["html"]})


class OutreachAgent(WorkerAgent):
    name = "Outreach"
    role = "Draft first-touch outreach"

    TEMPLATE = ("Hi {name}, I ran a quick read on {company}: fleets your size "
                "(~{trucks} trucks) are typically leaking ~$12k/month to unprofitable "
                "lanes, unbilled detention, and factoring drift that never shows on the P&L. "
                "We find it in a 90-day Margin Leak Audit — flat $1,500, credited to month one. "
                "Worth a 15-minute look at your numbers? — FleetVault")

    def run(self, ctx: OpsContext) -> AgentResult:
        prospects = os.path.join(ctx.repo_root, "prospects.csv")
        if not os.path.isfile(prospects):
            return AgentResult(self.name, self.role, True, "no prospects yet — skipped", {"drafts": 0})
        rows = list(csv.DictReader(open(prospects, encoding="utf-8")))
        top = rows[:25]  # prospects.csv is already sorted by power units, desc
        drafts = []
        for r in top:
            company = r.get("legal_name") or r.get("dba_name") or r.get("name") or "your fleet"
            officer = (r.get("officer_name") or "").split()[0] if r.get("officer_name") else "there"
            trucks = r.get("power_units") or r.get("trucks") or "your"
            drafts.append({"company": company, "contact": officer, "power_units": trucks,
                           "message": self.TEMPLATE.format(name=officer, company=company, trucks=trucks)})
        path = os.path.join(ctx.ops_dir, "outreach_drafts.csv")
        with open(path, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=["company", "contact", "power_units", "message"])
            w.writeheader()
            w.writerows(drafts)
        return AgentResult(self.name, self.role, True,
                           f"{len(drafts)} outreach drafts ready", {"drafts": len(drafts)})


class CFOAgent(WorkerAgent):
    name = "CFO"
    role = "Roll up the brand"

    def run(self, ctx: OpsContext) -> AgentResult:
        from . import dashboard
        o = dashboard.collect_overview(clients_dir=ctx.clients_dir, runs_dir=ctx.runs_dir,
                                       repo_root=ctx.repo_root)
        k = o["kpis"]
        ctx.cache["overview"] = k
        return AgentResult(self.name, self.role, True,
                           f"MRR ${k['mrr']:,.0f} · recovered ${k['recovered_for_clients_monthly']:,.0f}/mo · "
                           f"{k['clients_total']} clients · {k['pipeline_leads']} leads",
                           {"mrr": k["mrr"], "recovered_monthly": k["recovered_for_clients_monthly"],
                            "clients": k["clients_total"], "pipeline_leads": k["pipeline_leads"]})


CREW = [ProspectorAgent, AnalystAgent, CommandOfficerAgent, OutreachAgent, CFOAgent]


def run_operations(client: str = "sample", as_of: str = "", only: Optional[List[str]] = None,
                   ctx: Optional[OpsContext] = None) -> dict:
    """Run the daily operating loop. Returns the ops digest (also written to disk)."""
    if not as_of:
        import datetime
        as_of = datetime.date.today().isoformat()
    if ctx is None:
        ctx = OpsContext(client=client, as_of=as_of)
    only_set = {n.lower() for n in only} if only else None

    results: List[AgentResult] = []
    for cls in CREW:
        agent = cls()
        if only_set and agent.name.lower() not in only_set:
            continue
        try:
            results.append(agent.run(ctx))
        except Exception as exc:  # one agent failing never stops the crew
            results.append(AgentResult(agent.name, agent.role, False, f"error: {exc}"))

    digest = {
        "as_of": as_of,
        "client": client,
        "ok": all(r.ok for r in results),
        "agents": [r.__dict__ for r in results],
        "summary": {r.agent: r.summary for r in results},
    }
    latest = os.path.join(ctx.ops_dir, "latest.json")
    dated = os.path.join(ctx.ops_dir, f"ops-{as_of}.json")
    for p in (latest, dated):
        with open(p, "w", encoding="utf-8") as fh:
            json.dump(digest, fh, indent=2)
    return digest


def load_latest_operations(ops_dir: Optional[str] = None) -> Optional[dict]:
    ops_dir = ops_dir or os.path.join(REPO_ROOT, "operations")
    path = os.path.join(ops_dir, "latest.json")
    if not os.path.isfile(path):
        return None
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return None
