"""Account store + Stripe event handling (the provisioning core)."""

from fleetvault.accounts import AccountStore, handle_stripe_event, plan_from_session


def _checkout_event(email="a@fleet.com", plan="command", sub="sub_1"):
    return {"type": "checkout.session.completed", "data": {"object": {
        "customer_details": {"email": email}, "metadata": {"plan": plan},
        "mode": "subscription" if plan == "command" else "payment",
        "customer": "cus_1", "subscription": sub}}}


def test_upsert_creates_then_updates(tmp_path):
    s = AccountStore(str(tmp_path / "a.db"))
    a = s.upsert("Boss@Fleet.com ", "command", customer_id="cus_1", subscription_id="sub_1")
    assert a["email"] == "boss@fleet.com"          # normalized
    assert a["status"] == "active" and a["access_token"]
    token = a["access_token"]
    # second upsert keeps the same access token
    b = s.upsert("boss@fleet.com", "command", status="active")
    assert b["access_token"] == token


def test_authenticate(tmp_path):
    s = AccountStore(str(tmp_path / "a.db"))
    a = s.upsert("x@f.com", "command")
    assert s.authenticate("x@f.com", a["access_token"])["email"] == "x@f.com"
    assert s.authenticate("x@f.com", "wrong") is None
    assert s.authenticate("nope@f.com", a["access_token"]) is None


def test_handle_checkout_provisions(tmp_path):
    s = AccountStore(str(tmp_path / "a.db"))
    res = handle_stripe_event(_checkout_event(), s)
    assert res["handled"] and res["action"] == "provisioned"
    acct = s.get_by_email("a@fleet.com")
    assert acct["plan"] == "command" and acct["status"] == "active"
    assert acct["stripe_subscription_id"] == "sub_1"


def test_handle_subscription_deleted_and_payment_failed(tmp_path):
    s = AccountStore(str(tmp_path / "a.db"))
    handle_stripe_event(_checkout_event(sub="sub_9"), s)
    # payment failed -> past_due
    r1 = handle_stripe_event({"type": "invoice.payment_failed",
                              "data": {"object": {"subscription": "sub_9"}}}, s)
    assert r1["action"] == "past_due"
    assert s.get_by_email("a@fleet.com")["status"] == "past_due"
    # subscription deleted -> canceled
    r2 = handle_stripe_event({"type": "customer.subscription.deleted",
                              "data": {"object": {"id": "sub_9"}}}, s)
    assert r2["action"] == "canceled"
    assert s.get_by_email("a@fleet.com")["status"] == "canceled"


def test_handle_ignores_unknown_and_missing_email(tmp_path):
    s = AccountStore(str(tmp_path / "a.db"))
    assert handle_stripe_event({"type": "charge.refunded", "data": {"object": {}}}, s)["handled"] is False
    noemail = {"type": "checkout.session.completed", "data": {"object": {"metadata": {"plan": "audit"}}}}
    assert handle_stripe_event(noemail, s)["handled"] is False


def test_plan_from_session():
    assert plan_from_session({"metadata": {"plan": "audit"}}) == "audit"
    assert plan_from_session({"mode": "subscription"}) == "command"
    assert plan_from_session({"mode": "payment"}) == "audit"


def test_counts(tmp_path):
    s = AccountStore(str(tmp_path / "a.db"))
    s.upsert("a@f.com", "command")
    s.upsert("b@f.com", "audit")
    s.upsert("c@f.com", "command", status="canceled")
    c = s.counts()
    assert c["total"] == 3 and c["active"] == 2 and c["command"] == 1 and c["audit"] == 1
