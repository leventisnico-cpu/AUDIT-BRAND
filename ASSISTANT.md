# FleetVault Assistant — your calendar that runs itself

One subscription in Google Calendar and the business reports to your phone:
client meetings show up with 30-minute reminders, and every deal that closes
(audit purchase or Command subscription, straight from the Stripe → accounts
pipeline) appears on the day it happened. Troubled subscriptions (`past_due`,
`canceled`) get a ⚠️ marker so nothing slips.

## Subscribe (once, 2 minutes)

1. On your host (Render), set `FLEETVAULT_ASSISTANT_TOKEN` to a long random
   string (see `.env.example`). The feed is locked (403/503) without it —
   your pipeline and client list are not public.
2. Google Calendar → ⚙️ Settings → **Add calendar → From URL** →
   `https://<your-app>/assistant.ics?token=<that value>`
3. Done. Google refreshes subscribed calendars automatically (typically every
   few hours). The calendar is named **FleetVault Assistant**.

## Where events come from

| Event | Source | Updated by |
|---|---|---|
| 🤝 Client meetings | `meetings.csv` (repo root) + `operations/meetings.csv` | you / the daily agents |
| 💰 Deals closed | accounts store (provisioned via Stripe webhook) | automatically on payment |
| ⚠️ Past-due / canceled | accounts store status changes | automatically via webhook |

## Booking a meeting

Add one row to `meetings.csv`:

```csv
date,time,timezone,duration_min,client,topic,location,notes
2026-07-15,09:00,America/Chicago,45,Lone Star Express,Audit kickoff,Zoom,send sample report first
```

Times are **in the client's timezone** (same convention as outreach — a 9 AM
Dallas call is `09:00,America/Chicago`); the feed converts to UTC so every
calendar app renders it correctly, DST included. Bad rows are skipped, never
fatal.

## The morning briefing

The daily worker-agent run now ends with the **Assistant** agent, which writes
into `operations/` (and therefore into the GitHub Actions artifact):

- `assistant.ics` — the same feed, as a file
- `briefing-<date>.md` — today's meetings, active deals, MRR, pipeline, and
  the next five meetings

## Chat check-ins

A daily Routine wakes the Claude session each morning after the agents run,
reads the fresh digest, and pushes a one-line summary to your phone — meetings
today, deals closed, pipeline size. Reply in the session to act on any of it
(book a meeting, draft a reply, dig into a number).
