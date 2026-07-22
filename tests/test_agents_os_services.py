"""Agents OS services + jobs: the LLM wrapper's schema enforcement, Gmail
MIME/parsing and inert-without-config behavior, read-only Stripe, and the
cron entrypoints — external SDKs faked in sys.modules, no network ever."""

import base64
import json
import sys
import types

import pytest

from fleetvault_agents import db
from fleetvault_agents.framework import audit, llm
from fleetvault_agents.services import gmail, stripe_svc

SAMPLE_CENSUS = "sample_data/sample_census.csv"


@pytest.fixture(autouse=True)
def agents_env(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "sqlite:///%s" % (tmp_path / "agents.db"))
    for var in ("ANTHROPIC_API_KEY", "GOOGLE_SA_JSON", "GMAIL_SENDER",
                "STRIPE_SECRET_KEY", "DAILY_TOKEN_BUDGET", "AGENTS_NOTIFY_EMAIL",
                "FLEETVAULT_CENSUS_FILE"):
        monkeypatch.delenv(var, raising=False)
    db.reset_engine_cache()
    db.init_db()
    yield
    db.reset_engine_cache()


# --- LLM wrapper -------------------------------------------------------------

def _fake_anthropic(monkeypatch, responses):
    """Install a fake `anthropic` module; returns the recorded create() calls."""
    calls = []

    class _Messages:
        def create(self, **kwargs):
            calls.append(kwargs)
            return responses.pop(0)

    class _Client:
        def __init__(self, api_key=None):
            self.messages = _Messages()

    module = types.ModuleType("anthropic")
    module.Anthropic = _Client
    monkeypatch.setitem(sys.modules, "anthropic", module)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test-not-real")
    return calls


def _response(*blocks):
    return types.SimpleNamespace(
        content=list(blocks),
        usage=types.SimpleNamespace(input_tokens=10, output_tokens=5))


def _text(text):
    return types.SimpleNamespace(type="text", text=text)


def _tool_use(payload):
    return types.SimpleNamespace(type="tool_use", input=payload)


def test_llm_text_completion_meters_tokens(monkeypatch):
    calls = _fake_anthropic(monkeypatch, [_response(_text("hello Nico"))])
    out = llm.complete("sys prompt", [{"role": "user", "content": "hi"}], agent="probe")
    assert out == "hello Nico"
    assert llm.GLOBAL_GUARDRAILS in calls[0]["system"]        # guardrails injected
    rows = [r for r in audit.recent("probe") if r["phase"] == "llm"]
    assert rows and rows[0]["tokens"] == 15


def test_llm_schema_forces_tool_use_and_validates(monkeypatch):
    schema = {"type": "object", "properties": {"subject": {}, "body": {}},
              "required": ["subject", "body"]}
    calls = _fake_anthropic(monkeypatch, [
        _response(_tool_use({"subject": "s", "body": "b"}))])
    out = llm.complete("sys", [{"role": "user", "content": "draft"}], schema=schema)
    assert out == {"subject": "s", "body": "b"}
    assert calls[0]["tool_choice"] == {"type": "tool", "name": "emit"}


def test_llm_invalid_payload_retries_once_then_succeeds(monkeypatch):
    schema = {"type": "object", "required": ["subject", "body"]}
    calls = _fake_anthropic(monkeypatch, [
        _response(_tool_use({"subject": "only"})),            # missing body
        _response(_tool_use({"subject": "s", "body": "b"}))])
    out = llm.complete("sys", [{"role": "user", "content": "draft"}], schema=schema)
    assert out["body"] == "b" and len(calls) == 2
    assert "Invalid" in calls[1]["messages"][-1]["content"]


def test_llm_persistent_invalid_payload_raises(monkeypatch):
    schema = {"type": "object", "required": ["subject"]}
    _fake_anthropic(monkeypatch, [_response(_tool_use(None)),
                                  _response(_tool_use({"wrong": 1}))])
    with pytest.raises(llm.SchemaValidationError):
        llm.complete("sys", [{"role": "user", "content": "draft"}], schema=schema)


# --- Gmail -------------------------------------------------------------------

def test_gmail_inert_without_configuration():
    assert not gmail.is_configured()
    assert gmail.list_replies() == []                         # perception degrades
    with pytest.raises(gmail.GmailUnavailable):
        gmail.deliver(to="a@b.c", subject="s", body="b")      # transport fails closed


def test_gmail_mime_roundtrip():
    import email as email_lib
    raw = gmail.build_mime("dana@carrier.com", "The number", "Hi Dana,\nplain text.",
                           sender="nico@getfleetvault.com", reply_to="nico@getfleetvault.com")
    msg = email_lib.message_from_bytes(base64.urlsafe_b64decode(raw))
    assert msg["To"] == "dana@carrier.com"
    assert msg["From"] == "nico@getfleetvault.com"
    assert msg["Subject"] == "The number"
    assert msg["Reply-To"] == "nico@getfleetvault.com"
    assert msg.get_payload(decode=True).decode("utf-8") == "Hi Dana,\nplain text."


def test_gmail_address_only_parsing():
    assert gmail._address_only("Dana Reyes <Dana@Carrier.com>") == "dana@carrier.com"
    assert gmail._address_only("plain@carrier.com") == "plain@carrier.com"


class _Exec:
    def __init__(self, result):
        self._result = result

    def execute(self):
        return self._result


class _FakeGmailService:
    """users().messages().send/list/get chain with canned results."""

    def __init__(self, store):
        self.store = store
        self.sent = []

    def users(self):
        return self

    def messages(self):
        return self

    def send(self, userId, body):
        self.sent.append(body)
        return _Exec({"id": "gm-123"})

    def list(self, userId, q, maxResults):
        return _Exec({"messages": [{"id": mid} for mid in self.store]})

    def get(self, userId, id, format):
        return _Exec(self.store[id])


def _fake_google(monkeypatch, service):
    class _Creds:
        @classmethod
        def from_service_account_info(cls, info, scopes):
            return cls()

        def with_subject(self, subject):
            return self

    sa = types.ModuleType("google.oauth2.service_account")
    sa.Credentials = _Creds
    oauth2 = types.ModuleType("google.oauth2")
    oauth2.service_account = sa
    google = types.ModuleType("google")
    google.oauth2 = oauth2
    discovery = types.ModuleType("googleapiclient.discovery")
    discovery.build = lambda *a, **kw: service
    gac = types.ModuleType("googleapiclient")
    gac.discovery = discovery
    for name, mod in [("google", google), ("google.oauth2", oauth2),
                      ("google.oauth2.service_account", sa),
                      ("googleapiclient", gac),
                      ("googleapiclient.discovery", discovery)]:
        monkeypatch.setitem(sys.modules, name, mod)
    monkeypatch.setenv("GOOGLE_SA_JSON", base64.b64encode(
        json.dumps({"client_email": "sa@fleetvault.iam"}).encode()).decode())
    monkeypatch.setenv("GMAIL_SENDER", "nico@getfleetvault.com")


def test_gmail_deliver_and_list_replies(monkeypatch):
    body_b64 = base64.urlsafe_b64encode(b"Sounds interesting, send it over.").decode()
    service = _FakeGmailService(store={"m1": {"payload": {
        "mimeType": "multipart/alternative",
        "headers": [{"name": "From", "value": "Dana <dana@carrier.com>"},
                    {"name": "Subject", "value": "re: the number"}],
        "parts": [{"mimeType": "text/plain", "body": {"data": body_b64}}],
    }}})
    _fake_google(monkeypatch, service)
    assert gmail.is_configured()
    assert gmail.deliver(to="dana@carrier.com", subject="s", body="b") == "gm-123"
    assert len(service.sent) == 1 and "raw" in service.sent[0]
    (reply,) = gmail.list_replies(since_epoch_s=1000)
    assert reply == {"gmail_id": "m1", "from_email": "dana@carrier.com",
                     "subject": "re: the number",
                     "body": "Sounds interesting, send it over."}


# --- Stripe (read-only) ------------------------------------------------------

def _fake_stripe(monkeypatch):
    module = types.ModuleType("stripe")

    class _Balance:
        retrieve = staticmethod(lambda: {"available": [{"amount": 250000,
                                                        "currency": "usd"}]})

    class _Charge:
        list = staticmethod(lambda limit: {"data": [
            {"id": "ch_1", "amount": 150000, "currency": "usd", "paid": True,
             "status": "succeeded", "created": 1}]})

    class _Subs:
        def auto_paging_iter(self):
            yield {"items": {"data": [{"price": {"unit_amount": 1000000,
                                                 "recurring": {"interval": "month"}},
                                       "quantity": 1}]}}
            yield {"items": {"data": [{"price": {"unit_amount": 120000,
                                                 "recurring": {"interval": "year"}},
                                       "quantity": 1}]}}

    class _Subscription:
        list = staticmethod(lambda status, limit: _Subs())

    module.Balance = _Balance
    module.Charge = _Charge
    module.Subscription = _Subscription
    monkeypatch.setitem(sys.modules, "stripe", module)
    monkeypatch.setenv("STRIPE_SECRET_KEY", "rk_test_read_only")


def test_stripe_inert_without_key():
    assert not stripe_svc.is_configured()
    with pytest.raises(stripe_svc.StripeUnavailable):
        stripe_svc.balance()


def test_stripe_read_only_reads(monkeypatch):
    _fake_stripe(monkeypatch)
    assert stripe_svc.is_configured()
    assert stripe_svc.balance() == {"available": [{"amount": 250000, "currency": "usd"}]}
    assert stripe_svc.payments()[0]["id"] == "ch_1"
    # $10,000/mo Command sub + a $1,200/yr sub counted as $100/mo
    assert stripe_svc.mrr() == 10100.0


# --- Cron job entrypoints ----------------------------------------------------

def test_job_entrypoints_run_clean(monkeypatch, capsys):
    monkeypatch.setenv("FLEETVAULT_CENSUS_FILE", SAMPLE_CENSUS)
    from fleetvault_agents.jobs import (daily_digest, digital_twin_prospect,
                                        digital_twin_run, execute_approved)
    assert digital_twin_prospect.main() == 0
    assert digital_twin_run.main() == 0
    assert execute_approved.main() == 0
    assert daily_digest.main() == 0
    out = capsys.readouterr().out
    assert "prospecting" in out
    assert "digital_twin:" in out
    assert "nothing approved to execute" in out
    assert "daily digest" in out
