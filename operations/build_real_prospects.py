"""Build a real (non-demo) prospects CSV for the outreach generator.

Why this exists
---------------
`prospects.csv` at the repo root is the FMCSA-prospector output and is currently
100% SAMPLE/demo carriers. `fleetvault.outreach.write_outreach` quarantines any
firm whose name starts with "SAMPLE" into `outreach_sequences.DEMO.csv`, which is
exactly why `operations/outreach_sequences.csv` was header-only with zero rows —
the generator was working correctly, it just had nothing real to work on.

The only real, verified contact data on disk is the delivered-outreach roster in
`fleetvault-brand/bumps/roster.py` (37 fleets, real mailboxes, confirmed
delivered by Gmail message-id). It carries email + truck count + sometimes a
recipient first name, but no city/state, so the timezone the sender gates on
cannot be derived from it alone.

`fleetvault-brand/calls/call-list-2026-07-31.csv` has the missing half: city,
state and the NAMED decision-maker for 49 fleets. This script joins the two on
company name and emits the FMCSA `prospects.csv` schema that
`fleetvault.outreach.build_sequences` already expects, so the existing generator
does all the copy/leak/ROI work unchanged.

Run:  python3 operations/build_real_prospects.py
Out:  operations/prospects_real.csv
"""

from __future__ import annotations

import csv
import importlib.util
import os
import re

ROSTER_PY = "/home/claude/fleetvault-brand/bumps/roster.py"
CALL_LIST = "/home/claude/fleetvault-brand/calls/call-list-2026-07-31.csv"
OUT_CSV = os.path.join(os.path.dirname(os.path.abspath(__file__)), "prospects_real.csv")

# Roster company name -> call-list company name. The two files were written by
# different passes and abbreviate differently; an exact join loses 8 fleets, so
# the aliases are spelled out rather than guessed at with fuzzy matching.
# Keys are already _norm()'d (lowercase, punctuation -> single spaces).
ALIASES = {
    "united transport": "United Transport LLC",
    "direct trucking": "Direct Trucking (Sparcway)",
    "white transportation services": "White Transportation",
    "cal ark": "Cal-Ark International",
    "distribution solutions": "Distribution Solutions (DSI)",
}

# Fleets on the delivered roster that never made the call list, so we have no
# verified city/state for them. Left blank on purpose: outreach.STATE_TIMEZONES
# falls back to Eastern for a blank state, which is a safe send window, and
# inventing a city to fill a column would be fabricated data.
NO_LOCATION = {"walpole", "ficel transport"}

ROLE_PREFIXES = ("info@", "safety@", "dispatch@", "operations@", "sales@",
                 "admin@", "drive@", "garner@")

# Power-unit corrections against the authoritative FMCSA carrier record.
# `roster.py` is a *delivery log* of the July waves — it is deliberately not
# rewritten, because it records what we actually sent. Where the roster's truck
# count disagrees with the carrier's FMCSA filing, FMCSA wins here and the DOT
# number is cited so the figure stays reconstructable (guardrail #5): the email
# says "{trucks} trucks off your FMCSA record", so it had better be that record.
# Keys are _norm()'d roster names.
FMCSA_POWER_UNITS = {
    # Empire Express, USDOT 253615 — FMCSA shows ~153 power units, not the 140
    # carried in the July roster. At $540/truck/mo that is $82,620, not $75,600.
    "empire express": (153, "USDOT 253615"),
}


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def _decision_maker(raw: str) -> str:
    """Pull a clean person name out of the call list's `who_to_ask_for`.

    That column is free text: "Tim Gatlin (owner) / John Phillips (Pres & COO)",
    "(ask for owner)", "M. Ray Walker Jr.", "William 'Bo' Keith". Take the first
    named human and drop parentheticals; return "" when there is no name at all.
    """
    if not raw:
        return ""
    first = raw.split("/")[0]
    first = re.sub(r"\([^)]*\)", "", first)          # strip "(owner)", "(unconfirmed)"
    first = re.sub(r"['\"][^'\"]*['\"]", "", first)  # strip nicknames: 'Bo'
    first = re.sub(r"\s+", " ", first.replace(";", " ")).strip(" ,.")
    if not first or first.lower().startswith("ask for"):
        return ""
    return first


def load_roster():
    spec = importlib.util.spec_from_file_location("fv_roster", ROSTER_PY)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.ROSTER


def load_call_list():
    by_name = {}
    with open(CALL_LIST, newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            by_name[_norm(row["company"])] = row
    return by_name


def main():
    roster = load_roster()
    calls = load_call_list()
    rows, matched = [], 0

    for fleet, email, recipient_name, trucks, _msgid in roster:
        key = _norm(ALIASES.get(_norm(fleet), fleet))
        call = calls.get(key)
        if call:
            matched += 1

        # Greet whoever actually owns the mailbox we are writing to. When the
        # mailbox is a role account (safety@ etc.) nobody owns it, so fall back
        # to the named decision-maker we want the mail forwarded to — the
        # 2026-08-01 diagnosis found half the original sends opened "Hi there",
        # which is the weakest possible cold open.
        officer = recipient_name or (_decision_maker(call["who_to_ask_for"]) if call else "")

        # FMCSA overrides the roster's truck count where the two disagree.
        corrected, dot = FMCSA_POWER_UNITS.get(_norm(fleet), (None, ""))
        if corrected is not None and corrected != trucks:
            print(f"  FMCSA correction   : {fleet} {trucks} -> {corrected} power units ({dot})")
            trucks = corrected

        rows.append({
            "legal_name": fleet,
            "dba_name": "",
            "dot_number": "",          # not on file; sender dedupes on company when blank
            "power_units": trucks,
            "drivers": "",
            "street": "",
            "city": (call["city"] if call and _norm(fleet) not in NO_LOCATION else ""),
            "state": (call["state"] if call and _norm(fleet) not in NO_LOCATION else ""),
            "zip": "",
            "officer_name": officer,
            "phone": (call["phone"] if call else ""),
            "email": email,
        })

    # Biggest fleets first: build_sequences reads top-down and the ramp means the
    # earliest rows are the ones that actually go out on day one.
    rows.sort(key=lambda r: int(r["power_units"]), reverse=True)

    cols = ["legal_name", "dba_name", "dot_number", "power_units", "drivers", "street",
            "city", "state", "zip", "officer_name", "phone", "email"]
    with open(OUT_CSV, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)

    role = sum(1 for r in rows if r["email"].lower().startswith(ROLE_PREFIXES))
    named = len(rows) - role
    print(f"wrote {OUT_CSV}")
    print(f"  fleets            : {len(rows)}")
    print(f"  matched call list : {matched}")
    print(f"  named mailboxes   : {named}")
    print(f"  role mailboxes    : {role}")
    print(f"  with greeting name: {sum(1 for r in rows if r['officer_name'])}")


if __name__ == "__main__":
    main()
