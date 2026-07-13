"""Audit trail: every computed figure in a run is appended here with the exact
formula and the inputs that produced it, then written to ``audit_trail.csv``.

The point is traceability — a client (or you) can open the CSV and reconstruct
any headline number by hand from the inputs shown.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Dict, List

import pandas as pd


@dataclass
class AuditTrail:
    rows: List[Dict[str, Any]] = field(default_factory=list)

    def record(self, section: str, finding: str, formula: str, inputs: Dict[str, Any], value: float, unit: str = "$/mo") -> None:
        """Log one traceable figure.

        section  — report section the figure belongs to
        finding  — what the number represents
        formula  — human-readable formula string
        inputs   — dict of the raw inputs plugged into the formula
        value    — the resulting figure
        unit     — units of ``value`` (default monthly dollars)
        """
        self.rows.append(
            {
                "section": section,
                "finding": finding,
                "formula": formula,
                "inputs": json.dumps(_jsonable(inputs), sort_keys=True),
                "value": round(float(value), 2),
                "unit": unit,
            }
        )

    def to_frame(self) -> pd.DataFrame:
        cols = ["section", "finding", "formula", "inputs", "value", "unit"]
        if not self.rows:
            return pd.DataFrame(columns=cols)
        return pd.DataFrame(self.rows)[cols]

    def write_csv(self, path: str) -> str:
        self.to_frame().to_csv(path, index=False)
        return path


def _jsonable(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {k: _jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_jsonable(v) for v in obj]
    if isinstance(obj, float):
        # NaN/inf are not valid JSON — json.dumps would emit bare `NaN`, making
        # the trail unparseable. Missing means null.
        if obj != obj or obj in (float("inf"), float("-inf")):
            return None
        return round(obj, 4)
    if hasattr(obj, "item"):  # numpy scalar
        try:
            return _jsonable(obj.item())
        except Exception:
            return str(obj)
    return obj
