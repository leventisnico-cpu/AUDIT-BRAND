"""Postmaster — email-deliverability monitoring for the sending domain.

Cold outreach lives or dies on DNS: SPF, DKIM, and DMARC decide whether a
9 AM sequence lands in an inbox or a spam folder. The Postmaster agent checks
the records daily (from the CI runner, which has open egress) and surfaces
the result in the crew summary + morning briefing, so a missing or broken
record is caught the same day — not three weeks into a warm-up.

Lookups use DNS-over-HTTPS (dns.google) so this stays stdlib-only and works
anywhere plain port-53 DNS is blocked. Inert by design: without
FLEETVAULT_SENDING_DOMAIN set, the agent reports "not configured" and
nothing fails.

Checks per domain:
    SPF    TXT @ domain contains v=spf1
    DKIM   TXT @ {selector}._domainkey.domain contains v=DKIM1
           (selector: FLEETVAULT_DKIM_SELECTOR, default "google" — Google
           Workspace's default selector)
    DMARC  TXT @ _dmarc.domain contains v=DMARC1
    MX     domain has MX records (can receive replies)

Each check is ok / missing / unknown (unknown = the lookup itself failed,
e.g. no egress — never counted as a deliverability failure).
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from typing import List, Optional

DOH_ENDPOINT = "https://dns.google/resolve"
LOOKUP_TIMEOUT = 20
DEFAULT_DKIM_SELECTOR = "google"

ENV_DOMAIN = "FLEETVAULT_SENDING_DOMAIN"
ENV_SELECTOR = "FLEETVAULT_DKIM_SELECTOR"
DOMAIN_FILE = "sending-domain.txt"   # one-line committed fallback (see below)


def _doh_query(name: str, rtype: str) -> Optional[List[str]]:
    """Resolve via DNS-over-HTTPS. Returns record strings, [] if none,
    None if the lookup itself failed (network/parse trouble)."""
    params = urllib.parse.urlencode({"name": name, "type": rtype})
    req = urllib.request.Request(f"{DOH_ENDPOINT}?{params}",
                                 headers={"Accept": "application/dns-json"})
    try:
        with urllib.request.urlopen(req, timeout=LOOKUP_TIMEOUT) as resp:
            data = json.load(resp)
    except Exception:
        return None
    answers = data.get("Answer") or []
    return [str(a.get("data", "")).strip('"').replace('" "', "")
            for a in answers]


def _status(records: Optional[List[str]], marker: str) -> str:
    if records is None:
        return "unknown"
    return "ok" if any(marker.lower() in r.lower() for r in records) else "missing"


def check_domain(domain: str, selector: str = DEFAULT_DKIM_SELECTOR) -> dict:
    """Run all four checks. Every value is 'ok' / 'missing' / 'unknown'."""
    domain = domain.strip().lower().rstrip(".")
    spf = _status(_doh_query(domain, "TXT"), "v=spf1")
    dkim = _status(_doh_query(f"{selector}._domainkey.{domain}", "TXT"), "v=DKIM1")
    dmarc = _status(_doh_query(f"_dmarc.{domain}", "TXT"), "v=DMARC1")
    mx_records = _doh_query(domain, "MX")
    mx = "unknown" if mx_records is None else ("ok" if mx_records else "missing")
    checks = {"spf": spf, "dkim": dkim, "dmarc": dmarc, "mx": mx}
    missing = sorted(k for k, v in checks.items() if v == "missing")
    return {
        "domain": domain,
        "selector": selector,
        "checks": checks,
        "missing": missing,
        "all_ok": not missing and all(v == "ok" for v in checks.values()),
    }


def summarize(result: dict) -> str:
    """One crew-summary line of deliverability status."""
    marks = {"ok": "✓", "missing": "✗", "unknown": "?"}
    parts = [f"{k.upper()} {marks[v]}" for k, v in result["checks"].items()]
    line = f"{result['domain']}: " + " · ".join(parts)
    if result["missing"]:
        line += f" — FIX: {', '.join(m.upper() for m in result['missing'])}"
    return line


def sending_domain(repo_root: Optional[str] = None) -> Optional[str]:
    """The domain to monitor. Precedence: env var, then a committed one-line
    ``sending-domain.txt`` at the repo root — so a session with only file
    access (e.g. Claude Cowork, no GitHub-Settings powers) can still turn the
    watchdog on by committing the file. Blank/comment lines are ignored."""
    env = (os.environ.get(ENV_DOMAIN) or "").strip()
    if env:
        return env
    if repo_root is None:
        from .config import REPO_ROOT
        repo_root = REPO_ROOT
    path = os.path.join(repo_root, DOMAIN_FILE)
    if os.path.isfile(path):
        try:
            with open(path, encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if line and not line.startswith("#"):
                        return line
        except OSError:
            pass
    return None


def dkim_selector() -> str:
    return (os.environ.get(ENV_SELECTOR) or "").strip() or DEFAULT_DKIM_SELECTOR
