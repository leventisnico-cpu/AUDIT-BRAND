"""Per-firm outreach sequences — personalization, pledge gating, compliance."""

import csv
import os

from fleetvault.outreach import (
    DEFAULT_TIMEZONE, PLEDGE_FLOOR, STATE_TIMEZONES,
    build_sequence, build_sequences, write_outreach,
)


def _row(trucks=142, officer="MARIA SAMPLE", dba="LONE STAR EXPRESS",
         legal="SAMPLE LONE STAR FREIGHT LLC", city="DALLAS", state="TX"):
    return {"legal_name": legal, "dba_name": dba, "dot_number": "9000001",
            "power_units": str(trucks), "officer_name": officer, "city": city, "state": state}


def test_sequence_is_personalized_to_the_firm():
    s = build_sequence(_row())
    assert s["company"] == "Lone Star Express"
    assert s["first_name"] == "Maria"
    assert s["est_monthly_leak"] == 142 * 540
    t1 = s["touches"][0]
    assert "Lone Star Express" in t1["subject"]
    assert "Hi Maria" in t1["body"]
    assert "142 trucks" in t1["body"]
    assert f"${142*540:,.0f}" in t1["body"]


def test_touch_one_reads_as_a_follow_up_not_a_cold_open():
    """Every firm on the real list already had 2-3 emails from us in July.

    Touch 1 must acknowledge that (prior contact + no reply) and earn the read
    with the firm's OWN FMCSA-derived number, not a "fleets your size" average.
    A cold first-touch to a three-times-contacted firm reads as a broken CRM.
    """
    t1 = build_sequence(_row())["touches"][0]
    assert "July" in t1["subject"]                     # subject signals a re-open
    assert f"${142*540:,.0f}" in t1["subject"]         # ...and still carries the hook
    body = t1["body"]
    assert "written to you before" in body             # prior contact acknowledged
    assert "No reply" in body                          # their silence acknowledged
    assert "FMCSA record" in body and "142 trucks" in body   # the reason to read
    assert "$540 per truck per month" in body          # rate is stated, not hidden
    assert "circling back" not in body.lower()


def test_three_touch_cadence():
    s = build_sequence(_row())
    assert [t["day"] for t in s["touches"]] == [0, 4, 9]
    assert len({t["subject"] for t in s["touches"]}) == 3


def test_pledge_only_when_math_clears_it():
    big = build_sequence(_row(trucks=142))     # 142*540/10000 = 7.7x
    small = build_sequence(_row(trucks=25))    # 25*540/10000 = 1.35x
    assert big["uses_pledge"] and "5x Pledge" in big["touches"][0]["body"]
    assert not small["uses_pledge"]
    assert "5x Pledge" not in small["touches"][0]["body"]
    assert "pay that back" in small["touches"][0]["body"]   # audit-payback frame instead
    assert big["roi_multiple"] >= PLEDGE_FLOOR > small["roi_multiple"]


def test_compliance_footer_on_every_touch():
    s = build_sequence(_row())
    for t in s["touches"]:
        assert "{signature}" in t["body"]   # signature slot with address + opt-out is appended by sender


def test_skips_rows_without_fleet_size():
    assert build_sequence(_row(trucks=0)) is None
    assert build_sequence({"legal_name": "X", "power_units": "abc"}) is None


def test_send_time_respects_the_firms_timezone():
    # 9:00 AM local for every firm, whatever its state's timezone.
    dallas = build_sequence(_row(state="TX"))
    sacramento = build_sequence(_row(state="CA", city="SACRAMENTO"))
    boise = build_sequence(_row(state="ID", city="BOISE"))
    albany = build_sequence(_row(state="NY", city="ALBANY"))
    assert dallas["timezone"] == "America/Chicago"
    assert sacramento["timezone"] == "America/Los_Angeles"
    assert boise["timezone"] == "America/Denver"
    assert albany["timezone"] == "America/New_York"
    for s in (dallas, sacramento, boise, albany):
        assert s["send_time_local"] == "09:00"


def test_every_state_maps_to_a_timezone():
    import zoneinfo
    assert len(STATE_TIMEZONES) == 51                 # 50 states + DC
    for tz in set(STATE_TIMEZONES.values()) | {DEFAULT_TIMEZONE}:
        zoneinfo.ZoneInfo(tz)                          # must be a real IANA zone
    unknown = build_sequence(_row(state="", city=""))
    assert unknown["timezone"] == DEFAULT_TIMEZONE     # blank state still schedules


def test_write_outreach_csv(tmp_path):
    rows = [_row(legal="LONE STAR FREIGHT LLC"),
            _row(trucks=60, officer="JOHN EXAMPLE", dba="", legal="PEACH STATE HAULING")]
    csv_path = tmp_path / "prospects.csv"
    with open(csv_path, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader(); w.writerows(rows)
    seqs = build_sequences(str(csv_path))
    out = write_outreach(seqs, str(tmp_path / "ops"))
    assert out["firms"] == 2 and out["emails"] == 6
    with open(out["csv"], newline="") as fh:
        lines = list(csv.DictReader(fh))
    assert len(lines) == 6
    assert {l["touch"] for l in lines} == {"1", "2", "3"}
    assert all(l["subject"] and l["body"] for l in lines)
    assert all(l["timezone"] == "America/Chicago" and l["send_time_local"] == "09:00"
               for l in lines)   # both fixture firms are TX -> Central, 9 AM local


def test_exported_bodies_carry_the_can_spam_signature(tmp_path, monkeypatch):
    for var in ("FLEETVAULT_SENDER_NAME", "FLEETVAULT_FROM", "FLEETVAULT_SMTP_USER",
                "FLEETVAULT_SENDER_PHONE", "FLEETVAULT_SITE_URL",
                "FLEETVAULT_COMPANY_ADDRESS"):
        monkeypatch.delenv(var, raising=False)
    rows = [_row(legal="LONE STAR FREIGHT LLC")]
    csv_path = tmp_path / "prospects.csv"
    with open(csv_path, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader(); w.writerows(rows)
    out = write_outreach(build_sequences(str(csv_path)), str(tmp_path / "ops"))
    with open(out["csv"], newline="") as fh:
        bodies = [l["body"] for l in csv.DictReader(fh)]
    for body in bodies:
        assert "{signature}" not in body                    # token substituted...
        assert "unsubscribe" in body                        # ...with the opt-out line
        # the self-hosted sender delivers verbatim -> signature must arrive
        # fully rendered, with the operating identity, no placeholders left
        assert "{sender_name}" not in body and "{company_address}" not in body
        assert "{site_url}" not in body and "{sender_phone}" not in body
        assert "Nico Leventis" in body
        assert "nico@getfleetvault.com" in body
        assert "getfleetvault.com" in body


def test_signature_identity_is_env_overridable(monkeypatch):
    from fleetvault.outreach import render_signature, sender_profile, ADDRESS_UNSET
    for var in ("FLEETVAULT_SENDER_NAME", "FLEETVAULT_FROM", "FLEETVAULT_SMTP_USER",
                "FLEETVAULT_SENDER_PHONE", "FLEETVAULT_SITE_URL",
                "FLEETVAULT_COMPANY_ADDRESS"):
        monkeypatch.delenv(var, raising=False)
    sig = render_signature()
    assert sig.splitlines()[0] == "Nico Leventis"
    assert "nico@getfleetvault.com" in sig
    assert ADDRESS_UNSET in sig            # loud marker until the address is set
    assert " · \n" not in sig and not sig.rstrip().endswith("·")  # blank phone drops cleanly

    monkeypatch.setenv("FLEETVAULT_SENDER_NAME", "N. Leventis")
    monkeypatch.setenv("FLEETVAULT_FROM", "hello@getfleetvault.com")
    monkeypatch.setenv("FLEETVAULT_SENDER_PHONE", "(416) 555-0100")
    monkeypatch.setenv("FLEETVAULT_COMPANY_ADDRESS", "100 King St W, Toronto, ON M5X 1A9")
    sig = render_signature()
    assert sig.splitlines()[0] == "N. Leventis"
    assert "hello@getfleetvault.com" in sig
    assert "(416) 555-0100" in sig
    assert "100 King St W, Toronto, ON M5X 1A9" in sig
    assert ADDRESS_UNSET not in sig
    assert sender_profile()["sender_email"] == "hello@getfleetvault.com"


def test_demo_firms_are_quarantined_from_the_real_export(tmp_path):
    rows = [_row(legal="SAMPLE LONE STAR FREIGHT LLC"),          # demo census firm
            _row(trucks=60, officer="JOHN EXAMPLE", dba="", legal="PEACH STATE HAULING")]
    csv_path = tmp_path / "prospects.csv"
    with open(csv_path, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader(); w.writerows(rows)
    out = write_outreach(build_sequences(str(csv_path)), str(tmp_path / "ops"))
    assert out["firms"] == 1 and out["demo_firms"] == 1
    with open(out["csv"], newline="") as fh:
        real_companies = {l["company"] for l in csv.DictReader(fh)}
    assert real_companies == {"Peach State Hauling"}             # no SAMPLE firm
    demo_path = out["csv"].replace("outreach_sequences.csv", "outreach_sequences.DEMO.csv")
    with open(demo_path, newline="") as fh:
        assert {l["company"] for l in csv.DictReader(fh)} == {"Lone Star Express"}


def test_csv_formula_injection_is_defused(tmp_path):
    rows = [_row(officer='=WEBSERVICE("http://evil")', dba='@SUM(A1)',
                 legal="REAL FREIGHT LLC")]
    csv_path = tmp_path / "prospects.csv"
    with open(csv_path, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader(); w.writerows(rows)
    out = write_outreach(build_sequences(str(csv_path)), str(tmp_path / "ops"))
    with open(out["csv"], newline="") as fh:
        row = next(csv.DictReader(fh))
    assert not row["company"].startswith(("=", "+", "-", "@"))
    assert not row["contact"].startswith(("=", "+", "-", "@"))
    assert not row["subject"].startswith(("=", "+", "-", "@"))
