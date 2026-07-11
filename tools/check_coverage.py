#!/usr/bin/env python3
"""Per-file coverage floor: every source file must be at least 75% covered.

`coverage report --fail-under` only guards the total, which lets one dark
module hide behind well-tested neighbours. This reads the .coverage data
written by `coverage run -m pytest` and fails if any single file is below
the floor.

Usage: python tools/check_coverage.py [--floor 75]
"""

import argparse
import json
import subprocess
import sys
import tempfile


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--floor", type=float, default=75.0,
                        help="minimum line coverage per file, in percent (default 75)")
    args = parser.parse_args()

    with tempfile.NamedTemporaryFile(suffix=".json") as tmp:
        subprocess.run([sys.executable, "-m", "coverage", "json", "-q", "-o", tmp.name],
                       check=True)
        with open(tmp.name, encoding="utf-8") as fh:
            data = json.load(fh)

    failures = []
    for path in sorted(data["files"]):
        pct = data["files"][path]["summary"]["percent_covered"]
        if pct < args.floor:
            failures.append((path, pct))

    total = data["totals"]["percent_covered"]
    print(f"Total coverage: {total:.1f}% across {len(data['files'])} files "
          f"(per-file floor: {args.floor:.0f}%)")
    if failures:
        print("\nFiles below the floor:")
        for path, pct in failures:
            print(f"  {pct:5.1f}%  {path}")
        return 1
    print("Every file clears the floor.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
