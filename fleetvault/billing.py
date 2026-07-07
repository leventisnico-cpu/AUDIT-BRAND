"""Billing — Stripe Checkout for the one-time Audit and the Command subscription.

This is intentionally *configuration-driven and inert until set up*: it reads
credentials and price IDs from the environment and never hard-codes anything. If
Stripe isn't configured, ``is_configured()`` returns False and the portal shows
a "billing not configured" notice instead of failing — so the app runs fine with
no secrets, and goes live the moment you provide them.

Environment:
    STRIPE_SECRET_KEY      sk_test_… (or sk_live_…)
    STRIPE_PRICE_AUDIT     price_…  one-time $1,500 audit
    STRIPE_PRICE_COMMAND   price_…  recurring Command subscription
    STRIPE_SUCCESS_URL     optional; default {base}/billing/success
    STRIPE_CANCEL_URL      optional; default {base}/pricing
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Optional

# Human-facing catalog (display only — real amounts live on the Stripe Prices).
PLANS = {
    "audit": {
        "name": "The Margin Leak Audit",
        "blurb": "One-time, flat fee. Full audit built from your last 90 days, credited to month one of Command.",
        "price_label": "$1,500",
        "cadence": "one time",
        "mode": "payment",
        "env": "STRIPE_PRICE_AUDIT",
    },
    "command": {
        "name": "FleetVault Command",
        "blurb": "Continuous monitoring — weekly Monday Margin Report, below-breakeven alerts, recovered-value ledger.",
        "price_label": "$10,000",
        "cadence": "per month",
        "mode": "subscription",
        "env": "STRIPE_PRICE_COMMAND",
    },
}


class BillingNotConfigured(RuntimeError):
    pass


@dataclass
class BillingConfig:
    secret_key: str
    price_ids: dict
    success_url: Optional[str] = None
    cancel_url: Optional[str] = None


def load_config() -> Optional[BillingConfig]:
    key = os.environ.get("STRIPE_SECRET_KEY")
    if not key:
        return None
    return BillingConfig(
        secret_key=key,
        price_ids={
            "audit": os.environ.get("STRIPE_PRICE_AUDIT"),
            "command": os.environ.get("STRIPE_PRICE_COMMAND"),
        },
        success_url=os.environ.get("STRIPE_SUCCESS_URL"),
        cancel_url=os.environ.get("STRIPE_CANCEL_URL"),
    )


def is_configured() -> bool:
    return load_config() is not None


def create_checkout_url(plan: str, base_url: str) -> str:
    """Create a Stripe Checkout Session for ``plan`` and return its URL."""
    if plan not in PLANS:
        raise ValueError(f"Unknown plan '{plan}'.")
    cfg = load_config()
    if cfg is None:
        raise BillingNotConfigured("STRIPE_SECRET_KEY is not set.")
    price_id = cfg.price_ids.get(plan)
    if not price_id:
        raise BillingNotConfigured(f"{PLANS[plan]['env']} is not set — no Stripe price to charge.")

    try:
        import stripe  # imported lazily so the app runs without the SDK installed
    except ImportError as exc:  # pragma: no cover
        raise BillingNotConfigured("The 'stripe' package isn't installed (pip install fleetvault-engine[billing]).") from exc

    stripe.api_key = cfg.secret_key
    base = base_url.rstrip("/")
    success = cfg.success_url or f"{base}/billing/success"
    # carry the session id so the success page can confirm & provision immediately
    success += ("&" if "?" in success else "?") + "session_id={CHECKOUT_SESSION_ID}"
    kwargs = dict(
        mode=PLANS[plan]["mode"],
        line_items=[{"price": price_id, "quantity": 1}],
        success_url=success,
        cancel_url=cfg.cancel_url or f"{base}/pricing",
        metadata={"plan": plan},
    )
    if PLANS[plan]["mode"] == "payment":
        kwargs["customer_creation"] = "always"  # so one-time buyers also get a customer id
    session = stripe.checkout.Session.create(**kwargs)
    return session.url


def retrieve_checkout_session(session_id: str) -> dict:
    """Fetch a completed Checkout Session (for the success page to provision)."""
    cfg = load_config()
    if cfg is None:
        raise BillingNotConfigured("STRIPE_SECRET_KEY is not set.")
    import stripe
    stripe.api_key = cfg.secret_key
    s = stripe.checkout.Session.retrieve(session_id, expand=["customer_details"])
    return dict(s)
