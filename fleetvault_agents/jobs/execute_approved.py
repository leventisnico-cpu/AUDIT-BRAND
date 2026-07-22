"""Tick: execute owner-approved actions from the queue."""

from __future__ import annotations

from .. import db
from ..framework import approvals


def main() -> int:
    db.init_db()
    results = approvals.execute_approved()
    for r in results:
        print("#%(id)d %(agent)s/%(action_type)s -> %(outcome)s" % r)
    if not results:
        print("nothing approved to execute")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
