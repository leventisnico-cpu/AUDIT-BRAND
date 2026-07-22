"""Hourly tick: Digital Twin perceive/decide/act, then execute approved actions."""

from __future__ import annotations

from .. import db
from ..agents.digital_twin import DigitalTwin
from ..framework import approvals


def main() -> int:
    db.init_db()
    report = DigitalTwin().run()
    executed = approvals.execute_approved()
    print("digital_twin: %s; executor processed %d approval(s)"
          % (report.summary(), len(executed)))
    return 0 if report.status != "error" else 1


if __name__ == "__main__":
    raise SystemExit(main())
