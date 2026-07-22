"""Approval queue — the human-in-the-loop gate for irreversible actions.

Lifecycle: enqueue() -> pending -> approve()/reject() -> execute_approved()
on the next tick. Approved actions from an agent still in DRY_RUN are marked
done WITHOUT executing (dry-run era approvals are review artifacts, never
latent sends). A failed execution is marked done with the error and the owner
notified — fail closed, no silent retry loops.
"""

from __future__ import annotations

import datetime as _dt
import json
from typing import List, Optional

from .. import config, db
from . import audit, notifier, tools


def enqueue(agent: str, action_type: str, payload: dict, rationale: str,
            dedupe_key: str = "") -> Optional[int]:
    """Queue an irreversible action for the owner. Returns the approval id,
    or None when the dedupe key already has a live approval (idempotency)."""
    if dedupe_key and _dedupe_hit(dedupe_key):
        return None
    with db.session_scope() as s:
        row = db.Approval(agent=agent, action_type=action_type,
                          payload_json=json.dumps(payload, default=str),
                          rationale=rationale, dedupe_key=dedupe_key or "")
        s.add(row)
        s.flush()
        approval_id = row.id
    audit.record(agent, "act", "enqueued approval #%d: %s — %s"
                 % (approval_id, action_type, rationale[:200]),
                 actions=[{"approval_id": approval_id, "tool": action_type}])
    notifier.notify("Approval #%d [%s] %s: %s" % (approval_id, agent, action_type,
                                                  rationale[:200]),
                    level="approval", agent=agent)
    return approval_id


def _dedupe_hit(dedupe_key: str) -> bool:
    with db.session_scope() as s:
        live = (s.query(db.Approval)
                .filter(db.Approval.dedupe_key == dedupe_key,
                        db.Approval.status.in_(("pending", "approved", "done")))
                .count())
        if live:
            return True
        sent = (s.query(db.Message)
                .filter(db.Message.dedupe_key == dedupe_key).count())
        return bool(sent)


def pending(agent: str = None) -> List[db.Approval]:
    with db.session_scope() as s:
        q = s.query(db.Approval).filter(db.Approval.status == "pending")
        if agent:
            q = q.filter(db.Approval.agent == agent)
        return q.order_by(db.Approval.id).all()


def _decide(approval_id: int, status: str, decided_by: str, reason: str = "") -> bool:
    with db.session_scope() as s:
        row = s.get(db.Approval, approval_id)
        if row is None or row.status != "pending":
            return False
        row.status = status
        row.decided_at = db.utcnow()
        row.decided_by = decided_by
        if reason:
            row.outcome = reason
        agent = row.agent
    audit.record(agent, "approval", "#%d %s by %s %s"
                 % (approval_id, status, decided_by, reason and ("— " + reason)))
    return True


def approve(approval_id: int, decided_by: str = "owner") -> bool:
    return _decide(approval_id, "approved", decided_by)


def reject(approval_id: int, decided_by: str = "owner", reason: str = "") -> bool:
    return _decide(approval_id, "rejected", decided_by, reason or "rejected")


def approve_all(agent: str, decided_by: str = "owner", cap: int = None) -> int:
    """Batch-approve today's pending queue for one agent, capped by DAILY_CAP
    so "approve all" can never green-light an unbounded send burst."""
    cap = cap if cap is not None else config.daily_cap()
    count = 0
    for row in pending(agent):
        if count >= cap:
            break
        if approve(row.id, decided_by=decided_by):
            count += 1
    return count


def execute_approved(limit: int = None) -> List[dict]:
    """Run every approved action through the tool registry. Called each tick."""
    with db.session_scope() as s:
        rows = (s.query(db.Approval)
                .filter(db.Approval.status == "approved")
                .order_by(db.Approval.id))
        if limit:
            rows = rows.limit(limit)
        todo = [(r.id, r.agent, r.action_type, r.payload_json) for r in rows.all()]

    results = []
    for approval_id, agent, action_type, payload_json in todo:
        outcome, status = _execute_one(approval_id, agent, action_type, payload_json)
        with db.session_scope() as s:
            row = s.get(db.Approval, approval_id)
            if row is not None:
                row.status = "done"
                row.outcome = outcome[:2000]
        audit.record(agent, "execute", "approval #%d %s: %s"
                     % (approval_id, action_type, outcome[:300]), status=status,
                     error=outcome if status == "error" else "")
        if status == "error":
            notifier.notify("Approved action #%d (%s/%s) FAILED: %s"
                            % (approval_id, agent, action_type, outcome[:300]),
                            level="error", agent=agent)
        results.append({"id": approval_id, "agent": agent,
                        "action_type": action_type, "outcome": outcome,
                        "status": status})
    return results


def _execute_one(approval_id: int, agent: str, action_type: str, payload_json: str):
    if not config.agents_enabled() or not config.agent_enabled(agent):
        return "not executed — kill switch (%s disabled)" % agent, "skipped"
    if config.agent_dry_run(agent):
        return "dry-run — reviewed but not executed", "skipped"
    try:
        payload = json.loads(payload_json or "{}")
        result = tools.run(action_type, **payload)
        return "ok: %s" % (result if result is not None else "done"), "ok"
    except Exception as exc:                                   # noqa: BLE001
        return "error: %s" % exc, "error"


def parse_owner_reply(text: str) -> List[dict]:
    """Parse APPROVE <id> / REJECT <id> commands from an owner email reply.
    (Used by the Exec Assistant in Phase 3; the queue mutation lives here.)"""
    decisions = []
    for line in (text or "").splitlines():
        parts = line.strip().split()
        if len(parts) >= 2 and parts[0].upper() in ("APPROVE", "REJECT"):
            try:
                decisions.append({"verb": parts[0].upper(), "id": int(parts[1].lstrip("#"))})
            except ValueError:
                continue
    return decisions


def apply_owner_reply(text: str, decided_by: str = "owner-email") -> int:
    applied = 0
    for d in parse_owner_reply(text):
        fn = approve if d["verb"] == "APPROVE" else reject
        if fn(d["id"], decided_by=decided_by):
            applied += 1
    return applied
