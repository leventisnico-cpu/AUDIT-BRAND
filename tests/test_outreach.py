"""Per-firm outreach sequences — personalization, pledge gating, compliance."""

import csv
import os

from fleetvault.outreach import PLEDGE_FLOOR, build_sequence, build_sequences, write_outreach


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


def test_write_outreach_csv(tmp_path):
    rows = [_row(), _row(trucks=60, officer="JOHN EXAMPLE", dba="", legal="PEACH STATE HAULING")]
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
