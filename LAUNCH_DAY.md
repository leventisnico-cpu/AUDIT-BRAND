# FleetVault — Launch Day runbook

Everything below is sequenced for one morning. The assets are already built and
validated; this is assembly, not construction. Timings assume ~2.5 focused hours.

## Before you start (5 min)
- [ ] Have on hand: GitHub login, Stripe login, a credit card for the two
      tool signups, your business mailing address (CAN-SPAM requires it).

## 1 · Put the brand live — one deploy (15 min)
- [ ] render.com → sign in with GitHub → **New → Web Service** → `AUDIT-BRAND`
      · Build: `pip install -e ".[web]"`
      · Start: `uvicorn webapp.app:app --host 0.0.0.0 --port $PORT`
      · Starter tier + Disk at `/data` (accounts persist)
- [ ] Paste env vars from `.env.example` (admin login, session secret, Stripe
      key + both price IDs)
- [ ] Deploy → site live at `/`, calculator working, `/pricing` checks out with
      Stripe test card 4242 4242 4242 4242, `/ceo` opens with your admin login
- [ ] Stripe → Developers → Webhooks → add `https://<app>/webhooks/stripe`
      (checkout.session.completed, customer.subscription.deleted,
      invoice.payment_failed) → paste `whsec_…` into `STRIPE_WEBHOOK_SECRET`
- [ ] Set `FLEETVAULT_ASSISTANT_TOKEN`, then Google Calendar → Add calendar →
      From URL → `https://<app>/assistant.ics?token=…` — client meetings and
      deals closed now appear on your phone automatically (see ASSISTANT.md)

## 2 · Real prospect list (5 min) — do this before email setup
The daily workflow pulls the **live FMCSA census on GitHub's runners**
(`FLEETVAULT_CENSUS_FILE=LIVE`; falls back to the demo census only if the
download fails). To get real sequences right now:
- [ ] GitHub → **Actions → "Daily operations (worker agents)" → Run workflow**
- [ ] When green, open the run → download the **operations-digest** artifact —
      it contains `outreach_sequences.csv` + `email_finder_upload.csv` built
      from **real carriers**
- [ ] (Fallback, from your laptop: `python3 fmcsa_prospector.py` then
      `python3 -c "from fleetvault.outreach import *; write_outreach(build_sequences('prospects.csv'), 'operations')"`)

## 3 · Email infrastructure (30 min + warm-up runs in background)
- [ ] Sign up: **Instantly.ai** (or Smartlead) — the sender
- [ ] Sign up: **Hunter.io** (or Apollo) — the address finder
- [ ] Upload `operations/email_finder_upload.csv` to Hunter bulk-enrich →
      export addresses
- [ ] In Instantly: connect a sending mailbox on a **subdomain**
      (e.g. `go.` of your domain), enable SPF/DKIM/DMARC per their wizard,
      **turn on warm-up** (runs 2–3 weeks; you can send small volume meanwhile)
- [ ] Import `operations/outreach_sequences.csv`
      · map `subject` / `body`; schedule steps by `send_day` (0 / 4 / 9)
      · **9 AM in the firm's timezone**: split the import into one campaign per
        `timezone` column value (Eastern/Central/Mountain/Pacific) and set each
        campaign's send window to 9:00 AM in that timezone — see OUTREACH.md
      · fill signature variables: your name, phone, live site URL, business address
- [ ] Start with the **top 10 firms only** (biggest fleets, pledge-qualified),
      ≤30/day thereafter

## 4 · Social (30 min)
- [ ] Create LinkedIn company page + X account (profile copy in
      `marketing/social/launch-kit.md`; logo `brand/logo-dark.svg`, banner `website/og.png`)
- [ ] Post **LinkedIn Post 1** (the 240-truck flag plant) with your live URL
- [ ] Post **X-1**
- [ ] Schedule the rest per the 2-week calendar in the kit

## 5 · Point the domain (10 min, optional day one)
- [ ] Buy domain → Render custom domain (`app.` or apex) → update the Stripe
      webhook URL + Instantly signature links to match

## 6 · Close the loop (5 min)
- [ ] Reply handling: positive → send `/pricing` link; "unsubscribe"/"not now"
      → suppress the firm (drop its DOT from prospects)
- [ ] Check `/ceo` — the deck now tracks everything daily; the worker agents
      refresh prospects + sequences every day at 12:00 UTC

## Already done for you (verified)
✓ 25-firm × 3-touch sequence pipeline proven end-to-end (demo census; swap in
  the real list with the one command in step 2)
✓ Launch brief + a labeled first-touch template draft waiting in your Gmail
✓ Email-finder upload file · social launch kit · OG share card
✓ Engine, portal, checkout, CEO deck, daily agents — 91 tests green
