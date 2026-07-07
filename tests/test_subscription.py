"""End-to-end subscription loop through the portal: webhook → login → account."""

import hashlib
import hmac
import json
import time

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("multipart")
from fastapi.testclient import TestClient  # noqa: E402

from fleetvault.accounts import AccountStore  # noqa: E402
from webapp.app import app  # noqa: E402


def _client():
    return TestClient(app)


def test_webhook_requires_configuration(monkeypatch):
    monkeypatch.delenv("STRIPE_WEBHOOK_SECRET", raising=False)
    assert _client().post("/webhooks/stripe", content=b"{}").status_code == 503


def test_webhook_rejects_bad_signature(monkeypatch):
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", "whsec_test")
    r = _client().post("/webhooks/stripe", content=b"{}",
                       headers={"stripe-signature": "t=1,v1=bad"})
    assert r.status_code == 400


def test_webhook_provisions_account(tmp_path, monkeypatch):
    monkeypatch.setenv("FLEETVAULT_DB", str(tmp_path / "acc.db"))
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", "whsec_test")
    event = {"id": "evt_test", "object": "event", "type": "checkout.session.completed",
             "data": {"object": {
                 "customer_details": {"email": "buyer@fleet.com"}, "metadata": {"plan": "command"},
                 "mode": "subscription", "customer": "cus_1", "subscription": "sub_1"}}}
    payload = json.dumps(event)
    ts = int(time.time())
    sig = hmac.new(b"whsec_test", f"{ts}.{payload}".encode(), hashlib.sha256).hexdigest()
    r = _client().post("/webhooks/stripe", content=payload,
                       headers={"stripe-signature": f"t={ts},v1={sig}",
                                "content-type": "application/json"})
    assert r.status_code == 200 and r.json()["action"] == "provisioned"
    acct = AccountStore(str(tmp_path / "acc.db")).get_by_email("buyer@fleet.com")
    assert acct and acct["status"] == "active" and acct["plan"] == "command"


def test_login_and_account_flow(tmp_path, monkeypatch):
    monkeypatch.setenv("FLEETVAULT_DB", str(tmp_path / "acc.db"))
    monkeypatch.setenv("FLEETVAULT_SESSION_SECRET", "sess-secret")
    acct = AccountStore(str(tmp_path / "acc.db")).upsert("boss@fleet.com", "command")

    c = _client()
    # anonymous /account -> redirect to login
    r = c.get("/account", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login"

    # wrong key -> 401
    assert c.post("/login", data={"email": "boss@fleet.com", "token": "nope"}).status_code == 401

    # correct key -> sets a session cookie
    r = c.post("/login", data={"email": "boss@fleet.com", "token": acct["access_token"]},
               follow_redirects=False)
    assert r.status_code == 303 and r.cookies.get("fv_session")

    # now the account page renders (cookie is on the client jar)
    r = c.get("/account")
    assert r.status_code == 200 and "boss@fleet.com" in r.text and "COMMAND" in r.text.upper()

    # logout clears it
    r = c.get("/logout", follow_redirects=False)
    assert r.status_code == 303
    c.cookies.clear()
    assert c.get("/account", follow_redirects=False).status_code == 303


def test_forged_cookie_is_rejected(tmp_path, monkeypatch):
    monkeypatch.setenv("FLEETVAULT_DB", str(tmp_path / "acc.db"))
    monkeypatch.setenv("FLEETVAULT_SESSION_SECRET", "sess-secret")
    AccountStore(str(tmp_path / "acc.db")).upsert("boss@fleet.com", "command")
    c = _client()
    import base64
    forged = base64.urlsafe_b64encode(b"boss@fleet.com|deadbeef").decode()
    c.cookies.set("fv_session", forged)
    assert c.get("/account", follow_redirects=False).status_code == 303  # rejected -> login
