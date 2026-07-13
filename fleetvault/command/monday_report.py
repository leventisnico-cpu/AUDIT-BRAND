"""The Monday Margin Report — the weekly heartbeat of FleetVault Command.

Per-lane and per-customer profit, with week-over-week deltas against the last
snapshot, plus the lanes to watch. Rendered as a self-contained, printable HTML
page in the FleetVault brand and a companion CSV.
"""

from __future__ import annotations

import csv
import datetime as _dt
import os
from typing import Dict, Optional

STYLE = """
:root{--ink:#0A1B2A;--panel:#0F2A43;--line:rgba(255,255,255,.10);--paper:#E7EEF4;
--muted:#8FA3B4;--gold:#D6A73F;--green:#34B87A;--red:#E5735F;
--sans:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Arial,sans-serif;
--mono:ui-monospace,"SF Mono",Menlo,Consolas,monospace}
*{box-sizing:border-box}body{margin:0;background:var(--ink);color:var(--paper);font-family:var(--sans);font-size:15px;line-height:1.55}
.wrap{max-width:900px;margin:0 auto;padding:34px 22px 60px}
.eyebrow{font-family:var(--mono);text-transform:uppercase;letter-spacing:.2em;font-size:12px;color:var(--gold);font-weight:600}
h1{margin:8px 0 2px;font-size:30px;letter-spacing:-.02em}h2{font-size:18px;margin:34px 0 10px}
.muted{color:var(--muted)}.mono{font-family:var(--mono);font-variant-numeric:tabular-nums}
.head{display:flex;justify-content:space-between;align-items:flex-end;flex-wrap:wrap;gap:12px;border-bottom:1px solid var(--line);padding-bottom:18px}
.big{font-family:var(--mono);font-variant-numeric:tabular-nums;font-size:40px;font-weight:700;color:var(--green);letter-spacing:-.02em}
.tscroll{overflow-x:auto}table{width:100%;border-collapse:collapse;min-width:560px;margin-top:6px}
th,td{padding:11px 14px;text-align:right;font-family:var(--mono);font-variant-numeric:tabular-nums;font-size:14px}
th:first-child,td:first-child{text-align:left;font-family:var(--sans)}
thead th{font-size:11px;letter-spacing:.08em;text-transform:uppercase;color:var(--muted);border-bottom:1px solid var(--line)}
tbody tr{border-bottom:1px solid rgba(255,255,255,.05)}
td.pos{color:var(--green)}td.neg{color:var(--red)}.up{color:var(--green)}.down{color:var(--red)}
.foot{color:var(--muted);font-size:12px;margin-top:30px;border-top:1px solid var(--line);padding-top:16px}
"""


def _m(x: float) -> str:
    return ("+" if x >= 0 else "–") + f"${abs(x):,.0f}"


def _delta_cell(delta: Optional[float]) -> str:
    if delta is None:
        return "<td class='muted'>—</td>"
    cls = "up" if delta >= 0 else "down"
    arrow = "▲" if delta >= 0 else "▼"
    return f"<td class='{cls}'>{arrow} {_m(delta).lstrip('+–')}</td>"


def _load_snapshot(path: str) -> Dict[str, float]:
    snap: Dict[str, float] = {}
    if os.path.isfile(path):
        with open(path, newline="", encoding="utf-8") as fh:
            for r in csv.DictReader(fh):
                try:
                    snap[r["lane"]] = float(r["net_margin_monthly"])
                except (KeyError, ValueError):
                    continue
    return snap


def build_monday_report(res, out_dir: str, snapshot_dir: str, as_of: str) -> dict:
    os.makedirs(out_dir, exist_ok=True)
    os.makedirs(snapshot_dir, exist_ok=True)
    # Snapshots are keyed by ISO week: the crew runs DAILY, and an unkeyed
    # snapshot would make the "week-over-week" deltas compare to yesterday.
    year, week, _ = _dt.date.fromisoformat(as_of).isocalendar()
    snap_path = os.path.join(snapshot_dir, f"monday_snapshot-{year:04d}W{week:02d}.csv")
    prev_week = _dt.date.fromisoformat(as_of) - _dt.timedelta(days=7)
    py, pw, _ = prev_week.isocalendar()
    prev = _load_snapshot(os.path.join(snapshot_dir, f"monday_snapshot-{py:04d}W{pw:02d}.csv"))
    if not prev:   # migration: fall back to the legacy unkeyed snapshot once
        prev = _load_snapshot(os.path.join(snapshot_dir, "monday_snapshot.csv"))

    lanes = res.lanes.lanes.sort_values("net_margin_monthly", ascending=False)
    total = float(lanes["net_margin_total"].sum()) / res.tcpm.months
    prev_total = sum(prev.values()) if prev else None
    total_delta = (total - prev_total) if prev_total is not None else None

    # lane rows
    lane_html, csv_rows, new_snap = [], [], []
    for r in lanes.itertuples():
        nm = r.net_margin_monthly
        delta = (nm - prev[r.lane]) if r.lane in prev else None
        cls = "pos" if nm >= 0 else "neg"
        rev = "n/a" if nm != nm else (f"${r.rev_cpm:.2f}" if r.rev_cpm == r.rev_cpm else "n/a")
        tc = f"${r.true_cpm:.2f}" if r.true_cpm == r.true_cpm else "n/a"
        lane_html.append(
            f"<tr><td>{r.lane}</td><td>{int(r.loads)}</td><td>{rev}</td><td>{tc}</td>"
            f"<td class='{cls}'>{_m(nm)}</td>{_delta_cell(delta)}</tr>")
        csv_rows.append({"lane": r.lane, "loads": int(r.loads),
                         "net_margin_monthly": round(nm, 2)})
        new_snap.append({"lane": r.lane, "net_margin_monthly": round(nm, 2)})

    cust = res.lanes.customers.sort_values("net_margin_monthly", ascending=False)
    cust_html = []
    for r in cust.head(8).itertuples():
        nm = r.net_margin_monthly
        cls = "pos" if nm >= 0 else "neg"
        rev = f"${r.rev_cpm:.2f}" if r.rev_cpm == r.rev_cpm else "n/a"
        cust_html.append(f"<tr><td>{r.customer}</td><td>{int(r.loads)}</td><td>{rev}</td>"
                         f"<td class='{cls}'>{_m(nm)}</td></tr>")

    watch = res.lanes.losing_lanes
    watch_line = ("All lanes above breakeven this week."
                  if not len(watch) else
                  f"{len(watch)} lane(s) below breakeven: " +
                  ", ".join(watch["lane"].tolist()) + ".")

    html = f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Monday Margin Report — {res.cfg.name}</title><style>{STYLE}</style></head><body>
<div class="wrap">
  <div class="head">
    <div>
      <div class="eyebrow">Monday Margin Report · {as_of}</div>
      <h1>{res.cfg.name}</h1>
      <div class="muted">Per-lane &amp; per-customer profit · {res.tcpm.period_days}-day trailing window</div>
    </div>
    <div style="text-align:right">
      <div class="big">{_m(total)}</div>
      <div class="muted">net lane margin / mo {"· " + ("▲ " if (total_delta or 0)>=0 else "▼ ") + _m(total_delta).lstrip("+–") + " WoW" if total_delta is not None else ""}</div>
    </div>
  </div>

  <h2>Lanes</h2>
  <div class="tscroll"><table>
    <thead><tr><th>Lane</th><th>Loads</th><th>Rev / mi</th><th>Cost / mi</th><th>Net / mo</th><th>WoW</th></tr></thead>
    <tbody>{''.join(lane_html)}</tbody>
  </table></div>

  <h2>Customers</h2>
  <div class="tscroll"><table>
    <thead><tr><th>Customer</th><th>Loads</th><th>Rev / mi</th><th>Net / mo</th></tr></thead>
    <tbody>{''.join(cust_html)}</tbody>
  </table></div>

  <h2>Watch list</h2>
  <p class="muted">{watch_line}</p>

  <div class="foot">Generated by FleetVault Command · figures traceable in audit_trail.csv ·
    financial analysis, not accounting, legal, or investment advice.</div>
</div></body></html>"""

    html_path = os.path.join(out_dir, "Monday-Margin-Report.html")
    with open(html_path, "w", encoding="utf-8") as fh:
        fh.write(html)
    csv_path = os.path.join(out_dir, "monday_margin_report.csv")
    with open(csv_path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["lane", "loads", "net_margin_monthly"])
        w.writeheader()
        w.writerows(csv_rows)
    # persist snapshot for next week's WoW deltas
    with open(snap_path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["lane", "net_margin_monthly"])
        w.writeheader()
        w.writerows(new_snap)

    return {"html": html_path, "csv": csv_path, "total_monthly": total,
            "total_delta": total_delta, "losing_lanes": int(len(watch))}
