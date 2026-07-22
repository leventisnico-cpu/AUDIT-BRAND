"""Append-only audit log — the spine of "trustworthy".

Every perception, decision, tool call, notification, and error is a row in
audit_log. If it isn't logged, it didn't happen.
"""

from __future__ import annotations

import datetime as _dt
import json

from .. import db


def record(agent: str, phase: str, summary: str, model: str = "",
           tokens: int = 0, actions=None, status: str = "ok",
           error: str = "") -> int:
    """Write one audit row; returns its id. Never raises on bad `actions`."""
    try:
        actions_json = json.dumps(actions, default=str) if actions is not None else ""
    except (TypeError, ValueError):
        actions_json = str(actions)
    with db.session_scope() as s:
        row = db.AuditLog(agent=agent, phase=phase, summary=summary[:10000],
                          model=model, tokens=int(tokens or 0),
                          actions_json=actions_json, status=status,
                          error=(error or "")[:10000])
        s.add(row)
        s.flush()
        return row.id


def recent(agent: str = None, limit: int = 100):
    """Latest audit rows (as plain dicts), newest first."""
    with db.session_scope() as s:
        q = s.query(db.AuditLog)
        if agent:
            q = q.filter(db.AuditLog.agent == agent)
        rows = q.order_by(db.AuditLog.id.desc()).limit(limit).all()
        return [{
            "id": r.id, "agent": r.agent, "phase": r.phase, "summary": r.summary,
            "model": r.model, "tokens": r.tokens, "status": r.status,
            "error": r.error, "created_at": r.created_at,
        } for r in rows]


def tokens_spent_today() -> int:
    """LLM tokens burned since UTC midnight — the Finance agent's cost feed
    and the DAILY_TOKEN_BUDGET enforcement input."""
    midnight = _dt.datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    with db.session_scope() as s:
        total = 0
        for (tokens,) in (s.query(db.AuditLog.tokens)
                          .filter(db.AuditLog.created_at >= midnight,
                                  db.AuditLog.tokens > 0)):
            total += tokens
        return total
