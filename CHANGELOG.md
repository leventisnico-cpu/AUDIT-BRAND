# Changelog

All notable changes to FleetVault are documented here.
Format follows [Keep a Changelog](https://keepachangelog.com/); this project uses
date-based milestones during pre-1.0.

## [Unreleased]

### Added
- **Autonomous Operations OS** (`fleetvault_agents/`) — shared agent framework
  (BaseAgent, tool registry with side-effect metadata, approval queue, append-only
  audit log, LLM wrapper, notifier) plus the first agent, the Digital Twin SDR,
  in DRY_RUN: FMCSA prospecting → pledge-gated personalized drafts → approval
  queue. Every irreversible action waits for owner approval; kill switches and
  warm-up caps enforced framework-wide. Phases 0–1 of the Agent Fleet brief.
- **Brand kit** — `brand/logo.svg`, `brand/logo-dark.svg`, and `brand/BRAND.md`
  (palette, type, voice, logo usage).
- **Company docs** — `MASTER_PLAN.md`, `LICENSE`, `SECURITY.md`, this changelog.
- **Legal/trust pages** — `website/legal.html` (Terms, Privacy, Security),
  linked from the site and portal footers.
- **Developer API** — JSON endpoints on the portal (`/api/health`, `/api/audit`)
  plus FastAPI's interactive docs at `/docs`.

## [0.3.0] — FleetVault Command + billing

### Added
- **FleetVault Command** (`fleetvault/command/`): ranked alerts, the weekly
  Monday Margin Report (HTML + CSV with week-over-week deltas), and a Recovered
  Value ledger. CLI: `fleetvault command alerts|monday|ledger`.
- **Billing** (`fleetvault/billing.py` + portal `/pricing`, `/checkout`): Stripe
  Checkout for the one-time audit and the Command subscription, fully env-driven.

## [0.2.0] — Website + client portal

### Added
- **Marketing site** (`website/index.html`) — self-contained, deployable landing page.
- **Client portal** (`webapp/`, FastAPI) — upload CSVs (or run the sample),
  view the recoverable-margin breakdown, download PDF/DOCX/audit-trail.
- Reference `FleetVault-Margin-Leak-Audit-Template.docx`.

### Fixed
- Data-quality gate hardening: empty/header-only feeds, blank required fields,
  multi-file feeds, configurable day-first dates; NaN-safe reporting; high-burn
  detection only with reliable per-unit mileage; direct-bill saving from actual
  factored fees.

## [0.1.0] — Margin Leak Audit engine

### Added
- Ingest (column-mapping loaders + data-quality gate), analysis (`true_cpm`,
  `lane_pnl`, `fee_audit`, `detention`, `cashflow`), report (docx + PDF), the
  seeded sample generator, per-figure `audit_trail.csv`, and the `fleetvault`
  CLI (`ingest`/`analyze`/`report`/`run`). GitHub Actions CI on Python 3.9 & 3.11.
