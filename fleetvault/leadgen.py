"""Top-of-funnel lead engine.

Two jobs:

1. ``estimate()`` - a 60-second margin-leak estimate driven by four numbers a
   fleet owner knows without opening his TMS. This is what a cold visitor from
   an ad can actually complete. The full ``/audit`` flow needs four CSV exports;
   nobody does that on a first visit.

2. ``LeadStore`` - persist the resulting name/email/company so the estimate
   produces a *lead* instead of a page view.

Calibration (guardrail #5 - traceable or it doesn't count)
----------------------------------------------------------
The coefficients below are set so that the DEFAULT inputs on a 240-truck fleet
reproduce the FleetVault reference model: ~$129.5k/month recoverable, i.e.
**$540 per truck per month** - the same per-truck figure used in
``calls/call-list-2026-07-31.csv``. Nothing here is a measurement of any real
fleet, and every line item is shown to the visitor with its own arithmetic.
"""

from __future__ import annotations

import csv
import json
import os
import re
import sqlite3
import time
from typing import Optional

# --- model constants ---------------------------------------------------------
# Conservative market detention rate. Published carrier detention tariffs run
# $50-100/hr after a 2-hour free window; we model the bottom of that range.
DETENTION_RATE_PER_HOUR = 50.0

# Dry-van tractor averages ~102k loaded+empty miles/year => 8,500/month.
MILES_PER_TRUCK_MONTH = 8_500.0

WEEKS_PER_MONTH = 4.33

# Share of monthly linehaul revenue lost to each non-detention category.
ACCESSORIAL_PCT = 0.0060   # waived / never-invoiced accessorials
LANE_PCT = 0.0080          # loads that lose money once true cost/mile is loaded
FUEL_FEE_PCT = 0.0035      # fuel-surcharge drift + factoring/fee creep

# Defaults shown in the form.
DEFAULT_DETENTION_HRS = 1.5   # hours/truck/week PAST the free window
DEFAULT_BILLED_PCT = 30.0     # % of those hours that actually reach an invoice
DEFAULT_RATE_PER_MILE = 2.10

# 5x Pledge floor (guardrail #4).
PLEDGE_FLOOR_MONTHLY = 50_000.0

MIN_TRUCKS, MAX_TRUCKS = 1, 10_000


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


def estimate(trucks: int,
             detention_hrs_per_truck_week: float = DEFAULT_DETENTION_HRS,
             pct_detention_billed: float = DEFAULT_BILLED_PCT,
             rate_per_mile: float = DEFAULT_RATE_PER_MILE) -> dict:
    """Return a per-category monthly margin-leak estimate.

    Every category carries a human-readable ``how`` string so the visitor (and
    Nico on a phone call) can reconstruct the number by hand.
    """
    trucks = int(_clamp(trucks, MIN_TRUCKS, MAX_TRUCKS))
    hrs = _clamp(float(detention_hrs_per_truck_week), 0.0, 40.0)
    billed = _clamp(float(pct_detention_billed), 0.0, 100.0) / 100.0
    rpm = _clamp(float(rate_per_mile), 0.50, 12.0)

    revenue = trucks * MILES_PER_TRUCK_MONTH * rpm

    unbilled_hours = trucks * hrs * (1.0 - billed) * WEEKS_PER_MONTH
    detention = unbilled_hours * DETENTION_RATE_PER_HOUR

    accessorials = revenue * ACCESSORIAL_PCT
    lanes = revenue * LANE_PCT
    fuel_fee = revenue * FUEL_FEE_PCT

    cats = [
        {"key": "detention", "label": "Detention you sat for but never invoiced",
         "monthly": detention,
         "how": (f"{trucks:,} trucks x {hrs:g} hrs/week past the free window x "
                 f"{100 - billed * 100:g}% never invoiced x {WEEKS_PER_MONTH} weeks "
                 f"x ${DETENTION_RATE_PER_HOUR:.0f}/hr "
                 f"= {unbilled_hours:,.0f} unbilled hours a month"),
         "recoverability": "High - this is billing, not operations"},
        {"key": "lanes", "label": "Lanes that lose money once true cost/mile is loaded",
         "monthly": lanes,
         "how": (f"{LANE_PCT * 100:g}% of ${revenue:,.0f} monthly linehaul revenue - "
                 f"the share typically running below breakeven after fuel, driver pay, "
                 f"deadhead and allocated fixed cost"),
         "recoverability": "Medium - requires repricing or dropping the lane"},
        {"key": "accessorials", "label": "Accessorials waived or never billed",
         "monthly": accessorials,
         "how": (f"{ACCESSORIAL_PCT * 100:g}% of ${revenue:,.0f} monthly linehaul revenue - "
                 f"layovers, TONU, lumper and stop-off charges absorbed at the desk"),
         "recoverability": "High - this is billing, not operations"},
        {"key": "fuel_fee", "label": "Fuel-surcharge drift and fee creep",
         "monthly": fuel_fee,
         "how": (f"{FUEL_FEE_PCT * 100:g}% of ${revenue:,.0f} monthly linehaul revenue - "
                 f"FSC tables lagging the index, plus factoring and quick-pay drift"),
         "recoverability": "Medium - contract and table maintenance"},
    ]

    total = sum(c["monthly"] for c in cats)
    return {
        "trucks": trucks,
        "detention_hrs_per_truck_week": hrs,
        "pct_detention_billed": billed * 100.0,
        "rate_per_mile": rpm,
        "monthly_revenue": revenue,
        "categories": cats,
        "total_monthly": total,
        "total_annual": total * 12.0,
        "per_truck_monthly": total / trucks if trucks else 0.0,
        # Guardrail #4: the 5x Pledge is only offered at or above the floor.
        "pledge_eligible": total >= PLEDGE_FLOOR_MONTHLY,
        "audit_fee": 1500.0,
        "audit_multiple": (total / 1500.0) if total else 0.0,
    }


# --- lead persistence --------------------------------------------------------

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s.]+\.[^@\s]+$")

# Free/consumer domains are fine to accept but worth flagging - a fleet owner on
# gmail is common, a fleet owner on a company domain is easier to verify.
_FREE_DOMAINS = {"gmail.com", "yahoo.com", "hotmail.com", "outlook.com",
                 "aol.com", "icloud.com", "live.com", "msn.com", "comcast.net"}


def valid_email(email: str) -> bool:
    return bool(_EMAIL_RE.match((email or "").strip()))


def default_leads_path() -> str:
    return os.environ.get(
        "FLEETVAULT_LEADS_DB",
        os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                     "webapp", "leads.db"))


class LeadStore:
    """SQLite-backed lead capture. Mirrors the AccountStore pattern."""

    def __init__(self, path: Optional[str] = None):
        self.path = path or default_leads_path()
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with self._conn() as c:
            c.execute("""CREATE TABLE IF NOT EXISTS leads (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at REAL NOT NULL,
                email TEXT NOT NULL,
                name TEXT,
                company TEXT,
                phone TEXT,
                trucks INTEGER,
                est_monthly REAL,
                pledge_eligible INTEGER,
                source TEXT,
                inputs TEXT
            )""")
            c.execute("CREATE INDEX IF NOT EXISTS leads_email ON leads(email)")
            c.execute("CREATE INDEX IF NOT EXISTS leads_created ON leads(created_at)")

    def _conn(self):
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        return conn

    def add(self, email: str, *, name: str = "", company: str = "", phone: str = "",
            est: Optional[dict] = None, source: str = "estimate") -> dict:
        if not valid_email(email):
            raise ValueError("invalid email")
        est = est or {}
        row = {
            "created_at": time.time(),
            "email": email.strip().lower(),
            "name": (name or "").strip(),
            "company": (company or "").strip(),
            "phone": (phone or "").strip(),
            "trucks": int(est.get("trucks") or 0),
            "est_monthly": float(est.get("total_monthly") or 0.0),
            "pledge_eligible": 1 if est.get("pledge_eligible") else 0,
            "source": source,
            "inputs": json.dumps({k: est.get(k) for k in (
                "detention_hrs_per_truck_week", "pct_detention_billed",
                "rate_per_mile", "monthly_revenue")}),
        }
        with self._conn() as c:
            cur = c.execute(
                """INSERT INTO leads (created_at,email,name,company,phone,trucks,
                   est_monthly,pledge_eligible,source,inputs)
                   VALUES (:created_at,:email,:name,:company,:phone,:trucks,
                   :est_monthly,:pledge_eligible,:source,:inputs)""", row)
            row["id"] = cur.lastrowid
        return row

    def all_leads(self, limit: int = 500) -> list:
        with self._conn() as c:
            return [dict(r) for r in c.execute(
                "SELECT * FROM leads ORDER BY created_at DESC LIMIT ?", (limit,))]

    def counts(self) -> dict:
        with self._conn() as c:
            total = c.execute("SELECT COUNT(*) FROM leads").fetchone()[0]
            qualified = c.execute(
                "SELECT COUNT(*) FROM leads WHERE pledge_eligible=1").fetchone()[0]
            pipeline = c.execute(
                "SELECT COALESCE(SUM(est_monthly),0) FROM leads").fetchone()[0]
            day = c.execute("SELECT COUNT(*) FROM leads WHERE created_at > ?",
                            (time.time() - 86400,)).fetchone()[0]
        return {"total": total, "qualified": qualified,
                "est_pipeline_monthly": pipeline, "last_24h": day}

    def export_csv(self, path: str) -> str:
        rows = self.all_leads(limit=100_000)
        cols = ["id", "created_at", "email", "name", "company", "phone", "trucks",
                "est_monthly", "pledge_eligible", "source", "inputs"]
        with open(path, "w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=cols)
            w.writeheader()
            for r in rows:
                w.writerow({k: r.get(k) for k in cols})
        return path
