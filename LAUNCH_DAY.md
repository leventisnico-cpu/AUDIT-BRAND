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

## 2 · Real prospect list (10 min) — do this before email setup
The committed pipeline runs on a synthetic demo census (the cloud sandbox can't
reach data.transportation.gov). From your own machine:
- [ ] `python3 fmcsa_prospector.py` — downloads the live FMCSA census and writes
      `prospects.csv` + `email_finder_upload.csv` with **real carriers**
      (if the download URL is blocked, the script prints 3 manual sources)
- [ ] Regenerate sequences from the real list:
      `python3 -c "from fleetvault.outreach import *; write_outreach(build_sequences('prospects.csv'), 'operations')"`
      (or set `FLEETVAULT_CENSUS_FILE=<census.csv>` and run `fleetvault agents run`)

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
