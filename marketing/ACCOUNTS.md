# Official accounts — 15-minute setup pack

Google, LinkedIn and X require a human to open an account (phone verification,
CAPTCHA, identity checks) and ban automated signups — so these three signups
are yours. Everything else is prefilled below: copy, paste, done. Do them in
this order; each step feeds the next.

## 0 · Domain first (5 min) — everything hangs off it

Buy at Cloudflare Registrar or Namecheap. Try in order:
`fleetvault.com` → `getfleetvault.com` → `fleetvault.io` → `fleetvaultaudit.com`.
Whatever you buy is `{domain}` below; the live site URL becomes `https://app.{domain}`
(point it at Render per LAUNCH_DAY step 5).

## 1 · Official email (5 min)

**Recommended: Google Workspace** ($8/user/mo) on `{domain}`:
- Create user: `nico@{domain}` (you)
- Add free aliases: `hello@{domain}` (public/site), `billing@{domain}` (Stripe receipts)
- Workspace's wizard sets the MX/SPF/DKIM records — accept all of them.

Zero-budget alternative: Zoho Mail free tier (5 users, custom domain, IMAP).

**Rules that protect deliverability:**
- Cold outreach NEVER sends from this domain. Instantly sends from the
  `go.{domain}` subdomain mailbox (OUTREACH.md step 5) — a burned subdomain is
  replaceable, your root domain is not.
- Put `nico@{domain}` into the Instantly signature variables and the site
  footer; set it as the reply-to so conversations land in your real inbox.

## 2 · LinkedIn company page (5 min)

Needs your personal LinkedIn logged in → **Work ▾ → Create a company page**.

| Field | Paste |
|---|---|
| Name | FleetVault |
| Tagline | Know every mile. Keep every dollar. |
| Website | https://app.{domain} |
| Industry | Freight & Package Transportation |
| Size | 2–10 employees |
| Logo | `brand/avatar-400.png` (shield on navy, 400×400) |
| Cover | `website/og.png` (LinkedIn crops to 1128×191 — the headline band survives) |
| About | FleetVault finds the money leaking out of freight fleets — lanes priced under market, empty miles nobody monetizes, detention earned and never invoiced, factoring fees drifted above market. A flat $1,500 Margin Leak Audit from 90 days of your own data, then continuous monitoring backed by the 5× Pledge. Every figure traceable to its formula. https://app.{domain} |

## 3 · X account (5 min)

Sign up with `hello@{domain}`. Handle, in order of preference:
`@FleetVaultHQ` → `@GetFleetVault` → `@FleetVaultOps`.

| Field | Paste |
|---|---|
| Name | FleetVault |
| Bio | We find the $500/truck/month your P&L can't see. Margin Leak Audits for freight fleets · 5× ROI, guaranteed · app.{domain} |
| Avatar | `brand/avatar-400.png` |
| Header | `brand/x-header-1500x500.png` (pre-cropped to X's exact size) |
| Location | Toronto, ON |

## 4 · Wire the handles back in (2 min)

- Site footer + Instantly signature: add the LinkedIn page URL and @handle.
- First posts: the **Marketer agent** queues one ready-to-paste post every
  weekday in `operations/social-queue-<date>.md` (in the daily GitHub
  artifact, next to the outreach sequences). Day one is the 240-truck flag
  plant. Paste, post, reply to comments — that's the whole job.

## Assets inventory (all in the repo, all platform-sized)

| File | Use |
|---|---|
| `brand/avatar-512.png` / `avatar-400.png` | LinkedIn logo, X avatar, Gmail profile |
| `brand/x-header-1500x500.png` | X header, exact size |
| `website/og.png` | LinkedIn cover + the card every shared link renders |
| `brand/logo.svg` / `logo-dark.svg` | print/site use |
