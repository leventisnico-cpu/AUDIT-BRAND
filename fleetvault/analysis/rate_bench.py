"""rate_bench — under-market pricing: profitable lanes priced below market.

lane_pnl only flags lanes *losing* money. The larger, invisible leak is lanes
that are profitable but priced under the market rate — freight the fleet is
already hauling for less than it could bill. We compare each lane's realized
rev/mile to a market benchmark from config:

    benchmarks.market_rates:          {"Dallas – Memphis": 2.70, ...}  (per lane)
    benchmarks.market_rate_per_mile:  2.55                             (fallback)
    benchmarks.market_rate_tolerance: 0.02   (flag only >2% under market)

Lanes already below breakeven are EXCLUDED — their full loss is counted by
lane_pnl and repricing them is that category's remediation; counting them here
too would double-count. If no market benchmark is configured, the module skips
with a stated note rather than inventing a market.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from ..audit_trail import AuditTrail
from ..config import ClientConfig
from .lane_pnl import LanePnlResult
from .true_cpm import TrueCpmResult


@dataclass
class RateBenchResult:
    under_market: pd.DataFrame = field(default_factory=pd.DataFrame)
    uplift_monthly: float = 0.0
    lanes_flagged: int = 0
    note: str = ""


def compute_rate_bench(cfg: ClientConfig, lanes: LanePnlResult, tcpm: TrueCpmResult,
                       trail: AuditTrail) -> RateBenchResult:
    market_table = cfg.benchmark("market_rates") or {}
    default_rpm = cfg.benchmark("market_rate_per_mile")
    tolerance = float(cfg.benchmark("market_rate_tolerance", 0.02))
    months = tcpm.months

    if not market_table and not default_rpm:
        note = ("no market rate benchmarks configured (benchmarks.market_rates / "
                "market_rate_per_mile) — under-market pricing not assessed")
        trail.record("Rate benchmark", "Under-market pricing status",
                     "skipped: no market benchmark configured", {"note": note}, 0.0)
        return RateBenchResult(note=note)

    losing = set(lanes.losing_lanes["lane"]) if len(lanes.losing_lanes) else set()
    rows = []
    for r in lanes.lanes.itertuples():
        if r.lane in losing or not (r.loaded_miles and r.loaded_miles > 0):
            continue
        market = float(market_table.get(r.lane, default_rpm or 0.0) or 0.0)
        if market <= 0 or not (r.rev_cpm == r.rev_cpm):  # no benchmark / NaN rev
            continue
        if r.rev_cpm < market * (1.0 - tolerance):
            gap = market - r.rev_cpm
            uplift = gap * r.loaded_miles / months
            rows.append({"lane": r.lane, "loads": int(r.loads),
                         "rev_cpm": round(r.rev_cpm, 3), "market_rpm": market,
                         "gap_per_mile": round(gap, 3),
                         "loaded_miles": float(r.loaded_miles),
                         "uplift_monthly": round(uplift, 2)})
            trail.record(
                "Rate benchmark", f"Under-market lane: {r.lane}",
                "(market_rpm - rev_cpm) * loaded_miles / months",
                {"lane": r.lane, "rev_cpm": round(r.rev_cpm, 3), "market_rpm": market,
                 "loaded_miles": float(r.loaded_miles), "months": months}, uplift)

    frame = pd.DataFrame(rows).sort_values("uplift_monthly", ascending=False) if rows else pd.DataFrame()
    total = float(sum(x["uplift_monthly"] for x in rows))
    trail.record("Rate benchmark", "Under-market pricing — total monthly uplift",
                 "sum(lane uplifts)", {"lanes_flagged": len(rows)}, total)
    return RateBenchResult(under_market=frame, uplift_monthly=total, lanes_flagged=len(rows))
