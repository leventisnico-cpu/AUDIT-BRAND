"""fleetvault doctor — one command that proves every subsystem connects.

Exercises the real wiring end-to-end: engine pipeline, audit trail, report
toolchain, Command layer, outreach gate, prospector, agents crew, portal,
accounts store, billing mode, meetings feed. Each check reports one of:

    ok    the connection works
    warn  not configured yet — inert by design (env vars, secrets), or
          nothing to check yet (no prospects, no ops digest)
    fail  actually broken

Exit code is 0 unless something is broken, so this doubles as a deploy /
morning-loop smoke test: ``fleetvault doctor``.
"""

from __future__ import annotations

import csv
import os
import sys
from dataclasses import dataclass
from typing import List, Optional

from .config import REPO_ROOT, ClientConfig, load_client_config


def _ensure_repo_on_path() -> None:
    """webapp/ and fmcsa_prospector.py live at the repo root, not inside the
    installed package — when running as the `fleetvault` console script the
    root isn't on sys.path, so put it there before importing them."""
    if REPO_ROOT not in sys.path:
        sys.path.insert(0, REPO_ROOT)


@dataclass
class Check:
    name: str
    status: str  # ok | warn | fail
    detail: str


def _ok(name: str, detail: str) -> Check:
    return Check(name, "ok", detail)


def _warn(name: str, detail: str) -> Check:
    return Check(name, "warn", detail)


def _fail(name: str, detail: str) -> Check:
    return Check(name, "fail", detail)


def _check_engine(cfg: ClientConfig) -> List[Check]:
    """Ingest → analyze → report on the client: the core deliverable chain."""
    checks: List[Check] = []
    try:
        from .pipeline import run_analyze, run_report
        res = run_analyze(cfg)
        checks.append(_ok("engine", f"ingest→analyze OK · ${res.total_monthly:,.0f}/mo "
                                    f"recoverable · ROI {res.roi_multiple:.1f}x"))
    except Exception as exc:
        checks.append(_fail("engine", f"pipeline failed: {exc}"))
        return checks

    trail_csv = os.path.join(cfg.output_dir, "audit_trail.csv")
    if res.trail.rows and os.path.isfile(trail_csv):
        checks.append(_ok("audit-trail", f"{len(res.trail.rows)} formulas logged "
                                         f"— every number reconstructs"))
    else:
        checks.append(_fail("audit-trail", "no audit trail written — numbers are not traceable"))

    try:
        out = run_report(cfg, res, make_pdf=True)
        pdf = "PDF OK" if out.get("pdf") else f"PDF skipped ({out.get('pdf_error', '?')})"
        checks.append(_ok("report", f"DOCX OK · {pdf}"))
    except Exception as exc:
        checks.append(_fail("report", f"report build failed: {exc}"))

    try:
        from .command import RecoveredValueLedger, scan_alerts
        alerts = scan_alerts(res)
        RecoveredValueLedger(cfg.root).summary()
        checks.append(_ok("command", f"{len(alerts)} alert(s) scanned · ledger readable"))
    except Exception as exc:
        checks.append(_fail("command", f"Command layer failed: {exc}"))
    return checks


def _check_outreach() -> Check:
    prospects = os.path.join(REPO_ROOT, "prospects.csv")
    if not os.path.isfile(prospects):
        return _warn("outreach", "no prospects.csv yet — run the Prospector first")
    try:
        from .outreach import build_sequences
        seqs = build_sequences(prospects, limit=5)
        pledged = sum(1 for s in seqs if s["uses_pledge"])
        return _ok("outreach", f"{len(seqs)} sequence(s) built · {pledged} clear the 5x Pledge gate")
    except Exception as exc:
        return _fail("outreach", f"sequence build failed: {exc}")


def _check_prospector() -> Check:
    census = os.path.join(REPO_ROOT, "sample_data", "sample_census.csv")
    if not os.path.isfile(census):
        return _fail("prospector", "sample_data/sample_census.csv is missing")
    try:
        _ensure_repo_on_path()
        import fmcsa_prospector as fp
        rows = fp.load_local_file(census)
        kept = fp.filter_carriers(rows, 20, 150, None)
        return _ok("prospector", f"{len(rows)} census rows → {len(kept)} qualifying carriers")
    except Exception as exc:
        return _fail("prospector", f"filtering failed: {exc}")


def _check_agents() -> List[Check]:
    checks: List[Check] = []
    try:
        from .agents import CREW, OpsContext, load_latest_operations
        ctx = OpsContext(client="sample", as_of="")
        source = "LIVE FMCSA census" if ctx.census_file == "LIVE" else ctx.census_file
        checks.append(_ok("agents", f"crew of {len(CREW)} wired · census source: {source}"))
    except Exception as exc:
        checks.append(_fail("agents", f"crew import failed: {exc}"))
        return checks

    digest = load_latest_operations()
    if digest is None:
        checks.append(_warn("ops-digest", "no operations/latest.json yet — "
                                          "run `fleetvault agents run` or wait for the daily run"))
    else:
        state = "all green" if digest.get("ok") else "HAD FAILURES"
        checks.append(_ok("ops-digest", f"last crew run {digest.get('as_of', '?')} · {state}"))
    return checks


def _check_portal() -> List[Check]:
    checks: List[Check] = []
    try:
        _ensure_repo_on_path()
        from webapp.app import app
        checks.append(_ok("portal", f"webapp imports · {len(app.routes)} routes mounted"))
    except ImportError as exc:
        missing = getattr(exc, "name", None) or exc
        checks.append(_warn("portal", f"'{missing}' not importable — pip install '.[web]' to serve the portal"))
    except Exception as exc:
        checks.append(_fail("portal", f"webapp failed to import: {exc}"))

    surfaces = {
        "CEO deck": ("FLEETVAULT_ADMIN_USER", "FLEETVAULT_ADMIN_PASSWORD"),
        "customer login": ("FLEETVAULT_SESSION_SECRET",),
        "stripe webhook": ("STRIPE_WEBHOOK_SECRET",),
        "assistant feed": ("FLEETVAULT_ASSISTANT_TOKEN",),
    }
    unlocked = [name for name, vars_ in surfaces.items()
                if all(os.environ.get(v) for v in vars_)]
    locked = [name for name in surfaces if name not in unlocked]
    if locked:
        checks.append(_warn("portal-env", f"locked (inert by design): {', '.join(locked)}"))
    else:
        checks.append(_ok("portal-env", "all portal surfaces unlocked"))
    return checks


def _check_billing() -> Check:
    from . import billing
    key = os.environ.get("STRIPE_SECRET_KEY", "")
    if not key:
        return _warn("billing", "Stripe not configured — checkout shows the setup notice")
    prices = [p for p in ("STRIPE_PRICE_AUDIT", "STRIPE_PRICE_COMMAND") if not os.environ.get(p)]
    mode = "LIVE MODE — real cards will be charged" if key.startswith("sk_live") else "TEST mode"
    if prices:
        return _warn("billing", f"{mode} · missing {', '.join(prices)}")
    if key.startswith("sk_live") or not billing.is_configured():
        return _warn("billing", mode)
    return _ok("billing", f"{mode} · both prices set")


def _check_accounts() -> Check:
    try:
        from .accounts import AccountStore
        store = AccountStore()
        counts = store.counts()
        return _ok("accounts", f"store at {store.path} · "
                               f"{counts.get('active', 0)} active / {counts.get('total', 0)} total")
    except Exception as exc:
        return _fail("accounts", f"accounts store unreachable: {exc}")


def _check_meetings() -> Check:
    path = os.path.join(REPO_ROOT, "meetings.csv")
    if not os.path.isfile(path):
        return _warn("meetings", "meetings.csv missing — calendar feed will be empty")
    try:
        with open(path, newline="", encoding="utf-8") as fh:
            reader = csv.DictReader(fh)
            required = {"date", "time", "timezone", "client"}
            missing = required - set(reader.fieldnames or [])
            if missing:
                return _fail("meetings", f"meetings.csv missing columns: {', '.join(sorted(missing))}")
            n = sum(1 for _ in reader)
        return _ok("meetings", f"{n} meeting(s) on file — feeds calendar + briefing")
    except Exception as exc:
        return _fail("meetings", f"meetings.csv unreadable: {exc}")


def run_checks(client: str = "sample", cfg: Optional[ClientConfig] = None) -> List[Check]:
    """Run every connection check. Pass ``cfg`` to point at a specific client dir."""
    if cfg is None:
        cfg = load_client_config(client)
    checks: List[Check] = [_ok("config", f"client '{cfg.name}' loaded from {cfg.root}")]
    checks += _check_engine(cfg)
    checks.append(_check_outreach())
    checks.append(_check_prospector())
    checks += _check_agents()
    checks += _check_portal()
    checks.append(_check_billing())
    checks.append(_check_accounts())
    checks.append(_check_meetings())
    return checks


def healthy(checks: List[Check]) -> bool:
    return not any(c.status == "fail" for c in checks)
