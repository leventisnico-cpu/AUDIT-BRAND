"""Daily 08:00 tick: compile + deliver the owner digest."""

from __future__ import annotations

from .. import db
from ..framework import notifier


def main() -> int:
    db.init_db()
    print(notifier.daily_digest())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
