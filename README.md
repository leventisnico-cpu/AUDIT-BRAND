# FleetVault Engine

Turn a fleet's raw data exports (settlements, fuel card, factoring, ELD dwell)
into a **Margin Leak Audit** — a client-ready `.docx` + `.pdf` report that
quantifies recoverable margin across four categories: unprofitable lanes,
unbilled detention, factoring fee inefficiency, and fuel leakage.

> Know every mile. Keep every dollar.

The whole pipeline runs end-to-end today on generated sample data:

```bash
pip install -e .
fleetvault run --client sample
```

That produces `clients/sample/output/Margin-Leak-Audit.pdf` (and `.docx`), an
`audit_trail.csv`, and supporting CSVs. The sample fleet (46 trucks, 90 days,
~3,000 loads) surfaces **~$12.6k/month** of recoverable margin.

---

## Install

```bash
python -m pip install -e .          # installs the `fleetvault` CLI
# optional: python -m pip install -r requirements.txt   # pins + test deps
```

Requires Python 3.9+. PDF export uses LibreOffice when available (exact `.docx`
layout) and otherwise falls back to a built-in reportlab renderer, so a PDF is
always produced.

---

## CLI

```bash
fleetvault ingest   --client <name>   # load + validate raw feeds (data-quality gate)
fleetvault analyze  --client <name>   # run the analysis, write audit_trail.csv + CSVs
fleetvault report   --client <name>   # build the .docx + .pdf audit
fleetvault run      --client <name>   # all three, end to end
fleetvault gen-sample --client sample # (re)generate the sample fleet dataset
```

`--client` defaults to `sample`. Add `--no-pdf` to `report`/`run` to skip PDF export.

---

## When a real client's data arrives — the exact commands

1. **Create the client folder** (copy the sample config as a starting point):

   ```bash
   mkdir -p clients/acme/raw clients/acme/output
   cp clients/sample/config.yaml clients/acme/config.yaml
   ```

2. **Drop their exports** into `clients/acme/raw/` as CSVs. Filenames just need
   to start with the feed name:

   ```
   clients/acme/raw/settlements.csv   (or loads*.csv)
   clients/acme/raw/fuel.csv
   clients/acme/raw/factoring.csv
   clients/acme/raw/eld_dwell.csv     (or eld*.csv / dwell*.csv)
   ```

3. **Map their columns** in `clients/acme/config.yaml`. Every schema varies per
   client, so you map new exports here — **no code changes**. Each line is
   `canonical_field: their_column_name`:

   ```yaml
   column_maps:
     settlements:
       rate: linehaul_total      # <- their export calls it "linehaul_total"
       dest: destination_city
       loaded_miles: billable_miles
       # ...
   ```

   Multiple monthly exports for one feed are fine — drop
   `settlements_2026-03.csv`, `settlements_2026-04.csv`, … and they're
   concatenated. If the client's dates are day-first (`DD/MM/YYYY`), set
   `parsing.dayfirst: true` (or pin `parsing.date_format: "%d/%m/%Y"`).

   Then set their **fixed costs** and **benchmarks** in the same file:

   ```yaml
   fixed_costs_monthly:
     insurance: 17000
     truck_payments: 41000
     overhead: 19000
   benchmarks:
     factoring_rate: 0.025             # market rate to compare against
     detention_rate_per_hour: 50.0
     detention_free_hours: 2.0
     fuel_out_of_network_penalty_per_gallon: 0.34
     fuel_burn_threshold_pct: 0.10
   ```

4. **Validate, then run:**

   ```bash
   fleetvault ingest --client acme      # confirms the data-quality gate passes
   fleetvault run    --client acme      # analyze + report
   ```

   The finished audit lands in `clients/acme/output/`.

### Data-quality gate

If more than **5%** of rows in any feed fail to parse — or a required column is
missing entirely — the run **stops** and prints exactly what's wrong (which
field, how many rows). Nothing is silently dropped. Adjust the export or the
`column_maps` and re-run. (Threshold is configurable via `data_quality.max_fail_pct`.)

---

## What gets produced

In `clients/<name>/output/`:

| File | Contents |
|------|----------|
| `Margin-Leak-Audit.pdf` / `.docx` | The client-facing audit report |
| `audit_trail.csv` | **Every** computed figure with its formula + inputs |
| `findings_summary.csv` | The four categories + total, monthly & annual |
| `lane_pnl.csv`, `customer_pnl.csv` | Per-lane / per-customer true P&L |
| `cash_forecast_13wk.csv` | 13-week cash forecast (the working spreadsheet) |
| `customer_payment_behavior.csv` | Days-to-pay + revenue share per customer |
| `unbilled_detention.csv` | Every flagged dock-dwell event and its $ |
| `fuel_unit_burn.csv` | Per-unit fuel burn vs. fleet average |

**Traceability:** open `audit_trail.csv` and you can reconstruct any headline
number by hand from the inputs shown — the total, each lane's loss, the
factoring gap, each detention estimate, each high-burn unit.

---

## How the numbers are computed (`fleetvault/analysis/`)

- **`true_cpm.py`** — allocates fuel and fixed costs per load by total miles
  (incl. deadhead) and adds driver pay; true cost/mile divides by *loaded* miles
  so deadhead correctly inflates it. Yields the fleet all-in breakeven $/mile.
- **`lane_pnl.py`** — groups by lane and by customer; monthly net margin; flags
  lanes running below breakeven. The "unprofitable lanes" figure is the total
  monthly loss on those lanes.
- **`fee_audit.py`** — blended effective factoring rate vs. the config benchmark
  (+ wire/processing fees); out-of-network fuel penalty + units burning >10%
  above fleet average on comparable mileage.
- **`detention.py`** — joins ELD dwell to loads; flags stops over the free
  window with no detention billed; estimates the unbilled $ at the config rate.
- **`cashflow.py`** — days-to-pay by customer; a 13-week cash forecast against
  the fixed-cost calendar; direct-bill candidate among fast payers.

---

## Project layout

```
fleetvault/
  ingest/        column-mapping CSV loaders + data-quality gate
  analysis/      true_cpm, lane_pnl, fee_audit, detention, cashflow
  report/        python-docx builder + PDF export (LibreOffice / reportlab)
  audit_trail.py per-run traceability log
  config.py      client config + path resolution
  pipeline.py    ingest -> analyze -> report orchestration
  cli.py         the `fleetvault` command
sample_data/     realistic seeded fake-fleet generator
clients/<name>/  config.yaml + raw/ + output/  (one folder per client)
tools/           make_reference_template.py — regenerates the reference .docx
tests/           known-output tests on the sample fleet
```

`FleetVault-Margin-Leak-Audit-Template.docx` at the repo root is the reference
template the report replicates (regenerate with
`python tools/make_reference_template.py`). Reports are generated
programmatically, so replacing this file with your own polished Word version is
purely for reference — swap it freely.

---

## FleetVault Command (continuous monitoring)

The audit is a snapshot; **Command** is the always-on layer that re-runs the
engine on each new batch of data and turns it into ongoing signal:

```bash
fleetvault command alerts  --client sample   # ranked, actionable alerts
fleetvault command monday  --client sample   # weekly Monday Margin Report (HTML+CSV)
fleetvault command ledger  --client sample --record            # log findings to the ledger
fleetvault command ledger  --client sample --recovered detention  # mark a category banked
fleetvault doctor                            # one-shot health check: engine → report →
                                             # command → agents → portal → billing → accounts
```

- **Alerts** — lanes below breakeven, loads dispatched under breakeven, unbilled
  detention, factoring drift, high-burn units — as a digest you can email/Slack.
- **Monday Margin Report** — per-lane & per-customer profit with week-over-week
  deltas (snapshot kept between runs), rendered as a branded HTML page + CSV.
- **Recovered Value ledger** — a running record of every dollar *identified* and,
  as the client acts, every dollar *recovered*.

## Billing (Stripe checkout)

The portal has a `/pricing` page and Stripe Checkout, driven entirely by
environment variables — the app runs fine with none set (checkout shows a setup
notice) and goes live the moment you provide them:

```bash
pip install -e ".[billing]"
export STRIPE_SECRET_KEY=sk_test_...
export STRIPE_PRICE_AUDIT=price_...       # one-time $1,500 audit
export STRIPE_PRICE_COMMAND=price_...     # Command subscription
```

## Website & client portal

Two web front-ends live alongside the engine:

- **Marketing site** — `website/index.html`, a self-contained static page
  (deployable to any static host). Open it directly or serve the folder:
  `python -m http.server -d website 8000`.
- **Client portal** — `webapp/`, a FastAPI app over the engine. Upload a
  client's four CSVs (or run the built-in sample) in the browser and get the
  recoverable-margin breakdown plus downloadable PDF/DOCX/audit-trail.

  ```bash
  pip install -e ".[web]"
  uvicorn webapp.app:app --reload      # then open http://127.0.0.1:8000
  ```

  The portal runs the *same* audit engine and data-quality gate as the CLI — bad
  uploads get the "here's exactly what to fix" message, not a wrong number.

## Company, brand & platform

- **Brand kit** — `brand/` holds the logo (`logo.svg`, `logo-dark.svg`) and
  `BRAND.md` (palette, type, voice, logo usage).
- **The Master Plan** — `MASTER_PLAN.md` lays out the mission and staged plan
  (Find it → Keep it → Price it → Automate it).
- **Legal & trust** — `website/legal.html` (Terms, Privacy, Security), plus
  `LICENSE`, `SECURITY.md`, and `CHANGELOG.md`.
- **Developer API** — the portal exposes a JSON API with interactive docs:

  | Endpoint | Purpose |
  |---|---|
  | `GET /api/health` | status + engine version |
  | `POST /api/audit` | run an audit from four uploaded CSVs → JSON (422 on bad data) |
  | `POST /api/audit/sample` | run the sample fleet → JSON |
  | `GET /api/runs/{id}` | fetch a prior run's summary |
  | `GET /docs`, `/openapi.json` | Swagger UI + OpenAPI schema |

  ```bash
  curl -s -X POST http://127.0.0.1:8000/api/audit/sample | jq '.total_monthly, .categories'
  ```

## Tests

```bash
python -m pytest
```

Covers the data-quality gate, column remapping, per-category magnitudes, the
two seeded losing lanes, factoring rate, high-burn unit isolation, audit-trail
traceability, report generation, and the headline **~$12k/month** total.

---

# Also in this repo: fmcsa-prospector

A standalone lead-generation script (separate from the FleetVault engine) that
builds a prospect list of **active, for-hire motor carriers with 20–150 power
units headquartered in the continental US** (AK, HI, PR, and non-US addresses
excluded) from the public FMCSA MCMIS carrier census, deduped by USDOT number.

Requires Python 3.8+ — standard library only, nothing to install.

### Outputs

| File | Contents |
|---|---|
| `prospects.csv` | legal name, DBA name, DOT#, power units, drivers, street, city, state, zip, officer name, phone — sorted by power units, descending |
| `email_finder_upload.csv` | officer full name, company name, best-guess website — ready to upload to Hunter/Apollo/etc. |

### Run it

```bash
python3 fmcsa_prospector.py                          # pull latest census, build lists
python3 fmcsa_prospector.py --file census.csv        # use a local census file
python3 fmcsa_prospector.py --state TX --min-trucks 20 --max-trucks 150
```

Pulls the FMCSA **Motor Carrier Census** dataset from data.transportation.gov
(Socrata `az4n-8mr2`) with server-side filters. `sample_data/sample_census.csv`
is a small synthetic file for a smoke test. See the script's `--help` for all flags.
