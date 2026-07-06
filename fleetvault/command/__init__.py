"""FleetVault Command — the always-on layer over the one-shot audit.

Where the audit is a snapshot, Command is continuous: it re-runs the engine on
each new batch of operating data and turns the result into
  * alerts      — loads/lanes that just slipped below breakeven, fee drift, etc.
  * the Monday Margin Report — per-lane & per-customer profit, week over week
  * a Recovered Value ledger — every dollar identified, tracked over time
"""

from .alerts import Alert, scan_alerts
from .ledger import RecoveredValueLedger
from .monday_report import build_monday_report

__all__ = ["Alert", "scan_alerts", "RecoveredValueLedger", "build_monday_report"]
