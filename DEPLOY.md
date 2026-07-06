# Deploying the FleetVault marketing site

The marketing site is the static folder **`website/`** (`index.html`, `legal.html`).
Because this repo is **private**, GitHub Pages would need a paid plan — so instead
we host on a service that serves a private repo's static site for free. Pick one;
all three auto-redeploy on every push to `website/`.

Committed config in this repo:
- `netlify.toml` → Netlify (publish dir `website/`, `/legal` pretty URL)
- `vercel.json` → Vercel (output dir `website/`, clean URLs)

## Option 1 — Netlify (recommended, config already committed)
1. netlify.com → **Add new site → Import an existing project** → connect GitHub → pick this repo.
2. Netlify reads `netlify.toml`; leave build settings as detected (publish = `website`).
3. Deploy. You get `https://<name>.netlify.app`; add a custom domain in **Domain settings**.

## Option 2 — Cloudflare Pages
1. Cloudflare dashboard → **Workers & Pages → Create → Pages → Connect to Git** → pick this repo.
2. Build settings: **Framework preset: None**, **Build command: (empty)**,
   **Build output directory: `website`**.
3. Deploy. You get `https://<name>.pages.dev`.

## Option 3 — Vercel (config already committed)
1. vercel.com → **Add New → Project** → import this repo.
2. Vercel reads `vercel.json` (output dir `website`). Framework preset: **Other**.
3. Deploy. You get `https://<name>.vercel.app`.

## The portal is separate
`webapp/` is a FastAPI server, not a static site — it can't go on a static host.
Run it on a Python host (Render, Fly.io, Railway, or a VM):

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
