# FleetVault × the Scale Your Business Workbook (Dan Martell)

The workbook, completed for FleetVault — every phase, every exercise, in
order. Where an answer is a *system*, the system is named and lives in this
repo; where an answer is a decision, the decision is written down here and
this document is the source of truth. Blanks marked ✍️ are personal numbers
only Nico can fill.

> The two groups: Chaos Builder (the business runs you) vs Empire Builder
> (a machine builds the business). FleetVault was designed Group-2-first —
> the daily agent crew runs whether anyone is at a desk or not. This playbook
> keeps it that way as it grows.

---

## Phase 1 — Buy Back Your Time

**Exercise 1 · Time audit + Exercise 3 · Transfer plan** (merged: the
transfers are already made — to software agents instead of hires):

| Task | Old owner | Future owner | Status |
|---|---|---|---|
| Prospect sourcing (FMCSA census) | Founder | **Prospector agent** (daily 12:00 UTC) | ✅ transferred |
| Running client audits | Founder | **Analyst agent** + portal pipeline | ✅ transferred |
| Monitoring, alerts, Monday report | Founder | **CommandOfficer agent** | ✅ transferred |
| Drafting per-firm outreach | Founder | **Outreach agent** (timezone-aware 3-touch) | ✅ transferred |
| Financial rollup | Founder | **CFO agent** | ✅ transferred |
| Daily social post | Founder | **Marketer agent** (queue file, paste-ready) | ✅ transferred |
| Morning briefing + calendar | Founder | **Assistant agent** + /assistant.ics feed | ✅ transferred |
| Email-address enrichment | Founder | Hunter.io bulk-enrich (upload file is auto-built) | ✅ tooled |
| Sequence sending + follow-up timing | Founder | Instantly campaigns (per-timezone schedules) | ✅ tooled |
| **Sales calls with pledge-qualified fleets** | Founder | **Founder — this IS the $500+/hr work** | ✋ keep |
| Posting the queued content + replying | Founder | Founder now → VA/scheduler at first revenue | ⏳ next transfer |
| Reply triage (positive vs unsubscribe) | Founder | Founder now → VA with the OUTREACH.md rules | ⏳ next transfer |

**Exercise 2 · Buy back rate**: `annual income ✍️ ÷ 2000 hrs = $___/hr`.
Rule already enforced: everything the agents/tools can own is below the line
and has been moved. The founder's calendar should hold only: sales calls,
closing, partner conversations, and decisions above the ladder (Phase 5).

**Exercise 4 · High-value activities**: (1) sales conversations with the
pledge-qualified list the agents surface daily, (2) closing Command
subscriptions, (3) partner-channel development (Phase 3 gap).

**Action step — commit to one delegation this week**: hand posting + reply
triage to a VA the week the first Command payment lands ($10k MRR funds it
~40× over).

---

## Phase 2 — Clarify Strategy & Offer

**Exercise 1 · Offer audit**:

| Offer | % of revenue (model) | % of profit | Energy drain | Demand | Keep or cut |
|---|---|---|---|---|---|
| FleetVault Command — $10,000/mo | ~87% at steady state | ~90%+ (software margins) | Low (agents run it) | Proven by audit ROI | **KEEP — the ONE offer** |
| Margin Leak Audit — $1,500 flat | ~13% | ~10% | Medium | High (low-friction entry) | Keep — as the *funnel*, not a business |

**Exercise 2 · Value/Skill/Profit Venn**: the center is **Command** —
customers value found money monthly (value), the six-detector engine +
traceable audit trail is what we do best (skill), and recurring $10k/mo at
software margins is the profit. The audit deliberately sits just outside:
it exists to *prove* Command, which is why it's credited into month one.

**Exercise 3 · Sharpening questions**:
- Most profit right now → Command.
- Cut immediately → nothing; there are only two offers and one feeds the other. The discipline is **adding nothing else** (no consulting, no custom builds, no one-off dashboards).
- If we could only sell ONE thing at scale → Command. Locked.

**Action step — weekly focus block**: one hour, Fridays, on the calendar:
"Sharpen Command" — review the week's audits for a 7th leak detector,
tighten the pledge math, raise the demo. Nothing else in that hour.

---

## Phase 3 — Build a Predictable Growth Engine

**Exercise 1 · Current channels**:

| Channel | % of pipeline | Predictability | ROI | Notes |
|---|---|---|---|---|
| Outbound cold email | ~90% today | **High** — 43k-carrier census refreshed daily, sequences auto-built | High (cost ≈ tooling) | Fully systemized; the census can't "dry up" |
| Inbound (site + LinkedIn/X content) | ~10% early | Medium — compounds with posting streak | Medium→High | Marketer agent removes the consistency problem |
| Partners | **0% — the gap** | — | — | Not built. This is the workbook's finding. |

**Exercise 2 · Growth Engine Triangle**:
- **Inbound (attract)** — current: site + calculator, OG cards, daily post queue. To test: audit-teardown posts from every real (anonymized) client win.
- **Outbound (create)** — current: FMCSA census → per-firm 3-touch at 9 AM local, pledge-gated. To test: state-targeted batches (`--state TX`) around fuel-price spikes.
- **Partners (ask)** — current: none. To test: **the referral program in `marketing/PARTNERS.md`** — factoring brokers, fuel-card reps, and freight CPAs who already talk to 20–150-truck fleets daily.

**Exercise 3 · Predictability scorecard**: Outbound 5/5 consistency (cron),
4/5 ROI, scalable YES → priority: keep sending volume inside warm-up limits.
Inbound 4/5 consistency (agent queues, human posts), 3/5 ROI, scalable YES →
priority: never miss the daily paste. Partners 0 → priority: **the 30-day
test below.**

**Reflection**: if the biggest client left tomorrow → lose $10k MRR of ~N;
survivable by design because no client exceeds ~1/N of revenue at scale. If
cold email died tomorrow → inbound + partners must already exist. That's why
the partner engine gets built now, not when it's needed.

**Action step — one new system, 30-day goal**: launch the partner program
and land **3 signed referral partners and 5 partner-sourced intros in 30
days** (`marketing/PARTNERS.md` has the pitch, terms, and tracker).

---

## Phase 4 — Streamline Delivery & Operations

**Exercise 1 · Delivery health check**:

| Check | Y/N | Evidence / fix |
|---|---|---|
| SOPs documented for every major process | **Yes** | OUTREACH.md, LAUNCH_DAY.md, DEPLOY.md, ASSISTANT.md, SECURITY.md — the runbooks *are* the SOPs |
| Client onboarding mapped & consistent | **Yes** | Portal: upload 4 exports → gate → audit → report; same path every client |
| Customer-success roles defined | **Yes** | CommandOfficer agent owns alerts/Monday report; founder owns escalation |
| Support tickets within SLA | **Partial** | SLA now stated: reply within 1 business day (in SECURITY.md contact) |
| **Churn tracked & reported monthly** | **Was NO → now YES** | `net_retention()` in the engine: (CS−CL)/CS monthly, bands ≥90 great / 80–89 okay / <80 leaky — live on the CEO deck and in `/api/overview` |
| Automations for repetitive tasks | **Yes** | The seven-agent daily crew + Stripe webhook provisioning |

**Exercise 2 · Net Retention Tracker**: implemented in code, not on paper —
the deck shows the last months' `(start − lost) / start` from the real
accounts store, so the number can't be forgotten or fudged.

**Exercise 3 · Top 3 bottlenecks (next 30 days)**:
1. **Human send-button** — outreach drafts wait for a human to load Instantly. Fix: complete LAUNCH_DAY step 3 once; after that it's drag-and-drop weekly.
2. **Meetings book is manual** — booked calls must be typed into `meetings.csv`. Fix: add a Calendly-style booking link and have the Assistant ingest it (next sprint).
3. **Single-founder reply handling** — positive replies compete with everything else. Fix: VA + reply playbook at first revenue (Phase 1 transfer plan).

**Action step — systemize one process this week**: churn tracking. Done in
this commit.

---

## Phase 5 — Install Leadership & Management Systems

FleetVault's "team" is one human + seven agents, so the ladder governs
humans AND automation:

**Exercise 1 · Decision ladder**:

| Level | Owner |
|---|---|
| $50 | Agents act autonomously (send drafts to ops dir, refresh data, file reports) |
| $500 | Agents draft + founder approves (anything customer-facing: emails sent, posts published, refunds) |
| $5,000 | Founder only (pricing changes, new tooling contracts, VA hire) |
| $50,000 | Founder + outside counsel/advisor (partnerships with rev share, equity, legal exposure) |

**Exercise 2 · Delegation map** (top approvals still routing to founder):

| Current decision | Future owner | Deadline |
|---|---|---|
| Posting queued social content | VA / scheduler tool | first Command payment |
| Reply triage + suppression list | VA with OUTREACH.md rules | first Command payment |
| Hunter enrichment upload cycle | VA | first Command payment |
| Refunds ≤ $1,500 (one audit) | Written policy: refund fast, keep the relationship | now — policy IS the owner |

**Exercise 3 · The 1-3-1 rule**: standing instruction for every escalation
(agent alerts and future hires alike): one specific problem, three options,
one recommendation. The Claude session already operates this way; it's now
the written norm for anyone who joins.

**Exercise 4 · Leadership rhythm**:

| Cadence | What | DRI |
|---|---|---|
| Daily 12:00 UTC | Agent crew run (standup equivalent — digest is the notes) | Prospector→Assistant |
| Daily 8:34 ET | Morning briefing to founder's phone | Assistant + Claude EA |
| Weekly Monday | Monday report per Command client | CommandOfficer |
| Monthly 1st | Retention review: net-retention bands on the deck | CFO agent + founder |
| Quarterly | Master Plan review (MASTER_PLAN.md) — kill/keep/double-down | Founder |
| Annual | Vision rewrite (Phase 6 narrative) | Founder |

**Action step — transfer one recurring approval this month**: refunds ≤
$1,500 now follow written policy instead of case-by-case founder judgment.

---

## Phase 6 — Scale Culture & Vision

**Exercise 1 · Core values** (they already governed the build; now they're named):

| Value | What it means in action | How we reward it |
|---|---|---|
| **Traceable or it doesn't count** | Every dollar claimed reconstructs by hand from client data; no number ships without its formula | Work that survives a client CFO's audit gets showcased in marketing |
| **Simple scales** | Two offers, six detectors, one deploy; complexity is cut before it compounds | The person/agent who *deletes* something gets the shout-out |
| **The machine does the work** | If a task repeats, it becomes a system — founder hours are for selling and deciding | Automations that survive 30 days unattended get kept; heroics get systemized, not celebrated |

**Exercise 2 · Vision narrative (5 years out)**: *"It's 2031. FleetVault is
at $12M ARR — 100 fleets on Command. We are known for the 5× Pledge nobody
else dares to make, because our math is the only one clients can reconstruct
by hand. Our team feels like operators of a machine, not firefighters. Our
customers say 'the Monday report pays my week.' The culture here is quiet,
numeric, and honest. We've created impact by returning over $150M/year in
found margin to family-owned trucking companies."*

**Exercise 3 · People systems audit**: hiring (VA first) screens against the
three values — the interview includes auditing one of our own numbers.
Firing/promotion criteria: values over output. Rituals: the daily digest is
the all-hands; the Monday report is the trophy case.

**Exercise 4 · Culture score**: 21/25 today (solo + agents keeps alignment
trivially high; the test is keeping it there through hire #1 — revisit this
score the month the VA starts).

**Action step**: the three values above go into the next client-facing page
update and the VA job post verbatim.

---

## The closing rules, adopted

1. **Scale by doing less of the wrong things** → the offer list is frozen at two.
2. **Be the CEO, not the operator** → founder calendar = sales, partners, decisions above $5k. Everything else has a named owner in this document.
3. **Scaling is letting go** → next release: booking link → meetings book, VA onboarding pack.
4. **The 10× filter** (see "The engine: the 10× delta" in MASTER_PLAN.md) →
   before anything new is built, it must name the axis it strengthens: bigger
   ROI multiple, tighter integration, or deeper benchmark moat. A ~10%
   improvement is a distraction and is declined by default — at every level
   of the decision ladder, agents included.

*Revisit cadence: this playbook is reviewed at the quarterly Master Plan
review. Don't let these pages sit still.*
