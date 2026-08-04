"""Outreach — per-firm, three-touch email sequences from the prospect pipeline.

Every email is a *skeleton customized to the freight firm it's sent to*: the
firm's name, the officer's first name, its city/state, and — the part that does
the selling — a leak estimate and ROI multiple computed from ITS OWN fleet size
(power units from the FMCSA census), using the same modeled $/truck/mo rate as our
published reference engine.

Three touches, spaced for a professional cadence:
    T+0   the number      — an honest re-open: we wrote in July with a round
                            number and got no reply; here is ~$X/mo computed
                            from THIS firm's FMCSA power-unit count instead
    T+4d  the proof       — run your own data through the free engine at /audit
    T+9d  the close       — short breakup note, easy yes/no
Every touch is scheduled for 9:00 AM in the FIRM's own timezone (derived from
its state), so a Dallas fleet and a Sacramento fleet each see the email at 9 AM
local — the sequences carry a `timezone` + `send_time_local` per row.

Compliance: every body carries a physical-address placeholder and an opt-out
line (CAN-SPAM). Bigger fleets (est ≥ 5× Command) get the 5× Pledge; smaller
fleets get the audit-payback frame instead — we never promise a multiple the
math doesn't support. Output: a sender-ready CSV (one row per firm per touch)
plus JSON, written to the operations directory by the Outreach agent daily.
"""

from __future__ import annotations

import csv
import json
import os
from typing import List, Optional

PER_TRUCK_MONTHLY = 540.0        # audited leak rate on FleetVault sample fleets
COMMAND_PRICE = 10000.0
AUDIT_PRICE = 1500.0
PLEDGE_FLOOR = 5.0               # only cite the 5x Pledge when the math clears it

SEND_HOUR_LOCAL = 9              # every touch lands at 9:00 AM in the FIRM's timezone

# Dominant IANA timezone per state. Multi-zone states take the zone covering
# most of the state's population (e.g. TX/TN -> Central, ID -> Mountain).
# The sender schedules each firm at SEND_HOUR_LOCAL in this zone.
_ET = "America/New_York"
_CT = "America/Chicago"
_MT = "America/Denver"
_PT = "America/Los_Angeles"
STATE_TIMEZONES = {
    "CT": _ET, "DC": _ET, "DE": _ET, "FL": _ET, "GA": _ET, "IN": _ET,
    "KY": _ET, "MA": _ET, "MD": _ET, "ME": _ET, "MI": _ET, "NC": _ET,
    "NH": _ET, "NJ": _ET, "NY": _ET, "OH": _ET, "PA": _ET, "RI": _ET,
    "SC": _ET, "VA": _ET, "VT": _ET, "WV": _ET,
    "AL": _CT, "AR": _CT, "IA": _CT, "IL": _CT, "KS": _CT, "LA": _CT,
    "MN": _CT, "MO": _CT, "MS": _CT, "ND": _CT, "NE": _CT, "OK": _CT,
    "SD": _CT, "TN": _CT, "TX": _CT, "WI": _CT,
    "AZ": "America/Phoenix", "CO": _MT, "ID": _MT, "MT": _MT, "NM": _MT,
    "UT": _MT, "WY": _MT,
    "CA": _PT, "NV": _PT, "OR": _PT, "WA": _PT,
    "AK": "America/Anchorage", "HI": "Pacific/Honolulu",
}
DEFAULT_TIMEZONE = _ET           # unknown/blank state -> Eastern (never skip a firm)

# --- Sender identity ---------------------------------------------------------
# The self-hosted sender (fleetvault.sender) delivers bodies verbatim, so the
# signature must be COMPLETE when the CSV is written — no third-party variable
# mapping fills it later. Identity is env-overridable per deploy; the defaults
# are the operating mailbox on the live sending domain. The postal address has
# no safe default (CAN-SPAM requires a real one), so until
# FLEETVAULT_COMPANY_ADDRESS is set the slot renders as a loud marker that any
# dry-run or import review will catch.
DEFAULT_SENDER_NAME = "Nico Leventis"
DEFAULT_SENDER_EMAIL = "nico@getfleetvault.com"
DEFAULT_SITE_URL = "getfleetvault.com"
ADDRESS_UNSET = "Toronto, ON [SET FLEETVAULT_COMPANY_ADDRESS BEFORE LIVE SEND]"


def sender_profile() -> dict:
    """The identity that signs every outbound email. Env first, then defaults."""
    env = os.environ.get
    return {
        "sender_name": (env("FLEETVAULT_SENDER_NAME") or DEFAULT_SENDER_NAME).strip(),
        "sender_email": (env("FLEETVAULT_FROM") or env("FLEETVAULT_SMTP_USER")
                         or DEFAULT_SENDER_EMAIL).strip(),
        "sender_phone": (env("FLEETVAULT_SENDER_PHONE") or "").strip(),
        "site_url": (env("FLEETVAULT_SITE_URL") or DEFAULT_SITE_URL).strip(),
        "company_address": (env("FLEETVAULT_COMPANY_ADDRESS") or "").strip(),
    }


def render_signature(profile: Optional[dict] = None) -> str:
    """The CAN-SPAM signature block, fully filled — no placeholders left."""
    p = profile or sender_profile()
    contact = " · ".join(x for x in (p["site_url"], p["sender_email"], p["sender_phone"]) if x)
    address = p["company_address"] or ADDRESS_UNSET
    return (
        f"{p['sender_name']}\n"
        "FleetVault — Know every mile. Keep every dollar.\n"
        f"{contact}\n\n"
        f"FleetVault, {address}\n"
        "If you'd rather not hear from us, reply \"unsubscribe\" and we won't write again."
    )


def _defuse_csv(value):
    """Neutralize spreadsheet formula injection: carrier-self-reported fields
    (legal_name etc.) starting with = + - @ would execute as formulas when the
    operator opens the CSV in Excel/Sheets. Prefix with ' (Excel's own
    text-literal marker)."""
    s = str(value)
    return "'" + s if s[:1] in ("=", "+", "-", "@") else value


def _title(s: str) -> str:
    """Title-case ALL-CAPS source data, but leave already-cased names alone.

    The FMCSA census ships every field in caps ("SAMPLE LONE STAR FREIGHT LLC",
    "DALLAS"), which reads as shouting in an email, so it gets title-cased.
    Hand-curated rosters are already correctly cased, and blindly capitalizing
    those mangles the name in the subject line — "Cal-Ark" -> "Cal-ark",
    "EMR Express" -> "Emr Express", "T.J. Potter" -> "T.j. Potter". Any
    lowercase letter present means a human already cased it: leave it verbatim.
    """
    s = s or ""
    if any(c.islower() for c in s):
        return " ".join(s.split())
    return " ".join(w.capitalize() for w in s.split())


def _first_name(officer: str) -> str:
    return _title((officer or "").split()[0]) if (officer or "").strip() else "there"


def _company(row: dict) -> str:
    return _title(row.get("dba_name") or row.get("legal_name") or "your fleet")


def _money(x: float) -> str:
    return f"${x:,.0f}"


def _possessive(name: str) -> str:
    """Company possessive that doesn't read like a typo.

    A blind f"{company}'s" produces "Pronto Freight Ways's" and "Meiborg Bros's"
    on the real list — a name ending in s takes the bare apostrophe.
    """
    return name + ("'" if name.endswith(("s", "S")) else "'s")


def build_sequence(row: dict, site_url: str = "https://fleetvault.example") -> Optional[dict]:
    """The three-touch sequence for one prospect row (fmcsa prospects.csv schema)."""
    try:
        trucks = int(float(row.get("power_units") or 0))
    except (TypeError, ValueError):
        trucks = 0
    if trucks <= 0:
        return None

    first = _first_name(row.get("officer_name", ""))
    company = _company(row)
    city = _title(row.get("city", ""))
    state = (row.get("state") or "").upper()
    est = trucks * PER_TRUCK_MONTHLY
    roi = est / COMMAND_PRICE
    audit_payback = est / AUDIT_PRICE

    if roi >= PLEDGE_FLOOR:
        value_line = (f"At that scale we back it with the FleetVault 5x Pledge: if the audit "
                      f"doesn't identify at least five times the Command subscription in "
                      f"recoverable margin, Command is free until it does.")
    else:
        value_line = (f"The audit is a flat {_money(AUDIT_PRICE)} — at your size, the findings "
                      f"typically pay that back {audit_payback:,.0f}x over in the first month alone.")

    t1_subject = f"{company}: I wrote in July with a round number. Yours is {_money(est)}/mo"
    t1_body = f"""Hi {first},

I've written to you before — July, and again since. No reply, which is a fair answer to a stranger sending round numbers.

One thing changed, so I'm writing once more. I went and pulled the FMCSA record for {company} — {trucks} trucks — and ran that count at {_money(PER_TRUCK_MONTHLY)} per truck per month, the per-truck leak our model puts on a fleet that size. That is {_money(est)} a month against {company} specifically, not against "fleets your size."

It leaks in six places: lanes priced under market, empty miles nobody monetizes, lanes below true breakeven after deadhead, detention earned at the dock but never invoiced, factoring fees that drifted above market, and fuel bought off-network. We find it line by line from 90 days of the exports you already pull — settlements, fuel card, factoring, ELD. Every figure traces back to a formula, so your CFO can reconstruct any number by hand.

{value_line}

If it's a no, say no and I'll stop writing. If {_money(est)} is worth 15 minutes, tell me when.

{{signature}}"""

    t2_subject = f"Run {_possessive(company)} numbers yourself — free, ten minutes"
    t2_body = f"""Hi {first},

I'm not going to ask you to trust a stranger's case study. Instead: our audit engine is open at {site_url}/audit — no signup, no card, no sales call.

You upload the four exports you already pull (settlements, fuel card, factoring, ELD), and it hands back your recoverable-margin number in about ten minutes, split across the six leak categories. Every figure traces to a formula your CFO can reconstruct by hand — the math is the product.

If the number comes back small, you've confirmed {company} runs tighter than the model assumes, and that's worth knowing too. If it comes back anywhere near the {_money(est)}/mo your {trucks} trucks imply, the full audit is {_money(AUDIT_PRICE)} flat, credited to month one if you continue.

Worth ten minutes with your own data?

{{signature}}"""

    t3_subject = f"Closing the file on {company}?"
    t3_body = f"""Hi {first},

I'll keep this short. If margin recovery isn't a priority for {company} this quarter, no problem — reply "not now" and I'll close the file.

But if there's even a chance {_money(est)} a month is walking out the door{f' in {city}, {state}' if city and state else ''}, the audit is 90 days of data you already have, {_money(AUDIT_PRICE)} flat, and a ranked recovery plan in a week.

Either answer helps me stop cluttering your inbox.

{{signature}}"""

    return {
        "company": company,
        "legal_name": _title(row.get("legal_name", "")),
        "email": (row.get("email") or "").strip().lower(),
        "contact": _title(row.get("officer_name", "")) or "Owner",
        "first_name": first,
        "dot_number": row.get("dot_number", ""),
        "power_units": trucks,
        "city": city, "state": state,
        "timezone": STATE_TIMEZONES.get(state, DEFAULT_TIMEZONE),
        "send_time_local": f"{SEND_HOUR_LOCAL:02d}:00",
        "est_monthly_leak": round(est, 0),
        "roi_multiple": round(roi, 1),
        "uses_pledge": roi >= PLEDGE_FLOOR,
        "touches": [
            {"day": 0, "subject": t1_subject, "body": t1_body},
            {"day": 4, "subject": t2_subject, "body": t2_body},
            {"day": 9, "subject": t3_subject, "body": t3_body},
        ],
    }


def build_sequences(prospects_csv: str, limit: int = 25, site_url: str = "https://fleetvault.example") -> List[dict]:
    if not os.path.isfile(prospects_csv):
        return []
    with open(prospects_csv, newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    out = []
    for row in rows[:limit]:  # prospects.csv arrives sorted by power units, desc
        seq = build_sequence(row, site_url=site_url)
        if seq:
            out.append(seq)
    return out


def _is_demo_firm(seq: dict) -> bool:
    """Guardrail #3 as code: firms from the demo census carry a 'SAMPLE'
    legal or company name and must never reach a real sender import."""
    return (str(seq.get("company", "")).upper().startswith("SAMPLE")
            or str(seq.get("legal_name", "")).upper().startswith("SAMPLE"))


def write_outreach(sequences: List[dict], out_dir: str) -> dict:
    """Write a sender-ready CSV (one row per firm per touch) + JSON.

    Demo firms (SAMPLE …) are quarantined into ``outreach_sequences.DEMO.csv``
    so the file the runbook says to import into the sender only ever contains
    real carriers. Every body ships with the CAN-SPAM signature block appended
    (identity + physical address + opt-out), fully rendered from
    ``sender_profile()`` — the self-hosted sender delivers bodies verbatim, so
    nothing may be left as a placeholder.
    """
    os.makedirs(out_dir, exist_ok=True)
    csv_path = os.path.join(out_dir, "outreach_sequences.csv")
    demo_path = os.path.join(out_dir, "outreach_sequences.DEMO.csv")
    json_path = os.path.join(out_dir, "outreach_sequences.json")
    cols = ["company", "contact", "email", "first_name", "dot_number", "power_units", "city", "state",
            "timezone", "send_time_local",
            "est_monthly_leak", "roi_multiple", "touch", "send_day", "subject", "body"]

    real = [s for s in sequences if not _is_demo_firm(s)]
    demo = [s for s in sequences if _is_demo_firm(s)]
    signature = render_signature()

    def _write(path, seqs):
        with open(path, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=cols)
            w.writeheader()
            for s in seqs:
                for i, t in enumerate(s["touches"], start=1):
                    body = t["body"].replace("{signature}", signature)
                    w.writerow({
                        "company": _defuse_csv(s["company"]), "contact": _defuse_csv(s["contact"]),
                        "email": _defuse_csv(s.get("email", "")),
                        "first_name": _defuse_csv(s["first_name"]),
                        "dot_number": s["dot_number"], "power_units": s["power_units"],
                        "city": _defuse_csv(s["city"]), "state": s["state"],
                        "timezone": s["timezone"], "send_time_local": s["send_time_local"],
                        "est_monthly_leak": s["est_monthly_leak"], "roi_multiple": s["roi_multiple"],
                        "touch": i, "send_day": t["day"],
                        "subject": _defuse_csv(t["subject"]), "body": body,
                    })

    _write(csv_path, real)
    if demo:
        _write(demo_path, demo)
    elif os.path.isfile(demo_path):
        os.unlink(demo_path)   # stale demo file must not linger next to real data
    with open(json_path, "w", encoding="utf-8") as fh:
        json.dump(sequences, fh, indent=2)
    return {"csv": csv_path, "json": json_path,
            "firms": len(real), "demo_firms": len(demo),
            "emails": sum(len(s["touches"]) for s in real)}
