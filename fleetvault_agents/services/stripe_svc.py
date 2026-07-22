"""Stripe, strictly read-only for the agents OS.

Use a RESTRICTED key with read scopes only (§10 of the brief). There is
deliberately no write helper in this module: any Stripe mutation (refund,
price change) must be its own registered irreversible tool — and per the
repo guardrails, Stripe writes happen only on Nico's explicit request.
"""

from __future__ import annotations

from typing import List, Optional

from .. import config


class StripeUnavailable(RuntimeError):
    pass


def _client():
    key = config.stripe_secret_key()
    if not key:
        raise StripeUnavailable("STRIPE_SECRET_KEY is not set")
    try:
        import stripe
    except ImportError as exc:
        raise StripeUnavailable("stripe SDK not installed") from exc
    stripe.api_key = key
    return stripe


def is_configured() -> bool:
    return bool(config.stripe_secret_key())


def balance() -> dict:
    b = _client().Balance.retrieve()
    return {"available": [{"amount": x["amount"], "currency": x["currency"]}
                          for x in b.get("available", [])]}


def payments(limit: int = 25) -> List[dict]:
    charges = _client().Charge.list(limit=limit)
    return [{"id": c["id"], "amount": c["amount"], "currency": c["currency"],
             "paid": c["paid"], "status": c["status"], "created": c["created"]}
            for c in charges.get("data", [])]


def mrr() -> Optional[float]:
    """Monthly recurring revenue from active subscriptions, in dollars."""
    stripe = _client()
    total_cents = 0
    for sub in stripe.Subscription.list(status="active", limit=100).auto_paging_iter():
        for item in sub["items"]["data"]:
            price = item.get("price") or {}
            recurring = price.get("recurring") or {}
            amount = (price.get("unit_amount") or 0) * item.get("quantity", 1)
            interval = recurring.get("interval")
            if interval == "month":
                total_cents += amount
            elif interval == "year":
                total_cents += amount / 12.0
    return round(total_cents / 100.0, 2)
