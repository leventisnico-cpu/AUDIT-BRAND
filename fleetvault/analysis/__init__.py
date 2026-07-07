"""Analysis orchestrator — runs every module and assembles the audit result.

The four headline leak categories (unprofitable lanes, unbilled detention,
factoring inefficiency, fuel leakage) are summed into the recoverable-margin
figure that anchors the report cover and executive summary. The recovery plan
ranks those categories by monthly impact.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List

import pandas as pd

from ..audit_trail import AuditTrail
from ..config import ClientConfig
from ..ingest import IngestResult
from .backhaul import BackhaulResult, compute_backhaul
from .cashflow import CashflowResult, compute_cashflow
from .detention import DetentionResult, compute_detention
from .fee_audit import FeeAuditResult, compute_fee_audit
from .lane_pnl import LanePnlResult, compute_lane_pnl
from .rate_bench import RateBenchResult, compute_rate_bench
from .true_cpm import TrueCpmResult, compute_true_cpm


@dataclass
class LeakCategory:
    key: str
    label: str
    monthly: float
    recoverability: str
    action: str
    owner: str


@dataclass
class AuditResult:
    cfg: ClientConfig
    trail: AuditTrail
    tcpm: TrueCpmResult
    lanes: LanePnlResult
    fees: FeeAuditResult
    detention: DetentionResult
    cashflow: CashflowResult
    rates: RateBenchResult = field(default_factory=RateBenchResult)
    backhaul: BackhaulResult = field(default_factory=BackhaulResult)
    categories: List[LeakCategory] = field(default_factory=list)
    total_monthly: float = 0.0
    command_price_monthly: float = 10000.0

    @property
    def total_annual(self) -> float:
        return self.total_monthly * 12.0

    @property
    def roi_multiple(self) -> float:
        """Recoverable margin found per dollar of Command subscription."""
        return self.total_monthly / self.command_price_monthly if self.command_price_monthly else 0.0

    @property
    def recovery_plan(self) -> List[LeakCategory]:
        return sorted(self.categories, key=lambda c: c.monthly, reverse=True)


def run_analysis(cfg: ClientConfig, feeds: IngestResult) -> AuditResult:
    trail = AuditTrail()

    tcpm = compute_true_cpm(cfg, feeds["settlements"], feeds["fuel"], trail)
    lanes = compute_lane_pnl(tcpm, trail)
    fees = compute_fee_audit(cfg, feeds["factoring"], feeds["fuel"], tcpm, trail)
    detention = compute_detention(cfg, feeds["eld_dwell"], tcpm, trail)
    cashflow = compute_cashflow(cfg, feeds["settlements"], feeds["factoring"], tcpm, fees, trail)
    rates = compute_rate_bench(cfg, lanes, tcpm, trail)
    backhaul = compute_backhaul(cfg, lanes, tcpm, trail)

    categories = [
        LeakCategory(
            key="rates",
            label=f"Under-market pricing ({rates.lanes_flagged} lane(s) below market rate)",
            monthly=rates.uplift_monthly,
            recoverability="High — reprice at renewal with the rate pack",
            action="Reprice under-market lanes to benchmark (rate pack provided)",
            owner="FleetVault + Dispatch",
        ),
        LeakCategory(
            key="backhaul",
            label="Unmonetized deadhead (backhaul pairing)",
            monthly=backhaul.recoverable_monthly,
            recoverability="Medium — dispatch process",
            action="Stand up backhaul pairing on the top deadhead corridors",
            owner="Dispatch",
        ),
        LeakCategory(
            key="lanes",
            label=f"Unprofitable lanes ({len(lanes.losing_lanes)} lane(s) below breakeven)",
            monthly=lanes.unprofitable_lanes_monthly,
            recoverability="High — repriceable or replaceable",
            action="Reprice or exit below-breakeven lanes; pair backhaul freight",
            owner="Dispatch + FleetVault",
        ),
        LeakCategory(
            key="detention",
            label="Unbilled detention & accessorials",
            monthly=detention.unbilled_detention_monthly,
            recoverability="High — process fix",
            action="Implement dwell-to-invoice detention check",
            owner="Billing + FleetVault",
        ),
        LeakCategory(
            key="factoring",
            label="Factoring fee inefficiency",
            monthly=fees.factoring_leak_monthly,
            recoverability="Medium — renegotiation",
            action="Renegotiate factoring rate & fees (benchmark pack provided)",
            owner="FleetVault",
        ),
        LeakCategory(
            key="fuel",
            label="Fuel card leakage & routing variance",
            monthly=fees.fuel_leak_monthly,
            recoverability="Medium — policy + monitoring",
            action="Fuel network policy + flag high-burn units",
            owner="Ops",
        ),
    ]
    total = float(sum(c.monthly for c in categories))

    trail.record(
        section="Executive summary",
        finding="Total recoverable margin",
        formula="under_market + backhaul + unprofitable_lanes + unbilled_detention + factoring_leak + fuel_leak",
        inputs={c.key: round(c.monthly, 2) for c in categories},
        value=total,
    )
    command_price = float(cfg.benchmark("command_price_monthly", 10000.0))
    trail.record(
        section="Executive summary",
        finding="ROI multiple on FleetVault Command",
        formula="total_recoverable_monthly / command_price_monthly",
        inputs={"total_monthly": round(total, 2), "command_price_monthly": command_price},
        value=(total / command_price if command_price else 0.0),
        unit="x",
    )

    return AuditResult(
        cfg=cfg,
        trail=trail,
        tcpm=tcpm,
        lanes=lanes,
        fees=fees,
        detention=detention,
        cashflow=cashflow,
        rates=rates,
        backhaul=backhaul,
        categories=categories,
        total_monthly=total,
        command_price_monthly=command_price,
    )
