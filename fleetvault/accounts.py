"""Accounts — the subscription/provisioning backbone.

A tiny SQLite-backed store of customer accounts, plus the logic that turns Stripe
events into account state: a completed checkout provisions (or reactivates) an
account; a cancelled subscription or failed payment updates its status.

Stdlib only (sqlite3) so it deploys anywhere with a writable disk. The web layer
(webapp/) wraps this with a webhook endpoint, login, and an account page.
"""

from __future__ import annotations

import os
import secrets
import sqlite3
import time
from typing import Optional

from .config import REPO_ROOT

DEFAULT_DB = os.path.join(REPO_ROOT, "instance", "fleetvault.db")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  email TEXT UNIQUE NOT NULL,
  plan TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'active',
  access_token TEXT NOT NULL,
  stripe_customer_id TEXT,
  stripe_subscription_id TEXT,
  created_at INTEGER NOT NULL,
  updated_at INTEGER NOT NULL
);
"""

ACTIVE_STATUSES = {"active"}


def default_db_path() -> str:
    return os.environ.get("FLEETVAULT_DB", DEFAULT_DB)


class AccountStore:
    def __init__(self, path: Optional[str] = None):
        self.path = path or default_db_path()
        os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
        with self._conn() as c:
            c.executescript(_SCHEMA)

    def _conn(self):
        con = sqlite3.connect(self.path)
        con.row_factory = sqlite3.Row
        return con

    # -- writes ---------------------------------------------------------------
    def upsert(self, email: str, plan: str, *, status: str = "active",
               customer_id: Optional[str] = None, subscription_id: Optional[str] = None,
               now: Optional[int] = None) -> dict:
        """Create the account, or update an existing one (keeps its access token)."""
        if not email:
            raise ValueError("email is required to provision an account")
        email = email.strip().lower()
        now = now if now is not None else int(time.time())
        with self._conn() as c:
            row = c.execute("SELECT * FROM accounts WHERE email=?", (email,)).fetchone()
            if row is None:
                token = secrets.token_urlsafe(24)
                c.execute(
                    "INSERT INTO accounts(email,plan,status,access_token,stripe_customer_id,"
                    "stripe_subscription_id,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)",
                    (email, plan, status, token, customer_id, subscription_id, now, now),
                )
            else:
                c.execute(
                    "UPDATE accounts SET plan=?, status=?, "
                    "stripe_customer_id=COALESCE(?,stripe_customer_id), "
                    "stripe_subscription_id=COALESCE(?,stripe_subscription_id), updated_at=? "
                    "WHERE email=?",
                    (plan, status, customer_id, subscription_id, now, email),
                )
            c.commit()
        return self.get_by_email(email)

    def set_status_by_subscription(self, subscription_id: str, status: str,
                                   now: Optional[int] = None) -> int:
        now = now if now is not None else int(time.time())
        with self._conn() as c:
            cur = c.execute(
                "UPDATE accounts SET status=?, updated_at=? WHERE stripe_subscription_id=?",
                (status, now, subscription_id),
            )
            c.commit()
            return cur.rowcount

    # -- reads ----------------------------------------------------------------
    def get_by_email(self, email: str) -> Optional[dict]:
        with self._conn() as c:
            row = c.execute("SELECT * FROM accounts WHERE email=?", (email.strip().lower(),)).fetchone()
        return dict(row) if row else None

    def get_by_token(self, token: str) -> Optional[dict]:
        if not token:
            return None
        with self._conn() as c:
            row = c.execute("SELECT * FROM accounts WHERE access_token=?", (token,)).fetchone()
        return dict(row) if row else None

    def authenticate(self, email: str, token: str) -> Optional[dict]:
        acct = self.get_by_email(email or "")
        if acct and token and secrets.compare_digest(acct["access_token"], token):
            return acct
        return None

    def all_accounts(self) -> list:
        with self._conn() as c:
            rows = c.execute("SELECT * FROM accounts ORDER BY created_at DESC").fetchall()
        return [dict(r) for r in rows]

    def counts(self) -> dict:
        accts = self.all_accounts()
        active = [a for a in accts if a["status"] in ACTIVE_STATUSES]
        return {
            "total": len(accts),
            "active": len(active),
            "command": len([a for a in active if a["plan"] == "command"]),
            "audit": len([a for a in active if a["plan"] == "audit"]),
        }


def plan_from_session(session: dict, price_map: Optional[dict] = None) -> str:
    """Best-effort plan for a checkout session: metadata first, then mode."""
    meta = session.get("metadata") or {}
    if meta.get("plan") in ("audit", "command"):
        return meta["plan"]
    return "command" if session.get("mode") == "subscription" else "audit"


def _session_email(session: dict) -> Optional[str]:
    details = session.get("customer_details") or {}
    return details.get("email") or session.get("customer_email")


def handle_stripe_event(event: dict, store: AccountStore) -> dict:
    """Apply one Stripe event to the account store. Returns a small result dict.

    Handled:
      checkout.session.completed  -> provision/reactivate an active account
      customer.subscription.deleted -> mark the account canceled
      invoice.payment_failed      -> mark the account past_due
    """
    etype = event.get("type")
    obj = (event.get("data") or {}).get("object") or {}

    if etype == "checkout.session.completed":
        email = _session_email(obj)
        if not email:
            return {"handled": False, "reason": "no email on session"}
        acct = store.upsert(
            email, plan_from_session(obj), status="active",
            customer_id=obj.get("customer"), subscription_id=obj.get("subscription"),
        )
        return {"handled": True, "action": "provisioned", "email": acct["email"], "plan": acct["plan"]}

    if etype == "customer.subscription.deleted":
        n = store.set_status_by_subscription(obj.get("id", ""), "canceled")
        return {"handled": True, "action": "canceled", "rows": n}

    if etype == "invoice.payment_failed":
        sub = obj.get("subscription")
        n = store.set_status_by_subscription(sub, "past_due") if sub else 0
        return {"handled": True, "action": "past_due", "rows": n}

    return {"handled": False, "reason": f"ignored event {etype}"}
