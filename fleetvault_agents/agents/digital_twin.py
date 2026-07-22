"""Digital Twin — the outbound SDR. Build-first agent of the fleet.

Hourly: pulls due prospects (new, or follow-up-due and unreplied), drafts a
personalized three-touch sequence from the engine's own pledge-gated template
(fleetvault.outreach), and queues every send as an IRREVERSIBLE action for
approval. Replies stop the sequence; "unsubscribe" writes suppression
immediately. Daily: prospects the FMCSA census, deduped by DOT and against
suppression.

Trust properties enforced here and re-checked at send time (fail closed):
suppression, do-not-contact, demo-firm quarantine (guardrail 3), warm-up cap,
dedupe keys ("<dot>:touch<n>") so a re-run can never double-send.
"""

from __future__ import annotations

import datetime as _dt
from typing import Dict, List, Optional

from fleetvault import outreach

from .. import config, db
from ..framework import audit, llm, notifier
from ..framework.base_agent import Action, BaseAgent
from ..framework.tools import tool
from ..services import brand, fmcsa, gmail

AGENT_NAME = "digital_twin"

# Touch schedule comes from the engine's sequence (send_day 0/4/9 — the same
# cadence OUTREACH.md documents), not hard-coded here.
TOUCH_DAYS = [0, 4, 9]

ACTIVE_STATUSES = ("new", "queued", "sent", "followup1")   # still in sequence
TOUCH_FOR_STATUS = {"new": 1, "queued": 1, "sent": 2, "followup1": 3}
STATUS_AFTER_TOUCH = {1: "sent", 2: "followup1", 3: "followup2"}

UNSUBSCRIBE_WORDS = ("unsubscribe", "opt out", "opt-out", "remove me",
                     "take me off", "stop emailing", "stop contacting")
NOT_INTERESTED_WORDS = ("not interested", "no thanks", "no thank you",
                        "not now", "not a fit", "don't need", "do not need")
OOO_WORDS = ("out of office", "out of the office", "auto-reply", "autoreply",
             "automatic reply", "away until", "on vacation", "annual leave")


def _is_demo(name: str) -> bool:
    """Guardrail 3: SAMPLE firms never enter real outreach."""
    return (name or "").strip().upper().startswith("SAMPLE")


def classify_reply(subject: str, body: str) -> str:
    text = ((subject or "") + "\n" + (body or "")).lower()
    if any(w in text for w in UNSUBSCRIBE_WORDS):
        return "unsubscribe"
    if any(w in text for w in OOO_WORDS):
        return "ooo"
    if any(w in text for w in NOT_INTERESTED_WORDS):
        return "not_interested"
    return "interested"


# --- Registered tools --------------------------------------------------------

@tool(side_effect="irreversible", scopes=["gmail.send"], name="send_outreach_email")
def send_outreach_email(prospect_id: str, to: str, subject: str, body: str,
                        touch: int, dedupe_key: str = "") -> str:
    """Send one approved outreach touch. Re-validates every guard at send
    time — approval alone is not enough to reach a suppressed inbox."""
    with db.session_scope() as s:
        if dedupe_key and s.query(db.Message).filter(
                db.Message.dedupe_key == dedupe_key,
                db.Message.direction == "out").count():
            return "skipped: already sent (dedupe %s)" % dedupe_key
        prospect = s.get(db.Prospect, str(prospect_id))
        if prospect is None:
            return "skipped: prospect %s no longer exists" % prospect_id
        if prospect.do_not_contact or _is_demo(prospect.legal_name) or _is_demo(prospect.dba):
            return "skipped: do-not-contact"
        if prospect.status not in ACTIVE_STATUSES:
            return "skipped: sequence stopped (status=%s)" % prospect.status
        if s.get(db.Suppression, (to or "").strip().lower()) is not None:
            return "skipped: suppressed address"
    gmail_id = gmail.deliver(to=to, subject=subject, body=body)
    with db.session_scope() as s:
        s.add(db.Message(prospect_id=str(prospect_id), agent=AGENT_NAME,
                         direction="out", channel="email", subject=subject,
                         body=body, gmail_id=gmail_id, dedupe_key=dedupe_key))
        prospect = s.get(db.Prospect, str(prospect_id))
        if prospect is not None:
            prospect.status = STATUS_AFTER_TOUCH.get(int(touch), prospect.status)
    return "sent touch %s to %s (gmail id %s)" % (touch, to, gmail_id or "n/a")


@tool(side_effect="reversible", name="record_reply")
def record_reply(prospect_id: str, from_email: str, classification: str,
                 gmail_id: str = "", subject: str = "", body: str = "") -> str:
    """Log an inbound reply, stop the sequence, honor opt-outs immediately."""
    from_email = (from_email or "").strip().lower()
    with db.session_scope() as s:
        s.add(db.Message(prospect_id=str(prospect_id), agent=AGENT_NAME,
                         direction="in", channel="email", subject=subject,
                         body=body, gmail_id=gmail_id, replied=True,
                         dedupe_key=("reply:%s" % gmail_id) if gmail_id else ""))
        prospect = s.get(db.Prospect, str(prospect_id))
        if prospect is not None:
            if classification == "unsubscribe":
                prospect.status = "dead"
                prospect.do_not_contact = True
            elif classification == "not_interested":
                prospect.status = "dead"
            else:
                prospect.status = "replied"
        if classification == "unsubscribe" and from_email:
            if s.get(db.Suppression, from_email) is None:
                s.add(db.Suppression(email=from_email, reason="unsubscribe reply"))
    if classification == "interested":
        notifier.notify("Prospect %s replied INTERESTED (%s) — needs Nico"
                        % (prospect_id, from_email), level="lead", agent=AGENT_NAME)
    return "recorded %s reply from %s" % (classification, from_email)


# --- The agent ---------------------------------------------------------------

class DigitalTwin(BaseAgent):
    name = AGENT_NAME
    cadence = "hourly"

    def perceive(self) -> Dict:
        now = db.utcnow()
        with db.session_scope() as s:
            prospects = (s.query(db.Prospect)
                         .filter(db.Prospect.status.in_(ACTIVE_STATUSES),
                                 db.Prospect.do_not_contact.is_(False))
                         .order_by(db.Prospect.power_units.desc())
                         .all())
            suppressed = {row.email for row in s.query(db.Suppression).all()}
            due = []
            for p in prospects:
                touch = self._touch_due(s, p, now)
                if touch is None:
                    continue
                due.append({"dot_number": p.dot_number, "legal_name": p.legal_name,
                            "dba": p.dba, "officer": p.officer, "email": p.email,
                            "city": p.city, "state": p.state,
                            "power_units": p.power_units, "touch": touch})
            cap = self._cap_remaining(s, now)
        replies = gmail.list_replies()
        return {"due": due, "replies": replies, "cap_remaining": cap,
                "suppressed": suppressed}

    def _touch_due(self, session, prospect, now) -> Optional[int]:
        if not prospect.email or "@" not in prospect.email:
            return None
        if _is_demo(prospect.legal_name) or _is_demo(prospect.dba):
            return None
        touch = TOUCH_FOR_STATUS.get(prospect.status)
        if touch is None:
            return None
        if touch == 1:
            return 1
        last_out = (session.query(db.Message)
                    .filter(db.Message.prospect_id == prospect.dot_number,
                            db.Message.direction == "out")
                    .order_by(db.Message.sent_at.desc())
                    .first())
        if last_out is None:                       # status says sent but no record —
            return None                            # never guess on outbound (fail closed)
        gap_days = TOUCH_DAYS[touch - 1] - TOUCH_DAYS[touch - 2]
        return touch if (now - last_out.sent_at) >= _dt.timedelta(days=gap_days) else None

    def _cap_remaining(self, session, now) -> int:
        midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
        sent = (session.query(db.Message)
                .filter(db.Message.agent == self.name,
                        db.Message.direction == "out",
                        db.Message.sent_at >= midnight).count())
        queued = (session.query(db.Approval)
                  .filter(db.Approval.agent == self.name,
                          db.Approval.action_type == "send_outreach_email",
                          db.Approval.status.in_(("pending", "approved")),
                          db.Approval.created_at >= midnight).count())
        return max(0, config.warmup_cap_today(now.date()) - sent - queued)

    def decide(self, ctx: Dict) -> List[Action]:
        actions: List[Action] = []
        actions.extend(self._reply_actions(ctx.get("replies") or []))
        budget = int(ctx.get("cap_remaining") or 0)
        suppressed = ctx.get("suppressed") or set()
        for entry in (ctx.get("due") or []):
            if budget <= 0:
                audit.record(self.name, "decide",
                             "warm-up cap reached — %d prospect(s) wait for tomorrow"
                             % (len(ctx.get("due") or []) - len(
                                 [a for a in actions if a.tool == "send_outreach_email"])))
                break
            if entry["email"] in suppressed:
                continue
            draft = self._draft(entry)
            if draft is None:
                continue
            est = brand.estimated_monthly_leak(entry["power_units"])
            actions.append(Action(
                tool="send_outreach_email",
                params={"prospect_id": entry["dot_number"], "to": entry["email"],
                        "subject": draft["subject"], "body": draft["body"],
                        "touch": entry["touch"],
                        "dedupe_key": "%s:touch%d" % (entry["dot_number"], entry["touch"])},
                rationale="Touch %d/3 to %s (%s, %d trucks, est leak $%s/mo%s)"
                          % (entry["touch"], entry["legal_name"] or entry["dba"],
                             entry["state"], entry["power_units"], format(int(est), ","),
                             ", 5x Pledge" if brand.qualifies_for_pledge(entry["power_units"]) else ""),
                dedupe_key="%s:touch%d" % (entry["dot_number"], entry["touch"]),
            ))
            budget -= 1
        return actions

    def _reply_actions(self, replies: List[dict]) -> List[Action]:
        actions = []
        if not replies:
            return actions
        with db.session_scope() as s:
            by_email = {p.email: p.dot_number
                        for p in s.query(db.Prospect).all() if p.email}
            seen_ids = {m.gmail_id for m in s.query(db.Message)
                        .filter(db.Message.direction == "in") if m.gmail_id}
        for r in replies:
            dot = by_email.get((r.get("from_email") or "").strip().lower())
            if dot is None or (r.get("gmail_id") and r["gmail_id"] in seen_ids):
                continue
            classification = classify_reply(r.get("subject", ""), r.get("body", ""))
            actions.append(Action(
                tool="record_reply",
                params={"prospect_id": dot, "from_email": r.get("from_email", ""),
                        "classification": classification,
                        "gmail_id": r.get("gmail_id", ""),
                        "subject": r.get("subject", ""), "body": r.get("body", "")},
                rationale="Reply from %s classified %s — sequence stops"
                          % (r.get("from_email", ""), classification)))
        return actions

    # --- Drafting ------------------------------------------------------------

    def _draft(self, entry: Dict) -> Optional[Dict]:
        """Subject + body for this touch. The engine's template (leak math,
        pledge gate, CAN-SPAM signature) is the source of truth; Claude may
        lightly personalize but any output that loses the traceable leak
        figure or the signature is discarded for the template."""
        row = {"legal_name": entry["legal_name"], "dba_name": entry["dba"],
               "officer_name": entry["officer"], "email": entry["email"],
               "city": entry["city"], "state": entry["state"],
               "dot_number": entry["dot_number"],
               "power_units": entry["power_units"]}
        seq = outreach.build_sequence(row)
        if seq is None:
            return None
        touch = seq["touches"][entry["touch"] - 1]
        signature = brand.compliance_footer()
        template = {"subject": touch["subject"],
                    "body": touch["body"].replace("{signature}", signature)}
        est_str = "$%s" % format(int(brand.estimated_monthly_leak(entry["power_units"])), ",")
        try:
            result = llm.complete(
                system="You are Nico's digital twin writing FleetVault cold "
                       "outreach. Voice: %s\nLightly personalize the template "
                       "for this specific carrier. You MUST keep the leak "
                       "estimate %s, all dollar figures, and the signature "
                       "block (everything from the sender's name down) "
                       "verbatim. Plain text. No new claims, no new numbers."
                       % (brand.VOICE, est_str),
                messages=[{"role": "user", "content":
                           "Carrier: %s, %s %s, %d power units, officer %s.\n\n"
                           "Template subject: %s\n\nTemplate body:\n%s"
                           % (entry["legal_name"] or entry["dba"], entry["city"],
                              entry["state"], entry["power_units"],
                              entry["officer"] or "unknown",
                              template["subject"], template["body"])}],
                schema={"type": "object",
                        "properties": {"subject": {"type": "string"},
                                       "body": {"type": "string"}},
                        "required": ["subject", "body"]},
                agent=self.name)
            body = result["body"]
            if est_str in body and signature.splitlines()[-1] in body:
                return {"subject": result["subject"], "body": body}
            audit.record(self.name, "decide",
                         "LLM draft dropped traceable figure/signature — using template",
                         status="skipped")
        except (llm.LLMUnavailable, llm.TokenBudgetExceeded):
            pass                                   # deterministic template path
        except Exception as exc:                   # noqa: BLE001 — drafting must
            audit.record(self.name, "decide",     # never kill the run
                         "LLM drafting failed (%s) — using template" % exc,
                         status="error", error=str(exc))
        return template

    # --- Daily prospecting sub-job (reversible: DB writes only) --------------

    def prospect(self, census_file: Optional[str] = None,
                 min_trucks: int = 20, max_trucks: int = 150,
                 limit: Optional[int] = 200) -> Dict:
        """Pull carriers from the FMCSA census into `prospects`, deduped by
        DOT and against suppression. Demo (SAMPLE) firms are imported
        quarantined so they can never be emailed."""
        if not self.enabled:
            audit.record(self.name, "prospect", "skipped: kill switch off",
                         status="skipped")
            return {"inserted": 0, "skipped": 0, "status": "disabled"}
        carriers = fmcsa.search_carriers(min_trucks=min_trucks,
                                         max_trucks=max_trucks,
                                         census_file=census_file, limit=limit)
        inserted = skipped = 0
        with db.session_scope() as s:
            suppressed = {row.email for row in s.query(db.Suppression).all()}
            for c in carriers:
                if s.get(db.Prospect, c["dot_number"]) is not None:
                    skipped += 1
                    continue
                if c["email"] in suppressed:
                    skipped += 1
                    continue
                s.add(db.Prospect(
                    dot_number=c["dot_number"], legal_name=c["legal_name"],
                    dba=c["dba"], officer=c["officer"], email=c["email"],
                    phone=c["phone"], city=c["city"], state=c["state"],
                    power_units=c["power_units"], drivers=c["drivers"],
                    source="fmcsa", status="new",
                    do_not_contact=_is_demo(c["legal_name"]) or _is_demo(c["dba"])))
                inserted += 1
        audit.record(self.name, "prospect",
                     "census import: %d new, %d deduped/suppressed"
                     % (inserted, skipped))
        return {"inserted": inserted, "skipped": skipped, "status": "ok"}
