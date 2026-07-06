"""detention — join ELD dwell events to loads and find unbilled detention.

For every stop where the truck sat longer than the free window and the load
carries no detention line item in settlements, we estimate the detention that
could have been billed at the config rate. That sum is money earned at the
dock but never invoiced.
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from ..audit_trail import AuditTrail
from ..config import ClientConfig
from .true_cpm import TrueCpmResult


@dataclass
class DetentionResult:
    stops: pd.DataFrame            # per-stop dwell with billed/unbilled flag
    unbilled_stops: pd.DataFrame   # subset that is unbilled and over the window
    flagged_loads: int
    unbilled_detention_monthly: float
    avg_dwell_hours: float
    rate_per_hour: float
    free_hours: float
    caveat: str = ""


def compute_detention(cfg: ClientConfig, eld_dwell: pd.DataFrame, tcpm: TrueCpmResult, trail: AuditTrail) -> DetentionResult:
    months = tcpm.months
    rate = float(cfg.benchmark("detention_rate_per_hour", 50.0))
    free = float(cfg.benchmark("detention_free_hours", 2.0))

    stops = eld_dwell.copy()
    stops["dwell_hours"] = (stops["depart"] - stops["arrive"]).dt.total_seconds() / 3600.0
    stops = stops[stops["dwell_hours"].notna() & (stops["dwell_hours"] >= 0)]

    # Bring detention already billed per load over from settlements (if present).
    loads = tcpm.loads
    caveat = ""
    if "load_id" in loads.columns and "detention_billed" in loads.columns:
        billed = loads.groupby("load_id")["detention_billed"].sum()
        stops["detention_billed"] = stops["load_id"].map(billed).fillna(0.0)
        unmatched = int(stops["load_id"].map(billed).isna().sum())
        if unmatched:
            caveat = (f"{unmatched} ELD stop(s) had no matching settlement load_id and were "
                      f"treated as unbilled — verify the ELD↔settlement load_id join.")
    else:
        stops["detention_billed"] = 0.0
        caveat = ("settlements carry no detention_billed column — every over-window stop is "
                  "assumed unbilled. Verify none of this detention was already invoiced.")

    stops["over_window"] = stops["dwell_hours"] > free
    stops["billable_hours"] = (stops["dwell_hours"] - free).clip(lower=0)
    stops["is_unbilled"] = stops["over_window"] & (stops["detention_billed"].fillna(0.0) <= 0)
    stops["unbilled_amount"] = stops["billable_hours"] * rate * stops["is_unbilled"].astype(float)

    unbilled = stops[stops["is_unbilled"]].copy()
    total_unbilled = float(unbilled["unbilled_amount"].sum())
    monthly = total_unbilled / months
    flagged_loads = int(unbilled["load_id"].nunique()) if "load_id" in unbilled else len(unbilled)
    avg_dwell = float(unbilled["dwell_hours"].mean()) if len(unbilled) else 0.0

    trail.record(
        section="Detention",
        finding="Unbilled detention & accessorials",
        formula="sum((dwell_hours - free_hours) * rate for over-window stops with no billed detention) / months",
        inputs={
            "free_hours": free,
            "rate_per_hour": rate,
            "flagged_loads": flagged_loads,
            "unbilled_stops": int(len(unbilled)),
            "avg_dwell_hours": avg_dwell,
            "total_unbilled": total_unbilled,
            "months": months,
        },
        value=monthly,
    )

    return DetentionResult(
        stops=stops,
        unbilled_stops=unbilled,
        flagged_loads=flagged_loads,
        unbilled_detention_monthly=monthly,
        avg_dwell_hours=avg_dwell,
        rate_per_hour=rate,
        free_hours=free,
        caveat=caveat,
    )
