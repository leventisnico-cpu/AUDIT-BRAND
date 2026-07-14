"""Assistant — the digital-assistant calendar feed + daily briefing.

Turns live business state into a personal iCalendar feed the CEO subscribes to
once (Google Calendar → "Add calendar → From URL"). After that, the calendar
updates itself:

    🤝 client meetings   — from the meetings book (meetings.csv), each at its
                           own local time (timezone-aware, DST handled)
    💰 deals closed      — every provisioned account (audit purchase / Command
                           subscription) from the accounts store, the day it
                           closed
    ⚠️ account trouble   — subscriptions that went past_due or canceled

The feed is served by the portal at /assistant.ics?token=… (locked behind
FLEETVAULT_ASSISTANT_TOKEN — the business's pipeline is not public). The daily
Assistant agent also writes the same feed plus a morning-briefing markdown into
the operations directory, so the GitHub artifact carries both.

Meetings book: a CSV with columns
    date,time,timezone,duration_min,client,topic,location,notes
kept at the repo root (committed) and/or operations/meetings.csv (runtime);
both are merged. Rows with an unparseable date/time are skipped, not fatal.
"""

from __future__ import annotations

import csv
import hashlib
import os
from datetime import datetime, timedelta, timezone
from typing import List, Optional

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover - Python <3.9 fallback, never hit in CI
    ZoneInfo = None

from .config import REPO_ROOT

MEETINGS_FILE = "meetings.csv"
MEETING_COLUMNS = ["date", "time", "timezone", "duration_min",
                   "client", "topic", "location", "notes"]
DEFAULT_MEETING_MINUTES = 30
DEFAULT_MEETING_TZ = "America/Toronto"

PLAN_LABELS = {
    "audit": "Margin Leak Audit — $1,500",
    "command": "FleetVault Command — $10,000/mo",
}


# --- iCalendar plumbing -------------------------------------------------------

def _esc(text: str) -> str:
    """RFC 5545 TEXT escaping."""
    return (str(text or "").replace("\\", "\\\\").replace(";", "\\;")
            .replace(",", "\\,").replace("\r\n", "\\n").replace("\n", "\\n"))


def _fold(line: str) -> str:
    """RFC 5545 line folding (75-octet limit, measured in UTF-8 bytes — an
    emoji is 4 octets). Continuation lines start with a space; splits never
    land inside a multi-byte character."""
    out, cur, cur_bytes, limit = [], "", 0, 74
    for ch in line:
        b = len(ch.encode("utf-8"))
        if cur_bytes + b > limit:
            out.append(cur)
            cur, cur_bytes = " ", 1
        cur += ch
        cur_bytes += b
    out.append(cur)
    return "\r\n".join(out)


def _uid(*parts) -> str:
    digest = hashlib.sha256("|".join(str(p) for p in parts).encode()).hexdigest()[:16]
    return f"fv-{digest}@fleetvault"


def _utc_stamp(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


# --- meetings book ------------------------------------------------------------

def load_meetings(*paths: str) -> List[dict]:
    """Read + merge meetings CSVs. Bad rows are skipped, never fatal."""
    meetings = []
    for path in paths:
        if not path or not os.path.isfile(path):
            continue
        with open(path, newline="", encoding="utf-8-sig") as fh:
            for row in csv.DictReader(fh):
                parsed = _parse_meeting(row)
                if parsed:
                    meetings.append(parsed)
    meetings.sort(key=lambda m: m["start"])
    return meetings


def _parse_meeting(row: dict) -> Optional[dict]:
    date = (row.get("date") or "").strip()
    time_ = (row.get("time") or "09:00").strip()
    tz_name = (row.get("timezone") or DEFAULT_MEETING_TZ).strip()
    try:
        tz = ZoneInfo(tz_name)
        start = datetime.strptime(f"{date} {time_}", "%Y-%m-%d %H:%M").replace(tzinfo=tz)
        minutes = int(float(row.get("duration_min") or DEFAULT_MEETING_MINUTES))
    except Exception:
        return None
    return {
        "start": start,
        "end": start + timedelta(minutes=max(5, minutes)),
        "client": (row.get("client") or "Client").strip(),
        "topic": (row.get("topic") or "Meeting").strip(),
        "location": (row.get("location") or "").strip(),
        "notes": (row.get("notes") or "").strip(),
    }


# --- deal events from the accounts store ---------------------------------------

def deal_events(accounts_list: List[dict]) -> List[dict]:
    """One all-day event per account: the deal the day it closed, plus a
    trouble marker if the account later went past_due/canceled."""
    events = []
    for acct in accounts_list or []:
        plan = acct.get("plan", "audit")
        label = PLAN_LABELS.get(plan, plan)
        closed = datetime.fromtimestamp(int(acct.get("created_at") or 0), tz=timezone.utc)
        events.append({
            "date": closed.date(),
            "summary": f"💰 Deal closed — {acct.get('email', '?')} · {label}",
            "description": f"Provisioned via Stripe checkout. Plan: {label}.",
            "uid_key": ("deal", acct.get("email"), acct.get("created_at")),
        })
        status = acct.get("status", "active")
        if status not in ("active",):
            flagged = datetime.fromtimestamp(int(acct.get("updated_at") or 0), tz=timezone.utc)
            events.append({
                "date": flagged.date(),
                "summary": f"⚠️ Account {status} — {acct.get('email', '?')} ({plan})",
                "description": "Stripe reported this subscription as "
                               f"{status}. Follow up with the client.",
                "uid_key": ("status", acct.get("email"), status, acct.get("updated_at")),
            })
    return events


# --- the feed -------------------------------------------------------------------

def build_assistant_ics(meetings: List[dict], deals: List[dict],
                        cal_name: str = "FleetVault Assistant") -> str:
    """Render the subscription feed. Meeting times are emitted in UTC (converted
    from each meeting's own timezone), so every client handles DST correctly."""
    now = datetime.now(timezone.utc)
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//FleetVault//Assistant//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        f"X-WR-CALNAME:{_esc(cal_name)}",
        "X-WR-CALDESC:Client meetings and deals closed — generated from live "
        "FleetVault business data.",
        "REFRESH-INTERVAL;VALUE=DURATION:PT4H",
        "X-PUBLISHED-TTL:PT4H",
    ]
    for m in meetings:
        summary = f"🤝 {m['client']} — {m['topic']}"
        lines += [
            "BEGIN:VEVENT",
            f"UID:{_uid('meeting', m['client'], m['start'].isoformat())}",
            f"DTSTAMP:{_utc_stamp(now)}",
            f"DTSTART:{_utc_stamp(m['start'])}",
            f"DTEND:{_utc_stamp(m['end'])}",
            f"SUMMARY:{_esc(summary)}",
        ]
        if m["location"]:
            lines.append(f"LOCATION:{_esc(m['location'])}")
        if m["notes"]:
            lines.append(f"DESCRIPTION:{_esc(m['notes'])}")
        lines += [
            "BEGIN:VALARM",
            "TRIGGER:-PT30M",
            "ACTION:DISPLAY",
            f"DESCRIPTION:{_esc(summary)} in 30 minutes",
            "END:VALARM",
            "END:VEVENT",
        ]
    for d in deals:
        day = d["date"].strftime("%Y%m%d")
        next_day = (d["date"] + timedelta(days=1)).strftime("%Y%m%d")
        lines += [
            "BEGIN:VEVENT",
            f"UID:{_uid(*d['uid_key'])}",
            f"DTSTAMP:{_utc_stamp(now)}",
            f"DTSTART;VALUE=DATE:{day}",
            f"DTEND;VALUE=DATE:{next_day}",
            f"SUMMARY:{_esc(d['summary'])}",
            f"DESCRIPTION:{_esc(d['description'])}",
            "TRANSP:TRANSPARENT",
            "END:VEVENT",
        ]
    lines.append("END:VCALENDAR")
    return "\r\n".join(_fold(l) for l in lines) + "\r\n"


def render_feed(store=None, repo_root: str = REPO_ROOT,
                ops_dir: Optional[str] = None) -> str:
    """The live feed the portal serves: meetings book + accounts store."""
    if store is None:
        from .accounts import AccountStore
        store = AccountStore()
    paths = [os.path.join(repo_root, MEETINGS_FILE)]
    if ops_dir:
        paths.append(os.path.join(ops_dir, MEETINGS_FILE))
    else:
        paths.append(os.path.join(repo_root, "operations", MEETINGS_FILE))
    meetings = load_meetings(*paths)
    deals = deal_events(store.all_accounts())
    return build_assistant_ics(meetings, deals)


# --- daily briefing ---------------------------------------------------------------

def build_briefing(as_of: str, meetings: List[dict], counts: dict,
                   overview: Optional[dict] = None,
                   deliverability: Optional[dict] = None) -> str:
    """Morning-briefing markdown for the operations artifact."""
    today = [m for m in meetings if m["start"].date().isoformat() == as_of]
    upcoming = [m for m in meetings if m["start"].date().isoformat() > as_of][:5]
    lines = [f"# Morning briefing — {as_of}", ""]
    lines.append("## Today's meetings")
    if today:
        for m in today:
            local = m["start"].strftime("%H:%M %Z")
            lines.append(f"- {local} — **{m['client']}** · {m['topic']}"
                         + (f" · {m['location']}" if m["location"] else ""))
    else:
        lines.append("- none booked")
    lines += ["", "## Deals"]
    lines.append(f"- Active accounts: **{counts.get('active', 0)}** "
                 f"(Command: {counts.get('command', 0)}, Audit: {counts.get('audit', 0)})")
    if overview:
        lines.append(f"- MRR: **${overview.get('mrr', 0):,.0f}** · "
                     f"pipeline leads: {overview.get('pipeline_leads', 0)}")
    if deliverability:
        lines += ["", "## Deliverability"]
        marks = {"ok": "✅", "missing": "❌", "unknown": "❓"}
        checks = " · ".join(f"{k.upper()} {marks.get(v, '?')}"
                            for k, v in deliverability.get("checks", {}).items())
        lines.append(f"- {deliverability.get('domain', '?')}: {checks}")
        if deliverability.get("missing"):
            lines.append(f"- **Fix today:** {', '.join(m.upper() for m in deliverability['missing'])} "
                         f"— cold email underdelivers until these records exist (see OUTREACH.md)")
    lines += ["", "## Next meetings"]
    if upcoming:
        for m in upcoming:
            lines.append(f"- {m['start'].strftime('%Y-%m-%d %H:%M %Z')} — "
                         f"{m['client']} · {m['topic']}")
    else:
        lines.append("- none booked — book from positive outreach replies")
    lines.append("")
    return "\n".join(lines)


def write_assistant(ops_dir: str, as_of: str, repo_root: str = REPO_ROOT,
                    store=None, overview: Optional[dict] = None,
                    deliverability: Optional[dict] = None) -> dict:
    """Write the feed + briefing into the operations directory. Returns metrics."""
    if store is None:
        from .accounts import AccountStore
        store = AccountStore()
    os.makedirs(ops_dir, exist_ok=True)
    meetings = load_meetings(os.path.join(repo_root, MEETINGS_FILE),
                             os.path.join(ops_dir, MEETINGS_FILE))
    counts = store.counts()
    ics = build_assistant_ics(meetings, deal_events(store.all_accounts()))
    briefing = build_briefing(as_of, meetings, counts, overview, deliverability)
    ics_path = os.path.join(ops_dir, "assistant.ics")
    brief_path = os.path.join(ops_dir, f"briefing-{as_of}.md")
    with open(ics_path, "w", encoding="utf-8", newline="") as fh:
        fh.write(ics)
    with open(brief_path, "w", encoding="utf-8") as fh:
        fh.write(briefing)
    today = sum(1 for m in meetings if m["start"].date().isoformat() == as_of)
    return {"ics": ics_path, "briefing": brief_path,
            "meetings_total": len(meetings), "meetings_today": today,
            "deals_active": counts.get("active", 0)}
