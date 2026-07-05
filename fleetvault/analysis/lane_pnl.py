"""lane_pnl — group loads by lane and by customer, compute monthly net margin,
and flag lanes running below breakeven.

The "unprofitable lanes" leak figure is the total monthly loss carried by the
lanes whose all-in net margin is negative — i.e. money the fleet loses every
month by continuing to run that freight as priced.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List

import pandas as pd

from ..audit_trail import AuditTrail
from .true_cpm import TrueCpmResult


@dataclass
class LanePnlResult:
    lanes: pd.DataFrame          # per-lane P&L, sorted by net margin ascending (worst first)
    customers: pd.DataFrame      # per-customer P&L
    losing_lanes: pd.DataFrame   # subset flagged below breakeven
    unprofitable_lanes_monthly: float   # positive $ leak = total monthly loss on losing lanes


def _group_pnl(loads: pd.DataFrame, keys: List[str], months: float) -> pd.DataFrame:
    g = loads.groupby(keys, dropna=False).agg(
        loads=("rate", "size"),
        revenue=("rate", "sum"),
        true_cost=("true_cost", "sum"),
        loaded_miles=("loaded_miles", "sum"),
        total_miles=("total_miles", "sum"),
        driver_pay=("driver_pay", "sum"),
    ).reset_index()
    g["rev_cpm"] = g["revenue"] / g["loaded_miles"].where(g["loaded_miles"] > 0)
    g["true_cpm"] = g["true_cost"] / g["loaded_miles"].where(g["loaded_miles"] > 0)
    g["loaded_ratio"] = g["loaded_miles"] / g["total_miles"].where(g["total_miles"] > 0)
    g["net_margin_total"] = g["revenue"] - g["true_cost"]
    g["net_margin_monthly"] = g["net_margin_total"] / months
    return g


def compute_lane_pnl(tcpm: TrueCpmResult, trail: AuditTrail) -> LanePnlResult:
    loads = tcpm.loads.copy()
    months = tcpm.months
    loads["lane"] = loads["origin"].astype(str) + " – " + loads["dest"].astype(str)

    lanes = _group_pnl(loads, ["lane"], months).sort_values("net_margin_monthly").reset_index(drop=True)
    customers = _group_pnl(loads, ["customer"], months).sort_values("net_margin_monthly").reset_index(drop=True)

    losing = lanes[lanes["net_margin_total"] < 0].copy()
    unprofitable_monthly = float(-losing["net_margin_monthly"].sum()) if len(losing) else 0.0

    for _, r in losing.iterrows():
        trail.record(
            section="Lane P&L",
            finding=f"Below-breakeven lane: {r['lane']}",
            formula="(revenue - true_cost) / months",
            inputs={
                "lane": r["lane"],
                "loads": int(r["loads"]),
                "revenue": r["revenue"],
                "true_cost": r["true_cost"],
                "rev_cpm": r["rev_cpm"],
                "true_cpm": r["true_cpm"],
                "loaded_ratio": r["loaded_ratio"],
                "months": months,
            },
            value=r["net_margin_monthly"],
        )
    trail.record(
        section="Lane P&L",
        finding="Unprofitable lanes — total recoverable monthly margin",
        formula="-sum(net_margin_monthly for lanes with net_margin_total < 0)",
        inputs={"losing_lanes": losing["lane"].tolist(), "count": int(len(losing))},
        value=unprofitable_monthly,
    )

    return LanePnlResult(
        lanes=lanes,
        customers=customers,
        losing_lanes=losing,
        unprofitable_lanes_monthly=unprofitable_monthly,
    )
