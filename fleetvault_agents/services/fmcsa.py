"""FMCSA Motor Carrier Census search, built on the proven fmcsa_prospector.

Reuses its adaptive Socrata queries, layout detection, and business filters
(active, for-hire, continental US) rather than re-implementing them. The
numeric power-units filter is applied client-side in filter_carriers() —
the dataset's power_units column is text, so SoQL-side numeric comparison
is unreliable (the brief's §6.1 note).
"""

from __future__ import annotations

import os
import sys
from typing import List, Optional

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _ROOT not in sys.path:                       # fmcsa_prospector lives at repo root
    sys.path.insert(0, _ROOT)

import fmcsa_prospector as _prospector          # noqa: E402


def _canonical(row: dict) -> dict:
    pick = _prospector.pick
    return {
        "dot_number": pick(row, "dot"),
        "legal_name": pick(row, "legal_name"),
        "dba": pick(row, "dba_name"),
        "officer": pick(row, "officer"),
        "email": pick(row, "email").lower(),
        "phone": pick(row, "phone") or pick(row, "cell_phone"),
        "city": pick(row, "city"),
        "state": pick(row, "state").upper(),
        "power_units": row.get("_power_units") or _prospector.to_int(pick(row, "power_units")) or 0,
        "drivers": _prospector.to_int(pick(row, "drivers")) or 0,
    }


def search_carriers(min_trucks: int = 20, max_trucks: int = 150,
                    state: Optional[str] = None,
                    census_file: Optional[str] = None,
                    require_email: bool = True,
                    limit: Optional[int] = None) -> List[dict]:
    """Active for-hire carriers in the size band, as canonical dicts sorted by
    fleet size desc. `census_file` (or FLEETVAULT_CENSUS_FILE pointing at a
    local CSV) skips the network — anything else downloads the live census."""
    census_file = census_file or os.environ.get("FLEETVAULT_CENSUS_FILE", "").strip() or None
    if census_file and census_file.upper() != "LIVE" and os.path.isfile(census_file):
        rows = _prospector.load_local_file(census_file)
    else:
        rows = _prospector.normalize_soda_rows(
            _prospector.download_census(min_trucks, max_trucks, state))
    carriers = _prospector.filter_carriers(rows, min_trucks, max_trucks, state)
    out = []
    for row in carriers:
        c = _canonical(row)
        if not c["dot_number"]:
            continue
        if require_email and "@" not in c["email"]:
            continue
        out.append(c)
        if limit and len(out) >= limit:
            break
    return out
