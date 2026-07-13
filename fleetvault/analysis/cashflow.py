"""cashflow — payment behavior by customer and a 13-week cash forecast.

Days-to-pay comes from the factoring feed (and/or settlements customer mix).
The 13-week forecast lays steady weekly collections against a fixed-cost
calendar (insurance and truck payments landing mid-month) so the recurring
month-end pinch is visible.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import pandas as pd

from ..audit_trail import AuditTrail
from ..config import ClientConfig
from .fee_audit import FeeAuditResult
from .true_cpm import TrueCpmResult


@dataclass
class CashflowResult:
    by_customer: pd.DataFrame       # avg days-to-pay, revenue share, note
    forecast: pd.DataFrame          # 13-week inflow/outflow/net/cumulative
    direct_bill_candidate: Optional[str]
    direct_bill_saving_monthly: float
    pinch_weeks: list


def _customer_behavior(settlements: pd.DataFrame, factoring: pd.DataFrame) -> pd.DataFrame:
    rev = settlements.groupby("customer")["rate"].sum().rename("revenue")
    total_rev = float(rev.sum()) or 1.0
    out = rev.to_frame()
    out["revenue_share"] = out["revenue"] / total_rev

    # Prefer per-load days-to-pay carried on settlements (covers every customer);
    # fall back to the factoring feed, which only sees factored customers.
    if "days_to_pay" in settlements.columns and settlements["days_to_pay"].notna().any():
        dtp = settlements.groupby("customer")["days_to_pay"].mean().rename("avg_days_to_pay")
        out = out.join(dtp, how="left")
    elif ("customer" in factoring.columns
          and factoring["customer"].astype(str).str.strip().ne("").any()):
        # (blank strings are "present" to notna(); an all-blank column must
        # fall through to the fleet-wide mean, not group by "")
        dtp = factoring.groupby("customer")["days_to_pay"].mean().rename("avg_days_to_pay")
        out = out.join(dtp, how="left")
    else:
        out["avg_days_to_pay"] = float(factoring["days_to_pay"].mean()) if len(factoring) else float("nan")

    out = out.reset_index().sort_values("revenue_share", ascending=False).reset_index(drop=True)

    def note(r):
        parts = []
        if pd.notna(r["avg_days_to_pay"]):
            if r["avg_days_to_pay"] <= 28:
                parts.append("Candidate for direct-bill (skip factoring)")
            elif r["avg_days_to_pay"] >= 45:
                parts.append("Slow pay — forces factoring of every invoice")
            elif r["avg_days_to_pay"] >= 38:
                parts.append("Slow-ish pay")
        return "; ".join(parts)

    out["note"] = out.apply(note, axis=1)
    return out


def _forecast(cfg: ClientConfig, tcpm: TrueCpmResult) -> tuple:
    n_weeks = 13
    weeks = tcpm.period_days / 7.0
    weekly_revenue = tcpm.total_revenue / weeks if weeks else 0.0
    weekly_variable = (tcpm.total_driver_pay + tcpm.total_fuel_cost) / weeks if weeks else 0.0

    insurance = float(cfg.fixed_costs_monthly.get("insurance", 0.0))
    truck = float(cfg.fixed_costs_monthly.get("truck_payments", 0.0))
    overhead = float(cfg.fixed_costs_monthly.get("overhead", 0.0))
    weekly_overhead = overhead / 4.333

    rows = []
    cumulative = 0.0
    for w in range(1, n_weeks + 1):
        month_week = ((w - 1) % 4) + 1  # 1..4 within each ~4-week month
        fixed = weekly_overhead
        if month_week == 3:
            fixed += insurance
        if month_week == 4:
            fixed += truck
        inflow = weekly_revenue
        outflow = weekly_variable + fixed
        net = inflow - outflow
        cumulative += net
        rows.append(
            {
                "week": w,
                "inflow": round(inflow, 2),
                "variable_out": round(weekly_variable, 2),
                "fixed_out": round(fixed, 2),
                "outflow": round(outflow, 2),
                "net": round(net, 2),
                "cumulative": round(cumulative, 2),
            }
        )
    forecast = pd.DataFrame(rows)
    # A "pinch" week is a fixed-cost spike week — the recurring squeeze when
    # insurance and truck payments land (weeks 3-4 of each ~4-week month) — or
    # any week that actually goes cash-negative.
    med_fixed = forecast["fixed_out"].median()
    spike = forecast["fixed_out"] > med_fixed * 1.5
    negative = forecast["net"] < 0
    pinch = forecast[spike | negative]["week"].tolist()
    return forecast, pinch


def compute_cashflow(cfg: ClientConfig, settlements: pd.DataFrame, factoring: pd.DataFrame,
                     tcpm: TrueCpmResult, fees: FeeAuditResult, trail: AuditTrail) -> CashflowResult:
    by_customer = _customer_behavior(settlements, factoring)
    forecast, pinch = _forecast(cfg, tcpm)

    # Per-customer factoring cost, when the factoring feed identifies customers.
    cust_factoring = None
    if ("customer" in factoring.columns
            and factoring["customer"].astype(str).str.strip().ne("").any()):
        cust_factoring = (factoring["fee"].fillna(0) + factoring["wire_fees"].fillna(0))
        cust_factoring = cust_factoring.groupby(factoring["customer"]).sum()

    # Direct-bill candidate: fastest payer with a material revenue share.
    candidate = None
    saving = 0.0
    eligible = by_customer[(by_customer["avg_days_to_pay"] <= 28) & (by_customer["revenue_share"] >= 0.10)]
    if len(eligible):
        row = eligible.sort_values("avg_days_to_pay").iloc[0]
        candidate = str(row["customer"])
        if cust_factoring is not None:
            # Use the candidate's ACTUAL factored fees — a fast payer that is
            # never factored has little to save, and we shouldn't overstate it.
            actual = float(cust_factoring.get(candidate, 0.0))
            saving = actual / tcpm.months
            formula = "sum(candidate's factoring fee + wire_fees) / months"
            inputs = {"customer": candidate, "candidate_factoring_fees": actual, "months": tcpm.months}
        else:
            # No per-customer factoring data: fall back to a revenue-share estimate.
            factoring_monthly = (fees.total_fee + fees.total_wire) / tcpm.months
            saving = float(row["revenue_share"]) * factoring_monthly
            formula = "customer_revenue_share * (total_factoring_fees / months)  [estimate]"
            inputs = {"customer": candidate, "revenue_share": float(row["revenue_share"]),
                      "total_factoring_fees": fees.total_fee + fees.total_wire, "months": tcpm.months}
        # If the fast payer isn't actually factored, there's no saving to claim —
        # and nothing to record: the trail must never name a finding the result
        # doesn't ship.
        if saving <= 0:
            candidate = None
            saving = 0.0
        else:
            trail.record(
                section="Cash flow",
                finding=f"Direct-bill saving — move {candidate} off factoring",
                formula=formula,
                inputs=inputs,
                value=saving,
            )

    trail.record(
        section="Cash flow",
        finding="13-week forecast — weeks with negative net cash",
        formula="inflow(weekly_revenue) - [weekly variable + fixed-cost calendar]",
        inputs={"pinch_weeks": pinch, "weekly_revenue": round(tcpm.total_revenue / (tcpm.period_days / 7.0), 2)},
        value=float(len(pinch)),
        unit="weeks",
    )

    return CashflowResult(
        by_customer=by_customer,
        forecast=forecast,
        direct_bill_candidate=candidate,
        direct_bill_saving_monthly=saving,
        pinch_weeks=pinch,
    )
