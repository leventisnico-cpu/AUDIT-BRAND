"""Continuous alerts derived from an audit result — the things a dispatcher or
owner should act on this week: freight running below breakeven, detention going
unbilled, fees drifted above market, units burning hot.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List

SEVERITY_RANK = {"critical": 0, "warning": 1, "info": 2}


@dataclass
class Alert:
    severity: str        # critical | warning | info
    category: str        # lane | dispatch | detention | factoring | fuel
    message: str
    value_monthly: float = 0.0


def _m(x: float) -> str:
    return f"${x:,.0f}"


def _m2(x: float) -> str:
    return f"${x:,.2f}"


def _p(x: float) -> str:
    return f"{x * 100:.1f}%"


def scan_alerts(res) -> List[Alert]:
    """Turn an AuditResult into a ranked list of actionable alerts."""
    alerts: List[Alert] = []

    # Lanes below breakeven — the loudest signal.
    for r in res.lanes.losing_lanes.itertuples():
        alerts.append(Alert(
            "critical", "lane",
            f"Lane {r.lane} is below breakeven — true cost {_m2(r.true_cpm)}/mi vs "
            f"{_m2(r.rev_cpm)}/mi revenue, losing {_m(abs(r.net_margin_monthly))}/mo.",
            abs(r.net_margin_monthly),
        ))

    # Individual loads dispatched under the fleet breakeven.
    loads = res.tcpm.loads
    be = res.tcpm.breakeven_cpm
    below = loads[loads["rev_cpm"].notna() & (loads["rev_cpm"] < be)]
    if len(below):
        share = len(below) / len(loads) if len(loads) else 0.0
        alerts.append(Alert(
            "critical" if share > 0.1 else "warning", "dispatch",
            f"{len(below)} load(s) ({share:.0%}) were dispatched below the {_m2(be)}/mi "
            f"fleet breakeven this period.",
        ))

    # Unbilled detention.
    d = res.detention
    if d.unbilled_detention_monthly > 0:
        alerts.append(Alert(
            "warning", "detention",
            f"{d.flagged_loads} load(s) sat over {d.free_hours:.0f}h at dock with no detention "
            f"billed — ~{_m(d.unbilled_detention_monthly)}/mo unbilled.",
            d.unbilled_detention_monthly,
        ))

    # Factoring drift.
    f = res.fees
    if f.blended_rate > f.benchmark_rate and f.factoring_leak_monthly > 0:
        alerts.append(Alert(
            "warning", "factoring",
            f"Factoring blended rate {_p(f.blended_rate)} vs {_p(f.benchmark_rate)} benchmark "
            f"(+ wire fees) — ~{_m(f.factoring_leak_monthly)}/mo above market.",
            f.factoring_leak_monthly,
        ))

    # Fuel: out-of-network + high burn.
    if f.fuel_oon_penalty_monthly > 0:
        alerts.append(Alert(
            "info", "fuel",
            f"Out-of-network fuel forfeiting discount on {f.out_of_network_gallons:,.0f} gal — "
            f"~{_m(f.fuel_oon_penalty_monthly)}/mo.",
            f.fuel_oon_penalty_monthly,
        ))
    for u in f.high_burn_units.itertuples():
        alerts.append(Alert(
            "warning", "fuel",
            f"Unit {u.unit} burning {u.burn_vs_fleet:.0%} above fleet average — flag for maintenance.",
            float(getattr(u, "excess_cost", 0.0)) / max(res.tcpm.months, 1e-9),
        ))

    alerts.sort(key=lambda a: (SEVERITY_RANK.get(a.severity, 9), -a.value_monthly))
    return alerts


def digest(alerts: List[Alert], client: str = "") -> str:
    """A plain-text alert digest suitable for email/Slack/console."""
    if not alerts:
        return "No margin alerts — every lane above breakeven, detention billed, fees at market."
    icon = {"critical": "🔴", "warning": "🟠", "info": "🔵"}
    lines = [f"FleetVault Command — {len(alerts)} alert(s){' · ' + client if client else ''}", ""]
    for a in alerts:
        lines.append(f"{icon.get(a.severity, '•')} [{a.severity.upper()}] {a.message}")
    total = sum(a.value_monthly for a in alerts)
    lines.append("")
    lines.append(f"Estimated exposure in these alerts: ~${total:,.0f}/month.")
    return "\n".join(lines)
