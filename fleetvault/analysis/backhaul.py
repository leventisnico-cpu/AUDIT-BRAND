"""backhaul — monetize deadhead: what backhaul pairing on empty miles is worth.

true_cpm *costs* deadhead (it inflates cost/mile) but nothing monetized it:
every empty mile is a truck already fueled, insured, and driven past freight it
isn't hauling. Converting an empty mile to a loaded one earns roughly the
market rate minus the marginal cost the fleet pays either way is NOT — the
marginal cost of hauling (fuel + driver pay on that mile); fixed cost is
already sunk on the repositioning move.

    recoverable/mo = deadhead_miles(profitable lanes)
                     × (market_rpm − fuel_per_mile − driver_per_mile)
                     × capture_pct ÷ months

Deadhead on below-breakeven lanes is EXCLUDED — pairing backhaul there is
already the stated remediation in the lane P&L category. capture_pct (default
20%) keeps the estimate conservative: no dispatcher converts every empty mile.
Skips with a note when no market rate is configured.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..audit_trail import AuditTrail
from ..config import ClientConfig
from .lane_pnl import LanePnlResult
from .true_cpm import TrueCpmResult


@dataclass
class BackhaulResult:
    deadhead_miles: float = 0.0
    contribution_per_mile: float = 0.0
    capture_pct: float = 0.0
    recoverable_monthly: float = 0.0
    note: str = ""


def compute_backhaul(cfg: ClientConfig, lanes: LanePnlResult, tcpm: TrueCpmResult,
                     trail: AuditTrail) -> BackhaulResult:
    market_rpm = cfg.benchmark("market_rate_per_mile")
    if not market_rpm:
        note = ("no benchmarks.market_rate_per_mile configured — deadhead "
                "monetization not assessed")
        trail.record("Backhaul", "Deadhead monetization status",
                     "skipped: no market rate configured", {"note": note}, 0.0)
        return BackhaulResult(note=note)
    market_rpm = float(market_rpm)
    capture = float(cfg.benchmark("backhaul_capture_pct", 0.20))
    months = tcpm.months

    # empty miles on profitable lanes only (losing lanes' fix already includes backhaul)
    profitable = lanes.lanes[~lanes.lanes["lane"].isin(set(lanes.losing_lanes["lane"]))] \
        if len(lanes.losing_lanes) else lanes.lanes
    deadhead = float((profitable["total_miles"] - profitable["loaded_miles"]).clip(lower=0).sum())

    driver_per_mile = (tcpm.total_driver_pay / tcpm.total_loaded_miles
                       if tcpm.total_loaded_miles else 0.0)
    contribution = market_rpm - tcpm.fuel_cost_per_total_mile - driver_per_mile
    recoverable = max(0.0, deadhead * contribution * capture / months) if contribution > 0 else 0.0

    trail.record(
        "Backhaul", "Deadhead monetization — recoverable via backhaul pairing",
        "deadhead_miles(profitable lanes) × (market_rpm − fuel/mi − driver/mi) × capture ÷ months",
        {"deadhead_miles": round(deadhead, 0), "market_rpm": market_rpm,
         "fuel_per_mile": round(tcpm.fuel_cost_per_total_mile, 3),
         "driver_per_mile": round(driver_per_mile, 3),
         "capture_pct": capture, "months": months}, recoverable)

    return BackhaulResult(deadhead_miles=deadhead, contribution_per_mile=round(contribution, 3),
                          capture_pct=capture, recoverable_monthly=recoverable)
