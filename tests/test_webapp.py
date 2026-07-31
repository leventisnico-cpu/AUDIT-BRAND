"""Portal (FastAPI) smoke tests. Skipped if web deps aren't installed."""

import io

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("multipart")
from fastapi.testclient import TestClient  # noqa: E402

from webapp.app import app  # noqa: E402

client = TestClient(app)


def test_root_serves_marketing_site():
    r = client.get("/")
    assert r.status_code == 200
    assert "Margin Leak Audit" in r.text            # marketing hero
    assert "Know every mile" in r.text
    # the funnel CTAs point at the free tool and real checkout, not a mailto
    assert 'href="/audit"' in r.text and 'href="/pricing"' in r.text
    assert 'class="btn btn-gold" href="mailto:' not in r.text
    # honesty guardrail: the reference model is never presented as a real client audit
    assert "real FleetVault audit" not in r.text
    assert "reference model" in r.text


def test_legal_served_on_portal():
    for path in ("/legal", "/legal.html"):
        r = client.get(path)
        assert r.status_code == 200
        assert "Terms, Privacy" in r.text


def test_audit_form_moved_to_audit():
    r = client.get("/audit")
    assert r.status_code == 200
    assert "Run an audit" in r.text
    assert 'action="/sample"' in r.text


def test_health():
    assert client.get("/health").json()["status"] == "ok"


def test_sample_run_produces_results_and_downloads():
    r = client.post("/sample")
    assert r.status_code == 200
    assert "Recoverable margin found" in r.text
    # extract run id from a download link
    import re
    m = re.search(r"/download/([0-9a-f]{12})/Margin-Leak-Audit\.pdf", r.text)
    assert m, "no PDF download link rendered"
    run_id = m.group(1)

    pdf = client.get(f"/download/{run_id}/Margin-Leak-Audit.pdf")
    assert pdf.status_code == 200 and pdf.headers["content-type"] == "application/pdf"
    assert len(pdf.content) > 3000

    # results page reloads from disk
    assert client.get(f"/r/{run_id}").status_code == 200


def test_download_rejects_unknown_and_traversal():
    run_id = "deadbeef0000"
    assert client.get(f"/download/{run_id}/secrets.env").status_code == 404
    # path traversal is stripped to a basename that isn't in the allowlist
    assert client.get(f"/download/{run_id}/..%2f..%2fconfig.yaml").status_code == 404


def test_missing_run_is_404():
    assert client.get("/r/doesnotexist99").status_code == 404


def test_pricing_page_renders():
    r = client.get("/pricing")
    assert r.status_code == 200
    assert "The Margin Leak Audit" in r.text and "FleetVault Command" in r.text


def test_checkout_without_stripe_shows_setup_notice(monkeypatch):
    # ensure Stripe is not configured
    monkeypatch.delenv("STRIPE_SECRET_KEY", raising=False)
    r = client.post("/checkout/audit", follow_redirects=False)
    assert r.status_code == 200
    assert "Billing isn't set up" in r.text


def test_checkout_unknown_plan_404():
    assert client.post("/checkout/bogus").status_code == 404


def test_health_reports_billing_flag():
    body = client.get("/health").json()
    assert body["status"] == "ok"
    assert "billing_configured" in body


def test_api_health_reports_version():
    body = client.get("/api/health").json()
    assert body["status"] == "ok"
    assert body["engine_version"]


def test_api_sample_audit_returns_json():
    r = client.post("/api/audit/sample")
    assert r.status_code == 200
    body = r.json()
    assert 20000 <= body["total_monthly"] <= 30000
    assert len(body["categories"]) == 6
    assert body["run_id"]
    # the run is retrievable via the API
    assert client.get(f"/api/runs/{body['run_id']}").json()["total_monthly"] == body["total_monthly"]


def test_api_audit_bad_data_returns_422():
    import io
    bad = b"date,origin,dest,customer,loaded_miles,total_miles,driver_pay\n2026-03-01,A,B,C,100,110,60\n"
    ok = b"x\n"
    files = {n: (f"{n}.csv", io.BytesIO(bad if n == "settlements" else ok), "text/csv")
             for n in ("settlements", "fuel", "factoring", "eld_dwell")}
    r = client.post("/api/audit", data={"client_name": "Acme"}, files=files)
    assert r.status_code == 422
    assert r.json()["error"] == "data_quality_gate"


def test_openapi_docs_available():
    assert client.get("/openapi.json").status_code == 200


def test_api_run_not_found():
    assert client.get("/api/runs/nope").status_code == 404


def test_ceo_deck_renders_with_admin_auth(monkeypatch):
    monkeypatch.setenv("FLEETVAULT_ADMIN_USER", "boss")
    monkeypatch.setenv("FLEETVAULT_ADMIN_PASSWORD", "s3cret")
    r = client.get("/ceo", auth=("boss", "s3cret"))
    assert r.status_code == 200
    assert "Operations overview" in r.text and "Client roster" in r.text


def test_api_overview_shape_with_auth(monkeypatch):
    monkeypatch.setenv("FLEETVAULT_ADMIN_USER", "boss")
    monkeypatch.setenv("FLEETVAULT_ADMIN_PASSWORD", "s3cret")
    body = client.get("/api/overview", auth=("boss", "s3cret")).json()
    assert "kpis" in body and "clients" in body and "recent_runs" in body
    assert "mrr" in body["kpis"]


def test_ceo_locked_when_unconfigured(monkeypatch):
    monkeypatch.delenv("FLEETVAULT_ADMIN_USER", raising=False)
    monkeypatch.delenv("FLEETVAULT_ADMIN_PASSWORD", raising=False)
    # secure by default: no credentials configured -> locked, not exposed
    assert client.get("/ceo").status_code == 503
    assert client.get("/api/overview").status_code == 503


def test_ceo_rejects_wrong_credentials(monkeypatch):
    monkeypatch.setenv("FLEETVAULT_ADMIN_USER", "boss")
    monkeypatch.setenv("FLEETVAULT_ADMIN_PASSWORD", "s3cret")
    assert client.get("/ceo").status_code == 401                     # no creds sent
    assert client.get("/ceo", auth=("boss", "wrong")).status_code == 401


def test_upload_with_bad_data_hits_quality_gate():
    # settlements missing the required 'rate' column -> gate message, not a crash
    bad = b"date,origin,dest,customer,loaded_miles,total_miles,driver_pay\n2026-03-01,A,B,C,100,110,60\n"
    ok = b"x\n"  # other feeds don't matter; settlements fails first
    files = {
        "settlements": ("settlements.csv", io.BytesIO(bad), "text/csv"),
        "fuel": ("fuel.csv", io.BytesIO(ok), "text/csv"),
        "factoring": ("factoring.csv", io.BytesIO(ok), "text/csv"),
        "eld_dwell": ("eld_dwell.csv", io.BytesIO(ok), "text/csv"),
    }
    r = client.post("/run", data={"client_name": "Acme"}, files=files)
    assert r.status_code == 200
    assert "data-quality gate" in r.text.lower() or "quality gate" in r.text.lower()
    assert "rate" in r.text
