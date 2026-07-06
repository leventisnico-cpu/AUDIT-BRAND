"""Recovered Value ledger — a running record of every dollar Command identifies
and, as the client acts on it, every dollar actually recovered.

One row per leak category, upserted on each audit. Actions move from
`identified` to `recovered` as the client executes the recovery plan, so the
ledger always answers: how much have we found, and how much is now banked?
"""

from __future__ import annotations

import csv
import os
from typing import Dict, List, Optional

COLUMNS = ["category", "action", "monthly_impact", "annual_impact", "status",
           "recovered_monthly", "first_seen", "last_updated"]


class RecoveredValueLedger:
    def __init__(self, root_dir: str):
        self.dir = os.path.join(root_dir, "command")
        os.makedirs(self.dir, exist_ok=True)
        self.path = os.path.join(self.dir, "recovered_value_ledger.csv")
        self.rows: Dict[str, dict] = {}
        if os.path.isfile(self.path):
            with open(self.path, newline="", encoding="utf-8") as fh:
                for r in csv.DictReader(fh):
                    r["monthly_impact"] = float(r.get("monthly_impact") or 0)
                    r["annual_impact"] = float(r.get("annual_impact") or 0)
                    r["recovered_monthly"] = float(r.get("recovered_monthly") or 0)
                    self.rows[r["category"]] = r

    def record_audit(self, result, as_of: str) -> None:
        """Upsert each category from an AuditResult; preserves recovered status."""
        for c in result.recovery_plan:
            existing = self.rows.get(c.key)
            if existing is None:
                self.rows[c.key] = {
                    "category": c.key, "action": c.action,
                    "monthly_impact": round(c.monthly, 2), "annual_impact": round(c.monthly * 12, 2),
                    "status": "identified", "recovered_monthly": 0.0,
                    "first_seen": as_of, "last_updated": as_of,
                }
            else:
                existing["action"] = c.action
                existing["monthly_impact"] = round(c.monthly, 2)
                existing["annual_impact"] = round(c.monthly * 12, 2)
                existing["last_updated"] = as_of
        self._save()

    def mark_recovered(self, category: str, as_of: str, monthly: Optional[float] = None) -> bool:
        row = self.rows.get(category)
        if row is None:
            return False
        row["status"] = "recovered"
        row["recovered_monthly"] = round(monthly if monthly is not None else row["monthly_impact"], 2)
        row["last_updated"] = as_of
        self._save()
        return True

    def summary(self) -> dict:
        identified = sum(r["monthly_impact"] for r in self.rows.values())
        recovered = sum(r["recovered_monthly"] for r in self.rows.values() if r["status"] == "recovered")
        return {
            "identified_monthly": round(identified, 2),
            "recovered_monthly": round(recovered, 2),
            "open_monthly": round(identified - recovered, 2),
            "identified_annual": round(identified * 12, 2),
            "recovered_annual": round(recovered * 12, 2),
            "categories": len(self.rows),
        }

    def as_list(self) -> List[dict]:
        return sorted(self.rows.values(), key=lambda r: -r["monthly_impact"])

    def _save(self) -> None:
        with open(self.path, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=COLUMNS)
            w.writeheader()
            for r in self.as_list():
                w.writerow({k: r.get(k, "") for k in COLUMNS})
