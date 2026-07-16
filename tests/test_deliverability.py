"""Tests for the deliverability linter — clean mail passes, spammy mail fails."""

from fleetvault.deliverability import lint_touch, FAIL_AT


CLEAN_BODY = (
    "Hi Dana, I ran the numbers on Acme Freight's 120 trucks and it points to "
    "about $18,000/month leaking from under-market lanes and unbilled detention. "
    "Happy to show you the breakdown. If this isn't for you, just reply STOP and "
    "I'll close it out. FleetVault, 20 Bay St, Toronto, ON.\n"
    "https://app.getfleetvault.com"
)


def test_clean_personalized_email_passes():
    res = lint_touch("Acme Freight's ~$18k/mo", CLEAN_BODY,
                     company="Acme Freight", first_name="Dana")
    assert res["pass"] is True
    assert res["score"] < FAIL_AT


def test_spammy_email_fails():
    body = ("ACT NOW!! 100% FREE guarantee — click here www.a.com www.b.com "
            "www.c.com to make money FAST!!!")
    res = lint_touch("FREE MONEY GUARANTEED!!!", body)
    assert res["pass"] is False
    assert res["score"] >= FAIL_AT
    assert any("spam-phrase" in f for f in res["flags"])


def test_missing_optout_flagged():
    res = lint_touch("Acme's numbers", "Hi Dana at Acme Freight, quick note. 20 Bay St, Toronto ON",
                     company="Acme Freight", first_name="Dana")
    assert any("unsubscribe" in f or "opt-out" in f for f in res["flags"])


def test_missing_personalization_flagged():
    res = lint_touch("a note", "Hello, generic pitch here. reply STOP to opt-out. 20 Bay St Toronto ON")
    assert any("personalization" in f for f in res["flags"])


def test_too_many_links_flagged():
    body = ("Hi Dana at Acme Freight. reply STOP to opt out. 20 Bay St Toronto ON "
            "http://a.com http://b.com http://c.com http://d.com")
    res = lint_touch("Acme note", body, company="Acme Freight", first_name="Dana")
    assert any("links" in f for f in res["flags"])


def test_allcaps_subject_flagged():
    res = lint_touch("URGENT OPEN NOW", CLEAN_BODY, company="Acme Freight", first_name="Dana")
    assert any("ALL CAPS" in f for f in res["flags"])
