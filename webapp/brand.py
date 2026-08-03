"""Shared brand shell + styling for the portal, matching the FleetVault site
(dark "night-haul cockpit" identity, gold accent, mono ledger numerals).
"""

from __future__ import annotations

import html

STYLE = """
:root{
  --ink:#0A1B2A; --ink-2:#0C2033; --panel:#0F2A43; --panel-2:#13334F;
  --line:rgba(255,255,255,.10); --line-strong:rgba(255,255,255,.18);
  --paper:#E7EEF4; --muted:#8FA3B4; --muted-2:#6E8595;
  --gold:#D6A73F; --gold-soft:rgba(214,167,63,.14);
  --green:#34B87A; --green-soft:rgba(52,184,122,.14);
  --red:#E5735F; --red-soft:rgba(229,115,95,.14);
  --sans:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,"Helvetica Neue",Arial,sans-serif;
  --mono:ui-monospace,"SF Mono","Cascadia Mono","Roboto Mono",Menlo,Consolas,monospace;
  color-scheme:dark;
}
*{box-sizing:border-box}
body{margin:0;background:
  radial-gradient(1100px 640px at 80% -10%, rgba(214,167,63,.10), transparent 55%),
  radial-gradient(800px 520px at 6% 2%, rgba(52,184,122,.06), transparent 55%), var(--ink);
  color:var(--paper);font-family:var(--sans);font-size:16px;line-height:1.6;-webkit-font-smoothing:antialiased}
.wrap{max-width:960px;margin:0 auto;padding:0 22px}
a{color:var(--gold);text-decoration:none}
h1,h2,h3{margin:0;letter-spacing:-.02em;font-weight:800;line-height:1.1;text-wrap:balance}
p{margin:0}
.eyebrow{font-family:var(--mono);text-transform:uppercase;letter-spacing:.2em;font-size:12px;color:var(--gold);font-weight:600}
.mono{font-family:var(--mono);font-variant-numeric:tabular-nums}
.muted{color:var(--muted)}
header.nav{position:sticky;top:0;z-index:20;backdrop-filter:blur(10px);
  background:rgba(10,27,42,.72);border-bottom:1px solid var(--line)}
.nav-inner{display:flex;align-items:center;justify-content:space-between;height:62px}
.brand{display:flex;align-items:center;gap:10px;font-weight:800;letter-spacing:.13em;text-transform:uppercase;font-size:14px;color:var(--paper)}
.brand svg{width:20px;height:20px}
.btn{display:inline-flex;align-items:center;gap:8px;font-weight:700;font-size:15px;padding:12px 20px;border-radius:9px;
  border:1px solid transparent;cursor:pointer;font-family:var(--sans);transition:transform .12s,background .15s,border-color .15s;text-decoration:none}
.btn:hover{transform:translateY(-1px)}
.btn-gold{background:var(--gold);color:#241a05;box-shadow:0 8px 26px -12px rgba(214,167,63,.7)}
.btn-gold:hover{background:#e6bb54}
.btn-ghost{border-color:var(--line-strong);color:var(--paper)}
.btn-ghost:hover{border-color:var(--gold);color:var(--gold)}
:focus-visible{outline:2px solid var(--gold);outline-offset:3px;border-radius:6px}
main{padding:48px 0 80px}
.card{border:1px solid var(--line);border-radius:16px;padding:28px;background:rgba(255,255,255,.02)}
.card + .card{margin-top:20px}
.lead{color:#C7D4DE;font-size:18px;margin-top:14px;max-width:60ch}
.grid2{display:grid;grid-template-columns:1fr 1fr;gap:16px}
@media (max-width:720px){.grid2{grid-template-columns:1fr}}
label.field{display:block;margin:0 0 16px}
label.field .lab{display:block;font-family:var(--mono);font-size:12px;text-transform:uppercase;letter-spacing:.1em;color:var(--muted);margin-bottom:7px}
input[type=text],input[type=number]{width:100%;padding:11px 13px;border-radius:9px;border:1px solid var(--line-strong);
  background:var(--ink-2);color:var(--paper);font-family:var(--sans);font-size:15px}
input[type=file]{width:100%;font-size:14px;color:var(--muted);padding:10px;border:1px dashed var(--line-strong);
  border-radius:9px;background:rgba(255,255,255,.02)}
input[type=file]::file-selector-button{margin-right:12px;padding:8px 14px;border-radius:7px;border:0;
  background:var(--panel-2);color:var(--paper);font-weight:700;cursor:pointer}
.hint{color:var(--muted-2);font-size:13px;margin-top:6px}
.readout{font-family:var(--mono);font-variant-numeric:tabular-nums;font-size:clamp(38px,7vw,58px);font-weight:700;
  color:var(--green);letter-spacing:-.02em;line-height:1;margin:8px 0 2px}
.cats{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin-top:22px}
@media (max-width:620px){.cats{grid-template-columns:1fr}}
.cat{border:1px solid var(--line);border-radius:12px;padding:16px 18px;display:flex;justify-content:space-between;align-items:center;gap:12px;background:rgba(255,255,255,.02)}
.cat .amt{font-family:var(--mono);font-variant-numeric:tabular-nums;font-size:22px;font-weight:700;color:var(--gold)}
.tscroll{overflow-x:auto;margin-top:8px}
table{width:100%;border-collapse:collapse;min-width:520px}
th,td{padding:12px 16px;text-align:right;font-family:var(--mono);font-variant-numeric:tabular-nums;font-size:14px}
th:first-child,td:first-child{text-align:left;font-family:var(--sans)}
thead th{font-size:11px;letter-spacing:.09em;text-transform:uppercase;color:var(--muted-2);border-bottom:1px solid var(--line)}
tbody tr{border-bottom:1px solid rgba(255,255,255,.05)}
td.pos{color:var(--green)} td.neg{color:var(--red)}
.chips{display:flex;gap:10px;flex-wrap:wrap;margin-top:6px}
.chip{font-family:var(--mono);font-size:12px;text-transform:uppercase;letter-spacing:.08em;padding:6px 11px;border-radius:99px;border:1px solid var(--line-strong);color:var(--muted);text-decoration:none}
.chip:hover{border-color:var(--gold);color:var(--gold)}
.warn{border:1px solid var(--gold-soft);background:var(--gold-soft);color:#F0D79A;border-radius:12px;padding:14px 16px;font-size:14px;margin-top:16px}
.err{border:1px solid var(--red-soft);background:var(--red-soft);color:#F3B7AC;border-radius:12px;padding:16px 18px;margin-top:16px;white-space:pre-wrap;font-family:var(--mono);font-size:13px}
.foot{border-top:1px solid var(--line);margin-top:40px;padding:26px 0;color:var(--muted-2);font-size:12.5px}
/* ---- CEO command deck ---- */
.tiles{display:grid;grid-template-columns:repeat(4,1fr);gap:14px;margin-top:22px}
@media (max-width:900px){.tiles{grid-template-columns:repeat(2,1fr)}}
@media (max-width:520px){.tiles{grid-template-columns:1fr}}
.tile{border:1px solid var(--line);border-radius:14px;padding:18px 18px 16px;background:linear-gradient(180deg,rgba(255,255,255,.03),rgba(255,255,255,.01))}
.tile .k{font-family:var(--mono);text-transform:uppercase;letter-spacing:.12em;font-size:11px;color:var(--muted)}
.tile .v{font-family:var(--mono);font-variant-numeric:tabular-nums;font-size:30px;font-weight:700;letter-spacing:-.02em;margin-top:8px}
.tile .v.g{color:var(--green)} .tile .v.gold{color:var(--gold)} .tile .v.p{color:var(--paper)} .tile .v.red{color:var(--red)}
.tile .sub{color:var(--muted-2);font-size:12.5px;margin-top:4px}
.bar{height:9px;border-radius:99px;background:rgba(255,255,255,.07);overflow:hidden;margin-top:12px}
.bar>i{display:block;height:100%;border-radius:99px;background:linear-gradient(90deg,var(--gold),var(--green))}
.pill{font-family:var(--mono);font-size:11px;text-transform:uppercase;letter-spacing:.08em;padding:4px 10px;border-radius:99px;border:1px solid var(--line-strong);display:inline-block}
.pill.command{color:var(--green);border-color:var(--green-soft);background:var(--green-soft)}
.pill.audited{color:var(--gold);border-color:var(--gold-soft);background:var(--gold-soft)}
.pill.prospect{color:var(--muted);background:rgba(255,255,255,.03)}
"""

_MARK = ('<svg viewBox="0 0 24 24" fill="none" aria-hidden="true">'
         '<path d="M12 2 3 6v6c0 4.4 3.8 8.3 9 10 5.2-1.7 9-5.6 9-10V6l-9-4Z" stroke="#D6A73F" stroke-width="1.6"/>'
         '<path d="M8 12.5l2.6 2.6L16 9.5" stroke="#34B87A" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>')


def esc(s) -> str:
    return html.escape(str(s), quote=True)


def money(x) -> str:
    try:
        return f"${float(x):,.0f}"
    except (TypeError, ValueError):
        return "n/a"


def page(title: str, body: str) -> str:
    return f"""<!doctype html>
<html lang="en"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="icon" type="image/svg+xml" href="/favicon.svg">
<title>{esc(title)}</title>
<style>{STYLE}</style>
</head><body>
<header class="nav"><div class="wrap nav-inner">
  <a class="brand" href="/">{_MARK} FleetVault</a>
  <span style="display:flex;gap:14px;align-items:center">
    <a href="/ceo" style="color:var(--muted);font-size:14px">Command Deck</a>
    <a href="/audit" style="color:var(--muted);font-size:14px">Run an audit</a>
    <a href="/pricing" style="color:var(--muted);font-size:14px">Pricing</a>
    <a href="/account" style="color:var(--muted);font-size:14px">Account</a>
    <a class="btn btn-gold" href="/estimate">Free 60-sec estimate</a>
  </span>
</div></header>
<main><div class="wrap">
{body}
</div></main>
<div class="wrap foot">FleetVault provides financial analysis, not accounting, legal, or investment advice ·
figures are generated from the data you provide · <a href="/docs">API docs</a></div>
</body></html>"""
