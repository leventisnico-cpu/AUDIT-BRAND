"""Generate realistic fake fleet data so the whole pipeline runs end-to-end.

Produces four CSVs in a client's ``raw/`` directory:
  settlements.csv, fuel.csv, factoring.csv, eld_dwell.csv

The data is deterministic (fixed seed) and seeded with known leaks:
  * 46 trucks over 90 days, ~3,000 loads
  * 2 lanes that run below breakeven (low rate + heavy deadhead)
  * ~130 loads with unbilled detention (long dock dwell, no detention billed)
  * a blended factoring rate of ~3.4% with recurring wire fees
  * out-of-network fuel spend + 2 high-burn units

The knobs below are tuned so the audit lands near $12k/month of total findings.
"""

from __future__ import annotations

import csv
import os
import random
from datetime import datetime, timedelta

N_TRUCKS = 46
N_DAYS = 90
START = datetime(2026, 3, 1)
SEED = 20260701

# --- customers / brokers (name, avg days-to-pay, rate factor vs lane base) ----
CUSTOMERS = [
    ("Cargill Foods", 24, 1.00),      # fast payer, big share -> direct-bill candidate
    ("Tyson Logistics", 31, 1.00),
    ("Broker ABC", 39, 0.90),         # below-market rates, slow-ish
    ("Broker XYZ", 47, 0.97),         # slow payer
    ("Sysco Regional", 29, 1.01),
    ("PepsiCo Freight", 34, 1.00),
]

# --- lanes -------------------------------------------------------------------
# (origin, dest, rate_per_mile, loaded_ratio, avg_loaded_miles, weekly_loads,
#  customer_weights)  — two lanes at the end are intentional money-losers.
LANES = [
    ("Dallas", "Memphis",       2.58, 0.95, 452, 34, {"Cargill Foods": 3, "Tyson Logistics": 2, "PepsiCo Freight": 1}),
    ("Memphis", "Atlanta",      2.46, 0.93, 384, 30, {"Cargill Foods": 2, "Sysco Regional": 2, "Tyson Logistics": 1}),
    ("Atlanta", "Charlotte",    2.52, 0.94, 245, 24, {"Sysco Regional": 2, "PepsiCo Freight": 2}),
    ("Dallas", "Houston",       2.44, 0.92, 240, 24, {"Tyson Logistics": 2, "Cargill Foods": 1}),
    ("Memphis", "Nashville",    2.55, 0.93, 212, 20, {"Cargill Foods": 2, "PepsiCo Freight": 1}),
    ("Chicago", "Indianapolis", 2.49, 0.91, 184, 18, {"Sysco Regional": 2, "Tyson Logistics": 1}),
    ("Atlanta", "Nashville",    2.47, 0.92, 250, 18, {"PepsiCo Freight": 2, "Cargill Foods": 1}),
    ("Houston", "San Antonio",  2.41, 0.90, 199, 16, {"Tyson Logistics": 2, "Broker XYZ": 1}),
    ("Dallas", "Oklahoma City", 2.43, 0.90, 207, 16, {"Sysco Regional": 1, "PepsiCo Freight": 1}),
    ("Kansas City", "St Louis", 2.50, 0.92, 251, 14, {"Cargill Foods": 1, "Sysco Regional": 1}),
    # ---- losing lanes ----
    ("Atlanta", "Jacksonville", 1.67, 0.80, 346, 18, {"Broker XYZ": 3, "PepsiCo Freight": 1}),   # marginal loss (detention + deadhead)
    ("Houston", "Laredo",       1.80, 0.61, 236, 8,  {"Broker ABC": 4, "Broker XYZ": 1}),        # heavy-loss (deadhead + low rate)
]

DRIVER_PAY_PER_LOADED_MILE = 0.60
MPG = 6.4
FUEL_BASE_PRICE = 4.06

# leak knobs
N_UNBILLED_DETENTION = 119     # loads with long dwell and no detention billed
N_BILLED_DETENTION = 34        # loads with long dwell that WERE billed (control group)
OON_FUEL_FRACTION = 0.030      # fraction of fuel transactions out-of-network
HIGH_BURN_UNITS = ["U07", "U23"]
HIGH_BURN_FACTOR = 1.15        # these units burn 15% more fuel per mile
FACTORING_INVOICE_TARGET = 646000.0   # total invoiced through factoring over the period
FACTORING_BLENDED_RATE = 0.034
FACTORING_WIRE_TOTAL = 1900.0


def _unit(i: int) -> str:
    return f"U{i:02d}"


def _rand_datetime(rng: random.Random) -> datetime:
    day = rng.randint(0, N_DAYS - 1)
    return START + timedelta(days=day)


def generate_sample_data(raw_dir: str, trucks: int = N_TRUCKS) -> dict:
    """Generate the fleet. `trucks` scales the whole operation proportionally
    (load volume, detention counts, factoring volume) so the same seeded leak
    *rates* hold at any fleet size — 46 trucks or 460."""
    os.makedirs(raw_dir, exist_ok=True)
    rng = random.Random(SEED)
    scale = trucks / N_TRUCKS
    units = [_unit(i) for i in range(1, trucks + 1)]
    n_unbilled = max(1, int(round(N_UNBILLED_DETENTION * scale)))
    n_billed = max(1, int(round(N_BILLED_DETENTION * scale)))
    invoice_target = FACTORING_INVOICE_TARGET * scale

    # ---- 1) settlements (loads) --------------------------------------------
    weeks = N_DAYS / 7.0
    loads = []
    load_id = 0
    for (origin, dest, rpm, lratio, avg_loaded, weekly, cust_w) in LANES:
        n_loads = int(round(weekly * scale * weeks))
        cust_names = list(cust_w.keys())
        cust_weights = list(cust_w.values())
        cust_dtp = {c: d for (c, d, _f) in CUSTOMERS}
        cust_factor = {c: f for (c, _d, f) in CUSTOMERS}
        for _ in range(n_loads):
            load_id += 1
            loaded = max(40, int(rng.gauss(avg_loaded, avg_loaded * 0.10)))
            ratio = min(0.99, max(0.45, rng.gauss(lratio, 0.04)))
            total = int(round(loaded / ratio))
            customer = rng.choices(cust_names, weights=cust_weights, k=1)[0]
            eff_rpm = rpm * cust_factor.get(customer, 1.0) * rng.gauss(1.0, 0.03)
            rate = round(loaded * eff_rpm, 2)
            driver_pay = round(loaded * DRIVER_PAY_PER_LOADED_MILE * rng.gauss(1.0, 0.02), 2)
            unit = rng.choice(units)
            date = _rand_datetime(rng)
            loads.append({
                "load_id": f"L{load_id:05d}",
                "date": date.strftime("%Y-%m-%d"),
                "origin": origin,
                "dest": dest,
                "customer": customer,
                "rate": rate,
                "loaded_miles": loaded,
                "total_miles": total,
                "driver_pay": driver_pay,
                "unit": unit,
                "detention_billed": 0.0,
                "days_to_pay": cust_dtp[customer] + rng.randint(-3, 4),
            })

    rng.shuffle(loads)

    # ---- 2) detention: pick loads for long dwell (billed vs unbilled) -------
    # Bias unbilled detention toward the Atlanta–Jacksonville receiver.
    ajax_ids = {l["load_id"] for l in loads if l["origin"] == "Atlanta" and l["dest"] == "Jacksonville"}
    ajax = [l for l in loads if l["load_id"] in ajax_ids]
    others = [l for l in loads if l["load_id"] not in ajax_ids]
    rng.shuffle(others)
    unbilled_loads = ajax[: min(len(ajax), max(1, int(round(40 * scale))))]
    n_from_others = max(0, n_unbilled - len(unbilled_loads))
    unbilled_loads += others[:n_from_others]
    # billed-detention control group: draw from the *unused* remainder of `others`
    remaining = others[n_from_others:]
    rng.shuffle(remaining)
    billed_loads = remaining[:n_billed]

    long_dwell = {}
    for l in unbilled_loads:
        long_dwell[l["load_id"]] = round(rng.uniform(2.7, 4.4), 2)  # billable, but not billed
    for l in billed_loads:
        hrs = round(rng.uniform(2.5, 4.0), 2)
        long_dwell[l["load_id"]] = hrs
        l["detention_billed"] = round((hrs - 2.0) * 50.0, 2)  # they DID invoice it

    # ---- 3) eld_dwell: one delivery stop per load --------------------------
    eld_rows = []
    for l in loads:
        base = datetime.strptime(l["date"], "%Y-%m-%d") + timedelta(hours=rng.randint(7, 15))
        if l["load_id"] in long_dwell:
            dwell = long_dwell[l["load_id"]]
        else:
            dwell = round(rng.uniform(0.3, 1.8), 2)  # normal, under the 2h window
        arrive = base
        depart = base + timedelta(minutes=int(dwell * 60))
        eld_rows.append({
            "load_id": l["load_id"],
            "stop": f"{l['dest']} DC",
            "arrive": arrive.strftime("%Y-%m-%d %H:%M"),
            "depart": depart.strftime("%Y-%m-%d %H:%M"),
        })

    # ---- 4) fuel -----------------------------------------------------------
    total_miles = sum(l["total_miles"] for l in loads)
    unit_miles = {u: 0 for u in units}
    for l in loads:
        unit_miles[l["unit"]] += l["total_miles"]

    fuel_rows = []
    fuel_locations = ["Loves #204", "Pilot #881", "TA #310", "Petro #55", "Independent Fuel Stop", "QT #1123"]
    for u in units:
        miles = unit_miles[u]
        burn_factor = HIGH_BURN_FACTOR if u in HIGH_BURN_UNITS else 1.0
        gallons_needed = miles / MPG * burn_factor
        n_txn = max(1, int(round(gallons_needed / 125)))
        remaining = gallons_needed
        for _ in range(n_txn):
            g = round(min(remaining, max(40, rng.gauss(125, 20))), 1)
            remaining -= g
            if g <= 0:
                continue
            in_net = rng.random() > OON_FUEL_FRACTION
            # out-of-network stations tend to be independents and priced higher
            price = round(FUEL_BASE_PRICE + rng.gauss(0, 0.10) + (0.0 if in_net else 0.18), 3)
            loc = rng.choice(fuel_locations if in_net else ["Independent Fuel Stop", "Roadside Diesel", "Rural Co-op"])
            fuel_rows.append({
                "date": (_rand_datetime(rng)).strftime("%Y-%m-%d"),
                "unit": u,
                "location": loc,
                "gallons": g,
                "price": price,
                "in_network": "Y" if in_net else "N",
            })
        if remaining > 5:
            fuel_rows.append({
                "date": (_rand_datetime(rng)).strftime("%Y-%m-%d"),
                "unit": u, "location": rng.choice(fuel_locations),
                "gallons": round(remaining, 1), "price": round(FUEL_BASE_PRICE + rng.gauss(0, 0.10), 3),
                "in_network": "Y",
            })

    # ---- 5) factoring: invoice-level, blended ~3.4% + wire fees ------------
    # Factor loads across all customers until we reach the invoice target. Real
    # fleets factor even their fast payers for liquidity, which is exactly what
    # the direct-bill recommendation targets — so every customer can appear here.
    factor_pool = list(loads)
    rng.shuffle(factor_pool)
    factoring_rows = []
    invoiced = 0.0
    for l in factor_pool:
        if invoiced >= invoice_target:
            break
        amt = float(l["rate"])
        invoiced += amt
        rate_i = max(0.02, rng.gauss(FACTORING_BLENDED_RATE, 0.003))
        fee = round(amt * rate_i, 2)
        wire = round(rng.uniform(3.0, 6.0), 2)
        factoring_rows.append({
            "date": l["date"],
            "customer": l["customer"],
            "invoice_amt": round(amt, 2),
            "fee": fee,
            "wire_fees": wire,
            "days_to_pay": l["days_to_pay"],
        })
    # normalize wire fees to hit the wire target
    cur_wire = sum(r["wire_fees"] for r in factoring_rows) or 1.0
    wire_scale = (FACTORING_WIRE_TOTAL * scale) / cur_wire
    for r in factoring_rows:
        r["wire_fees"] = round(r["wire_fees"] * wire_scale, 2)

    # ---- write CSVs --------------------------------------------------------
    settle_cols = ["load_id", "unit", "date", "origin", "dest", "customer", "rate",
                   "loaded_miles", "total_miles", "driver_pay", "detention_billed", "days_to_pay"]
    _write_csv(os.path.join(raw_dir, "settlements.csv"), loads, settle_cols)
    _write_csv(os.path.join(raw_dir, "fuel.csv"), fuel_rows,
               ["date", "unit", "location", "gallons", "price", "in_network"])
    _write_csv(os.path.join(raw_dir, "factoring.csv"), factoring_rows,
               ["date", "customer", "invoice_amt", "fee", "wire_fees", "days_to_pay"])
    _write_csv(os.path.join(raw_dir, "eld_dwell.csv"), eld_rows,
               ["load_id", "stop", "arrive", "depart"])

    return {
        "loads": len(loads),
        "fuel_txns": len(fuel_rows),
        "factoring_invoices": len(factoring_rows),
        "factored_invoice_total": round(invoiced, 2),
        "factoring_target_met": invoiced >= invoice_target,
        "eld_stops": len(eld_rows),
        "unbilled_detention_loads": len(unbilled_loads),
        "billed_detention_loads": len(billed_loads),
        "raw_dir": raw_dir,
    }


def _write_csv(path: str, rows, columns) -> None:
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=columns, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow(r)


if __name__ == "__main__":
    import sys
    out = sys.argv[1] if len(sys.argv) > 1 else "clients/sample/raw"
    print(generate_sample_data(out))
