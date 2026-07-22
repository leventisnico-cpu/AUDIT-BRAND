"""Daily tick: FMCSA census -> new prospects (deduped, suppression-aware)."""

from __future__ import annotations

from .. import db
from ..agents.digital_twin import DigitalTwin


def main() -> int:
    db.init_db()
    result = DigitalTwin().prospect()
    print("digital_twin prospecting: %(inserted)d new, %(skipped)d skipped "
          "(%(status)s)" % result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
