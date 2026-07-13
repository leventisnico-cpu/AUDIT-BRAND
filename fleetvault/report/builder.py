"""Build the Margin Leak Audit as a .docx replicating the FleetVault template,
then export a PDF alongside it.

Structure mirrors the template:
  cover -> executive summary -> lane & customer P&L -> fee/factoring/fuel
  -> cash flow -> recovery plan -> "keeping it fixed" -> methodology.
Every figure shown here is also written to audit_trail.csv by the analysis layer.
"""

from __future__ import annotations

import os
from typing import Optional

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.oxml import OxmlElement
from docx.shared import Pt, RGBColor, Inches

from ..analysis import AuditResult
from .pdf_export import docx_to_pdf

# --- brand palette -----------------------------------------------------------
NAVY = RGBColor(0x0F, 0x2A, 0x43)
GOLD = RGBColor(0xC7, 0x9A, 0x3C)
GREEN = RGBColor(0x1F, 0x7A, 0x4D)
RED = RGBColor(0xB0, 0x2A, 0x2A)
GREY = RGBColor(0x55, 0x5F, 0x6B)
LIGHT = "EAF0F5"
NAVY_HEX = "0F2A43"
GOLD_HEX = "C79A3C"


def _finite(x) -> bool:
    try:
        return x == x and x not in (float("inf"), float("-inf"))  # NaN != NaN
    except Exception:
        return False


def money(x: float) -> str:
    return f"${x:,.0f}" if _finite(x) else "n/a"


def money2(x: float) -> str:
    return f"${x:,.2f}" if _finite(x) else "n/a"


def pct(x: float, dp: int = 1) -> str:
    return f"{x*100:.{dp}f}%" if _finite(x) else "n/a"


# --- low-level docx helpers --------------------------------------------------
def _shade(cell, hex_color: str) -> None:
    tcpr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:fill"), hex_color)
    tcpr.append(shd)


def _set_run(run, size=11, bold=False, color: Optional[RGBColor] = None, font="Calibri", italic=False):
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.italic = italic
    run.font.name = font
    if color is not None:
        run.font.color.rgb = color
    return run


def _para(doc, text="", size=11, bold=False, color=None, align=None, space_after=6, italic=False, font="Calibri"):
    p = doc.add_paragraph()
    if align is not None:
        p.alignment = align
    p.paragraph_format.space_after = Pt(space_after)
    if text:
        _set_run(p.add_run(text), size=size, bold=bold, color=color, italic=italic, font=font)
    return p


def _section_heading(doc, text):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(14)
    p.paragraph_format.space_after = Pt(6)
    _set_run(p.add_run(text), size=16, bold=True, color=NAVY)
    # gold rule under the heading
    pPr = p._p.get_or_add_pPr()
    borders = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    bottom.set(qn("w:val"), "single")
    bottom.set(qn("w:sz"), "12")
    bottom.set(qn("w:space"), "2")
    bottom.set(qn("w:color"), GOLD_HEX)
    borders.append(bottom)
    pPr.append(borders)
    return p


def _bullet(doc, text, color=None, bold_prefix=None):
    p = doc.add_paragraph(style="List Bullet")
    p.paragraph_format.space_after = Pt(3)
    if bold_prefix:
        _set_run(p.add_run(bold_prefix), size=10.5, bold=True, color=NAVY)
    _set_run(p.add_run(text), size=10.5, color=color or GREY)
    return p


def _table(doc, headers, rows, widths=None, total_row=False, right_cols=None):
    right_cols = right_cols or set()
    t = doc.add_table(rows=1, cols=len(headers))
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    t.style = "Table Grid"
    hdr = t.rows[0].cells
    for i, h in enumerate(headers):
        _shade(hdr[i], NAVY_HEX)
        para = hdr[i].paragraphs[0]
        para.alignment = WD_ALIGN_PARAGRAPH.RIGHT if i in right_cols else WD_ALIGN_PARAGRAPH.LEFT
        _set_run(para.add_run(str(h)), size=10, bold=True, color=RGBColor(0xFF, 0xFF, 0xFF))
    for r_idx, row in enumerate(rows):
        cells = t.add_row().cells
        shade = LIGHT if (r_idx % 2 == 0) else None
        is_total = total_row and r_idx == len(rows) - 1
        for i, val in enumerate(row):
            if is_total:
                _shade(cells[i], GOLD_HEX)
            elif shade:
                _shade(cells[i], shade)
            para = cells[i].paragraphs[0]
            para.alignment = WD_ALIGN_PARAGRAPH.RIGHT if i in right_cols else WD_ALIGN_PARAGRAPH.LEFT
            color = NAVY if is_total else RGBColor(0x22, 0x2A, 0x33)
            _set_run(para.add_run(str(val)), size=10, bold=is_total, color=color)
    if widths:
        for i, w in enumerate(widths):
            for row in t.rows:
                row.cells[i].width = Inches(w)
    return t


# --- sections ----------------------------------------------------------------
def _cover(doc, res: AuditResult):
    meta = res.cfg.client_meta
    for _ in range(2):
        doc.add_paragraph()
    _para(doc, "FLEETVAULT", size=34, bold=True, color=NAVY, align=WD_ALIGN_PARAGRAPH.CENTER, space_after=0)
    _para(doc, "Know every mile. Keep every dollar.", size=12, italic=True, color=GOLD,
          align=WD_ALIGN_PARAGRAPH.CENTER, space_after=24)
    _para(doc, "MARGIN LEAK AUDIT", size=22, bold=True, color=NAVY, align=WD_ALIGN_PARAGRAPH.CENTER, space_after=2)
    _para(doc, f"Prepared for {res.cfg.name}", size=13, color=GREY,
          align=WD_ALIGN_PARAGRAPH.CENTER, space_after=28)

    _para(doc, "RECOVERABLE MARGIN IDENTIFIED", size=11, bold=True, color=GREY,
          align=WD_ALIGN_PARAGRAPH.CENTER, space_after=0)
    _para(doc, f"{money(res.total_monthly)} / month", size=40, bold=True, color=GREEN,
          align=WD_ALIGN_PARAGRAPH.CENTER, space_after=2)
    _para(doc, f"{money(res.total_annual)} annualized · based on {res.tcpm.period_days} days of your operating data",
          size=11, color=GREY, align=WD_ALIGN_PARAGRAPH.CENTER, space_after=28)

    _para(doc, f"Audit period: {meta.get('audit_period_label', '—')}  ·  Fleet size: {meta.get('fleet_size', '—')} trucks",
          size=11, bold=True, color=NAVY, align=WD_ALIGN_PARAGRAPH.CENTER, space_after=4)
    _para(doc, f"Prepared by {meta.get('prepared_by', 'FleetVault')}, FleetVault  ·  "
               f"{meta.get('prepared_date', '')}  ·  Confidential",
          size=9.5, italic=True, color=GREY, align=WD_ALIGN_PARAGRAPH.CENTER)


def _exec_summary(doc, res: AuditResult):
    _section_heading(doc, "1. Executive Summary")
    n_loads = len(res.tcpm.loads)
    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(8)
    _set_run(p.add_run(
        f"Over the {res.tcpm.period_days}-day audit period, {res.cfg.name} generated "
        f"{money(res.tcpm.total_revenue)} in gross revenue across {n_loads:,} loads. Our analysis of your "
        f"settlements, fuel card data, factoring statements, and load history identified "), size=11, color=GREY)
    _set_run(p.add_run(f"{money(res.total_monthly)} per month"), size=11, bold=True, color=NAVY)
    _set_run(p.add_run(f" in recoverable margin across {len(res.categories)} categories:"), size=11, color=GREY)

    rows = [[c.label, money(c.monthly), c.recoverability] for c in res.recovery_plan]
    rows.append(["TOTAL", money(res.total_monthly), ""])
    _table(doc, ["Leak Category", "Monthly Impact", "Recoverability"], rows,
           widths=[3.4, 1.4, 2.1], total_row=True, right_cols={1})

    _para(doc,
          f"That is {res.roi_multiple:.1f}× the cost of FleetVault Command — every month.",
          size=11, bold=True, color=GREEN, space_after=8)

    _para(doc, "What this means", size=12, bold=True, color=NAVY, space_after=3)
    _para(doc,
          "Your fleet is operationally sound — trucks are moving and revenue is steady. The leaks are "
          "financial, not operational: money earned but never collected, lanes that look busy but lose money "
          "after deadhead and detention, and fees that have drifted above market. None of these are visible in "
          "a standard P&L. All of them are fixable.",
          size=10.5, color=GREY, space_after=6)


def _lane_pnl(doc, res: AuditResult):
    _section_heading(doc, "2. Lane & Customer Profitability")
    _para(doc,
          "True profit per lane after fuel, driver pay, deadhead, detention, and allocated fixed cost. "
          f"Your all-in breakeven for the audit period was {money2(res.tcpm.breakeven_cpm)} / mile.",
          size=10.5, color=GREY, space_after=6)

    # Show the strongest lanes, then every losing lane, deduped.
    ordered = list(res.lanes.lanes.sort_values("net_margin_monthly", ascending=False).itertuples())
    picked = ordered[:4] + [r for r in ordered if r.net_margin_total < 0]
    seen = set()
    rows = []
    for r in picked:
        if r.lane in seen:
            continue
        seen.add(r.lane)
        margin = r.net_margin_monthly
        mtxt = ("+" if margin >= 0 else "–") + money(abs(margin)).lstrip("$")
        rows.append([r.lane, f"{int(r.loads)}", money2(r.rev_cpm), money2(r.true_cpm), "$" + mtxt])
    _table(doc, ["Lane", "Loads", "Rev / mile", "True cost / mile", "Net margin / mo"], rows,
           widths=[2.3, 0.8, 1.2, 1.5, 1.5], right_cols={1, 2, 3, 4})

    _para(doc, "Findings", size=12, bold=True, color=NAVY, space_after=3)
    losing = res.lanes.losing_lanes
    if len(losing):
        worst = losing.iloc[0]
        _bullet(doc,
                f"is your highest-loss lane: loaded ratio of {pct(worst['loaded_ratio'],0)} puts true cost at "
                f"{money2(worst['true_cpm'])}/mile against {money2(worst['rev_cpm'])} revenue. Every load on this "
                f"lane costs you money ({money(abs(worst['net_margin_monthly']))}/mo).",
                bold_prefix=f"{worst['lane']} ")
    if len(losing) > 1:
        second = losing.iloc[1]
        _bullet(doc,
                f"runs marginally underwater ({money(abs(second['net_margin_monthly']))}/mo), driven by chronic "
                f"detention and deadhead (loaded ratio {pct(second['loaded_ratio'],0)}). See Section 3.",
                bold_prefix=f"{second['lane']} ")
    # below-market broker
    cust = res.lanes.customers
    lowrate = cust.sort_values("rev_cpm").iloc[0]
    _bullet(doc,
            f"pays rates around {money2(lowrate['rev_cpm'])}/mile — well below your fleet average of "
            f"{money2(res.tcpm.avg_rev_cpm)}/mile. Rebalancing this customer mix is a major lever in this report.",
            bold_prefix=f"{lowrate['customer']} ")

    _para(doc, "Recommended actions", size=12, bold=True, color=NAVY, space_after=3)
    for r in res.lanes.losing_lanes.itertuples():
        _bullet(doc,
                f"Reprice or exit {r.lane}: request roughly +{money2(max(0.05, r.true_cpm - r.rev_cpm + 0.05))}/mile "
                f"or replace with backhaul-paired freight. Impact: ~{money(abs(r.net_margin_monthly))}/mo.")


def _fee_audit(doc, res: AuditResult):
    f = res.fees
    _section_heading(doc, "3. Fee, Factoring & Fuel Audit")

    _para(doc, "Factoring", size=12, bold=True, color=NAVY, space_after=3)
    _para(doc,
          f"Your blended effective factoring rate over the period was {pct(f.blended_rate)} — against a market "
          f"benchmark of {pct(f.benchmark_rate)} for fleets of your size and invoice quality. Recurring wire and "
          f"invoice-processing charges add {money(f.wire_fees_monthly)}/mo on top.",
          size=10.5, color=GREY, space_after=6)
    _table(doc, ["Item", "Your current", "Market", "Monthly gap"],
           [["Factoring rate (blended effective)", pct(f.blended_rate), pct(f.benchmark_rate),
             money(f.factoring_rate_gap_monthly)],
            ["Wire / processing fees", money(f.wire_fees_monthly), "$0–150", money(f.wire_fees_monthly)]],
           widths=[2.9, 1.4, 1.2, 1.4], right_cols={1, 2, 3})

    _para(doc, "Unbilled detention & accessorials", size=12, bold=True, color=NAVY, space_after=3)
    d = res.detention
    _para(doc,
          f"Cross-referencing ELD dwell time against settlement data: {d.flagged_loads} loads in the period "
          f"exceeded {d.free_hours:.0f} hours at dock with no detention billed — an average of "
          f"{money(d.unbilled_detention_monthly)}/month earned but never invoiced (avg dwell "
          f"{d.avg_dwell_hours:.1f} hrs at ${d.rate_per_hour:.0f}/hr after the free window). Root cause: no "
          f"automated dwell-to-invoice check between dispatch and billing.",
          size=10.5, color=GREY, space_after=6)

    _para(doc, "Fuel", size=12, bold=True, color=NAVY, space_after=3)
    units = ", ".join(str(u) for u in f.high_burn_units["unit"].tolist()) or "none"
    _para(doc,
          f"Fuel card data shows {money(f.fuel_leak_monthly)}/mo of leakage: out-of-network purchases forfeiting "
          f"your negotiated discount ({money(f.fuel_oon_penalty_monthly)}/mo across "
          f"{f.out_of_network_gallons:,.0f} gallons), plus {len(f.high_burn_units)} unit(s) [{units}] burning "
          f"fuel above fleet average on comparable mileage — flagged for maintenance review "
          f"({money(f.fuel_high_burn_monthly)}/mo).",
          size=10.5, color=GREY, space_after=6)


def _cashflow(doc, res: AuditResult):
    _section_heading(doc, "4. Cash Flow & Payment Behavior")
    _para(doc,
          "Who actually pays you on time — and what slow payers cost you in factoring dependence.",
          size=10.5, color=GREY, space_after=6)

    cust = res.cashflow.by_customer.head(6)
    rows = []
    for r in cust.itertuples():
        dtp = "—" if r.avg_days_to_pay != r.avg_days_to_pay else f"{r.avg_days_to_pay:.0f}"
        rows.append([r.customer, dtp, pct(r.revenue_share, 0), r.note or ""])
    _table(doc, ["Customer / Broker", "Avg days to pay", "% of revenue", "Note"], rows,
           widths=[1.9, 1.3, 1.2, 2.6], right_cols={1, 2})

    _para(doc, "Findings", size=12, bold=True, color=NAVY, space_after=3)
    if res.cashflow.direct_bill_candidate:
        cand = res.cashflow.direct_bill_candidate
        row = res.cashflow.by_customer.set_index("customer").loc[cand]
        _bullet(doc,
                f"Your fastest material payer ({cand}, {row['avg_days_to_pay']:.0f} days) represents "
                f"{pct(row['revenue_share'],0)} of revenue — moving them to direct billing would remove "
                f"~{money(res.cashflow.direct_bill_saving_monthly)}/mo of factoring cost from your best freight.")
    pinch = res.cashflow.pinch_weeks
    if pinch:
        rng = f"weeks {pinch[0]}–{pinch[1]}" if len(pinch) > 1 else f"week {pinch[0]}"
        _bullet(doc,
                f"The 13-week cash forecast (delivered as a working spreadsheet, cash_forecast_13wk.csv) shows a "
                f"recurring pinch around {rng} of each month, driven by insurance and truck-payment timing "
                f"colliding with slow-payer cycles.")


def _recovery_plan(doc, res: AuditResult):
    _section_heading(doc, "5. Recovery Plan")
    rows = []
    for i, c in enumerate(res.recovery_plan, start=1):
        rows.append([f"{i}. {c.action}", c.owner, money(c.monthly)])
    _table(doc, ["Action (in priority order)", "Owner", "Monthly impact"], rows,
           widths=[3.7, 1.9, 1.3], right_cols={2})

    doc.add_paragraph()
    _para(doc, "KEEPING IT FIXED: FLEETVAULT COMMAND", size=13, bold=True, color=NAVY, space_after=3)
    _para(doc,
          "This audit is a snapshot. Leaks reopen: rates drift, detention goes unbilled again, new lanes slip "
          "below breakeven. FleetVault Command monitors every load, every fee, and every payer — continuously.",
          size=10.5, color=GREY, space_after=4)
    for b in [
        "Monday Margin Report: per-lane and per-customer profit, every week",
        "Real-time alerts to your dispatcher when a load falls below breakeven",
        "Automated detention, factoring, and fuel-fee audits — every settlement",
        "13-week rolling cash forecast + annual vendor renegotiation",
        "Running 'Recovered Value' ledger — every dollar we save, tracked",
    ]:
        _bullet(doc, b)
    _para(doc,
          "$10,000 / month · your $1,500 audit fee is credited to month one · cancel anytime",
          size=10.5, bold=True, color=GOLD, space_after=10)

    caveats = [c for c in (res.tcpm.period_warning, res.detention.caveat, res.fees.fuel_note) if c]
    if caveats:
        _para(doc, "Notes on this run", size=10, bold=True, color=NAVY, space_after=2)
        for c in caveats:
            _bullet(doc, c)

    _para(doc,
          "Methodology & data sources: settlements, fuel card exports, factoring statements, and ELD dwell data "
          "provided by the client. Figures are generated from the client's actual "
          f"{res.tcpm.period_days}-day data; every figure is traceable in audit_trail.csv. FleetVault provides "
          "financial analysis, not accounting, legal, or investment advice.",
          size=8.5, italic=True, color=GREY)


def build_report(res: AuditResult, output_dir: str, basename: str = "Margin-Leak-Audit",
                 make_pdf: bool = True) -> dict:
    """Build the .docx (and PDF) report into ``output_dir``. Returns paths."""
    os.makedirs(output_dir, exist_ok=True)
    doc = Document()
    for section in doc.sections:
        section.top_margin = Inches(0.8)
        section.bottom_margin = Inches(0.8)
        section.left_margin = Inches(0.9)
        section.right_margin = Inches(0.9)
    style = doc.styles["Normal"]
    style.font.name = "Calibri"
    style.font.size = Pt(11)

    _cover(doc, res)
    doc.add_page_break()
    _exec_summary(doc, res)
    _lane_pnl(doc, res)
    doc.add_page_break()
    _fee_audit(doc, res)
    _cashflow(doc, res)
    doc.add_page_break()
    _recovery_plan(doc, res)

    docx_path = os.path.join(output_dir, f"{basename}.docx")
    doc.save(docx_path)

    result = {"docx": docx_path, "pdf": None}
    if make_pdf:
        pdf_path = os.path.join(output_dir, f"{basename}.pdf")
        # Prefer LibreOffice (exact docx layout); fall back to a native reportlab
        # render so a PDF is always produced regardless of environment.
        try:
            docx_to_pdf(docx_path, pdf_path)
            result["pdf"] = pdf_path
            result["pdf_engine"] = "libreoffice"
        except Exception as lo_exc:
            try:
                from .pdf_render import render_pdf
                render_pdf(res, pdf_path)
                result["pdf"] = pdf_path
                result["pdf_engine"] = "reportlab"
            except Exception as rl_exc:  # pragma: no cover
                result["pdf_error"] = f"libreoffice: {lo_exc}; reportlab: {rl_exc}"
    return result
