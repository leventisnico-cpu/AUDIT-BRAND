#!/usr/bin/env python3
"""Zero-cost email verification for the prospect pipeline.

For every address in prospects.csv: syntax check + MX lookup on the domain
(DNS-over-HTTPS via the postmaster module, so it runs anywhere the CI runner
runs). An address whose domain has MX records is deliverable-in-principle —
that plus "self-reported to FMCSA on the carrier's own MCS-150 filing" is a
stronger signal than pattern-guessing. No third-party service, no API key.

Writes operations/email_verification.csv:
    dot_number,email,domain,status   (valid_mx | no_mx | bad_syntax | missing)

Usage: python3 tools/verify_emails.py [prospects.csv] [--limit 100]
"""

import csv
import re
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from fleetvault import postmaster  # noqa: E402

EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-']+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")


def verify_rows(rows, limit=100):
    """Check up to `limit` rows; MX results cached per domain."""
    mx_cache = {}
    out = []
    for row in rows[:limit]:
        email = (row.get("email") or "").strip().lower().lstrip("'")
        dot = row.get("dot_number", "")
        if not email:
            out.append({"dot_number": dot, "email": "", "domain": "", "status": "missing"})
            continue
        if not EMAIL_RE.match(email):
            out.append({"dot_number": dot, "email": email, "domain": "", "status": "bad_syntax"})
            continue
        domain = email.rsplit("@", 1)[1]
        if domain not in mx_cache:
            records = postmaster._doh_query(domain, "MX")
            mx_cache[domain] = ("unknown" if records is None
                                else ("valid_mx" if records else "no_mx"))
        out.append({"dot_number": dot, "email": email, "domain": domain,
                    "status": mx_cache[domain]})
    return out


def main():
    src = sys.argv[1] if len(sys.argv) > 1 and not sys.argv[1].startswith("--") else "prospects.csv"
    limit = 100
    if "--limit" in sys.argv:
        limit = int(sys.argv[sys.argv.index("--limit") + 1])
    if not os.path.isfile(src):
        print(f"no {src} — run the prospector first", file=sys.stderr)
        return 0
    with open(src, newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    results = verify_rows(rows, limit=limit)
    os.makedirs("operations", exist_ok=True)
    out_path = os.path.join("operations", "email_verification.csv")
    with open(out_path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["dot_number", "email", "domain", "status"])
        w.writeheader()
        w.writerows(results)
    counts = {}
    for r in results:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    print(f"verified {len(results)} rows -> {out_path} · " +
          " · ".join(f"{k}: {v}" for k, v in sorted(counts.items())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
