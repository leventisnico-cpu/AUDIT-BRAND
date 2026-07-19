# FleetVault outreach — deployment runbook

The pipeline end-to-end: FMCSA census → prospect list → per-firm 3-touch email
sequences → your sending tool. The worker agents regenerate all of it daily.

## What the system produces (automatically, every day)

`fleetvault agents run` (or the scheduled GitHub Action) leaves in `operations/`:

| File | Contents |
|---|---|
| `outreach_sequences.csv` | one row per firm **per touch** — subject + full body, personalized |
| `outreach_sequences.json` | same data for API-based senders |
| `email_finder_upload.csv` | officer + company + website guess — upload to Hunter/Apollo to find addresses |

Personalization per firm (from its FMCSA record): officer first name, company,
city/state, fleet size — and a **leak estimate + ROI multiple computed from its
own truck count**. Firms whose estimate clears 5× Command get the 5× Pledge;
smaller firms get the audit-payback frame. Every body ends with a physical
address + opt-out line (CAN-SPAM).

## Deploy in 5 steps

1. **Find addresses.** Upload `email_finder_upload.csv` to Hunter.io or Apollo
   (their bulk-enrich). Export emails, join on company name.
2. **Pick a sender.** Instantly.ai / Smartlead / Apollo sequences all import CSV.
   Map columns: `subject`, `body`, and schedule by `send_day` (0 / 4 / 9).
3. **Send at 9:00 AM in the FIRM's timezone — not yours.** Every row carries a
   `timezone` (IANA, derived from the firm's state) and `send_time_local`
   (`09:00`). In Instantly/Smartlead, split the import into one campaign per
   `timezone` value (Eastern / Central / Mountain+Phoenix / Pacific) and set
   each campaign's schedule window to 9:00–11:00 AM **in that campaign's
   timezone**. A Dallas fleet gets 9 AM Central; a Sacramento fleet 9 AM
   Pacific. (From Toronto that means batches go out 9 AM, 10 AM, 11 AM/12 PM,
   and 12 PM ET.)
4. **Check the signature.** Every exported body already ends with the CAN-SPAM
   signature block, **fully rendered** — identity defaults to
   Nico Leventis / nico@getfleetvault.com / getfleetvault.com, overridable via
   `FLEETVAULT_SENDER_NAME` / `FLEETVAULT_SENDER_PHONE` / `FLEETVAULT_SITE_URL`.
   Set `FLEETVAULT_COMPANY_ADDRESS` (a real postal address — required by
   CAN-SPAM) before any live send: until it's set, signatures carry a visible
   `[SET FLEETVAULT_COMPANY_ADDRESS...]` marker so an unfinished export can't
   slip out unnoticed.
   Never delete the block — the opt-out line is a legal requirement.
   Note: demo-census firms are quarantined into `outreach_sequences.DEMO.csv`
   automatically; `outreach_sequences.csv` only ever contains real carriers.
   If the real file is empty, the run used the demo census — don't import.
5. **Warm up before volume.** New domain: send from a *subdomain* (e.g.
   `go.fleetvault.com`), set up **SPF, DKIM, DMARC**, warm 2–3 weeks, keep under
   ~30 new firms/day. Never blast day one — deliverability is the whole game.

**Batch size.** The Outreach agent sequences the top **25** firms per run
(prospects are sorted by fleet size, so it's always the 25 biggest). Once the
domain is warm, turn the dial with `FLEETVAULT_OUTREACH_LIMIT` — e.g. set
`FLEETVAULT_OUTREACH_LIMIT: 50` in the env of the "Run the worker-agent crew"
step in `.github/workflows/agents.yml`. Invalid or non-positive values fall
back to 25.
6. **Route replies to a human.** Positive replies → book the audit (`/pricing`).
   "Unsubscribe"/"not now" → suppress the firm (remove its DOT number from
   prospects before the next agent run).

## Deliverability (day zero → week 3)

Landing in spam on day zero is the EXPECTED result for a fresh domain — no
sending history, no DKIM. The fix sequence, in order of impact:

1. **DKIM tonight** (biggest single spam-score fix): admin.google.com → Apps →
   Google Workspace → Gmail → Authenticate email → Generate new record → copy
   the TXT → registrar DNS → Add TXT record, host `google._domainkey`, paste
   the long value → save → back in Google Admin press **Start authentication**.
2. **Mark "Not spam"** on any test sends that landed in junk — a real positive
   reputation signal (Instantly's warm-up network automates this at scale).
3. **Instantly warm-up ON** and leave it on for 2–3 weeks. Volume stays at the
   top-10-then-≤30/day ramp regardless of how good week one looks.
4. **Reply visibility**: the morning briefings monitor the leventisnico@gmail.com
   inbox. If prospect replies land in a different mailbox (the Workspace
   account), set up forwarding from that account (Gmail → Settings → Forwarding)
   or replies will be invisible to the daily loop.

**Automated watchdog**: the daily crew's **Postmaster agent** checks SPF, DKIM,
DMARC and MX on the sending domain every run and flags anything missing in the
crew summary + morning briefing. Turn it on once by setting the GitHub Actions
repo variable `FLEETVAULT_SENDING_DOMAIN` (Settings → Secrets and variables →
Actions → Variables) to your domain — and `FLEETVAULT_DKIM_SELECTOR` if you
didn't use Google's default `google` selector. **No GitHub-settings access?**
Commit a one-line `sending-domain.txt` at the repo root containing the domain
instead — the watchdog reads it as a fallback (env var wins if both exist).

## Cadence

- **T+0** — the number (their estimated monthly leak)
- **T+4 days** — the proof (240-truck audit, category by category)
- **T+9 days** — the close (short breakup note)

Stop the sequence the moment a firm replies.

## Compliance notes

- CAN-SPAM: physical postal address + working opt-out in every email (already in
  the template), honor opt-outs within 10 days, no deceptive subjects.
- Keep the leak figures framed as **estimates** (the templates do) — the firm's
  real number comes from its audit.
- B2B cold email to company officers is lawful in the US under CAN-SPAM; if you
  target Canada (CASL) or the EU (GDPR/ePrivacy), get consent first — don't
  export these sequences there as-is.

## Social

See `marketing/social/launch-kit.md` for the LinkedIn/X launch content and
posting calendar, and `website/og.png` for the link-preview card that renders
when the site is shared.
