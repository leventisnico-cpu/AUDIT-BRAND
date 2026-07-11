"""Billing — checkout creation/retrieval against a stubbed Stripe SDK (no network)."""

import sys
import types

import pytest

from fleetvault import billing


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for var in ("STRIPE_SECRET_KEY", "STRIPE_PRICE_AUDIT", "STRIPE_PRICE_COMMAND",
                "STRIPE_SUCCESS_URL", "STRIPE_CANCEL_URL"):
        monkeypatch.delenv(var, raising=False)


def _stub_stripe(monkeypatch, created):
    """Install a fake `stripe` module so no call ever leaves the process."""
    mod = types.ModuleType("stripe")

    class Session:
        @staticmethod
        def create(**kwargs):
            created.append(kwargs)
            return types.SimpleNamespace(url="https://checkout.stripe.test/cs_123")

        @staticmethod
        def retrieve(session_id, expand=None):
            return {"id": session_id, "mode": "payment",
                    "customer_details": {"email": "buyer@fleet.com"},
                    "metadata": {"plan": "audit"}}

    mod.checkout = types.SimpleNamespace(Session=Session)
    monkeypatch.setitem(sys.modules, "stripe", mod)
    return mod


def test_not_configured_without_secret_key():
    assert billing.load_config() is None
    assert not billing.is_configured()
    with pytest.raises(billing.BillingNotConfigured):
        billing.create_checkout_url("audit", "https://app.test/")
    with pytest.raises(billing.BillingNotConfigured):
        billing.retrieve_checkout_session("cs_123")


def test_load_config_reads_environment(monkeypatch):
    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_test_x")
    monkeypatch.setenv("STRIPE_PRICE_AUDIT", "price_a")
    monkeypatch.setenv("STRIPE_PRICE_COMMAND", "price_c")
    cfg = billing.load_config()
    assert cfg.secret_key == "sk_test_x"
    assert cfg.price_ids == {"audit": "price_a", "command": "price_c"}
    assert billing.is_configured()


def test_unknown_plan_rejected():
    with pytest.raises(ValueError):
        billing.create_checkout_url("gold", "https://app.test/")


def test_missing_price_id_is_a_config_error(monkeypatch):
    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_test_x")
    with pytest.raises(billing.BillingNotConfigured) as exc:
        billing.create_checkout_url("audit", "https://app.test/")
    assert "STRIPE_PRICE_AUDIT" in str(exc.value)


def test_audit_checkout_session(monkeypatch):
    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_test_x")
    monkeypatch.setenv("STRIPE_PRICE_AUDIT", "price_a")
    created = []
    _stub_stripe(monkeypatch, created)
    url = billing.create_checkout_url("audit", "https://app.test/")
    assert url == "https://checkout.stripe.test/cs_123"
    kwargs = created[0]
    assert kwargs["mode"] == "payment"
    assert kwargs["line_items"] == [{"price": "price_a", "quantity": 1}]
    assert kwargs["metadata"] == {"plan": "audit"}
    # one-time buyers must still get a Stripe customer id
    assert kwargs["customer_creation"] == "always"
    # the success page needs the session id to provision immediately
    assert kwargs["success_url"] == "https://app.test/billing/success?session_id={CHECKOUT_SESSION_ID}"
    assert kwargs["cancel_url"] == "https://app.test/pricing"


def test_command_checkout_with_custom_urls(monkeypatch):
    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_test_x")
    monkeypatch.setenv("STRIPE_PRICE_COMMAND", "price_c")
    monkeypatch.setenv("STRIPE_SUCCESS_URL", "https://x.test/thanks?src=ad")
    monkeypatch.setenv("STRIPE_CANCEL_URL", "https://x.test/plans")
    created = []
    _stub_stripe(monkeypatch, created)
    billing.create_checkout_url("command", "https://app.test/")
    kwargs = created[0]
    assert kwargs["mode"] == "subscription"
    assert "customer_creation" not in kwargs
    # existing query string means the session id is appended with '&'
    assert kwargs["success_url"] == "https://x.test/thanks?src=ad&session_id={CHECKOUT_SESSION_ID}"
    assert kwargs["cancel_url"] == "https://x.test/plans"


def test_retrieve_checkout_session(monkeypatch):
    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_test_x")
    _stub_stripe(monkeypatch, [])
    session = billing.retrieve_checkout_session("cs_456")
    assert session["id"] == "cs_456"
    assert session["customer_details"]["email"] == "buyer@fleet.com"
