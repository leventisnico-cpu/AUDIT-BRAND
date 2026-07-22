"""Owner notifications + the daily digest.

Every notification is an audit row first (so nothing is ever silently lost);
delivery to the owner's inbox happens only when Gmail is configured and
notifications haven't been muted. Notification failures never crash a run.
"""

from __future__ import annotations

import datetime as _dt

from .. import config, db
from . import audit


def notify(message: str, level: str = "info", agent: str = "notifier") -> None:
    audit.record(agent, "notify", "[%s] %s" % (level, message))
    if not config.env_bool("AGENTS_NOTIFY_EMAIL", False):
        return
    try:
        from ..services import gmail
        if gmail.is_configured():
            gmail.deliver(to=config.owner_email(),
                          subject="[FleetVault agents] %s" % level.upper(),
                          body=message)
    except Exception as exc:                       # noqa: BLE001 — never let a
        audit.record(agent, "notify", "delivery failed: %s" % exc,  # notification
                     status="error", error=str(exc))                # kill a run


def daily_digest() -> str:
    """One text block: today's runs, pending approvals, errors, token spend."""
    midnight = _dt.datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    with db.session_scope() as s:
        runs = (s.query(db.AuditLog)
                .filter(db.AuditLog.created_at >= midnight,
                        db.AuditLog.phase == "run")
                .order_by(db.AuditLog.id).all())
        errors = (s.query(db.AuditLog)
                  .filter(db.AuditLog.created_at >= midnight,
                          db.AuditLog.status == "error")
                  .count())
        pending = (s.query(db.Approval)
                   .filter(db.Approval.status == "pending")
                   .order_by(db.Approval.id).all())
        sent_today = (s.query(db.Message)
                      .filter(db.Message.direction == "out",
                              db.Message.sent_at >= midnight)
                      .count())
        lines = ["FleetVault agents — daily digest (%s UTC)" % midnight.date().isoformat(), ""]
        lines.append("Runs today: %d   Emails sent: %d   Errors: %d   Tokens: %d"
                     % (len(runs), sent_today, errors, audit.tokens_spent_today()))
        lines.append("")
        if pending:
            lines.append("PENDING APPROVALS (%d) — reply APPROVE <id> / REJECT <id>:" % len(pending))
            for a in pending[:40]:
                lines.append("  #%d [%s] %s — %s" % (a.id, a.agent, a.action_type,
                                                     (a.rationale or "")[:140]))
        else:
            lines.append("No approvals pending.")
        for r in runs:
            lines.append("  run: %s — %s (%s)" % (r.agent, (r.summary or "")[:120], r.status))
    text = "\n".join(lines)
    notify(text, level="digest", agent="command")
    return text
