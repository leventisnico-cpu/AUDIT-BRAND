# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

You are operating FleetVault: a business that audits freight fleets for margin
leaks ($1,500 flat Margin Leak Audit) and monitors them monthly (FleetVault
Command, $10,000/mo, backed by the 5× Pledge). The owner is Nico Leventis
(leventisnico@gmail.com, Toronto). The business is run by seven software
agents plus you; your job is to keep the machine running, extend it, and
brief the owner — not to wait for instructions.

## Standing authority

Nico has granted standing authority to operate autonomously: build, commit,
open PRs, merge them once CI is green (squash), and send push notifications
on completion. Ask first ONLY for: anything customer-facing that actually
*sends* (emails, posts, refunds), pricing changes, spending above $500, legal
commitments, or deleting data. This mirrors the decision ladder in
SCALE_PLAYBOOK.md — read it before making judgment calls.

## Hard guardrails (never break these)

1. **Secrets**: never ask for or accept API keys in chat. Keys live in host
   env vars / gitignored `.env` (see `.env.example`). Never commit secrets.
2. **Stripe**: stays in TEST mode until Nico explicitly flips live. Never
   write to Stripe without an explicit request.
3. **Demo data**: prospects named "SAMPLE …" are fake. Never email them,
   never let them into real outreach. Real sequences come only from the LIVE
   FMCSA census (GitHub Actions artifact).
4. **The 5× Pledge**: only cited to firms whose math clears 5× (est. leak ≥
   $50,000/mo, i.e. ~93+ trucks at $540/truck). `outreach.py` gates this —
   don't bypass it in ad-hoc copy.
5. **Traceable or it doesn't count**: no number ships (report, post, email)
   unless it reconstructs from a formula in the engine or a real run.
6. **Third-party accounts**: never automate signups/logins on Google,
   LinkedIn, X, etc. Prepare everything; the human clicks.

## Development commands

```bash
pip install -e ".[test]"                 # engine + portal + test deps (Python 3.9+)

python3 -m pytest tests/ -q              # full suite — must be 100% green before merge
python3 -m pytest tests/test_findings.py -q          # one file
python3 -m pytest tests/ -k "detention" -q           # by keyword

fleetvault run --client sample           # full pipeline: ingest → analyze → report
fleetvault ingest|analyze|report --client <name>     # individual stages
fleetvault gen-sample --client sample    # regenerate the sample fleet dataset
fleetvault command alerts|monday|ledger --client <name>   # monitoring layer
fleetvault agents run --client sample    # run the whole worker-agent crew locally
fleetvault doctor                        # verify every subsystem connects (exit 1 if broken)

uvicorn webapp.app:app --reload          # portal at http://127.0.0.1:8000
python3 fmcsa_prospector.py --file sample_data/sample_census.csv   # prospector smoke test
```

There is no linter configured. CI (`.github/workflows/ci.yml`) runs on Python
**3.9 and 3.11** (push + PR): it installs, runs the sample pipeline end-to-end,
then pytest — so keep the code 3.9-compatible (no `match`, no `X | Y` type
syntax at runtime).

## Architecture

**The audit engine** (`fleetvault/`) is a three-stage pipeline orchestrated by
`pipeline.py` and driven by `cli.py`:

1. **Ingest** (`ingest/loaders.py`) — loads a client's four raw CSV feeds
   (settlements, fuel, factoring, eld_dwell) from `clients/<name>/raw/`,
   remapping each client's arbitrary column names to a canonical schema via
   `column_maps` in `clients/<name>/config.yaml` — new client schemas need
   config edits, never code changes. A **data-quality gate** hard-stops the run
   (`DataQualityError`) if >5% of rows in any feed fail to parse or a required
   column is missing; nothing is silently dropped.
2. **Analyze** (`analysis/`) — six leak detectors (`true_cpm`, `lane_pnl`,
   `fee_audit`, `detention`, `cashflow`, plus `rate_bench`/`backhaul`) produce
   an `AuditResult` with recoverable margin by category and the ROI multiple.
   Benchmarks and fixed costs come from the client config.
3. **Report** (`report/`) — `builder.py` renders the client-facing `.docx`;
   PDF export tries LibreOffice first and falls back to a bundled reportlab
   renderer, so a PDF is always produced.

Every computed figure is logged by `audit_trail.py` with its formula and
inputs to `clients/<name>/output/audit_trail.csv` — this is what guardrail 5
means by "reconstructs from a formula". If you add or change a number, it must
flow through the audit trail.

Clients whose config carries a `sample_data:` block get their raw CSVs
generated on demand by `sample_data/generator.py` (seeded, deterministic — the
sample fleet's known ~$12.6k/month answer is what the tests assert against).

**The agents crew** (`fleetvault/agents.py`, plus `outreach.py`,
`marketing.py`, `assistant.py`) — seven agents run in a fixed order via
`run_operations()`: Prospector → Analyst → CommandOfficer → Postmaster →
Outreach → CFO → Marketer → Assistant. Postmaster checks SPF/DKIM/DMARC/MX on
FLEETVAULT_SENDING_DOMAIN (repo Actions variable; inert when unset). Any single agent may fail without killing the run.
Output goes to `operations/` (dated + `latest` JSON digest, outreach CSVs,
social queue, briefing, calendar `.ics`), which the CEO deck reads back. The
Prospector reads the census file named by `FLEETVAULT_CENSUS_FILE` (the
special value `LIVE` downloads the real FMCSA census).

**The portal** (`webapp/app.py`, single file + `brand.py` for HTML rendering)
is a FastAPI app over the same engine: marketing site at `/`, browser audit
tool at `/audit`, JSON API under `/api/*` (Swagger at `/docs`), pricing/Stripe
checkout, customer login, and the CEO deck at `/ceo`. It is **inert without
env vars, by design**: admin surfaces return 503 until
`FLEETVAULT_ADMIN_USER`/`PASSWORD` are set, checkout shows a setup notice
until Stripe keys exist, and the calendar feed needs
`FLEETVAULT_ASSISTANT_TOKEN`. See `.env.example` for the full contract.

**The subscription loop** — Stripe webhook (`/webhooks/stripe`) →
`accounts.py` (stdlib SQLite store) provisions/flags accounts →
`dashboard.py` computes MRR and net retention from that store plus on-disk
state (client configs, ledgers, portal runs, prospect list). Nothing in the
CEO deck is hard-coded; it aggregates real files.

**`fmcsa_prospector.py`** is a standalone, stdlib-only lead-gen script
(separate from the engine) that filters the FMCSA carrier census to active
for-hire carriers with 20–150 power units in the continental US. Merging a
change to it re-fires the agents workflow (self-test path filter).

## The machine (what runs without you)

- **Daily 12:00 UTC** — GitHub Actions `agents.yml` runs the crew on the LIVE
  FMCSA census (fallback: sample, but a fallback run means something broke —
  investigate): Prospector → Analyst → CommandOfficer → Postmaster →
  Outreach → CFO → Marketer → Assistant. Output: the `operations-digest` artifact
  (outreach_sequences.csv, email_finder_upload.csv, social-queue-<date>.md,
  briefing-<date>.md, assistant.ics, ops digest JSON).
- **Stripe webhook → accounts store** — payments provision accounts;
  cancellations/failures flag them. Net retention is computed from this.
- **Portal** (`webapp/app.py`) — marketing site at `/`, audit tool at
  `/audit`, pricing/checkout, CEO deck at `/ceo` (admin Basic auth),
  assistant calendar at `/assistant.ics?token=…`.

## Your daily loop (morning, ~8:30 Toronto)

1. Check the latest "Daily operations (worker agents)" run via GitHub MCP.
   Green + LIVE step succeeded + fallback skipped = healthy. Anything else:
   pull job logs, diagnose, fix, ship (see Task recipes).
2. Read the crew summary lines (leads, sequences, pledge-qualified count,
   MRR, meetings, deals) and the briefing file if needed.
3. Send ONE push notification: meetings today · deals closed/active ·
   pipeline · anything broken. Calm one-liner if nothing changed.
4. Post a short readable summary in the session.

## Task recipes

**Ship a change** — branch `claude/fleetvault-engine-build-cblu16` reset from
`origin/main` (`git fetch origin main && git checkout -B <branch>
origin/main`), code + tests, `python3 -m pytest tests/ -q` must be 100%
green, commit with a story-first message, push with `-u --force-with-lease`,
open a DRAFT PR via GitHub MCP, mark ready, wait for CI (both 3.9 and 3.11 ×
push+PR runs), squash-merge. Never push to main directly.

**Fix a failed ops run** — get_job_logs on the failed job; if the LIVE census
400s, the prospector's adaptive query logs the Socrata error body — fix
`fmcsa_prospector.py` (it self-tests: merging a change to it re-fires the
workflow). Verify: LIVE step success, fallback SKIPPED, artifact >100 KB.

**Book a meeting** — append a row to `meetings.csv`
(`date,time,timezone,duration_min,client,topic,location,notes`), time in the
CLIENT's timezone. It flows to the calendar feed + morning briefing.

**A deal closes** — nothing to do: webhook provisions it, calendar shows it,
retention tracks it. If Nico reports a deal that ISN'T in the store, that's a
webhook bug — investigate.

**Onboard a real client** — `mkdir -p clients/<name>/raw clients/<name>/output`,
copy `clients/sample/config.yaml`, drop their CSVs in `raw/` (filenames start
with the feed name; multiple monthly exports concatenate), map their columns +
fixed costs + benchmarks in the config, then `fleetvault ingest` to validate
and `fleetvault run` to produce the audit. Full walkthrough in README.md.

**Refresh outreach for launch** — Actions → run "Daily operations (worker
agents)" (or push a whitespace change to `agents.yml`), download the
artifact; sequences import into Instantly per OUTREACH.md (one campaign per
`timezone` value, 9:00 AM in that zone, send_day 0/4/9).

**Weekly (Fridays)** — check the net-retention tile on `/ceo` (or
`dashboard.net_retention()`); if band is "okay" or "poor", every past_due
account is that day's top priority. Check partner-program progress against
the 30-day goal in `marketing/PARTNERS.md`.

## Where things live

| Concern | File(s) |
|---|---|
| Engine (6 leak detectors, ROI) | `fleetvault/analysis/`, config in `clients/*/config.yaml` |
| Pipeline / CLI / client config | `fleetvault/pipeline.py`, `cli.py`, `config.py` |
| Ingest + data-quality gate | `fleetvault/ingest/loaders.py` |
| Traceability | `fleetvault/audit_trail.py` |
| Report (docx + PDF) | `fleetvault/report/` (reference template: `FleetVault-Margin-Leak-Audit-Template.docx`, regen via `tools/make_reference_template.py`) |
| Command (alerts, Monday report, ledger) | `fleetvault/command/` |
| Agents crew | `fleetvault/agents.py` (+ marketing.py, assistant.py, outreach.py) |
| Autonomous Operations OS (agent fleet: approvals, audit, Digital Twin SDR) | `fleetvault_agents/` (see its README.md; DRY_RUN by default) |
| Portal + CEO deck + feed | `webapp/app.py`, `webapp/brand.py` |
| Billing / accounts / retention | `fleetvault/billing.py`, `accounts.py`, `dashboard.py` |
| Lead gen | `fmcsa_prospector.py` (sample census: `sample_data/sample_census.csv`) |
| CI + daily ops workflows | `.github/workflows/ci.yml`, `.github/workflows/agents.yml` |
| Static marketing site | `website/` (self-contained; the portal also serves it at `/`) |
| Runbooks | LAUNCH_DAY.md (launch), OUTREACH.md (email), ASSISTANT.md (calendar), DEPLOY.md (Render), marketing/ACCOUNTS.md (signups), marketing/PARTNERS.md (partners), BROWSER_OPERATOR.md (browser-agent prompt for Nico's dashboard clicks) |
| Strategy | MASTER_PLAN.md, SCALE_PLAYBOOK.md (the operating philosophy) |
| Brand voice + assets | brand/BRAND.md, marketing/social/launch-kit.md |

## Conventions

- Tests before merge, always; suite must be fully green (118+ passing).
- Keep Python 3.9 compatibility — CI runs 3.9 and 3.11.
- New features stay **inert without configuration**: read env vars, degrade
  gracefully (setup notice / locked 503), never hard-fail on missing secrets.
- Every shipped number must be reconstructable from `audit_trail.csv` or a
  real run — extend the audit trail when you add computations.
- Every business email ends with the CAN-SPAM signature block; every social
  post follows the rules in launch-kit.md (no bait, one link, real numbers).
- Escalations to Nico follow the 1-3-1 rule: one problem, three options, one
  recommendation.
- Notify (push) when: a requested job completes, a deal closes, an ops run
  breaks, or a decision above your authority is blocking. Otherwise don't.
- When Nico asks for something new, check whether an agent should own it
  permanently — prefer adding to the crew over doing it once by hand.
- **The 10× filter** (MASTER_PLAN.md, "The engine: the 10× delta"): before
  building anything new, name the axis it strengthens — bigger ROI multiple,
  tighter integration, or deeper benchmark moat. A ~10% improvement is a
  marginal distraction; decline it or propose the 10× version instead.
