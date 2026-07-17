"""Zero-cost email verification tool (mocked DoH, no network)."""

import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from tools.verify_emails import verify_rows
import fleetvault.postmaster as pm


def test_verify_rows_statuses(monkeypatch):
    monkeypatch.setattr(pm, "_doh_query",
                        lambda name, rtype: (["10 mx.good.com."] if name == "good.com"
                                             else ([] if name == "dead.com" else None)))
    rows = [
        {"dot_number": "1", "email": "ops@good.com"},
        {"dot_number": "2", "email": "x@dead.com"},
        {"dot_number": "3", "email": "not-an-email"},
        {"dot_number": "4", "email": ""},
        {"dot_number": "5", "email": "hq@offline.net"},   # lookup failure
        {"dot_number": "6", "email": "second@good.com"},  # domain cache hit
    ]
    out = verify_rows(rows)
    statuses = {r["dot_number"]: r["status"] for r in out}
    assert statuses == {"1": "valid_mx", "2": "no_mx", "3": "bad_syntax",
                        "4": "missing", "5": "unknown", "6": "valid_mx"}
