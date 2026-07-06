"""fee_audit — factoring and fuel leakage.

Factoring:
  * blended effective rate = total fees / total invoiced, compared to the
    market benchmark in config; the gap on your invoice volume is a monthly leak
  * wire / processing fees are added on top (they should be $0-ish at market)

Fuel:
  * out-of-network spend forfeits the negotiated discount — penalty per gallon
    from config, applied to every out-of-network gallon
  * high-burn units: units whose fuel burn (gal/mile) runs more than the config
    threshold above the fleet average are flagged; their excess gallons are
    costed at the fleet average price
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List

import pandas as pd

from ..audit_trail import AuditTrail
from ..config import ClientConfig
from .true_cpm import TrueCpmResult


@dataclass
class FeeAuditResult:
    # factoring
    total_invoice: float
    total_fee: float
    total_wire: float
    blended_rate: float
    benchmark_rate: float
    factoring_rate_gap_monthly: float
    wire_fees_monthly: float
    factoring_leak_monthly: float
    # fuel
    out_of_network_gallons: float
    out_of_network_spend: float
    fuel_oon_penalty_monthly: float
    high_burn_units: pd.DataFrame
    fuel_high_burn_monthly: float
    fuel_leak_monthly: float
    # rollups
    factoring_total_monthly: float
    fuel_total_monthly: float
    unit_burn: pd.DataFrame = field(default_factory=pd.DataFrame)
    fuel_note: str = ""


def _factoring(cfg: ClientConfig, factoring: pd.DataFrame, months: float, trail: AuditTrail):
    total_invoice = float(factoring["invoice_amt"].sum())
    total_fee = float(factoring["fee"].sum())
    total_wire = float(factoring["wire_fees"].sum())
    blended = total_fee / total_invoice if total_invoice else 0.0
    benchmark = float(cfg.benchmark("factoring_rate", 0.025))

    rate_gap_monthly = max(0.0, blended - benchmark) * total_invoice / months
    wire_monthly = total_wire / months
    leak = rate_gap_monthly + wire_monthly

    trail.record(
        section="Fee audit — factoring",
        finding="Factoring rate gap vs. benchmark",
        formula="max(0, blended_rate - benchmark) * total_invoice / months",
        inputs={
            "blended_rate": blended,
            "benchmark": benchmark,
            "total_invoice": total_invoice,
            "total_fee": total_fee,
            "months": months,
        },
        value=rate_gap_monthly,
    )
    trail.record(
        section="Fee audit — factoring",
        finding="Wire / processing fees",
        formula="sum(wire_fees) / months",
        inputs={"total_wire": total_wire, "months": months},
        value=wire_monthly,
    )
    return total_invoice, total_fee, total_wire, blended, benchmark, rate_gap_monthly, wire_monthly, leak


def _fuel(cfg: ClientConfig, fuel: pd.DataFrame, tcpm: TrueCpmResult, trail: AuditTrail):
    months = tcpm.months
    penalty_per_gal = float(cfg.benchmark("fuel_out_of_network_penalty_per_gallon", 0.34))
    threshold = float(cfg.benchmark("fuel_burn_threshold_pct", 0.10))

    fuel = fuel.copy()
    fuel["spend"] = fuel["gallons"] * fuel["price"]
    oon = fuel[~fuel["in_network"].fillna(True)] if "in_network" in fuel else fuel.iloc[0:0]

    oon_gallons = float(oon["gallons"].sum())
    oon_spend = float(oon["spend"].sum())
    oon_penalty_monthly = oon_gallons * penalty_per_gal / months

    trail.record(
        section="Fee audit — fuel",
        finding="Out-of-network fuel penalty (forfeited discount)",
        formula="out_of_network_gallons * penalty_per_gallon / months",
        inputs={
            "out_of_network_gallons": oon_gallons,
            "penalty_per_gallon": penalty_per_gal,
            "out_of_network_spend": oon_spend,
            "months": months,
        },
        value=oon_penalty_monthly,
    )

    # High-burn units: compare each unit's burn (gal/mile) to the fleet average.
    # This is only trustworthy when settlements tag a `unit` per load AND those
    # tags cover most of the fleet's miles — otherwise a unit's estimated miles
    # are unreliable and a normal truck can be falsely flagged. If we can't get
    # reliable per-unit mileage, we SKIP high-burn detection (and say so) rather
    # than fabricate a leak.
    avg_price = float((fuel["spend"].sum() / fuel["gallons"].sum())) if fuel["gallons"].sum() else 0.0
    units = fuel.groupby("unit").agg(gallons=("gallons", "sum"), spend=("spend", "sum")).reset_index()
    n_units = len(units)
    fleet_miles = tcpm.total_miles
    loads = tcpm.loads

    fuel_note = ""
    units["est_miles"] = 0.0
    if "unit" in loads.columns and loads["unit"].notna().any():
        unit_miles_map = loads.groupby("unit")["total_miles"].sum()
        units["est_miles"] = units["unit"].map(unit_miles_map).fillna(0.0)
        coverage = float(units["est_miles"].sum()) / fleet_miles if fleet_miles else 0.0
    else:
        coverage = 0.0
        fuel_note = ("no per-unit mileage available (settlements carry no `unit` column) — "
                     "high-burn detection skipped")

    MIN_COVERAGE = 0.85
    if coverage >= MIN_COVERAGE:
        # fleet burn on the SAME mileage basis as the per-unit estimate, so the
        # comparison is apples-to-apples
        est_total = float(units["est_miles"].sum())
        fleet_burn = float(units["gallons"].sum()) / est_total if est_total else 0.0
        units["burn"] = units.apply(lambda r: (r["gallons"] / r["est_miles"]) if r["est_miles"] > 0 else 0.0, axis=1)
        units["burn_vs_fleet"] = (units["burn"] / fleet_burn - 1.0) if fleet_burn else 0.0
        units["excess_gallons"] = (units["gallons"] - fleet_burn * units["est_miles"]).clip(lower=0)
        units["excess_cost"] = units["excess_gallons"] * avg_price
        # ignore units with negligible miles (parked/spare) to avoid divide-by-noise
        min_miles = 0.2 * (fleet_miles / n_units) if n_units else 0.0
        units.loc[units["est_miles"] < min_miles, "burn_vs_fleet"] = 0.0
        high = units[units["burn_vs_fleet"] > threshold].copy().sort_values("burn_vs_fleet", ascending=False)
    else:
        fleet_burn = float(units["gallons"].sum()) / fleet_miles if fleet_miles else 0.0
        for col in ("burn", "burn_vs_fleet", "excess_gallons", "excess_cost"):
            units[col] = 0.0
        if not fuel_note:
            fuel_note = (f"per-unit `unit` tags cover only {coverage:.0%} of fleet miles "
                         f"(need ≥{MIN_COVERAGE:.0%}) — high-burn detection skipped as unreliable")
        high = units.iloc[0:0].copy()

    high_burn_monthly = float(high["excess_cost"].sum()) / months
    if fuel_note:
        trail.record(
            section="Fee audit — fuel",
            finding="High-burn detection status",
            formula="skipped when per-unit mileage is unavailable/incomplete",
            inputs={"coverage": round(coverage, 3), "note": fuel_note},
            value=0.0,
        )

    for _, r in high.iterrows():
        trail.record(
            section="Fee audit — fuel",
            finding=f"High-burn unit {r['unit']} ({r['burn_vs_fleet']:.0%} above fleet avg)",
            formula="(unit_gallons - fleet_burn * est_unit_miles) * avg_price / months",
            inputs={
                "unit": r["unit"],
                "unit_gallons": r["gallons"],
                "est_unit_miles": r["est_miles"],
                "fleet_burn_gal_per_mile": fleet_burn,
                "avg_price": avg_price,
                "months": months,
            },
            value=r["excess_cost"] / months,
        )

    fuel_leak_monthly = oon_penalty_monthly + high_burn_monthly
    return (oon_gallons, oon_spend, oon_penalty_monthly, high, high_burn_monthly, fuel_leak_monthly, units, fuel_note)


def compute_fee_audit(cfg: ClientConfig, factoring: pd.DataFrame, fuel: pd.DataFrame, tcpm: TrueCpmResult, trail: AuditTrail) -> FeeAuditResult:
    months = tcpm.months
    (total_invoice, total_fee, total_wire, blended, benchmark,
     rate_gap_monthly, wire_monthly, factoring_leak) = _factoring(cfg, factoring, months, trail)
    (oon_gallons, oon_spend, oon_penalty_monthly, high, high_burn_monthly,
     fuel_leak, units, fuel_note) = _fuel(cfg, fuel, tcpm, trail)

    return FeeAuditResult(
        total_invoice=total_invoice,
        total_fee=total_fee,
        total_wire=total_wire,
        blended_rate=blended,
        benchmark_rate=benchmark,
        factoring_rate_gap_monthly=rate_gap_monthly,
        wire_fees_monthly=wire_monthly,
        factoring_leak_monthly=factoring_leak,
        out_of_network_gallons=oon_gallons,
        out_of_network_spend=oon_spend,
        fuel_oon_penalty_monthly=oon_penalty_monthly,
        high_burn_units=high,
        fuel_high_burn_monthly=high_burn_monthly,
        fuel_leak_monthly=fuel_leak,
        factoring_total_monthly=factoring_leak,
        fuel_total_monthly=fuel_leak,
        unit_burn=units,
        fuel_note=fuel_note,
    )
