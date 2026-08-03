"""FleetVault client portal (FastAPI).

Upload a fleet's four exports (or run the built-in sample), and the app runs the
same audit engine as the CLI, shows the recoverable-margin breakdown, and serves
the generated PDF/DOCX report + audit trail for download.

Run locally:  uvicorn webapp.app:app --reload
"""

from __future__ import annotations

import base64
import copy
import hashlib
import hmac
import json
import os
import secrets
import uuid

# Load a local .env if present (no-op on hosts that inject env vars directly).
try:  # pragma: no cover - convenience only
    from dotenv import load_dotenv

    load_dotenv()
except Exception:
    pass

import yaml
from fastapi import Cookie, Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.security import HTTPBasic, HTTPBasicCredentials

from fleetvault import accounts, billing, dashboard
from fleetvault.analysis import run_analysis
from fleetvault.config import CLIENTS_DIR, ClientConfig
from fleetvault.ingest import DataQualityError, ingest_all
from fleetvault.pipeline import _write_analysis_artifacts
from fleetvault.report import build_report

from .brand import esc, money, page

app = FastAPI(title="FleetVault Portal")

RUNS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "webapp", "runs")
FEEDS = ["settlements", "fuel", "factoring", "eld_dwell"]
MAX_UPLOAD_BYTES = 30 * 1024 * 1024  # 30 MB per file — reject oversized uploads

# --- admin auth (protects the CEO deck / brand-wide financials) --------------
# Credentials come from the environment. If unset, admin surfaces are LOCKED by
# default (503) rather than exposing brand financials — secure by default.
_basic = HTTPBasic(auto_error=False)


def require_admin(credentials: HTTPBasicCredentials = Depends(_basic)) -> bool:
    user = os.environ.get("FLEETVAULT_ADMIN_USER")
    pw = os.environ.get("FLEETVAULT_ADMIN_PASSWORD")
    if not user or not pw:
        raise HTTPException(
            status_code=503,
            detail="Admin area is locked. Set FLEETVAULT_ADMIN_USER and FLEETVAULT_ADMIN_PASSWORD to enable it.",
        )
    if credentials is None or not (
        secrets.compare_digest(credentials.username, user)
        and secrets.compare_digest(credentials.password, pw)
    ):
        raise HTTPException(status_code=401, detail="Not authenticated",
                            headers={"WWW-Authenticate": "Basic"})
    return True


async def _save_upload(up: UploadFile, dest: str) -> None:
    # Stream in chunks and stop AT the limit — reading the whole body first
    # would let one oversized POST occupy gigabytes of memory before the 413.
    written = 0
    with open(dest, "wb") as fh:
        while True:
            chunk = await up.read(1024 * 1024)
            if not chunk:
                break
            written += len(chunk)
            if written > MAX_UPLOAD_BYTES:
                fh.close()
                os.unlink(dest)
                raise HTTPException(status_code=413,
                                    detail=f"{up.filename or 'file'} exceeds the "
                                           f"{MAX_UPLOAD_BYTES // (1024 * 1024)} MB upload limit.")
            fh.write(chunk)


# --- customer accounts + signed session cookie -------------------------------
COOKIE_NAME = "fv_session"


def _store() -> accounts.AccountStore:
    return accounts.AccountStore()


# Unconfigured deployments get a RANDOM per-process secret, never a public
# constant a stranger could sign cookies with. Sessions won't survive a restart
# until FLEETVAULT_SESSION_SECRET is set — that's the correct failure mode.
_EPHEMERAL_SECRET = secrets.token_bytes(32)


def _session_secret() -> bytes:
    s = (os.environ.get("FLEETVAULT_SESSION_SECRET")
         or os.environ.get("FLEETVAULT_ADMIN_PASSWORD"))
    return s.encode() if s else _EPHEMERAL_SECRET


def _sign_email(email: str) -> str:
    mac = hmac.new(_session_secret(), email.encode(), hashlib.sha256).hexdigest()
    return base64.urlsafe_b64encode(f"{email}|{mac}".encode()).decode()


def _read_session(value: str):
    try:
        raw = base64.urlsafe_b64decode(value.encode()).decode()
        email, mac = raw.rsplit("|", 1)
    except Exception:
        return None
    expect = hmac.new(_session_secret(), email.encode(), hashlib.sha256).hexdigest()
    return email if hmac.compare_digest(mac, expect) else None


def current_account(fv_session: str = Cookie(default=None)):
    """The logged-in customer account, or None."""
    if not fv_session:
        return None
    email = _read_session(fv_session)
    return _store().get_by_email(email) if email else None
DOWNLOADS = {
    "Margin-Leak-Audit.pdf": "Audit report (PDF)",
    "Margin-Leak-Audit.docx": "Audit report (Word)",
    "audit_trail.csv": "Audit trail — every figure & formula",
    "findings_summary.csv": "Findings summary",
    "cash_forecast_13wk.csv": "13-week cash forecast",
    "lane_pnl.csv": "Lane P&L",
}


def _default_config_data() -> dict:
    with open(os.path.join(CLIENTS_DIR, "sample", "config.yaml"), "r", encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def _new_run() -> tuple[str, str]:
    run_id = uuid.uuid4().hex[:12]
    run_dir = os.path.join(RUNS_DIR, run_id)
    os.makedirs(os.path.join(run_dir, "raw"), exist_ok=True)
    os.makedirs(os.path.join(run_dir, "output"), exist_ok=True)
    return run_id, run_dir


def _make_cfg(run_dir: str, client_name: str) -> ClientConfig:
    data = copy.deepcopy(_default_config_data())
    data.setdefault("client", {})["name"] = client_name or "Your Fleet"
    return ClientConfig(
        name=data["client"]["name"],
        root=run_dir,
        raw_dir=os.path.join(run_dir, "raw"),
        output_dir=os.path.join(run_dir, "output"),
        data=data,
    )


def _summarize(run_id: str, cfg: ClientConfig, res) -> dict:
    lanes = res.lanes.lanes.sort_values("net_margin_monthly", ascending=False)
    picked = list(lanes.head(3).itertuples()) + list(lanes.tail(3).itertuples())
    seen, lane_rows = set(), []
    for r in picked:
        if r.lane in seen:
            continue
        seen.add(r.lane)
        lane_rows.append({
            "lane": r.lane, "loads": int(r.loads),
            "rev_cpm": None if r.rev_cpm != r.rev_cpm else round(r.rev_cpm, 2),
            "true_cpm": None if r.true_cpm != r.true_cpm else round(r.true_cpm, 2),
            "net_monthly": round(r.net_margin_monthly, 0),
        })
    files = [f for f in DOWNLOADS if os.path.isfile(os.path.join(cfg.output_dir, f))]
    return {
        "run_id": run_id,
        "client": cfg.name,
        "period_days": res.tcpm.period_days,
        "revenue": round(res.tcpm.total_revenue, 0),
        "loads": int(len(res.tcpm.loads)),
        "breakeven": round(res.tcpm.breakeven_cpm, 2),
        "total_monthly": round(res.total_monthly, 0),
        "total_annual": round(res.total_annual, 0),
        "roi_multiple": round(res.roi_multiple, 1),
        "categories": [
            {"label": c.label, "monthly": round(c.monthly, 0), "recoverability": c.recoverability}
            for c in res.recovery_plan
        ],
        "lanes": lane_rows,
        "warnings": [w for w in (res.tcpm.period_warning, res.detention.caveat, res.fees.fuel_note) if w],
        "files": files,
    }


def _execute(cfg: ClientConfig, run_id: str) -> dict:
    """Run the full pipeline and persist a summary. Raises DataQualityError."""
    feeds = ingest_all(cfg)
    res = run_analysis(cfg, feeds)
    _write_analysis_artifacts(cfg, res)
    build_report(res, cfg.output_dir, make_pdf=True)
    summary = _summarize(run_id, cfg, res)
    with open(os.path.join(cfg.output_dir, "run.json"), "w", encoding="utf-8") as fh:
        json.dump(summary, fh)
    return summary


def _run_and_render(cfg: ClientConfig, run_id: str) -> HTMLResponse:
    try:
        summary = _execute(cfg, run_id)
    except DataQualityError as exc:
        return HTMLResponse(page("Audit — data quality", _error_body(str(exc))), status_code=200)
    return HTMLResponse(page(f"{cfg.name} — Margin Leak Audit", _results_body(summary)))


# ---------------------------------------------------------------- routes -----
# The portal serves the marketing site itself, so one deployment launches the
# whole brand — site, funnel, checkout, accounts, CEO deck — on one origin.
WEBSITE_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "website")


@app.get("/", include_in_schema=False)
@app.get("/index.html", include_in_schema=False)
def marketing_home() -> FileResponse:
    return FileResponse(os.path.join(WEBSITE_DIR, "index.html"), media_type="text/html")


@app.get("/legal", include_in_schema=False)
@app.get("/legal.html", include_in_schema=False)
def marketing_legal() -> FileResponse:
    return FileResponse(os.path.join(WEBSITE_DIR, "legal.html"), media_type="text/html")


@app.get("/privacy", include_in_schema=False)
@app.get("/privacy.html", include_in_schema=False)
def marketing_privacy() -> FileResponse:
    return FileResponse(os.path.join(WEBSITE_DIR, "privacy.html"), media_type="text/html")


@app.get("/terms", include_in_schema=False)
@app.get("/terms.html", include_in_schema=False)
def marketing_terms() -> FileResponse:
    return FileResponse(os.path.join(WEBSITE_DIR, "terms.html"), media_type="text/html")


@app.get("/robots.txt", include_in_schema=False)
def robots_txt() -> FileResponse:
    return FileResponse(os.path.join(WEBSITE_DIR, "robots.txt"), media_type="text/plain")


@app.get("/sitemap.xml", include_in_schema=False)
def sitemap_xml() -> FileResponse:
    return FileResponse(os.path.join(WEBSITE_DIR, "sitemap.xml"), media_type="application/xml")


@app.get("/blog", include_in_schema=False)
@app.get("/blog.html", include_in_schema=False)
def blog_index() -> FileResponse:
    return FileResponse(os.path.join(WEBSITE_DIR, "blog.html"), media_type="text/html")


_BLOG_POSTS = {
    "six-margin-leaks": "blog-six-margin-leaks.html",
    "unbilled-detention": "blog-unbilled-detention.html",
}


@app.get("/blog/{slug}", include_in_schema=False)
def blog_post(slug: str) -> FileResponse:
    filename = _BLOG_POSTS.get(slug.removesuffix(".html"))
    if not filename:
        raise HTTPException(status_code=404, detail="Post not found")
    return FileResponse(os.path.join(WEBSITE_DIR, filename), media_type="text/html")


@app.get("/favicon.svg", include_in_schema=False)
@app.get("/favicon.ico", include_in_schema=False)
def favicon() -> FileResponse:
    return FileResponse(os.path.join(WEBSITE_DIR, "favicon.svg"), media_type="image/svg+xml")


@app.get("/og.png", include_in_schema=False)
def og_image() -> FileResponse:
    return FileResponse(os.path.join(WEBSITE_DIR, "og.png"), media_type="image/png")


@app.get("/audit", response_class=HTMLResponse)
def index() -> str:
    return page("FleetVault — run a Margin Leak Audit", _form_body())


# --- top of funnel: 60-second estimate -> captured lead ----------------------
# /audit needs four CSV exports. A cold visitor from an ad will never do that on
# a first touch, which is why paid traffic converted at zero. /estimate asks for
# four numbers an owner knows from memory, shows the number immediately, and
# only then asks for an email. This is the page ads point at.

def _leads():
    from fleetvault.leadgen import LeadStore
    return LeadStore()


@app.get("/estimate", response_class=HTMLResponse)
def estimate_form() -> str:
    return page("What is your fleet leaking? — 60-second estimate", _estimate_body())


@app.post("/estimate", response_class=HTMLResponse)
def estimate_run(trucks: int = Form(...),
                 detention_hrs: float = Form(1.5),
                 pct_billed: float = Form(30.0),
                 rate_per_mile: float = Form(2.10)) -> HTMLResponse:
    from fleetvault.leadgen import estimate as run_estimate
    try:
        est = run_estimate(trucks, detention_hrs, pct_billed, rate_per_mile)
    except (ValueError, TypeError):
        return HTMLResponse(page("Estimate", _estimate_body(
            error="Enter a truck count and we'll do the rest.")), status_code=400)
    return HTMLResponse(page(
        f"Your fleet is leaking about {money(est['total_monthly'])} a month",
        _estimate_result_body(est)))


@app.post("/lead", response_class=HTMLResponse)
def capture_lead(email: str = Form(...),
                 name: str = Form(""),
                 company: str = Form(""),
                 phone: str = Form(""),
                 trucks: int = Form(0),
                 detention_hrs: float = Form(1.5),
                 pct_billed: float = Form(30.0),
                 rate_per_mile: float = Form(2.10)) -> HTMLResponse:
    from fleetvault.leadgen import estimate as run_estimate, valid_email
    if not valid_email(email):
        est = run_estimate(trucks or 1, detention_hrs, pct_billed, rate_per_mile)
        return HTMLResponse(page("Estimate", _estimate_result_body(
            est, error="That email doesn't look right — check it and try again.")),
            status_code=400)
    est = run_estimate(trucks or 1, detention_hrs, pct_billed, rate_per_mile)
    try:
        _leads().add(email, name=name, company=company, phone=phone, est=est,
                     source="estimate")
    except Exception:  # never lose the visitor to a storage error
        pass
    return HTMLResponse(page("Thanks — check your inbox", _lead_thanks_body(est, company)))


@app.get("/leads", response_class=HTMLResponse)
def leads_dashboard(_: bool = Depends(require_admin)) -> str:
    return page("Leads", _leads_body(_leads()))


@app.post("/sample", response_class=HTMLResponse)
def run_sample() -> HTMLResponse:
    from sample_data.generator import generate_sample_data
    run_id, run_dir = _new_run()
    cfg = _make_cfg(run_dir, "Sample Fleet Co.")
    generate_sample_data(cfg.raw_dir)
    return _run_and_render(cfg, run_id)


@app.post("/run", response_class=HTMLResponse)
async def run_upload(
    client_name: str = Form(""),
    settlements: UploadFile = File(...),
    fuel: UploadFile = File(...),
    factoring: UploadFile = File(...),
    eld_dwell: UploadFile = File(...),
) -> HTMLResponse:
    run_id, run_dir = _new_run()
    cfg = _make_cfg(run_dir, client_name)
    uploads = {"settlements": settlements, "fuel": fuel, "factoring": factoring, "eld_dwell": eld_dwell}
    for feed, up in uploads.items():
        await _save_upload(up, os.path.join(cfg.raw_dir, f"{feed}.csv"))
    return _run_and_render(cfg, run_id)


@app.get("/r/{run_id}", response_class=HTMLResponse)
def results(run_id: str) -> HTMLResponse:
    safe = os.path.basename(run_id)
    path = os.path.join(RUNS_DIR, safe, "output", "run.json")
    if not os.path.isfile(path):
        return HTMLResponse(page("Not found", "<div class='card'><h1>Run not found</h1>"
                                 "<p class='lead'>That audit has expired or never existed. "
                                 "<a href='/audit'>Start a new one</a>.</p></div>"), status_code=404)
    with open(path, encoding="utf-8") as fh:
        return HTMLResponse(page("Margin Leak Audit", _results_body(json.load(fh))))


@app.get("/download/{run_id}/{name}")
def download(run_id: str, name: str):
    safe_run, safe_name = os.path.basename(run_id), os.path.basename(name)
    if safe_name not in DOWNLOADS:
        return HTMLResponse("Unknown file", status_code=404)
    path = os.path.join(RUNS_DIR, safe_run, "output", safe_name)
    if not os.path.isfile(path):
        return HTMLResponse("File not found", status_code=404)
    return FileResponse(path, filename=safe_name)


@app.get("/ceo", response_class=HTMLResponse)
def ceo(_: bool = Depends(require_admin)) -> str:
    from fleetvault.agents import load_latest_operations
    overview = dashboard.collect_overview(runs_dir=RUNS_DIR)
    overview["operations"] = load_latest_operations()
    return page("FleetVault — Command Deck", _ceo_body(overview))


@app.get("/api/overview")
def api_overview(_: bool = Depends(require_admin)) -> dict:
    o = dashboard.collect_overview(runs_dir=RUNS_DIR)
    return {"kpis": o["kpis"], "clients": o["clients"], "recent_runs": o["recent_runs"]}


@app.get("/pricing", response_class=HTMLResponse)
def pricing() -> str:
    return page("FleetVault — pricing", _pricing_body())


@app.post("/checkout/{plan}")
def checkout(plan: str, request: Request):
    if plan not in billing.PLANS:
        return HTMLResponse("Unknown plan", status_code=404)
    try:
        url = billing.create_checkout_url(plan, str(request.base_url))
        return RedirectResponse(url, status_code=303)
    except billing.BillingNotConfigured as exc:
        return HTMLResponse(page("Checkout", _billing_unconfigured(str(exc))), status_code=200)


@app.get("/billing/success", response_class=HTMLResponse)
def billing_success(session_id: str = "") -> HTMLResponse:
    # Provision immediately from the checkout session (idempotent with the
    # webhook) so the customer gets their login credentials right away.
    acct = None
    if session_id:
        try:
            session = billing.retrieve_checkout_session(session_id)
            res = accounts.handle_stripe_event(
                {"type": "checkout.session.completed", "data": {"object": session}}, _store())
            if res.get("handled"):
                acct = _store().get_by_email(res["email"])
        except Exception:
            acct = None
    return HTMLResponse(page("Welcome to FleetVault", _success_body(acct)))


@app.post("/webhooks/stripe")
async def stripe_webhook(request: Request):
    """Stripe → account provisioning. Verifies the signature with STRIPE_WEBHOOK_SECRET."""
    secret = os.environ.get("STRIPE_WEBHOOK_SECRET")
    if not secret:
        return JSONResponse({"error": "webhook_not_configured"}, status_code=503)
    payload = await request.body()
    sig = request.headers.get("stripe-signature")
    try:
        import stripe
        stripe.Webhook.construct_event(payload, sig, secret)  # verify signature only
    except Exception as exc:
        return JSONResponse({"error": "invalid_signature", "detail": str(exc)}, status_code=400)
    # Use a plain dict for our handler (avoids StripeObject attribute quirks).
    event = json.loads(payload)
    result = accounts.handle_stripe_event(event, _store())
    return {"received": True, **result}


@app.get("/login", response_class=HTMLResponse)
def login_form() -> str:
    return page("FleetVault — sign in", _login_body())


@app.post("/login")
def login(email: str = Form(...), token: str = Form(...)):
    acct = _store().authenticate(email, token)
    if not acct:
        return HTMLResponse(page("Sign in", _login_body(error="Email or access key not recognized.")),
                            status_code=401)
    resp = RedirectResponse("/account", status_code=303)
    resp.set_cookie(COOKIE_NAME, _sign_email(acct["email"]), httponly=True, samesite="lax",
                    max_age=60 * 60 * 24 * 30)
    return resp


@app.get("/logout")
def logout():
    resp = RedirectResponse("/login", status_code=303)
    resp.delete_cookie(COOKIE_NAME)
    return resp


@app.get("/account", response_class=HTMLResponse)
def account_page(acct: dict = Depends(current_account)):
    if not acct:
        return RedirectResponse("/login", status_code=303)
    return HTMLResponse(page("Your FleetVault account", _account_body(acct)))


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "billing_configured": billing.is_configured()}


# --- digital-assistant calendar feed ------------------------------------------
# Subscribe once in Google Calendar ("Add calendar → From URL"):
#   https://<app>/assistant.ics?token=<FLEETVAULT_ASSISTANT_TOKEN>
# and client meetings + deals closed appear on the CEO's phone automatically.
# Locked behind a token: the pipeline and client list are not public.
@app.get("/assistant.ics", include_in_schema=False)
def assistant_feed(token: str = ""):
    expected = os.environ.get("FLEETVAULT_ASSISTANT_TOKEN", "")
    if not expected:
        raise HTTPException(status_code=503,
                            detail="Assistant feed is locked. Set FLEETVAULT_ASSISTANT_TOKEN to enable it.")
    if not token or not secrets.compare_digest(token, expected):
        raise HTTPException(status_code=403, detail="Bad or missing token.")
    from fleetvault.assistant import render_feed
    ics = render_feed(store=_store())
    return Response(content=ics, media_type="text/calendar; charset=utf-8",
                    headers={"Cache-Control": "private, max-age=900",
                             "Content-Disposition": 'inline; filename="fleetvault-assistant.ics"'})


# ------------------------------------------------------------- JSON API ------
# Interactive docs are auto-served by FastAPI at /docs and /redoc.
from fleetvault import __version__ as _ENGINE_VERSION  # noqa: E402


@app.get("/api/health")
def api_health() -> dict:
    return {"status": "ok", "engine_version": _ENGINE_VERSION,
            "billing_configured": billing.is_configured()}


@app.post("/api/audit")
async def api_audit(
    client_name: str = Form(""),
    settlements: UploadFile = File(...),
    fuel: UploadFile = File(...),
    factoring: UploadFile = File(...),
    eld_dwell: UploadFile = File(...),
):
    """Run an audit from four uploaded CSVs and return the result as JSON.
    On bad data, returns 422 with the data-quality gate message."""
    run_id, run_dir = _new_run()
    cfg = _make_cfg(run_dir, client_name)
    for feed, up in {"settlements": settlements, "fuel": fuel,
                     "factoring": factoring, "eld_dwell": eld_dwell}.items():
        await _save_upload(up, os.path.join(cfg.raw_dir, f"{feed}.csv"))
    try:
        return _execute(cfg, run_id)
    except DataQualityError as exc:
        return JSONResponse({"error": "data_quality_gate", "detail": str(exc)}, status_code=422)


@app.post("/api/audit/sample")
def api_audit_sample() -> dict:
    from sample_data.generator import generate_sample_data
    run_id, run_dir = _new_run()
    cfg = _make_cfg(run_dir, "Sample Fleet Co.")
    generate_sample_data(cfg.raw_dir)
    return _execute(cfg, run_id)


@app.get("/api/runs/{run_id}")
def api_run(run_id: str):
    path = os.path.join(RUNS_DIR, os.path.basename(run_id), "output", "run.json")
    if not os.path.isfile(path):
        return JSONResponse({"error": "not_found"}, status_code=404)
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


# ------------------------------------------------------------- rendering -----
def _form_body() -> str:
    fields = "".join(
        f"""<label class="field"><span class="lab">{esc(f.replace('_',' '))} CSV</span>
        <input type="file" name="{f}" accept=".csv" required></label>"""
        for f in FEEDS
    )
    return f"""
<div class="card">
  <span class="eyebrow">Margin Leak Audit</span>
  <h1>Run an audit on your fleet data</h1>
  <p class="lead">Upload your four exports and we'll compute the recoverable margin — unprofitable lanes,
    unbilled detention, factoring drift and fuel leakage — then generate the report and audit trail.</p>
  <form method="post" action="/sample" style="margin-top:20px">
    <button class="btn btn-gold" type="submit">▶ Run the sample fleet (no upload needed)</button>
    <span class="hint" style="display:inline-block;margin-left:12px">46 trucks · 90 days · ~3,000 loads</span>
  </form>
</div>

<div class="card">
  <h2 style="font-size:22px">…or upload your own</h2>
  <p class="hint">CSV headers should match the canonical fields (see the sample export / README). If a required
    column is missing, the data-quality gate will tell you exactly what to fix — nothing is silently dropped.</p>
  <form method="post" action="/run" enctype="multipart/form-data" style="margin-top:18px">
    <label class="field"><span class="lab">Client / fleet name</span>
      <input type="text" name="client_name" placeholder="Acme Freight LLC"></label>
    <div class="grid2">{fields}</div>
    <button class="btn btn-gold" type="submit" style="margin-top:8px">Run the audit →</button>
  </form>
</div>"""


def _estimate_body(error: str = "") -> str:
    from fleetvault.leadgen import (DEFAULT_BILLED_PCT, DEFAULT_DETENTION_HRS,
                                    DEFAULT_RATE_PER_MILE)
    err = f"<div class='err'>{esc(error)}</div>" if error else ""
    return f"""
<div class="card">
  <span class="eyebrow">60-second estimate · no upload, no login</span>
  <h1>What is your fleet leaking every month?</h1>
  <p class="lead">Four numbers you already know. No TMS export, no call, no credit card.
    You'll see the number on the next screen.</p>
  {err}
  <form method="post" action="/estimate" style="margin-top:22px">
    <label class="field"><span class="lab">How many trucks do you run?</span>
      <input type="number" name="trucks" min="1" max="10000" placeholder="140" required
             autofocus></label>
    <div class="grid2">
      <label class="field"><span class="lab">Detention hours per truck per week,
        past the free window</span>
        <input type="number" step="0.5" min="0" max="40" name="detention_hrs"
               value="{DEFAULT_DETENTION_HRS}"></label>
      <label class="field"><span class="lab">% of those hours you actually invoice</span>
        <input type="number" step="5" min="0" max="100" name="pct_billed"
               value="{DEFAULT_BILLED_PCT:g}"></label>
    </div>
    <label class="field"><span class="lab">Average linehaul revenue per mile</span>
      <input type="number" step="0.05" min="0.5" max="12" name="rate_per_mile"
             value="{DEFAULT_RATE_PER_MILE}"></label>
    <button class="btn btn-gold" type="submit" style="margin-top:10px">
      Show me the number →</button>
    <p class="hint" style="margin-top:12px">Not sure on the middle two? Leave the defaults —
      they're the dry-van averages. You can change them on the results page.</p>
  </form>
</div>

<div class="card">
  <h2 style="font-size:20px">Why this isn't a guess</h2>
  <p class="hint">Every line on the result page shows its own arithmetic — truck count,
    hours, rate, percentage — so you can check it on paper before you believe it.
    It's a model, not a measurement of your books. The only way to get your real number
    is <a href="/audit">the audit</a>, which reads your actual exports.</p>
</div>"""


def _hidden_inputs(est: dict) -> str:
    return (f"<input type='hidden' name='trucks' value='{est['trucks']}'>"
            f"<input type='hidden' name='detention_hrs' "
            f"value='{est['detention_hrs_per_truck_week']}'>"
            f"<input type='hidden' name='pct_billed' "
            f"value='{est['pct_detention_billed']}'>"
            f"<input type='hidden' name='rate_per_mile' value='{est['rate_per_mile']}'>")


def _estimate_result_body(est: dict, error: str = "") -> str:
    cats = "".join(
        f"""<div class="cat"><span>{esc(c['label'])}<br>
        <span class="hint">{esc(c['how'])}</span></span>
        <span class="amt">{money(c['monthly'])}</span></div>"""
        for c in est["categories"])
    err = f"<div class='err'>{esc(error)}</div>" if error else ""
    pledge = ""
    if est["pledge_eligible"]:
        pledge = f"""
  <div class="warn" style="border-color:var(--gold)">At this size the audit carries the
    <b>5× Pledge</b> — if we don't identify at least 5× the ${est['audit_fee']:,.0f} fee in
    recoverable margin, you don't pay.</div>"""
    return f"""
<div class="card">
  <span class="eyebrow">Estimated recoverable margin · {est['trucks']:,} trucks</span>
  <div class="readout">{money(est['total_monthly'])}</div>
  <div class="muted">per month · <span class="mono">{money(est['total_annual'])}</span> a year ·
    <span class="mono">{money(est['per_truck_monthly'])}</span> per truck per month</div>
  <div class="cats">{cats}</div>
  <div class="warn">This is a <b>model, not a measurement</b>. It's built from fleet averages and
    the four numbers you entered — we have not seen a single row of your data. Treat it as a
    reason to look, not as a finding.</div>
  {pledge}
</div>

<div class="card">
  <span class="eyebrow">Get the breakdown</span>
  <h2 style="font-size:23px">Where do we send it?</h2>
  <p class="lead">We'll email you this breakdown as a one-page PDF, plus the CSV template that
    turns this estimate into your real number. No sequence, no drip. One email.</p>
  {err}
  <form method="post" action="/lead" style="margin-top:18px">
    {_hidden_inputs(est)}
    <div class="grid2">
      <label class="field"><span class="lab">Your name</span>
        <input type="text" name="name" placeholder="Sam Whitfield"></label>
      <label class="field"><span class="lab">Company</span>
        <input type="text" name="company" placeholder="Whitfield Carriers"></label>
    </div>
    <div class="grid2">
      <label class="field"><span class="lab">Work email</span>
        <input type="email" name="email" placeholder="you@yourfleet.com" required></label>
      <label class="field"><span class="lab">Phone (optional)</span>
        <input type="text" name="phone" placeholder="(555) 555-0123"></label>
    </div>
    <button class="btn btn-gold" type="submit" style="margin-top:8px">
      Send me the breakdown →</button>
  </form>
</div>

<div class="card" style="text-align:center">
  <p class="lead" style="margin:0 auto">Want the real number instead of the model?
    The audit reads your own exports.</p>
  <a class="btn btn-ghost" href="/audit" style="margin-top:16px">Run the audit on my data</a>
  <a class="btn btn-ghost" href="/estimate" style="margin-top:16px">Change my numbers</a>
</div>"""


def _lead_thanks_body(est: dict, company: str = "") -> str:
    who = f" for {esc(company)}" if company else ""
    return f"""
<div class="card">
  <span class="eyebrow">You're on the list</span>
  <h1>Breakdown is on its way{who}.</h1>
  <p class="lead">You'll get the one-page PDF and the CSV template shortly. If it hasn't landed
    in ten minutes, check spam and then reply to us directly at
    <a href="mailto:nico@getfleetvault.com">nico@getfleetvault.com</a>.</p>
  <div class="cats">
    <div class="cat"><span>Your estimate<br><span class="hint">model, not a measurement</span></span>
      <span class="amt">{money(est['total_monthly'])}/mo</span></div>
  </div>
</div>

<div class="card">
  <h2 style="font-size:21px">If you'd rather skip ahead</h2>
  <p class="lead">The estimate uses averages. The audit uses your data — 90 days of exports,
    a real number, and a line-by-line trail you can reconstruct by hand.</p>
  <a class="btn btn-gold" href="/audit" style="margin-top:8px">Run the audit →</a>
  <a class="btn btn-ghost" href="/pricing" style="margin-top:8px">See pricing</a>
</div>"""


def _leads_body(store) -> str:
    rows = store.all_leads(limit=500)
    k = store.counts()
    import datetime as _dt
    trs = ""
    for r in rows:
        when = _dt.datetime.fromtimestamp(r["created_at"]).strftime("%Y-%m-%d %H:%M")
        star = " ★" if r["pledge_eligible"] else ""
        trs += (f"<tr><td class='mono'>{esc(when)}</td>"
                f"<td>{esc(r['name'] or '—')}{star}</td>"
                f"<td>{esc(r['company'] or '—')}</td>"
                f"<td class='mono'>{esc(r['email'])}</td>"
                f"<td class='mono'>{esc(r['phone'] or '—')}</td>"
                f"<td class='mono'>{r['trucks'] or '—'}</td>"
                f"<td class='mono'>{money(r['est_monthly'])}</td></tr>")
    if not trs:
        trs = ("<tr><td colspan='7' class='hint'>No leads yet. Send traffic to "
               "<b>/estimate</b> — that's the capture page.</td></tr>")
    return f"""
<div class="card">
  <span class="eyebrow">Lead capture</span>
  <h1>{k['total']:,} leads · {k['last_24h']:,} in the last 24h</h1>
  <p class="lead">{k['qualified']:,} are at or above the 5× Pledge floor.
    Combined estimated leak across all leads:
    <span class="mono">{money(k['est_pipeline_monthly'])}</span>/month.</p>
</div>
<div class="card">
  <div class="tscroll"><table>
    <thead><tr><th>When</th><th>Name</th><th>Company</th><th>Email</th><th>Phone</th>
      <th>Trucks</th><th>Est/mo</th></tr></thead>
    <tbody>{trs}</tbody>
  </table></div>
  <p class="hint" style="margin-top:14px">★ = qualifies for the 5× Pledge.
    Call the starred rows first.</p>
</div>"""


def _results_body(s: dict) -> str:
    cats = "".join(
        f"""<div class="cat"><span>{esc(c['label'])}<br><span class="hint">{esc(c['recoverability'])}</span></span>
        <span class="amt">{money(c['monthly'])}</span></div>"""
        for c in s["categories"]
    )
    lane_rows = ""
    for r in s["lanes"]:
        net = r["net_monthly"]
        cls = "pos" if net >= 0 else "neg"
        sign = "+" if net >= 0 else "–"
        rev = "n/a" if r["rev_cpm"] is None else f"${r['rev_cpm']:.2f}"
        tc = "n/a" if r["true_cpm"] is None else f"${r['true_cpm']:.2f}"
        lane_rows += (f"<tr><td>{esc(r['lane'])}</td><td>{r['loads']}</td><td>{rev}</td>"
                      f"<td>{tc}</td><td class='{cls}'>{sign}{money(abs(net))}</td></tr>")
    warnings = "".join(f"<div class='warn'>! {esc(w)}</div>" for w in s.get("warnings", []))
    files = "".join(
        f"<a class='chip' href='/download/{esc(s['run_id'])}/{esc(f)}'>↓ {esc(DOWNLOADS[f])}</a>"
        for f in s["files"]
    )
    return f"""
<div class="card">
  <span class="eyebrow">Recoverable margin found · {esc(s['client'])}</span>
  <div class="readout">{money(s['total_monthly'])}</div>
  <div class="muted">per month · <span class="mono">{money(s['total_annual'])}</span> a year ·
    from {esc(s['period_days'])} days · {esc(f"{s['loads']:,}")} loads ·
    breakeven <span class="mono">${esc(f"{s['breakeven']:.2f}")}</span>/mi{
    f" · <span class='mono' style='color:var(--green)'>{s['roi_multiple']}× ROI on Command</span>"
    if s.get('roi_multiple') else ""}</div>
  <div class="cats">{cats}</div>
  {warnings}
  <div class="chips" style="margin-top:22px">{files}</div>
</div>

<div class="card">
  <h2 style="font-size:20px">Lane &amp; customer profitability</h2>
  <p class="hint">True cost per mile after fuel, driver pay, deadhead and allocated fixed cost. Losses in red.</p>
  <div class="tscroll"><table>
    <thead><tr><th>Lane</th><th>Loads</th><th>Rev / mi</th><th>True cost / mi</th><th>Net margin / mo</th></tr></thead>
    <tbody>{lane_rows}</tbody>
  </table></div>
</div>

<div class="card" style="text-align:center">
  <p class="lead" style="margin:0 auto">Every figure above is traceable — download the audit trail to reconstruct any number by hand.</p>
  <a class="btn btn-ghost" href="/audit" style="margin-top:16px">Run another audit</a>
</div>"""


def _retention_tile(k: dict, tile) -> str:
    # Net retention: (start - lost) / start per month. Revenue is for vanity,
    # retention is for sanity — bands: ≥90 great, 80–89 okay, <80 leaky.
    pct = k.get("net_retention_pct")
    if pct is None:
        return tile("Net retention", "—", "p", "no paying accounts yet this month")
    cls = "g" if pct >= 90 else ("gold" if pct >= 80 else "red")
    label = "great — growth compounds" if pct >= 90 else (
        "okay — room to improve" if pct >= 80 else "leaky — growth will stall")
    return tile("Net retention", f"{pct:.0f}%", cls, label)


def _ceo_body(o: dict) -> str:
    k = o["kpis"]
    fmt_ts = o["fmt_ts"]

    def tile(label, value, cls="p", sub=""):
        return (f"<div class='tile'><div class='k'>{esc(label)}</div>"
                f"<div class='v {cls}'>{value}</div>"
                f"<div class='sub'>{sub}</div></div>")

    tiles = "".join([
        tile("Recurring revenue", money(k["mrr"]), "g", f"{money(k['arr'])} ARR · {k['clients_on_command']} on Command"),
        tile("Recovered for clients", money(k["recovered_for_clients_monthly"]) + "<span style='font-size:14px'>/mo</span>",
             "gold", f"of {money(k['identified_for_clients_monthly'])}/mo found"),
        tile("Active clients", str(k["clients_total"]),
             "p", f"{k['clients_on_command']} command · {k['clients_audited'] - k['clients_on_command']} audited · {k['clients_prospect']} prospect"),
        tile("Pipeline leads", f"{k['pipeline_leads']:,}", "p", "fmcsa prospects sourced"),
        _retention_tile(k, tile),
    ])

    # recovery progress
    pct = k["recovery_pct"]
    recovery = f"""
    <div class="card">
      <div style="display:flex;justify-content:space-between;align-items:baseline;flex-wrap:wrap;gap:8px">
        <h2 style="font-size:19px">Recovered Value ledger</h2>
        <span class="mono muted">{money(k['recovered_for_clients_monthly'])} banked / {money(k['identified_for_clients_monthly'])} found · {pct:.0f}%</span>
      </div>
      <div class="bar"><i style="width:{min(100.0, max(2.0, pct)):.1f}%"></i></div>
      <div class="sub" style="color:var(--muted-2);margin-top:10px">
        Audit revenue booked: <span class="mono">{money(k['audit_revenue_booked'])}</span> ·
        Open below-breakeven lanes across clients: <span class="mono">{k['open_losing_lanes']}</span>
      </div>
    </div>"""

    # client roster
    rows = ""
    for c in o["clients"]:
        rows += (f"<tr><td>{esc(c['name'])}</td>"
                 f"<td><span class='pill {c['stage']}'>{c['stage']}</span></td>"
                 f"<td>{money(c['identified_monthly'])}</td>"
                 f"<td class='pos'>{money(c['recovered_monthly'])}</td>"
                 f"<td>{c['losing_lanes']}</td>"
                 f"<td class='muted'>{esc(fmt_ts(c['last_updated']))}</td></tr>")
    if not rows:
        rows = "<tr><td colspan='6' class='muted'>No clients yet — run an audit to populate the deck.</td></tr>"
    roster = f"""
    <div class="card">
      <h2 style="font-size:19px">Client roster</h2>
      <p class="hint">Every client and where they are in the funnel — prospect → audited → on Command.</p>
      <div class="tscroll"><table>
        <thead><tr><th>Client</th><th>Stage</th><th>Found / mo</th><th>Recovered / mo</th><th>Losing lanes</th><th>Last activity</th></tr></thead>
        <tbody>{rows}</tbody>
      </table></div>
    </div>"""

    # autonomous operations (last worker-agent run)
    ops = o.get("operations")
    ops_html = ""
    if ops:
        rows = ""
        for a in ops.get("agents", []):
            mark = "<span style='color:var(--green)'>✓</span>" if a.get("ok") else "<span style='color:var(--red)'>✗</span>"
            rows += (f"<tr><td>{mark} {esc(a.get('agent',''))}</td>"
                     f"<td class='muted'>{esc(a.get('role',''))}</td>"
                     f"<td>{esc(a.get('summary',''))}</td></tr>")
        status = "all green" if ops.get("ok") else "needs attention"
        ops_html = f"""
    <div class="card">
      <div style="display:flex;justify-content:space-between;align-items:baseline;flex-wrap:wrap;gap:8px">
        <h2 style="font-size:19px">Autonomous operations</h2>
        <span class="mono muted">last run {esc(ops.get('as_of',''))} · {esc(status)}</span>
      </div>
      <p class="hint">Worker agents run the daily loop — prospect, audit, monitor, draft outreach, roll up.</p>
      <div class="tscroll"><table>
        <thead><tr><th>Agent</th><th>Role</th><th>Result</th></tr></thead>
        <tbody>{rows}</tbody>
      </table></div>
    </div>"""

    # recent activity
    act = ""
    for r in o["recent_runs"]:
        link = f"/r/{esc(r['run_id'])}" if r["run_id"] else "#"
        act += (f"<tr><td>{esc(r['client'])}</td><td>{money(r['total_monthly'])}</td>"
                f"<td class='muted'>{esc(fmt_ts(r['ts']))}</td>"
                f"<td><a class='chip' href='{link}'>open →</a></td></tr>")
    activity = "" if not act else f"""
    <div class="card">
      <h2 style="font-size:19px">Recent audits run</h2>
      <div class="tscroll"><table>
        <thead><tr><th>Client</th><th>Recoverable / mo</th><th>When (UTC)</th><th></th></tr></thead>
        <tbody>{act}</tbody>
      </table></div>
    </div>"""

    return f"""
<div class="card">
  <div style="display:flex;justify-content:space-between;align-items:flex-start;flex-wrap:wrap;gap:10px">
    <div>
      <span class="eyebrow">Command Deck · oversee the whole brand</span>
      <h1 style="margin-top:8px">Operations overview</h1>
    </div>
    <a class="chip" href="/api/overview">JSON</a>
  </div>
  <div class="tiles">{tiles}</div>
</div>
{recovery}
{ops_html}
{roster}
{activity}"""


def _success_body(acct) -> str:
    if not acct:
        return ("<div class='card'><span class='eyebrow'>Payment received</span>"
                "<h1>Welcome to FleetVault</h1>"
                "<p class='lead'>Thanks! Your account is being set up. If you don't see a login "
                "credential yet, check your email or <a href='/login'>sign in</a> shortly.</p></div>")
    plan = "FleetVault Command" if acct["plan"] == "command" else "the Margin Leak Audit"
    return f"""
<div class="card">
  <span class="eyebrow">Payment received</span>
  <h1>Welcome to FleetVault</h1>
  <p class="lead">Your account for <b>{esc(acct['email'])}</b> is active on {esc(plan)}.</p>
  <label class="field" style="margin-top:18px"><span class="lab">Your access key — save this to sign in</span>
    <input type="text" readonly value="{esc(acct['access_token'])}"
      onclick="this.select()" style="font-family:var(--mono)"></label>
  <p class="hint">Keep this private — it's your login credential. You can always sign in with your
    email + this key.</p>
  <a class="btn btn-gold" href="/account" style="margin-top:8px">Go to your account →</a>
</div>"""


def _login_body(error: str = "") -> str:
    err = f"<div class='err'>{esc(error)}</div>" if error else ""
    return f"""
<div class="card">
  <span class="eyebrow">Customer sign in</span>
  <h1>Sign in to FleetVault</h1>
  <p class="lead">Use the email you paid with and the access key shown after checkout.</p>
  {err}
  <form method="post" action="/login" style="margin-top:16px">
    <label class="field"><span class="lab">Email</span>
      <input type="text" name="email" placeholder="you@fleet.com" required></label>
    <label class="field"><span class="lab">Access key</span>
      <input type="text" name="token" placeholder="your access key" required></label>
    <button class="btn btn-gold" type="submit">Sign in →</button>
  </form>
  <p class="hint" style="margin-top:14px">No account yet? <a href="/pricing">See pricing</a>.</p>
</div>"""


def _account_body(acct: dict) -> str:
    status = acct["status"]
    color = {"active": "var(--green)", "past_due": "var(--gold)", "canceled": "var(--red)"}.get(status, "var(--muted)")
    plan_name = "FleetVault Command — $10,000/mo" if acct["plan"] == "command" else "Margin Leak Audit — one-time"
    return f"""
<div class="card">
  <div style="display:flex;justify-content:space-between;align-items:flex-start;flex-wrap:wrap;gap:10px">
    <div><span class="eyebrow">Your account</span><h1 style="margin-top:8px">{esc(acct['email'])}</h1></div>
    <a class="chip" href="/logout">Sign out</a>
  </div>
  <div class="cats" style="margin-top:20px">
    <div class="cat"><span>Plan</span><span class="amt" style="font-size:16px">{esc(plan_name)}</span></div>
    <div class="cat"><span>Status</span><span class="mono" style="color:{color};text-transform:uppercase">{esc(status)}</span></div>
  </div>
  <p class="hint" style="margin-top:18px">Member since {esc(str(acct.get('created_at','')))} (unix).
    Questions or changes to your subscription? Contact your FleetVault rep.</p>
  <a class="btn btn-ghost" href="/audit" style="margin-top:12px">Run an audit →</a>
</div>"""


PAYMENT_LINKS = {
    "audit": "https://buy.stripe.com/5kQbJ274aar9aBI0A7eZ200",
    "command": "https://buy.stripe.com/bJe00k9ci9n5bFMfv1eZ201",
}


def _pricing_body() -> str:
    cards = ""
    for plan, meta in billing.PLANS.items():
        cta = (f"<a class='btn btn-gold' style='display:inline-block;margin-top:18px' "
               f"href='{PAYMENT_LINKS[plan]}'>"
               f"{'Get the audit' if plan == 'audit' else 'Start Command'} →</a>")
        cards += f"""<div class="card">
          <span class="eyebrow">{esc(meta['cadence'])}</span>
          <h2 style="font-size:22px;margin-top:8px">{esc(meta['name'])}</h2>
          <div class="readout" style="font-size:34px;margin:8px 0 2px">{esc(meta['price_label'])}</div>
          <p class="muted" style="font-size:15px">{esc(meta['blurb'])}</p>
          {cta}
        </div>"""
    note = ""
    return f"""
<div class="card">
  <span class="eyebrow">Pricing</span>
  <h1>Find the leaks. Keep them closed.</h1>
  <p class="lead">Start with a one-time audit; keep it fixed with continuous monitoring —
    backed by the <b style="color:var(--green)">FleetVault 5× Pledge</b>: if your audit doesn't
    identify at least five times your Command subscription in recoverable margin, Command is
    free until it does.</p>
  {note}
</div>
<div class="grid2">{cards}</div>"""


def _billing_unconfigured(msg: str) -> str:
    return f"""
<div class="card">
  <span class="eyebrow">Checkout</span>
  <h1>Billing isn't set up yet</h1>
  <p class="lead">This server doesn't have Stripe configured, so there's nothing to charge against.</p>
  <div class="err">{esc(msg)}</div>
  <p class="hint" style="margin-top:14px">Set <span class="mono">STRIPE_SECRET_KEY</span>,
    <span class="mono">STRIPE_PRICE_AUDIT</span> and <span class="mono">STRIPE_PRICE_COMMAND</span>,
    then this button opens Stripe Checkout.</p>
  <a class="btn btn-ghost" href="/pricing" style="margin-top:18px">← Back to pricing</a>
</div>"""


def _error_body(msg: str) -> str:
    return f"""
<div class="card">
  <span class="eyebrow">Data quality gate</span>
  <h1>We stopped before producing a report</h1>
  <p class="lead">Your data didn't pass the quality gate — so rather than hand you a wrong number, here's exactly
    what to fix. Nothing was dropped.</p>
  <div class="err">{esc(msg)}</div>
  <a class="btn btn-ghost" href="/audit" style="margin-top:20px">← Try again</a>
</div>"""
