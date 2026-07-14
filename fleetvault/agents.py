"""Autonomous worker agents that operate FleetVault's daily tasks.

Each agent owns one job in the operating loop and runs unattended on a schedule:

    Prospector      → refresh the lead pipeline (fmcsa carrier census)
    Analyst         → run the Margin Leak Audit on each client with data
    CommandOfficer  → weekly Monday report, alerts digest, recovered-value ledger
    Postmaster      → SPF/DKIM/DMARC/MX health of the sending domain
    Outreach        → draft first-touch outreach for the top fresh prospects
    CFO             → roll the whole brand up into an operations digest
    Marketer        → today's ready-to-paste social post (launch-kit rotation)
    Assistant       → digital assistant: calendar feed (meetings + deals closed)
                      and the CEO's morning briefing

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
            # Production: point FLEETVAULT_CENSUS_FILE at a real FMCSA census
            # download and the Prospector builds the pipeline from real carriers.
            self.census_file = os.environ.get(
                "FLEETVAULT_CENSUS_FILE",
                os.path.join(self.repo_root, "sample_data", "sample_census.csv"))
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
        cmd = [sys.executable, script, "--output", out,
               "--email-finder-output", os.path.join(ctx.ops_dir, "email_finder_upload.csv")]
        # FLEETVAULT_CENSUS_FILE=LIVE -> download the real FMCSA census (needs
        # open egress, e.g. CI runners); a path -> use that file; default sample.
        if ctx.census_file and ctx.census_file.upper() != "LIVE":
            cmd += ["--file", ctx.census_file]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
        if proc.returncode != 0:
            return self._fail(f"prospector failed: {(proc.stderr or proc.stdout)[:200]}")
        n = 0
        if os.path.isfile(out):
            with open(out, newline="", encoding="utf-8") as fh:
                n = max(0, sum(1 for _ in csv.reader(fh)) - 1)  # records, not lines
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


class PostmasterAgent(WorkerAgent):
    name = "Postmaster"
    role = "Email deliverability (SPF/DKIM/DMARC/MX)"

    def run(self, ctx: OpsContext) -> AgentResult:
        from . import postmaster
        domain = postmaster.sending_domain(ctx.repo_root)
        if not domain:
            return AgentResult(self.name, self.role, True,
                               "not configured — set FLEETVAULT_SENDING_DOMAIN or commit "
                               "sending-domain.txt to monitor the sending domain's DNS health",
                               {"configured": False})
        result = postmaster.check_domain(domain, postmaster.dkim_selector())
        ctx.cache["deliverability"] = result
        return AgentResult(self.name, self.role, True, postmaster.summarize(result),
                           {"configured": True, "domain": result["domain"],
                            "all_ok": result["all_ok"], "missing": result["missing"],
                            **result["checks"]})


class OutreachAgent(WorkerAgent):
    name = "Outreach"
    role = "Build per-firm outreach sequences"

    DEFAULT_LIMIT = 25  # firms per run; a deliverability-safe cold-email volume

    def run(self, ctx: OpsContext) -> AgentResult:
        from .outreach import build_sequences, write_outreach
        prospects = os.path.join(ctx.repo_root, "prospects.csv")
        try:
            limit = int(os.environ.get("FLEETVAULT_OUTREACH_LIMIT", self.DEFAULT_LIMIT))
        except ValueError:
            limit = self.DEFAULT_LIMIT
        if limit < 1:
            limit = self.DEFAULT_LIMIT
        sequences = build_sequences(prospects, limit=limit)
        if not sequences:
            return AgentResult(self.name, self.role, True, "no prospects yet — skipped",
                               {"firms": 0, "emails": 0})
        from .outreach import _is_demo_firm
        out = write_outreach(sequences, ctx.ops_dir)
        pledged = sum(1 for s in sequences if s["uses_pledge"] and not _is_demo_firm(s))
        demo_note = (f" · {out['demo_firms']} demo firm(s) quarantined to the DEMO file"
                     if out.get("demo_firms") else "")
        return AgentResult(self.name, self.role, True,
                           f"{out['firms']} firms × 3-touch sequences ({out['emails']} emails; "
                           f"{pledged} qualify for the 5× Pledge){demo_note}",
                           {"firms": out["firms"], "emails": out["emails"],
                            "pledge_qualified": pledged, "demo_firms": out.get("demo_firms", 0)})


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


class MarketerAgent(WorkerAgent):
    name = "Marketer"
    role = "Daily social content queue"

    def run(self, ctx: OpsContext) -> AgentResult:
        from .marketing import write_social_queue
        plan = write_social_queue(ctx.ops_dir, ctx.as_of,
                                  stats=ctx.cache.get("overview"))
        what = (f"{plan['channel']}: \"{plan['slot']}\" queued"
                if plan["channel"] else "engagement day — checklist queued")
        return AgentResult(self.name, self.role, True, what,
                           {"channel": plan["channel"] or "none", "slot": plan["slot"]})


class AssistantAgent(WorkerAgent):
    name = "Assistant"
    role = "Digital assistant — calendar feed & morning briefing"

    def run(self, ctx: OpsContext) -> AgentResult:
        from .assistant import write_assistant
        out = write_assistant(ctx.ops_dir, ctx.as_of, repo_root=ctx.repo_root,
                              overview=ctx.cache.get("overview"),
                              deliverability=ctx.cache.get("deliverability"))
        return AgentResult(self.name, self.role, True,
                           f"{out['meetings_today']} meeting(s) today · "
                           f"{out['deals_active']} active deal(s) · briefing + calendar feed written",
                           {"meetings_today": out["meetings_today"],
                            "meetings_total": out["meetings_total"],
                            "deals_active": out["deals_active"]})


# CFO rolls up first so Marketer/Assistant can cite live numbers;
# Assistant runs last: it briefs on what the rest of the crew just produced.
CREW = [ProspectorAgent, AnalystAgent, CommandOfficerAgent, PostmasterAgent,
        OutreachAgent, CFOAgent, MarketerAgent, AssistantAgent]


def run_operations(client: str = "sample", as_of: str = "", only: Optional[List[str]] = None,
                   ctx: Optional[OpsContext] = None) -> dict:
    """Run the daily operating loop. Returns the ops digest (also written to disk)."""
    if not as_of:
        if ctx is not None and ctx.as_of:
            as_of = ctx.as_of          # honor the caller's context date
        else:
            import datetime
            as_of = datetime.date.today().isoformat()
    if ctx is None:
        ctx = OpsContext(client=client, as_of=as_of)
    only_set = {n.lower() for n in only} if only else None
    if only_set:
        known = {cls.name.lower() for cls in CREW}
        unknown = only_set - known
        if unknown:
            # A typo'd --only must not report "Operations OK" over an empty run.
            raise ValueError(f"unknown agent(s): {', '.join(sorted(unknown))}. "
                             f"Valid: {', '.join(c.name for c in CREW)}")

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
