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
3. **Fill the placeholders** in the signature: `{sender_name}`, `{sender_phone}`,
   `{site_url}` (your live portal URL), `{company_address}` (required by CAN-SPAM).
4. **Warm up before volume.** New domain: send from a *subdomain* (e.g.
   `go.fleetvault.com`), set up **SPF, DKIM, DMARC**, warm 2–3 weeks, keep under
   ~30 new firms/day. Never blast day one — deliverability is the whole game.
5. **Route replies to a human.** Positive replies → book the audit (`/pricing`).
   "Unsubscribe"/"not now" → suppress the firm (remove its DOT number from
   prospects before the next agent run).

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
