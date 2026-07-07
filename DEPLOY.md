# Deploying FleetVault — one deploy launches everything

**The portal serves the marketing site itself.** `GET /` is the landing page,
`/legal` the legal page, and the "Book your audit" CTA flows straight into
`/pricing` → Stripe Checkout → `/account` — all on one origin. So a single
deployment of `webapp/` puts the ENTIRE brand live: marketing site, funnel,
checkout, customer accounts, developer API, and the CEO Command Deck.

No static-site host (Netlify/Vercel/Pages) is required. (`netlify.toml` /
`vercel.json` remain in the repo only as an optional static mirror of
`website/` if you ever want a CDN copy; note the CTA there points at `/pricing`,
which only resolves on the portal.)

## The one deployment (Render — or Fly/Railway/any Python host)

1. **render.com** → sign in with GitHub → **New → Web Service** → pick this repo.
2. Settings:
   - **Build command:** `pip install -e ".[web]"`
   - **Start command:** `uvicorn webapp.app:app --host 0.0.0.0 --port $PORT`
   - (Starter tier recommended; add a **Disk** at `/data` so accounts persist.)
3. Add the environment variables below, then **Deploy**.
4. Your whole brand is live at `https://<name>.onrender.com` — landing page at `/`,
   audit tool at `/audit`, pricing at `/pricing`, your deck at `/ceo`.

Running it anywhere else is the same two commands:

```bash
pip install -e ".[web]"
uvicorn webapp.app:app --host 0.0.0.0 --port 8000
```

Environment variables:

- `FLEETVAULT_ADMIN_USER` / `FLEETVAULT_ADMIN_PASSWORD` — **required to unlock the
  CEO Command Deck** (`/ceo`, `/api/overview`). Until set, those admin surfaces are
  locked (HTTP 503) so brand financials are never exposed by default.
- `STRIPE_SECRET_KEY`, `STRIPE_PRICE_AUDIT`, `STRIPE_PRICE_COMMAND` — enable live
  checkout on `/pricing`.
- `FLEETVAULT_SESSION_SECRET` — signs customer login cookies (long random string).
- `STRIPE_WEBHOOK_SECRET` — enables the subscription webhook (see below).
- `FLEETVAULT_DB` — optional path for the accounts SQLite DB (put it on a
  **persistent disk** so accounts survive restarts).

### Subscriptions (pay → account → login)

The portal provisions an account automatically when a customer pays, and they
sign in at `/login` to manage it at `/account`.

1. In the Stripe Dashboard → **Developers → Webhooks → Add endpoint**:
   - URL: `https://app.yourdomain.com/webhooks/stripe`
   - Events: `checkout.session.completed`, `customer.subscription.deleted`,
     `invoice.payment_failed`
2. Copy the endpoint's **Signing secret** (`whsec_…`) into `STRIPE_WEBHOOK_SECRET`.
3. Local testing: `stripe listen --forward-to localhost:8000/webhooks/stripe`.

On payment, the customer lands on a success page showing their **access key**
(their login credential) and can then sign in at `/login` with their email + key.
