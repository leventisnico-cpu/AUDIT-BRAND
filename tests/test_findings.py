"""Known-output tests on the sample fleet.

The sample generator is seeded, so these expected values are stable. The
headline: the sample fleet must surface ~$12k/month of total recoverable margin.
"""

import os


def test_sample_generates_expected_volume(sample_client):
    _, info = sample_client
    assert 2900 <= info["loads"] <= 3300, info["loads"]
    assert info["fuel_txns"] > 500
    assert info["factoring_invoices"] > 300
    assert info["eld_stops"] == info["loads"]


def test_total_findings_about_12k(audit):
    _, _, res = audit
    # sample fleet must yield ~$12k/month total findings
    assert 11500 <= res.total_monthly <= 13500, f"total={res.total_monthly:.0f}"
    # a tighter regression band around the seeded value
    assert abs(res.total_monthly - 12600) <= 900, f"total={res.total_monthly:.0f}"


def test_four_categories_present_and_positive(audit):
    _, _, res = audit
    keys = {c.key for c in res.categories}
    assert keys == {"lanes", "detention", "factoring", "fuel"}
    for c in res.categories:
        assert c.monthly > 0, c.key


def test_category_magnitudes(audit):
    _, _, res = audit
    by = {c.key: c.monthly for c in res.categories}
    assert 4000 <= by["lanes"] <= 6000, by["lanes"]
    assert 2500 <= by["detention"] <= 4000, by["detention"]
    assert 2000 <= by["factoring"] <= 3200, by["factoring"]
    assert 1200 <= by["fuel"] <= 2600, by["fuel"]


def test_two_losing_lanes(audit):
    _, _, res = audit
    losing = res.lanes.losing_lanes
    assert len(losing) == 2, losing["lane"].tolist()
    lanes = set(losing["lane"])
    assert "Houston – Laredo" in lanes
    assert "Atlanta – Jacksonville" in lanes


def test_factoring_rate_is_about_3_4_pct(audit):
    _, _, res = audit
    assert 0.032 <= res.fees.blended_rate <= 0.036, res.fees.blended_rate
    assert res.fees.benchmark_rate == 0.025


def test_high_burn_flags_exactly_the_seeded_units(audit):
    _, _, res = audit
    flagged = set(res.fees.high_burn_units["unit"].tolist())
    # generator seeds U07 and U23 as high-burn; the analysis must isolate them
    assert flagged == {"U07", "U23"}, flagged


def test_detention_flagged_loads(audit):
    _, _, res = audit
    assert 100 <= res.detention.flagged_loads <= 140, res.detention.flagged_loads
    assert res.detention.rate_per_hour == 50.0
    assert res.detention.free_hours == 2.0


def test_direct_bill_candidate_is_fast_payer(audit):
    _, _, res = audit
    assert res.cashflow.direct_bill_candidate == "Cargill Foods"
    assert res.cashflow.direct_bill_saving_monthly > 1500


def test_total_equals_sum_of_categories(audit):
    _, _, res = audit
    assert abs(res.total_monthly - sum(c.monthly for c in res.categories)) < 1e-6


def test_annual_is_twelve_months(audit):
    _, _, res = audit
    assert abs(res.total_annual - res.total_monthly * 12) < 1e-6


def test_deterministic_totals(tmp_path):
    """Re-generating with the fixed seed reproduces identical totals."""
    from sample_data.generator import generate_sample_data
    from fleetvault.ingest import ingest_all
    from fleetvault.analysis import run_analysis
    from .conftest import make_cfg

    totals = []
    for i in range(2):
        cfg = make_cfg(tmp_path / f"run{i}")
        generate_sample_data(cfg.raw_dir)
        res = run_analysis(cfg, ingest_all(cfg))
        totals.append(round(res.total_monthly, 2))
    assert totals[0] == totals[1]
