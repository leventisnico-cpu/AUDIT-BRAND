#!/usr/bin/env python3
"""fmcsa-prospector: build a prospect list of mid-size for-hire motor carriers
from the public FMCSA MCMIS census data.

Data source (no login required):
  FMCSA "Motor Carrier Census Information" mirrored on data.transportation.gov
  (Socrata dataset az4n-8mr2). The script pulls it via the SODA API with
  server-side filters so it only downloads the rows it needs.

If the download fails (URL changed, network blocked, dataset moved), the
script prints instructions for getting the census file manually and you can
re-run with --file pointing at a local CSV copy. Both the SAFER "Company
Census File" layout and the full MCMIS census layout are recognized.

Outputs:
  prospects.csv            - full prospect list, sorted by power units desc
  email_finder_upload.csv  - officer name + company + best-guess website,
                             formatted for email-finder tools

Usage:
  python3 fmcsa_prospector.py                      # download + filter
  python3 fmcsa_prospector.py --state TX           # only Texas carriers
  python3 fmcsa_prospector.py --min-trucks 30 --max-trucks 100
  python3 fmcsa_prospector.py --file census.csv    # use a local census CSV
"""

import argparse
import csv
import io
import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter

SODA_BASE = "https://data.transportation.gov/resource/az4n-8mr2.json"
SODA_METADATA_URL = "https://data.transportation.gov/api/views/az4n-8mr2.json"
SODA_PAGE_SIZE = 50000
DOWNLOAD_TIMEOUT = 120

# Lower-48 + DC ("continental US" for prospecting purposes)
CONTINENTAL_STATES = {
    "AL", "AZ", "AR", "CA", "CO", "CT", "DC", "DE", "FL", "GA", "IA", "ID",
    "IL", "IN", "KS", "KY", "LA", "MA", "MD", "ME", "MI", "MN", "MO", "MS",
    "MT", "NC", "ND", "NE", "NH", "NJ", "NM", "NV", "NY", "OH", "OK", "OR",
    "PA", "RI", "SC", "SD", "TN", "TX", "UT", "VA", "VT", "WA", "WI", "WV",
    "WY",
}

# Free/ISP mail providers whose domains are useless as a company website guess
FREE_MAIL_DOMAINS = {
    "gmail.com", "yahoo.com", "hotmail.com", "outlook.com", "aol.com",
    "msn.com", "live.com", "icloud.com", "me.com", "comcast.net", "att.net",
    "verizon.net", "sbcglobal.net", "bellsouth.net", "cox.net", "charter.net",
    "earthlink.net", "juno.com", "netzero.net", "ymail.com", "mail.com",
    "protonmail.com", "gmx.com", "frontier.com", "windstream.net", "aim.com",
    "roadrunner.com", "rocketmail.com", "centurylink.net", "hughes.net",
}

# Column-name candidates per logical field. Handles the Socrata dataset,
# the SAFER Company Census File, and the full MCMIS census extract, all of
# which use slightly different headers.
COLUMN_CANDIDATES = {
    "dot": ["dot_number", "census_num", "usdot_number", "usdot", "dot_num"],
    "legal_name": ["legal_name"],
    "dba_name": ["dba_name"],
    "power_units": ["nbr_power_unit", "power_units", "tot_pwr",
                    "total_power_units", "nbr_power_units"],
    "drivers": ["driver_total", "total_drivers", "tot_drs", "drivers"],
    "street": ["phy_street", "phy_str", "physical_street", "phy_street_address"],
    "city": ["phy_city"],
    "state": ["phy_state", "phy_st"],
    "zip": ["phy_zip", "phy_zip_code", "phy_zipcode"],
    "country": ["phy_country", "phy_natn", "phy_cntry", "phy_nationality"],
    "officer": ["company_officer_1", "co_officer_1", "company_officer1",
                "officer_name", "principal_name"],
    "officer_2": ["company_officer_2", "co_officer_2", "company_officer2"],
    "phone": ["telephone", "phone", "tel_num", "business_phone"],
    "cell_phone": ["cell_phone", "cellphone"],
    "email": ["email_address", "email"],
    "status": ["status_code", "carrier_status", "act_stat", "status", "crrsts"],
    "auth_for_hire": ["auth_for_hire", "authorized_for_hire"],
    "exempt_for_hire": ["exempt_for_hire"],
    "private_only": ["private_only", "private_property", "priv_only"],
}

TRUTHY_FLAGS = {"X", "Y", "1", "T", "A", "TRUE", "YES"}

MANUAL_DOWNLOAD_INSTRUCTIONS = """
================================================================================
COULD NOT DOWNLOAD THE FMCSA CENSUS DATA AUTOMATICALLY.

Get the census file manually from one of these public sources, then re-run
this script with:  python3 fmcsa_prospector.py --file <path-to-census.csv>

  1. data.transportation.gov (recommended, no login):
     https://data.transportation.gov/Trucking-and-Motorcoaches/Motor-Carrier-Census-Information/az4n-8mr2
     Click "Export" -> "CSV". (~1 GB, all US carriers)

  2. FMCSA SAFER Company Census File:
     https://ai.fmcsa.dot.gov/SMS/Tools/Downloads.aspx
     Look for the "Motor Carrier Census" / "Company Census" file (monthly).

  3. FMCSA Data Dissemination Program (full MCMIS extract, includes
     company officer names):
     https://ask.fmcsa.dot.gov -> search "MCMIS census file"

The script accepts any of those layouts via --file.
================================================================================
"""


def pick(row, field):
    """Return the value for a logical field from a normalized (lowercase-key) row."""
    for candidate in COLUMN_CANDIDATES[field]:
        value = row.get(candidate)
        if value is not None and str(value).strip():
            return str(value).strip()
    return ""


def to_int(value):
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def is_flag_set(value):
    return value.strip().upper() in TRUTHY_FLAGS


def _get_json(url):
    """GET a JSON URL; on an HTTP error, surface the response body (Socrata
    returns the actual SoQL problem — 'No such column ...' — in the body)."""
    request = urllib.request.Request(url, headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=DOWNLOAD_TIMEOUT) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        try:
            detail = error.read().decode("utf-8", "replace")[:400]
        except Exception:
            detail = ""
        raise urllib.error.HTTPError(
            url, error.code, f"{error.reason} — {detail}".strip(" —"),
            error.headers, None)


def fetch_dataset_columns():
    """Return {field_name: socrata_type} for the census dataset."""
    meta = _get_json(SODA_METADATA_URL)
    return {
        (col.get("fieldName") or "").lower(): (col.get("dataTypeName") or "")
        for col in meta.get("columns", [])
        if col.get("fieldName")
    }


def _first_present(logical, columns):
    """First column-name candidate for a logical field that the dataset has."""
    for candidate in COLUMN_CANDIDATES[logical]:
        if candidate in columns:
            return candidate
    return None


def build_query_variants(min_trucks, max_trucks, state, columns):
    """Candidate ($where, $order) pairs, most-specific first.

    filter_carriers() re-applies every filter client-side, so the server-side
    $where only needs to shrink the download — a simpler variant that succeeds
    beats a precise one the API rejects with a 400.
    """
    variants = []

    def power_expr(name, cast):
        expr = f"{name}::number" if cast else name
        return f"{expr} >= {min_trucks} AND {expr} <= {max_trucks}"

    if columns:
        pu = _first_present("power_units", columns)
        if pu:
            cast = columns.get(pu) != "number"
            where = power_expr(pu, cast)
            country = _first_present("country", columns)
            if country:
                where += f" AND upper({country}) in ('US', 'USA')"
            st = _first_present("state", columns)
            if state and st:
                where += f" AND upper({st}) = '{state}'"
            dot = _first_present("dot", columns)
            variants.append((where, dot or ":id"))
            # Same filter without the country/state extras, stable :id order
            variants.append((power_expr(pu, cast), ":id"))

    # Metadata-free fallbacks: the classic layout, raw then ::number-cast
    for cast in (False, True):
        where = power_expr("nbr_power_unit", cast) + " AND phy_country in ('US', 'USA')"
        if state:
            where += f" AND upper(phy_state) = '{state}'"
        variants.append((where, "dot_number"))
        variants.append((power_expr("nbr_power_unit", cast), ":id"))

    seen, unique = set(), []
    for v in variants:
        if v not in seen:
            seen.add(v)
            unique.append(v)
    return unique


def _download_pages(where, order):
    rows = []
    offset = 0
    while True:
        params = urllib.parse.urlencode({
            "$where": where,
            "$limit": SODA_PAGE_SIZE,
            "$offset": offset,
            "$order": order,
        })
        page = _get_json(f"{SODA_BASE}?{params}")
        rows.extend(page)
        print(f"  downloaded {len(rows):,} rows...", file=sys.stderr)
        if len(page) < SODA_PAGE_SIZE:
            break
        offset += SODA_PAGE_SIZE
    return rows


def download_census(min_trucks, max_trucks, state):
    """Pull filtered rows from the Socrata SODA API. Returns a list of dicts.

    The dataset's column names/types have shifted over time, so the query is
    built from the live dataset metadata (numeric filters cast with ::number
    when the column is typed text). If a query variant is rejected with a 400,
    the next simpler variant is tried before giving up.
    """
    try:
        columns = fetch_dataset_columns()
        print(f"  dataset metadata: {len(columns)} columns", file=sys.stderr)
    except Exception as error:
        print(f"  metadata fetch failed ({error}); using default queries",
              file=sys.stderr)
        columns = {}

    last_error = None
    for where, order in build_query_variants(min_trucks, max_trucks, state, columns):
        try:
            return _download_pages(where, order)
        except urllib.error.HTTPError as error:
            if error.code != 400:
                raise
            print(f"  query rejected (400): {error.reason}\n"
                  f"    $where={where}  $order={order}\n"
                  f"  trying a simpler query...", file=sys.stderr)
            last_error = error
    raise last_error if last_error else RuntimeError("no query variants built")


def load_local_file(path):
    """Load a local census CSV (any recognized layout) into a list of dicts."""
    with open(path, "r", encoding="utf-8-sig", errors="replace", newline="") as handle:
        # Sniff the delimiter: census extracts ship as CSV or pipe/tab-delimited
        sample = handle.read(65536)
        handle.seek(0)
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",|\t")
        except csv.Error:
            dialect = csv.excel
        reader = csv.DictReader(handle, dialect=dialect)
        return [
            {(key or "").strip().lower(): value for key, value in row.items()}
            for row in reader
        ]


def normalize_soda_rows(rows):
    return [{key.lower(): value for key, value in row.items()} for row in rows]


def filter_carriers(rows, min_trucks, max_trucks, state):
    """Apply all business filters and dedupe by DOT number."""
    available = set()
    for row in rows:
        available.update(row.keys())
    has_status = any(c in available for c in COLUMN_CANDIDATES["status"])
    has_for_hire = any(
        c in available
        for c in COLUMN_CANDIDATES["auth_for_hire"] + COLUMN_CANDIDATES["exempt_for_hire"]
    )
    if not has_status:
        print("NOTE: no carrier-status column in this file; assuming the source "
              "contains active carriers only (true for the monthly census file).",
              file=sys.stderr)
    if not has_for_hire:
        print("NOTE: no for-hire authority columns in this file; for-hire "
              "filtering skipped (use the full MCMIS extract to enable it).",
              file=sys.stderr)

    best_by_dot = {}
    for row in rows:
        dot = pick(row, "dot")
        if not dot:
            continue
        power_units = to_int(pick(row, "power_units"))
        if power_units is None or not (min_trucks <= power_units <= max_trucks):
            continue
        row_state = pick(row, "state").upper()
        if state:
            if row_state != state:
                continue
        elif row_state not in CONTINENTAL_STATES:
            continue
        country = pick(row, "country").upper()
        if country and country not in ("US", "USA"):
            continue
        if has_status:
            status = pick(row, "status").upper()
            if status and status not in ("A", "ACTIVE"):
                continue
        if has_for_hire:
            for_hire = (is_flag_set(pick(row, "auth_for_hire"))
                        or is_flag_set(pick(row, "exempt_for_hire")))
            if not for_hire:
                continue
        existing = best_by_dot.get(dot)
        if existing is None or power_units > existing["_power_units"]:
            row["_power_units"] = power_units
            best_by_dot[dot] = row
    carriers = list(best_by_dot.values())
    carriers.sort(key=lambda r: r["_power_units"], reverse=True)
    return carriers


def guess_website(row):
    """Best-guess company website from the carrier's email domain."""
    email = pick(row, "email")
    if "@" not in email:
        return ""
    domain = email.rsplit("@", 1)[1].strip().lower().rstrip(".")
    if not domain or "." not in domain or domain in FREE_MAIL_DOMAINS:
        return ""
    return domain


def defuse_csv(value):
    """Prefix ' to values starting with = + - @ so carrier-self-reported fields
    (legal_name etc.) can't execute as formulas when opened in Excel/Sheets."""
    s = str(value)
    return "'" + s if s[:1] in ("=", "+", "-", "@") else value


def write_outputs(carriers, prospects_path, email_finder_path):
    with open(prospects_path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["legal_name", "dba_name", "dot_number", "power_units",
                         "drivers", "street", "city", "state", "zip",
                         "officer_name", "phone", "email"])
        for row in carriers:
            writer.writerow([
                defuse_csv(pick(row, "legal_name")),
                defuse_csv(pick(row, "dba_name")),
                pick(row, "dot"),
                row["_power_units"],
                pick(row, "drivers"),
                defuse_csv(pick(row, "street")),
                defuse_csv(pick(row, "city")),
                pick(row, "state").upper(),
                pick(row, "zip"),
                defuse_csv(pick(row, "officer")),
                defuse_csv(pick(row, "phone") or pick(row, "cell_phone")),
                defuse_csv(pick(row, "email").lower()),
            ])

    with open(email_finder_path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["full_name", "company_name", "website"])
        for row in carriers:
            officer = pick(row, "officer")
            if not officer:
                continue
            company = pick(row, "dba_name") or pick(row, "legal_name")
            writer.writerow([defuse_csv(officer.title()), defuse_csv(company.title()),
                             defuse_csv(guess_website(row))])


def print_summary(carriers):
    print()
    print("=" * 52)
    print("SUMMARY")
    print("=" * 52)
    print(f"Total carriers found: {len(carriers):,}")
    if not carriers:
        return
    by_state = Counter(pick(row, "state").upper() for row in carriers)
    print()
    print("Top 10 states:")
    for state, count in by_state.most_common(10):
        bar = "#" * max(1, round(count * 40 / by_state.most_common(1)[0][1]))
        print(f"  {state:2}  {count:>7,}  {bar}")
    power_units = [row["_power_units"] for row in carriers]
    print()
    print(f"Power units: min {min(power_units)}, max {max(power_units)}, "
          f"total {sum(power_units):,}")
    with_officer = sum(1 for row in carriers if pick(row, "officer"))
    print(f"Carriers with an officer name: {with_officer:,}")


def main():
    parser = argparse.ArgumentParser(
        description="Build a prospect list of for-hire motor carriers from "
                    "the public FMCSA census data.")
    parser.add_argument("--state", help="filter to one state, e.g. TX")
    parser.add_argument("--min-trucks", type=int, default=20,
                        help="minimum power units (default 20)")
    parser.add_argument("--max-trucks", type=int, default=150,
                        help="maximum power units (default 150)")
    parser.add_argument("--file", help="path to a local census CSV (skips download)")
    parser.add_argument("--output", default="prospects.csv",
                        help="prospect list output path (default prospects.csv)")
    parser.add_argument("--email-finder-output", default="email_finder_upload.csv",
                        help="email-finder upload output path "
                             "(default email_finder_upload.csv)")
    args = parser.parse_args()

    state = args.state.upper() if args.state else None
    if state and state not in CONTINENTAL_STATES:
        parser.error(f"--state {state} is not a continental-US state")
    if args.min_trucks > args.max_trucks:
        parser.error("--min-trucks cannot exceed --max-trucks")

    if args.file:
        print(f"Loading local census file: {args.file}", file=sys.stderr)
        rows = load_local_file(args.file)
    else:
        print("Downloading FMCSA motor carrier census "
              "(data.transportation.gov, dataset az4n-8mr2)...", file=sys.stderr)
        try:
            rows = normalize_soda_rows(
                download_census(args.min_trucks, args.max_trucks, state))
        except (urllib.error.URLError, urllib.error.HTTPError, OSError,
                json.JSONDecodeError) as error:
            print(f"\nDownload failed: {error}", file=sys.stderr)
            print(MANUAL_DOWNLOAD_INSTRUCTIONS, file=sys.stderr)
            sys.exit(1)

    print(f"Loaded {len(rows):,} raw census rows.", file=sys.stderr)
    carriers = filter_carriers(rows, args.min_trucks, args.max_trucks, state)
    write_outputs(carriers, args.output, args.email_finder_output)
    print(f"\nWrote {len(carriers):,} prospects to {args.output}")
    print(f"Wrote email-finder upload to {args.email_finder_output}")
    print_summary(carriers)


if __name__ == "__main__":
    main()
