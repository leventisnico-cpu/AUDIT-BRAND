"""Sender — FleetVault's own outreach delivery arm (replaces Instantly/Smartlead).

Reads a sender-ready CSV (the one `fleetvault.outreach.write_outreach` produces:
one row per firm per touch, carrying `timezone`, `send_day`, `subject`, `body`,
`contact` email) and sends each touch over Gmail SMTP — but only under the
deliverability discipline a brand-new sending domain requires. This module does
NOT fabricate engagement; there is no "warm-up network." It protects the domain
the honest way: a slow daily ramp, per-firm-timezone send windows, reply-aware
stopping, and a persistent suppression list.

Deliverability rules enforced in code
--------------------------------------
* **Ramp.** Day 1 caps at ``RAMP_START`` (5) sends; the ceiling rises by
  ``RAMP_STEP`` (5) each calendar day the sender runs, up to ``DAILY_MAX`` (30).
  A domain that jumps to full volume on day one gets filtered — the ramp is the
  single most important safeguard, so it is not optional.
* **Timezone window.** A touch only sends when it is inside ``SEND_WINDOW``
  (09:00–11:00) in the FIRM's own ``timezone`` column. A Dallas fleet gets 9 AM
  Central; a Sacramento fleet 9 AM Pacific.
* **Cadence.** ``send_day`` (0 / 4 / 9) gates each touch against the campaign
  start date recorded in state; touch 2 will not go before day 4, etc.
* **Reply-aware.** A firm on the suppression list (added on reply or opt-out) is
  skipped for all remaining touches. Stop the moment they answer.
* **SAMPLE guard.** Any row whose company/contact starts with ``SAMPLE`` is
  never sent — belt-and-braces with the outreach quarantine.
* **Dry-run by default.** Nothing leaves the building unless ``live=True`` AND
  ``FLEETVAULT_SEND_LIVE=1``. Default runs print exactly what *would* send.

Auth (only read when live): ``FLEETVAULT_SMTP_HOST`` (default smtp.gmail.com),
``FLEETVAULT_SMTP_PORT`` (587), ``FLEETVAULT_SMTP_USER`` (e.g.
nico@getfleetvault.com), ``FLEETVAULT_SMTP_PASSWORD`` (a Google App Password —
never the account password), ``FLEETVAULT_FROM`` (defaults to SMTP_USER),
``FLEETVAULT_REPLY_TO``.

State lives in ``operations/sender_state.json`` (campaign start date, per-day
sent counts, and which firm+touch pairs already went) so re-runs are idempotent
and the ramp is honest across days.
"""

from __future__ import annotations

import csv
import json
import os
import smtplib
import ssl
from dataclasses import dataclass, field
from datetime import date, datetime
from email.message import EmailMessage
from email.utils import formataddr, make_msgid
from typing import Optional
from zoneinfo import ZoneInfo

RAMP_START = 5          # sends allowed on day 1
RAMP_STEP = 5           # ceiling rises this much per calendar day of operation
DAILY_MAX = 30          # never exceed this many sends/day, ever
SEND_WINDOW = (9, 11)   # inclusive-start, exclusive-end hour, in the FIRM's tz
CADENCE_DAYS = {1: 0, 2: 4, 3: 9}   # touch number -> earliest day since start


@dataclass
class SendPlan:
    """One decision about one touch to one firm."""
    company: str
    to_email: str
    touch: int
    subject: str
    body: str
    timezone: str
    key: str = ""             # dedupe key (dot|touch) — state.sent is keyed by this
    reason: str = ""          # why skipped (empty if it would send)
    would_send: bool = False


@dataclass
class SenderState:
    campaign_start: str                       # ISO date the campaign began
    sent: dict = field(default_factory=dict)  # "dot|touch" -> ISO timestamp
    per_day: dict = field(default_factory=dict)  # ISO date -> count

    @classmethod
    def load(cls, path: str, today: str) -> "SenderState":
        if os.path.isfile(path):
            with open(path, encoding="utf-8") as fh:
                d = json.load(fh)
            return cls(d.get("campaign_start", today), d.get("sent", {}), d.get("per_day", {}))
        return cls(campaign_start=today)

    def save(self, path: str) -> None:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({"campaign_start": self.campaign_start,
                       "sent": self.sent, "per_day": self.per_day}, fh, indent=2)


def _is_sample(row: dict) -> bool:
    return (str(row.get("company", "")).upper().startswith("SAMPLE")
            or str(row.get("contact", "")).upper().startswith("SAMPLE"))


def load_suppression(path: str) -> set:
    """One email or domain per line; '#' comments and blanks ignored."""
    out = set()
    if os.path.isfile(path):
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip().lower()
                if line and not line.startswith("#"):
                    out.add(line)
    return out


def _suppressed(email: str, suppression: set) -> bool:
    email = (email or "").strip().lower()
    if not email or "@" not in email:
        return True
    if email in suppression:
        return True
    dom = email.split("@")[-1]
    return dom in suppression


def daily_ceiling(state: SenderState, today: date) -> int:
    """How many sends are allowed today given how long the campaign has run."""
    start = date.fromisoformat(state.campaign_start)
    days_in = (today - start).days                 # 0 on the first day
    ceiling = RAMP_START + RAMP_STEP * max(days_in, 0)
    return min(ceiling, DAILY_MAX)


def _within_window(tz_name: str, now_utc: datetime) -> bool:
    try:
        tz = ZoneInfo(tz_name)
    except Exception:
        tz = ZoneInfo("America/New_York")
    local = now_utc.astimezone(tz)
    if local.weekday() >= 5:        # weekends off — looks human, protects reputation
        return False
    return SEND_WINDOW[0] <= local.hour < SEND_WINDOW[1]


def plan_run(csv_path: str, *, now_utc: datetime, state: SenderState,
             suppression: set, remaining_today: int) -> list[SendPlan]:
    """Decide, in order, which touches would send right now. Pure — no I/O out."""
    plans: list[SendPlan] = []
    budget = remaining_today
    start = date.fromisoformat(state.campaign_start)
    days_in = (now_utc.date() - start).days

    with open(csv_path, encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))

    for row in rows:
        touch = int(row.get("touch") or 0)
        dot = str(row.get("dot_number") or row.get("company"))
        key = f"{dot}|{touch}"
        # Prefer the carrier's self-reported MCS-150 email column; the legacy
        # contact column holds an officer NAME. Anything without "@" can never
        # be an address -> suppressed, not attempted.
        email = (row.get("email") or "").strip().lower()
        if not email and "@" in (row.get("contact") or ""):
            email = row.get("contact").strip().lower()
        p = SendPlan(company=row.get("company", ""), to_email=email, touch=touch,
                     subject=row.get("subject", ""), body=row.get("body", ""),
                     timezone=row.get("timezone", "America/New_York"), key=key)

        if _is_sample(row):
            p.reason = "SAMPLE row — never send"
        elif key in state.sent:
            p.reason = "already sent"
        elif _suppressed(email, suppression):
            p.reason = "suppressed (replied/opted-out/no address)"
        elif days_in < CADENCE_DAYS.get(touch, 0):
            p.reason = f"cadence: touch {touch} not due until day {CADENCE_DAYS.get(touch,0)} (day {days_in} now)"
        elif not _within_window(p.timezone, now_utc):
            p.reason = f"outside 9-11am window in {p.timezone}"
        elif budget <= 0:
            p.reason = "daily ramp cap reached"
        else:
            p.would_send = True
            budget -= 1
        plans.append(p)
    return plans


def _build_message(plan: SendPlan, from_addr: str, reply_to: str) -> EmailMessage:
    msg = EmailMessage()
    msg["From"] = formataddr(("FleetVault", from_addr))
    msg["To"] = plan.to_email
    msg["Subject"] = plan.subject
    if reply_to:
        msg["Reply-To"] = reply_to
    msg["Message-ID"] = make_msgid(domain=from_addr.split("@")[-1])
    msg.set_content(plan.body)
    return msg


def run(csv_path: str, out_dir: str = "operations", *, live: bool = False,
        now_utc: Optional[datetime] = None) -> dict:
    """Plan and (optionally) send. Dry-run unless live=True AND env opt-in set.

    Returns a summary dict; always writes ``operations/sender_log.json``.
    """
    now_utc = now_utc or datetime.now(ZoneInfo("UTC"))
    today = now_utc.date()
    state_path = os.path.join(out_dir, "sender_state.json")
    supp_path = os.path.join(out_dir, "suppression.txt")

    state = SenderState.load(state_path, today.isoformat())
    suppression = load_suppression(supp_path)
    ceiling = daily_ceiling(state, today)
    already_today = state.per_day.get(today.isoformat(), 0)
    remaining = max(ceiling - already_today, 0)

    plans = plan_run(csv_path, now_utc=now_utc, state=state,
                     suppression=suppression, remaining_today=remaining)
    to_send = [p for p in plans if p.would_send]

    env_live = os.environ.get("FLEETVAULT_SEND_LIVE") == "1"
    really_send = live and env_live
    sent_count = 0
    errors = []

    if really_send and to_send:
        host = os.environ.get("FLEETVAULT_SMTP_HOST", "smtp.gmail.com")
        port = int(os.environ.get("FLEETVAULT_SMTP_PORT", "587"))
        user = os.environ.get("FLEETVAULT_SMTP_USER", "")
        pw = os.environ.get("FLEETVAULT_SMTP_PASSWORD", "")
        from_addr = os.environ.get("FLEETVAULT_FROM", user)
        reply_to = os.environ.get("FLEETVAULT_REPLY_TO", user)
        if not (user and pw):
            errors.append("live send requested but SMTP_USER/PASSWORD not set")
        else:
            ctx = ssl.create_default_context()
            with smtplib.SMTP(host, port, timeout=30) as s:
                s.starttls(context=ctx)
                s.login(user, pw)
                for p in to_send:
                    try:
                        s.send_message(_build_message(p, from_addr, reply_to))
                        # record against the SAME key plan_run dedupes on — recording
                        # company|touch while checking dot|touch re-sent every touch
                        state.sent[p.key] = now_utc.isoformat()
                        sent_count += 1
                    except Exception as exc:   # keep going; one bad address != stop
                        errors.append(f"{p.to_email}: {exc}")
            state.per_day[today.isoformat()] = already_today + sent_count
            state.save(state_path)

    summary = {
        "mode": "LIVE" if really_send else "DRY-RUN",
        "campaign_start": state.campaign_start,
        "daily_ceiling": ceiling,
        "already_sent_today": already_today,
        "eligible_now": len(to_send),
        "sent": sent_count,
        "errors": errors,
        "skips": {},
    }
    for p in plans:
        if not p.would_send:
            summary["skips"][p.reason] = summary["skips"].get(p.reason, 0) + 1
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "sender_log.json"), "w", encoding="utf-8") as fh:
        json.dump({**summary,
                   "would_send": [{"company": p.company, "to": p.to_email,
                                   "touch": p.touch, "tz": p.timezone} for p in to_send]},
                  fh, indent=2)
    return summary


if __name__ == "__main__":   # pragma: no cover
    import argparse
    ap = argparse.ArgumentParser(description="FleetVault sender (dry-run by default)")
    ap.add_argument("csv", help="path to outreach_sequences.csv")
    ap.add_argument("--out", default="operations")
    ap.add_argument("--live", action="store_true",
                    help="attempt real send (also requires FLEETVAULT_SEND_LIVE=1)")
    args = ap.parse_args()
    print(json.dumps(run(args.csv, args.out, live=args.live), indent=2))
