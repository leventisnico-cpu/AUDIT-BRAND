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


def test_total_findings_about_25k(audit):
    _, _, res = audit
    # 46-truck sample fleet: ~$25k/month across all six leak categories
    assert 23000 <= res.total_monthly <= 28500, f"total={res.total_monthly:.0f}"
    # ~$500-600 per truck per month — the rate the marketing claims scale from
    per_truck = res.total_monthly / 46
    assert 450 <= per_truck <= 650, per_truck


def test_six_categories_present_and_positive(audit):
    _, _, res = audit
    keys = {c.key for c in res.categories}
    assert keys == {"rates", "backhaul", "lanes", "detention", "factoring", "fuel"}
    for c in res.categories:
        assert c.monthly > 0, c.key


def test_category_magnitudes(audit):
    _, _, res = audit
    by = {c.key: c.monthly for c in res.categories}
    assert 6000 <= by["rates"] <= 9500, by["rates"]
    assert 4000 <= by["backhaul"] <= 7000, by["backhaul"]
    assert 4000 <= by["lanes"] <= 6000, by["lanes"]
    assert 2500 <= by["detention"] <= 4000, by["detention"]
    assert 2000 <= by["factoring"] <= 3200, by["factoring"]
    assert 1200 <= by["fuel"] <= 2600, by["fuel"]


def test_rate_bench_excludes_losing_lanes(audit):
    _, _, res = audit
    flagged = set(res.rates.under_market["lane"]) if len(res.rates.under_market) else set()
    losing = set(res.lanes.losing_lanes["lane"])
    assert flagged, "expected under-market lanes on the sample"
    assert not (flagged & losing), "losing lanes must not be double-counted in rate_bench"


def test_backhaul_is_conservative(audit):
    _, _, res = audit
    b = res.backhaul
    assert b.recoverable_monthly > 0
    assert b.capture_pct <= 0.5                       # conservative capture only
    assert b.contribution_per_mile < 2.50             # never credits full market rate


def test_roi_multiple(audit):
    _, _, res = audit
    assert abs(res.roi_multiple - res.total_monthly / 10000.0) < 0.01


def test_enterprise_fleet_clears_5x_roi(tmp_path):
    """A 240-truck fleet must demonstrate >=5x ROI on Command — the guarantee."""
    import yaml
    from fleetvault.config import ClientConfig
    from fleetvault.ingest import ingest_all
    from fleetvault.analysis import run_analysis
    from sample_data.generator import generate_sample_data

    data = yaml.safe_load(open("clients/enterprise/config.yaml"))
    raw, out = str(tmp_path / "raw"), str(tmp_path / "out")
    import os
    os.makedirs(raw); os.makedirs(out)
    cfg = ClientConfig(name=data["client"]["name"], root=str(tmp_path), raw_dir=raw,
                       output_dir=out, data=data)
    generate_sample_data(raw, trucks=240)
    res = run_analysis(cfg, ingest_all(cfg))
    assert res.total_monthly >= 50000, f"total={res.total_monthly:,.0f}"
    assert res.roi_multiple >= 5.0, f"roi={res.roi_multiple:.1f}"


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
