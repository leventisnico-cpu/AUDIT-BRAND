# FleetVault Autonomous Operations OS

A fleet of always-on agents on one shared framework. Each agent **perceives**
(pulls data), **decides** (Claude with a role prompt, structured output only),
and **acts** (via registered tools), and everything lands in an append-only
audit log.

**The trust model, in one line:** tools declare `side_effect ∈ {none,
reversible, irreversible}`; anything irreversible (send an email, publish,
refund) is *never executed directly* — it goes to the approval queue with a
one-line rationale, and only `execute_approved()` runs it after the owner
says yes. Every agent is `DRY_RUN` by default and has a kill switch.

## Status (build phases)

| Phase | Scope | Status |
|---|---|---|
| 0 | Framework: config, DB models, BaseAgent, tools, approvals, audit, LLM, notifier | ✅ shipped |
| 1 | Digital Twin (SDR) in DRY_RUN: FMCSA prospecting → drafts → approval queue | ✅ shipped |
| 2 | Digital Twin live (Gmail send behind approval + warm-up cap) | ⏳ needs owner setup below |
| 3 | Command brief + Exec Assistant (approve-by-reply) | not started |
| 4 | Finance (read-only) + `/agents` dashboard | not started |
| 5 | Support, Marketing, Churn | not started |

## Layout

```
fleetvault_agents/
  config.py        env + per-agent flags (ENABLED, DRY_RUN, caps, budget)
  db.py            SQLAlchemy models (prospects, messages, approvals, audit_log,
                   clients, support_tickets, suppression, content, metrics_daily)
  framework/       base_agent, tools registry, approvals, audit, llm, notifier
  services/        gmail, stripe (read-only), fmcsa census, brand/compliance
  agents/          digital_twin (more to come, one file per agent)
  jobs/            cron entrypoints: python -m fleetvault_agents.jobs.<name>
```

## Running it

```bash
pip install -e ".[test,agents]"

# Daily: pull FMCSA carriers into the prospect table (deduped, suppression-aware)
python -m fleetvault_agents.jobs.digital_twin_prospect

# Hourly: draft due touches -> approval queue; then execute approved actions
python -m fleetvault_agents.jobs.digital_twin_run

# Any tick: run owner-approved actions
python -m fleetvault_agents.jobs.execute_approved

# Daily 08:00: the owner digest (runs today, pending approvals, errors, tokens)
python -m fleetvault_agents.jobs.daily_digest
```

With no env vars set, all of this works and **nothing external happens**:
SQLite lands in `operations/agents.db`, drafting uses the engine's
deterministic template (`fleetvault.outreach` — audited $540/truck/mo leak
rate, 5× Pledge gated, CAN-SPAM signature), and sends sit in the approval
queue where the executor marks them *"dry-run — reviewed but not executed"*.

## Flags & guardrails

| Var | Default | Meaning |
|---|---|---|
| `AGENTS_ENABLED` | `true` | global kill switch |
| `DIGITAL_TWIN_ENABLED` | `true` | per-agent kill switch (same pattern per agent) |
| `DIGITAL_TWIN_DRY_RUN` | `true` | **live is opt-in, per agent** |
| `DAILY_CAP` | `50` | absolute outbound/day ceiling |
| `WARMUP_SCHEDULE` / `WARMUP_START` | `10,25,50` / unset | weekly ramp; unset start = lowest stage |
| `DAILY_TOKEN_BUDGET` | `500000` | LLM tokens/day across the fleet |
| `AGENT_MODEL` / `AGENT_MODEL_STRONG` | `claude-sonnet-5` | drafting / judgment models |
| `DATABASE_URL` | `sqlite:///operations/agents.db` | Postgres URL in prod |
| `AGENTS_NOTIFY_EMAIL` | `false` | email notifications to `OWNER_EMAIL` (needs Gmail) |

Also enforced in code: unsubscribe/opt-out replies write the `suppression`
table immediately; every send re-checks suppression + status at execution
time; dedupe keys (`<dot>:touch<n>`) make re-runs double-send-proof; demo
firms (`SAMPLE …`) are imported quarantined and can never be emailed;
approvals from an agent still in DRY_RUN are closed *without* executing.

## Owner setup checklist (for going live — Phase 2+)

1. **Anthropic API key** — `ANTHROPIC_API_KEY` from console.anthropic.com
   (paid API account; set a monthly budget there too). Optional until set:
   drafting falls back to the deterministic template.
2. **Gmail sending auth** for `nico@getfleetvault.com` (Workspace):
   Google Cloud project → enable Gmail API → service account → domain-wide
   delegation → authorize its client ID in Workspace Admin for scopes
   `gmail.send`, `gmail.readonly`, `gmail.modify` → download the JSON key →
   set `GOOGLE_SA_JSON` (base64 of the JSON) + `GMAIL_SENDER=nico@getfleetvault.com`.
   Requires `pip install google-api-python-client google-auth`.
3. **Stripe restricted key** — `STRIPE_SECRET_KEY` with **read** scopes only
   (payments/subscriptions/balance). The agents OS contains no Stripe write
   path by design.
4. **Postgres** — `DATABASE_URL` (Render Postgres).
5. **Owner contact** — `OWNER_EMAIL` (defaults to leventisnico@gmail.com),
   `AGENTS_NOTIFY_EMAIL=true` once Gmail works.
6. **Compliance** — `FLEETVAULT_COMPANY_ADDRESS` (real postal address; until
   set, signatures carry a loud `[SET FLEETVAULT_COMPANY_ADDRESS…]` marker
   that any draft review will catch).
7. Optional: `SOCRATA_TOKEN` if FMCSA rate-limits.
8. Flip live per agent: set `WARMUP_START=<today>` and
   `DIGITAL_TWIN_DRY_RUN=false` — only after a reviewed dry run.

## Approvals

- Review: `fleetvault_agents.framework.approvals.pending()` (dashboard UI in
  Phase 4) or the daily digest listing.
- Decide: `approve(id)` / `reject(id)`, batch `approve_all("digital_twin")`
  (capped by `DAILY_CAP`), or — once the Exec Assistant ships — reply
  `APPROVE <id>` / `REJECT <id>` to the notification email
  (`approvals.apply_owner_reply` already parses this).
- Execute: the next `execute_approved()` tick runs them, logs the outcome,
  and notifies on failure. Rejected actions are archived with the reason.

## Tests

```bash
python3 -m pytest tests/test_agents_os_framework.py tests/test_agents_os_digital_twin.py -q
```
