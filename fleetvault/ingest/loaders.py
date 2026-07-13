"""CSV loaders driven by the client's column map, with a hard data-quality gate.

Each canonical feed (settlements / fuel / factoring / eld_dwell) is loaded by:
  1. reading the raw CSV,
  2. renaming the client's columns to canonical names via ``column_maps``,
  3. coercing types (numeric / datetime) row by row,
  4. counting rows that fail parsing or are missing required fields.

If more than ``data_quality.max_fail_pct`` of rows fail — or a required column
is entirely absent — we raise ``DataQualityError`` and print exactly what is
missing. We never silently drop data.
"""

from __future__ import annotations

import glob
import os
from dataclasses import dataclass, field
from typing import Dict, List, Optional

import pandas as pd

from ..config import OPTIONAL_FIELDS, REQUIRED_FIELDS, ClientConfig

NUMERIC_FIELDS = {
    "settlements": ["rate", "loaded_miles", "total_miles", "driver_pay", "detention_billed", "days_to_pay"],
    "fuel": ["gallons", "price"],
    "factoring": ["invoice_amt", "fee", "wire_fees", "days_to_pay"],
    "eld_dwell": [],
}
DATETIME_FIELDS = {
    "settlements": ["date"],
    "fuel": ["date"],
    "factoring": ["date"],
    "eld_dwell": ["arrive", "depart"],
}
BOOL_FIELDS = {"fuel": ["in_network"]}

# Filename patterns we accept for each feed inside a client's raw/ directory.
FEED_GLOBS = {
    "settlements": ["settlements*.csv", "loads*.csv"],
    "fuel": ["fuel*.csv"],
    "factoring": ["factoring*.csv"],
    "eld_dwell": ["eld_dwell*.csv", "eld*.csv", "dwell*.csv"],
}

_TRUE = {"1", "true", "t", "yes", "y", "in", "in_network", "innetwork", "network"}
# A blank is NOT false — it's missing data, and must fail a required field so
# the gate sees it (a blank treated as "out-of-network" would fabricate a leak).
_FALSE = {"0", "false", "f", "no", "n", "out", "out_of_network", "oon"}


class DataQualityError(Exception):
    """Raised when a feed fails the data-quality gate."""


@dataclass
class IngestResult:
    frames: Dict[str, pd.DataFrame] = field(default_factory=dict)
    reports: Dict[str, dict] = field(default_factory=dict)

    def __getitem__(self, key: str) -> pd.DataFrame:
        return self.frames[key]

    def get(self, key: str) -> Optional[pd.DataFrame]:
        return self.frames.get(key)


def _to_bool(val) -> Optional[bool]:
    if isinstance(val, bool):
        return val
    if pd.isna(val):
        return None
    s = str(val).strip().lower()
    if s in _TRUE:
        return True
    if s in _FALSE:
        return False
    return None


def _find_feed_files(cfg: ClientConfig, feed: str) -> List[str]:
    """All CSVs in raw/ that belong to this feed (a client may split exports
    across several monthly files — we load and concatenate all of them)."""
    found: List[str] = []
    for pattern in FEED_GLOBS.get(feed, [f"{feed}*.csv"]):
        found.extend(glob.glob(os.path.join(cfg.raw_dir, pattern)))
    # de-dup while keeping a stable, sorted order
    return sorted(set(found))


def load_feed(cfg: ClientConfig, feed: str, path: Optional[str] = None) -> pd.DataFrame:
    """Load one feed as a canonical DataFrame, enforcing the quality gate."""
    if path is not None:
        paths = [path]
    else:
        paths = _find_feed_files(cfg, feed)
    paths = [p for p in paths if os.path.isfile(p)]
    if not paths:
        raise DataQualityError(
            f"[{feed}] no input file found in {cfg.raw_dir} "
            f"(looked for: {', '.join(FEED_GLOBS.get(feed, [feed + '*.csv']))})."
        )

    frames = [pd.read_csv(p, dtype=str, keep_default_na=False) for p in paths]
    raw = pd.concat(frames, ignore_index=True) if len(frames) > 1 else frames[0]
    path = paths[0] if len(paths) == 1 else f"{len(paths)} files ({os.path.basename(paths[0])} …)"
    n_rows = len(raw)
    colmap = cfg.column_maps.get(feed, {})

    required = REQUIRED_FIELDS[feed]
    optional = OPTIONAL_FIELDS[feed]

    # --- structural check: is every required canonical field mapped & present?
    missing_cols: List[str] = []
    for canon in required:
        src = colmap.get(canon, canon)
        if src not in raw.columns:
            missing_cols.append(f"{canon} (expected source column '{src}')")
    if missing_cols:
        raise DataQualityError(
            f"[{feed}] missing required columns:\n    - "
            + "\n    - ".join(missing_cols)
            + f"\n  Fix the column_maps for '{feed}' in the client config, or add the column to the export."
        )

    # --- rename to canonical names (only the mapped fields we care about) ------
    present_canon: Dict[str, str] = {}
    for canon in list(required) + list(optional):
        src = colmap.get(canon, canon)
        if src in raw.columns:
            present_canon[canon] = src
    df = raw[list(present_canon.values())].copy()
    df.columns = list(present_canon.keys())

    # --- type coercion (track per-row failures) -------------------------------
    row_ok = pd.Series(True, index=df.index)
    fail_reasons: Dict[str, int] = {}

    for col in NUMERIC_FIELDS[feed]:
        if col in df.columns:
            coerced = pd.to_numeric(df[col].replace("", pd.NA), errors="coerce")
            bad = coerced.isna() & (col in required)  # only required numerics count as failures
            if bad.any():
                fail_reasons[col] = int(bad.sum())
            row_ok &= ~bad
            df[col] = coerced

    date_fmt = cfg.date_format
    dayfirst = cfg.dayfirst
    for col in DATETIME_FIELDS[feed]:
        if col in df.columns:
            series = df[col].replace("", pd.NA)
            if date_fmt:
                coerced = pd.to_datetime(series, format=date_fmt, errors="coerce")
                # A single pinned format can't cover feeds that mix date-only and
                # timestamp columns (e.g. ELD arrive/depart). Values the pinned
                # format rejects get one generic retry instead of bricking the run.
                retry = coerced.isna() & series.notna()
                if retry.any():
                    coerced.loc[retry] = pd.to_datetime(
                        series[retry], errors="coerce", dayfirst=dayfirst)
            else:
                # No explicit format: infer, honoring the client's day/month order.
                coerced = pd.to_datetime(series, errors="coerce", dayfirst=dayfirst)
            bad = coerced.isna() & (col in required)
            if bad.any():
                fail_reasons[col] = fail_reasons.get(col, 0) + int(bad.sum())
            row_ok &= ~bad
            df[col] = coerced

    for col in BOOL_FIELDS.get(feed, []):
        if col in df.columns:
            df[col] = df[col].map(_to_bool)
            bad = df[col].isna() & (col in required)
            if bad.any():
                fail_reasons[col] = fail_reasons.get(col, 0) + int(bad.sum())
            row_ok &= ~bad

    # Required TEXT fields (e.g. origin/dest/customer, unit, load_id/stop) aren't
    # type-coerced above, so blank values would otherwise slip through the gate
    # and produce blank lanes/customers or unmatched joins downstream. A blank in
    # any required text field fails the row.
    text_required = required - set(NUMERIC_FIELDS[feed]) - set(DATETIME_FIELDS[feed]) - set(BOOL_FIELDS.get(feed, []))
    for col in text_required:
        if col in df.columns:
            blank = df[col].isna() | (df[col].astype(str).str.strip() == "")
            if blank.any():
                fail_reasons[col] = fail_reasons.get(col, 0) + int(blank.sum())
            row_ok &= ~blank

    n_fail = int((~row_ok).sum())
    fail_pct = (n_fail / n_rows) if n_rows else 0.0

    if fail_pct > cfg.max_fail_pct:
        detail = ", ".join(f"{k}: {v} bad" for k, v in sorted(fail_reasons.items()))
        raise DataQualityError(
            f"[{feed}] data-quality gate FAILED: {n_fail}/{n_rows} rows "
            f"({fail_pct:.1%}) could not be parsed (limit {cfg.max_fail_pct:.1%}).\n"
            f"  Offending fields -> {detail or 'unknown'}.\n"
            f"  Nothing was dropped. Fix the source data or column_maps and re-run."
        )

    # Drop the small residue of bad rows (<= gate) but record that we did.
    clean = df[row_ok].reset_index(drop=True)

    # Boolean columns must leave here with a real boolean dtype. `map(_to_bool)`
    # yields object dtype whenever any value failed to parse, and object-dtype
    # `~series` does Python int invert (-1/-2) instead of logical NOT — which
    # turns downstream boolean masks into KeyErrors. Nullable "boolean" keeps
    # None for optional columns while making ~/fillna behave logically.
    for col in BOOL_FIELDS.get(feed, []):
        if col in clean.columns:
            clean[col] = clean[col].astype("boolean")

    # An empty (or header-only) feed passes the percentage gate vacuously but
    # produces no analysis — stop cleanly here instead of crashing downstream.
    if len(clean) == 0:
        raise DataQualityError(
            f"[{feed}] no usable rows after parsing ({n_rows} row(s) read, {n_fail} unparseable). "
            f"The feed is empty or every row failed. Fix the export or column_maps and re-run."
        )

    report = {
        "feed": feed,
        "path": path,
        "rows_in": n_rows,
        "rows_ok": len(clean),
        "rows_dropped": n_fail,
        "fail_pct": fail_pct,
        "fail_reasons": fail_reasons,
    }
    clean.attrs["quality_report"] = report
    return clean


def ingest_all(cfg: ClientConfig) -> IngestResult:
    """Load all four feeds for a client. Raises on the first gate failure."""
    result = IngestResult()
    for feed in ("settlements", "fuel", "factoring", "eld_dwell"):
        df = load_feed(cfg, feed)
        result.frames[feed] = df
        result.reports[feed] = df.attrs.get("quality_report", {})
    return result
