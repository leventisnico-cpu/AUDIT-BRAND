"""Client configuration + path resolution.

A ``ClientConfig`` wraps one client's ``config.yaml`` and knows where that
client's ``raw/`` inputs and ``output/`` artifacts live. Everything the engine
needs that varies per client (column maps, fixed costs, benchmarks) is read
from here so the analysis code never hard-codes a client's schema.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any, Dict

import yaml

# Repo root = parent of the fleetvault package directory.
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLIENTS_DIR = os.path.join(REPO_ROOT, "clients")

# Canonical field sets. Fields marked optional may be absent from a client's
# export without failing the data-quality gate.
REQUIRED_FIELDS = {
    "settlements": {"date", "origin", "dest", "customer", "rate", "loaded_miles", "total_miles", "driver_pay"},
    "fuel": {"date", "unit", "gallons", "price", "in_network"},
    "factoring": {"invoice_amt", "fee", "wire_fees", "days_to_pay"},
    "eld_dwell": {"load_id", "stop", "arrive", "depart"},
}
OPTIONAL_FIELDS = {
    "settlements": {"load_id", "detention_billed", "unit", "days_to_pay"},
    "fuel": {"location"},
    "factoring": {"date", "customer"},
    "eld_dwell": set(),
}


@dataclass
class ClientConfig:
    name: str
    root: str
    raw_dir: str
    output_dir: str
    data: Dict[str, Any] = field(default_factory=dict)

    # -- convenience accessors -------------------------------------------------
    @property
    def column_maps(self) -> Dict[str, Dict[str, str]]:
        return self.data.get("column_maps", {})

    @property
    def fixed_costs_monthly(self) -> Dict[str, float]:
        return self.data.get("fixed_costs_monthly", {})

    @property
    def total_fixed_monthly(self) -> float:
        return float(sum(self.fixed_costs_monthly.values()))

    @property
    def benchmarks(self) -> Dict[str, Any]:
        return self.data.get("benchmarks", {})

    @property
    def max_fail_pct(self) -> float:
        return float(self.data.get("data_quality", {}).get("max_fail_pct", 0.05))

    @property
    def date_format(self):
        """Optional strptime format for date columns (e.g. '%d/%m/%Y'). When set,
        dates are parsed with this exact format instead of being inferred."""
        return self.data.get("parsing", {}).get("date_format")

    @property
    def dayfirst(self) -> bool:
        """Whether ambiguous dates are day-first (DD/MM/YYYY). Default False."""
        return bool(self.data.get("parsing", {}).get("dayfirst", False))

    @property
    def client_meta(self) -> Dict[str, Any]:
        return self.data.get("client", {})

    def benchmark(self, key: str, default: Any = None) -> Any:
        return self.benchmarks.get(key, default)


def client_dir(name: str) -> str:
    return os.path.join(CLIENTS_DIR, name)


def load_client_config(name: str) -> ClientConfig:
    """Load ``clients/<name>/config.yaml`` and resolve its data directories."""
    root = client_dir(name)
    cfg_path = os.path.join(root, "config.yaml")
    if not os.path.isfile(cfg_path):
        raise FileNotFoundError(
            f"No config for client '{name}'. Expected {cfg_path}. "
            f"Create clients/{name}/config.yaml (copy clients/sample/config.yaml as a starting point)."
        )
    with open(cfg_path, "r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh) or {}

    raw_dir = os.path.join(root, "raw")
    output_dir = os.path.join(root, "output")
    os.makedirs(raw_dir, exist_ok=True)
    os.makedirs(output_dir, exist_ok=True)

    display_name = data.get("client", {}).get("name", name)
    return ClientConfig(name=display_name, root=root, raw_dir=raw_dir, output_dir=output_dir, data=data)
