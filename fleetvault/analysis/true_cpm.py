"""true_cpm — allocate fuel, driver pay, and fixed costs to each load and
compute the fleet's true cost per (loaded) mile including deadhead.

Deadhead is captured by dividing allocated cost by *loaded* miles: a load that
runs 800 total miles to deliver 500 loaded miles carries its full fuel and
fixed-cost burden over only the 500 revenue-earning miles, so its cost/mile
rises accordingly.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict

import pandas as pd

from ..audit_trail import AuditTrail
from ..config import ClientConfig


MIN_RECOMMENDED_DAYS = 21  # below this, monthly extrapolation gets shaky


MIN_RECOMMENDED_DAYS = 21  # below this, monthly extrapolation gets shaky


@dataclass
class TrueCpmResult:
    loads: pd.DataFrame          # per-load frame with allocated costs + cpm columns
    period_days: int
    months: float
    total_loaded_miles: float
    total_miles: float
    total_fuel_cost: float
    total_driver_pay: float
    total_fixed_cost: float
    total_true_cost: float
    total_revenue: float
    breakeven_cpm: float
    avg_rev_cpm: float
    fuel_cost_per_total_mile: float
    fixed_cost_per_total_mile: float
    period_warning: str = ""


def _period(settlements: pd.DataFrame):
    dmin, dmax = settlements["date"].min(), settlements["date"].max()
    if pd.isna(dmin) or pd.isna(dmax):
        raise ValueError("settlements has no valid dates to establish the audit period.")
    period_days = int((dmax - dmin).days) + 1
    months = max(period_days / 30.4375, 1e-9)
    return period_days, months, dmin, dmax


def compute_true_cpm(cfg: ClientConfig, settlements: pd.DataFrame, fuel: pd.DataFrame, trail: AuditTrail) -> TrueCpmResult:
    loads = settlements.copy()
    period_days, months, _, _ = _period(loads)
    period_warning = ""
    if period_days < MIN_RECOMMENDED_DAYS:
        period_warning = (
            f"Audit period is only {period_days} day(s); monthly figures are extrapolated "
            f"from a short window (×{30.4375 / period_days:.1f}) and may be unreliable. "
            f"A full ~90-day export is recommended."
        )

    total_loaded = float(loads["loaded_miles"].sum())
    total_miles = float(loads["total_miles"].sum())
    total_driver_pay = float(loads["driver_pay"].sum())
    total_revenue = float(loads["rate"].sum())

    total_fuel_cost = float((fuel["gallons"] * fuel["price"]).sum())
    total_fixed_cost = cfg.total_fixed_monthly * months

    # Per-total-mile allocation rates (fuel and fixed costs are incurred over
    # every mile the truck turns, loaded or empty).
    fuel_rate = total_fuel_cost / total_miles if total_miles else 0.0
    fixed_rate = total_fixed_cost / total_miles if total_miles else 0.0

    loads["fuel_alloc"] = loads["total_miles"] * fuel_rate
    loads["fixed_alloc"] = loads["total_miles"] * fixed_rate
    loads["true_cost"] = loads["driver_pay"] + loads["fuel_alloc"] + loads["fixed_alloc"]
    loads["loaded_ratio"] = loads["loaded_miles"] / loads["total_miles"].where(loads["total_miles"] > 0)
    loads["rev_cpm"] = loads["rate"] / loads["loaded_miles"].where(loads["loaded_miles"] > 0)
    loads["true_cpm"] = loads["true_cost"] / loads["loaded_miles"].where(loads["loaded_miles"] > 0)
    loads["net_margin"] = loads["rate"] - loads["true_cost"]

    # Keep numerator and denominator consistent: only sum true_cost over loads
    # that also contribute loaded miles, so a stray non-finite row can't deflate
    # the fleet breakeven (required fields are gated, but be defensive).
    finite = loads["true_cost"].notna() & (loads["loaded_miles"] > 0)
    total_true_cost = float(loads["true_cost"].sum())
    breakeven_true_cost = float(loads.loc[finite, "true_cost"].sum())
    breakeven_loaded = float(loads.loc[finite, "loaded_miles"].sum())
    breakeven_cpm = breakeven_true_cost / breakeven_loaded if breakeven_loaded else 0.0
    avg_rev_cpm = total_revenue / total_loaded if total_loaded else 0.0

    # The trail must reconstruct: record the SAME sums the value was computed
    # from (the loaded-miles>0 subset), not the all-loads totals — a paid
    # repositioning move (0 loaded miles) would otherwise make the recorded
    # inputs disagree with the recorded value.
    trail.record(
        section="True cost/mile",
        finding="Fleet all-in breakeven cost per loaded mile",
        formula="breakeven_true_cost / breakeven_loaded_miles (loads with loaded_miles > 0)",
        inputs={
            "breakeven_true_cost": breakeven_true_cost,
            "breakeven_loaded_miles": breakeven_loaded,
            "total_true_cost_all_loads": total_true_cost,
            "total_driver_pay": total_driver_pay,
            "total_fuel_cost": total_fuel_cost,
            "total_fixed_cost": total_fixed_cost,
            "months": months,
        },
        value=breakeven_cpm,
        unit="$/mi",
    )
    trail.record(
        section="True cost/mile",
        finding="Fuel cost allocated per total mile (incl. deadhead)",
        formula="total_fuel_cost / total_miles",
        inputs={"total_fuel_cost": total_fuel_cost, "total_miles": total_miles},
        value=fuel_rate,
        unit="$/mi",
    )
    trail.record(
        section="True cost/mile",
        finding="Fixed cost allocated per total mile",
        formula="(sum(fixed_costs_monthly) * months) / total_miles",
        inputs={"fixed_monthly": cfg.fixed_costs_monthly, "months": months, "total_miles": total_miles},
        value=fixed_rate,
        unit="$/mi",
    )

    return TrueCpmResult(
        loads=loads,
        period_days=period_days,
        months=months,
        total_loaded_miles=total_loaded,
        total_miles=total_miles,
        total_fuel_cost=total_fuel_cost,
        total_driver_pay=total_driver_pay,
        total_fixed_cost=total_fixed_cost,
        total_true_cost=total_true_cost,
        total_revenue=total_revenue,
        breakeven_cpm=breakeven_cpm,
        avg_rev_cpm=avg_rev_cpm,
        fuel_cost_per_total_mile=fuel_rate,
        fixed_cost_per_total_mile=fixed_rate,
        period_warning=period_warning,
    )
