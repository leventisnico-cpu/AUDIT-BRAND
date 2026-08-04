"""Lead engine: estimator math, guardrails, and capture."""

import pytest
from fastapi.testclient import TestClient

from fleetvault.leadgen import LeadStore, PLEDGE_FLOOR_MONTHLY, estimate, valid_email
from webapp.app import app


# --- guardrail #5: traceable ------------------------------------------------

def test_defaults_reproduce_the_reference_model_per_truck():
    """240 trucks on defaults must land on the published $540/truck figure.

    That number is what calls/call-list-2026-07-31.csv uses and what appears in
    outreach. If this drifts, the site and the call list start telling a
    prospect two different stories.
    """
    e = estimate(240)
    assert abs(e["per_truck_monthly"] - 540.0) < 1.0


@pytest.mark.parametrize("trucks", [25, 83, 140, 220, 339])
def test_estimate_tracks_the_call_list_within_half_a_percent(trucks):
    e = estimate(trucks)
    expected = trucks * 540
    assert abs(e["total_monthly"] - expected) / expected < 0.005


def test_every_category_shows_its_arithmetic():
    for c in estimate(140)["categories"]:
        assert c["how"].strip(), f"{c['key']} has no traceable derivation"


def test_categories_sum_to_the_total():
    e = estimate(97)
    assert abs(sum(c["monthly"] for c in e["categories"]) - e["total_monthly"]) < 0.01


# --- guardrail #4: the 5x Pledge floor --------------------------------------

def test_pledge_gate_matches_the_floor():
    assert estimate(83)["pledge_eligible"] is False      # Pronto Freight Ways
    assert estimate(153)["pledge_eligible"] is True      # Empire Express (USDOT 253615)
    assert estimate(93)["total_monthly"] >= PLEDGE_FLOOR_MONTHLY


def test_pledge_never_rendered_below_the_floor():
    c = TestClient(app)
    small = c.post("/estimate", data={"trucks": 83}).text
    assert "Pledge" not in small, "5x Pledge offered to a fleet under the floor"
    big = c.post("/estimate", data={"trucks": 140}).text
    assert "Pledge" in big


# --- guardrail #3: a model is never presented as a measurement --------------

def test_result_page_says_model_not_measurement():
    body = TestClient(app).post("/estimate", data={"trucks": 140}).text
    assert "model, not a measurement" in body
    assert "have not seen a single row of your data" in body


# --- input handling ---------------------------------------------------------

def test_inputs_are_clamped_not_crashed():
    assert estimate(-5)["trucks"] == 1
    assert estimate(10 ** 9)["trucks"] == 10_000
    assert estimate(100, detention_hrs_per_truck_week=999)["total_monthly"] > 0
    assert estimate(100, pct_detention_billed=100)["categories"][0]["monthly"] == 0


def test_fully_billed_detention_removes_that_category_only():
    e = estimate(100, pct_detention_billed=100)
    assert e["categories"][0]["monthly"] == 0
    assert e["total_monthly"] > 0  # the revenue-based categories survive


# --- capture ----------------------------------------------------------------

@pytest.mark.parametrize("bad", ["", "nope", "a@b", "a b@c.com", "@x.com"])
def test_invalid_emails_rejected(bad):
    assert not valid_email(bad)


def test_lead_round_trip(tmp_path):
    s = LeadStore(str(tmp_path / "l.db"))
    s.add("owner@fleet.com", name="Sam", company="Whitfield", est=estimate(140))
    s.add("small@fleet.com", name="Dee", company="Dee King", est=estimate(30))
    k = s.counts()
    assert k["total"] == 2
    assert k["qualified"] == 1          # only the 140-truck fleet clears the floor
    assert s.all_leads()[0]["email"] == "small@fleet.com"   # newest first


def test_store_rejects_bad_email(tmp_path):
    with pytest.raises(ValueError):
        LeadStore(str(tmp_path / "l.db")).add("garbage")


def test_post_lead_persists_and_thanks(tmp_path, monkeypatch):
    monkeypatch.setenv("FLEETVAULT_LEADS_DB", str(tmp_path / "leads.db"))
    c = TestClient(app)
    r = c.post("/lead", data={"email": "j@empireexpress.com", "name": "John",
                              "company": "Empire Express", "trucks": 153})
    assert r.status_code == 200 and "on its way" in r.text
    assert LeadStore(str(tmp_path / "leads.db")).counts()["total"] == 1


def test_post_lead_rejects_garbage_email():
    assert TestClient(app).post(
        "/lead", data={"email": "nope", "trucks": 140}).status_code == 400


# --- the funnel exists at all ----------------------------------------------

def test_estimate_page_asks_for_no_upload_and_no_login():
    body = TestClient(app).get("/estimate").text
    assert "no upload" in body.lower()
    assert "<input type=\"file\"" not in body


def test_nav_leads_with_the_free_estimate():
    """Regression: the site once had no lead capture at all - the only CTA was a
    $1,500 Stripe button or a four-CSV upload. Paid traffic converted at zero."""
    body = TestClient(app).get("/estimate").text
    assert 'href="/estimate"' in body


def test_leads_dashboard_is_locked_without_admin_creds():
    assert TestClient(app).get("/leads").status_code == 503
