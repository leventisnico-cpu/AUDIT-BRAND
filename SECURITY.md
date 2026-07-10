# Security Policy

FleetVault processes sensitive client financial data (settlements, fuel, factoring,
ELD). We take its confidentiality and integrity seriously.

## Reporting a vulnerability

Please report suspected vulnerabilities privately to **security@fleetvault**
(replace with your real security contact before launch). Support and
security reports get a reply within **1 business day** (our support SLA).
Include steps to
reproduce and, if possible, a proof of concept. Do **not** open a public issue
for security reports.

We aim to acknowledge reports within 2 business days and to provide a remediation
timeline after triage.

## Handling of client data

- Client operating data belongs to the client and is processed only to produce
  that client's audit and monitoring outputs.
- Raw inputs and generated artifacts live under `clients/<name>/` and the
  portal's `webapp/runs/` — both are git-ignored and must never be committed.
- No client data, secrets, API keys, or connection strings belong in the
  repository. Configuration that varies by environment (e.g. `STRIPE_SECRET_KEY`)
  is read from environment variables, never hard-coded.

## Data-quality gate

The ingest layer refuses to proceed on bad data: if more than 5% of rows fail to
parse, or a required field is missing or blank, the run stops and reports exactly
what is wrong. This is a safety control — a silently corrupted audit is treated
as worse than no audit.

## Dependencies

Dependencies are pinned in `pyproject.toml` / `requirements.txt`. Review and
update them regularly; CI runs the full test suite on every push.
