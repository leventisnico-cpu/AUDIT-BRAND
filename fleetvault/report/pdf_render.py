"""Render the Margin Leak Audit straight to PDF with reportlab.

This is the reliable PDF path (used when LibreOffice can't convert the .docx in
the environment). It reproduces the same six-section template from the audit
result so the PDF and DOCX carry identical figures.
"""

from __future__ import annotations

import os

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import (
    PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle, KeepTogether,
)

from ..analysis import AuditResult
from .builder import money, money2, pct

NAVY = colors.HexColor("#0F2A43")
GOLD = colors.HexColor("#C79A3C")
GREEN = colors.HexColor("#1F7A4D")
GREY = colors.HexColor("#555F6B")
LIGHT = colors.HexColor("#EAF0F5")
WHITE = colors.white


def _styles():
    ss = getSampleStyleSheet()
    s = {}
    s["brand"] = ParagraphStyle("brand", parent=ss["Title"], fontName="Helvetica-Bold",
                                fontSize=32, textColor=NAVY, alignment=TA_CENTER, spaceAfter=2, leading=36)
    s["tag"] = ParagraphStyle("tag", fontName="Helvetica-Oblique", fontSize=12, textColor=GOLD,
                              alignment=TA_CENTER, spaceAfter=22)
    s["title"] = ParagraphStyle("title", fontName="Helvetica-Bold", fontSize=20, textColor=NAVY,
                                alignment=TA_CENTER, spaceAfter=10, leading=26)
    s["subtitle"] = ParagraphStyle("subtitle", fontSize=13, textColor=GREY, alignment=TA_CENTER,
                                   spaceBefore=2, spaceAfter=26, leading=16)
    s["kicker"] = ParagraphStyle("kicker", fontName="Helvetica-Bold", fontSize=10, textColor=GREY,
                                 alignment=TA_CENTER, spaceAfter=2)
    s["big"] = ParagraphStyle("big", fontName="Helvetica-Bold", fontSize=40, textColor=GREEN,
                              alignment=TA_CENTER, spaceAfter=2, leading=44)
    s["cap"] = ParagraphStyle("cap", fontSize=10.5, textColor=GREY, alignment=TA_CENTER, spaceAfter=22)
    s["meta"] = ParagraphStyle("meta", fontName="Helvetica-Bold", fontSize=11, textColor=NAVY,
                               alignment=TA_CENTER, spaceAfter=4)
    s["metasmall"] = ParagraphStyle("metasmall", fontName="Helvetica-Oblique", fontSize=9,
                                    textColor=GREY, alignment=TA_CENTER)
    s["h"] = ParagraphStyle("h", fontName="Helvetica-Bold", fontSize=15, textColor=NAVY,
                            spaceBefore=12, spaceAfter=8, borderColor=GOLD, borderWidth=0,
                            borderPadding=0)
    s["sub"] = ParagraphStyle("sub", fontName="Helvetica-Bold", fontSize=11.5, textColor=NAVY,
                              spaceBefore=6, spaceAfter=3)
    s["body"] = ParagraphStyle("body", fontSize=10, textColor=GREY, alignment=TA_LEFT,
                               spaceAfter=6, leading=14)
    s["bullet"] = ParagraphStyle("bullet", fontSize=10, textColor=GREY, leftIndent=14,
                                 bulletIndent=4, spaceAfter=3, leading=13)
    s["fine"] = ParagraphStyle("fine", fontName="Helvetica-Oblique", fontSize=8, textColor=GREY,
                               spaceBefore=8, leading=11)
    s["gold"] = ParagraphStyle("gold", fontName="Helvetica-Bold", fontSize=10.5, textColor=GOLD, spaceAfter=10)
    return s


def _hrule(color=GOLD, width=6.7 * inch, thickness=1.5):
    t = Table([[""]], colWidths=[width], rowHeights=[2])
    t.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, -1), thickness, color)]))
    return t


def _table(data, col_widths, right_cols=None, total_row=False):
    right_cols = right_cols or set()
    style = [
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("TEXTCOLOR", (0, 0), (-1, 0), WHITE),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("FONTNAME", (0, 1), (-1, -1), "Helvetica"),
        ("TEXTCOLOR", (0, 1), (-1, -1), colors.HexColor("#222A33")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#C9D3DD")),
    ]
    for c in right_cols:
        style.append(("ALIGN", (c, 0), (c, -1), "RIGHT"))
    n = len(data)
    for r in range(1, n):
        if (r - 1) % 2 == 0:
            style.append(("BACKGROUND", (0, r), (-1, r), LIGHT))
    if total_row:
        style.append(("BACKGROUND", (0, n - 1), (-1, n - 1), GOLD))
        style.append(("FONTNAME", (0, n - 1), (-1, n - 1), "Helvetica-Bold"))
        style.append(("TEXTCOLOR", (0, n - 1), (-1, n - 1), NAVY))
    t = Table(data, colWidths=[w * inch for w in col_widths], repeatRows=1)
    t.setStyle(TableStyle(style))
    return t


def _x(v) -> str:
    """XML-escape a data-derived value for reportlab Paragraph markup — a client
    or customer name containing & or < must never break (or style) the PDF."""
    return (str(v).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


def render_pdf(res: AuditResult, pdf_path: str) -> str:
    os.makedirs(os.path.dirname(os.path.abspath(pdf_path)) or ".", exist_ok=True)
    s = _styles()
    story = []
    P = lambda text, st: story.append(Paragraph(text, s[st]))
    meta = res.cfg.client_meta

    # ---- cover ----
    story.append(Spacer(1, 1.1 * inch))
    P("FLEETVAULT", "brand")
    P("Know every mile. Keep every dollar.", "tag")
    P("MARGIN LEAK AUDIT", "title")
    P(f"Prepared for {_x(res.cfg.name)}", "subtitle")
    P("RECOVERABLE MARGIN IDENTIFIED", "kicker")
    P(f"{money(res.total_monthly)} / month", "big")
    P(f"{money(res.total_annual)} annualized &middot; based on {res.tcpm.period_days} days of your operating data", "cap")
    P(f"Audit period: {meta.get('audit_period_label','—')} &middot; Fleet size: {meta.get('fleet_size','—')} trucks", "meta")
    P(f"Prepared by {meta.get('prepared_by','FleetVault')}, FleetVault &middot; {meta.get('prepared_date','')} &middot; Confidential", "metasmall")
    story.append(PageBreak())

    # ---- 1. executive summary ----
    P("1. Executive Summary", "h")
    story.append(_hrule())
    story.append(Spacer(1, 6))
    n_loads = len(res.tcpm.loads)
    P(f"Over the {res.tcpm.period_days}-day audit period, {_x(res.cfg.name)} generated <b>{money(res.tcpm.total_revenue)}</b> "
      f"in gross revenue across <b>{n_loads:,}</b> loads. Our analysis of your settlements, fuel card data, factoring "
      f"statements, and load history identified <b><font color='#0F2A43'>{money(res.total_monthly)} per month</font></b> "
      f"in recoverable margin across {len(res.categories)} categories:", "body")
    rows = [["Leak Category", "Monthly Impact", "Recoverability"]]
    for c in res.recovery_plan:
        rows.append([c.label, money(c.monthly), c.recoverability])
    rows.append(["TOTAL", money(res.total_monthly), ""])
    story.append(_table(rows, [3.4, 1.4, 2.0], right_cols={1}, total_row=True))
    story.append(Spacer(1, 8))
    P("What this means", "sub")
    P("Your fleet is operationally sound — trucks are moving and revenue is steady. The leaks are financial, not "
      "operational: money earned but never collected, lanes that look busy but lose money after deadhead and detention, "
      "and fees that have drifted above market. None of these are visible in a standard P&amp;L. All of them are fixable.", "body")

    # ---- 2. lane & customer ----
    P("2. Lane &amp; Customer Profitability", "h")
    story.append(_hrule())
    story.append(Spacer(1, 6))
    P(f"True profit per lane after fuel, driver pay, deadhead, detention, and allocated fixed cost. Your all-in "
      f"breakeven for the audit period was <b>{money2(res.tcpm.breakeven_cpm)} / mile</b>.", "body")
    top = res.lanes.lanes.sort_values("net_margin_monthly", ascending=False)
    picked = list(top.head(4).itertuples()) + [r for r in top.itertuples() if r.net_margin_total < 0]
    seen = set()
    lrows = [["Lane", "Loads", "Rev / mile", "True cost / mile", "Net margin / mo"]]
    for r in picked:
        if r.lane in seen:
            continue
        seen.add(r.lane)
        sign = "+" if r.net_margin_monthly >= 0 else "–"
        mcolor = "#1F7A4D" if r.net_margin_monthly >= 0 else "#B02A2A"
        lrows.append([r.lane, f"{int(r.loads)}", money2(r.rev_cpm), money2(r.true_cpm),
                      f"<font color='{mcolor}'>{sign}{money(abs(r.net_margin_monthly))}</font>"])
    # wrap the styled net-margin cell in Paragraph so font color renders
    lrows = [lrows[0]] + [[c[0], c[1], c[2], c[3], Paragraph(c[4], s["body"])] for c in lrows[1:]]
    story.append(_table(lrows, [2.2, 0.7, 1.1, 1.4, 1.4], right_cols={1, 2, 3, 4}))
    story.append(Spacer(1, 6))
    P("Findings", "sub")
    losing = res.lanes.losing_lanes
    bl = []
    if len(losing):
        w = losing.iloc[0]
        bl.append(f"<b>{_x(w['lane'])}</b> is your highest-loss lane: loaded ratio of {pct(w['loaded_ratio'],0)} puts true "
                  f"cost at {money2(w['true_cpm'])}/mile against {money2(w['rev_cpm'])} revenue — every load loses money "
                  f"({money(abs(w['net_margin_monthly']))}/mo).")
    if len(losing) > 1:
        w = losing.iloc[1]
        bl.append(f"<b>{_x(w['lane'])}</b> runs marginally underwater ({money(abs(w['net_margin_monthly']))}/mo), driven by "
                  f"detention and deadhead (loaded ratio {pct(w['loaded_ratio'],0)}). See Section 3.")
    lowrate = res.lanes.customers.sort_values("rev_cpm").iloc[0]
    bl.append(f"<b>{_x(lowrate['customer'])}</b> pays around {money2(lowrate['rev_cpm'])}/mile — below your fleet average of "
              f"{money2(res.tcpm.avg_rev_cpm)}/mile. Rebalancing this customer mix is a major lever.")
    for b in bl:
        story.append(Paragraph(b, s["bullet"], bulletText="•"))
    P("Recommended actions", "sub")
    for r in losing.itertuples():
        ask = max(0.05, r.true_cpm - r.rev_cpm + 0.05)
        story.append(Paragraph(f"Reprice or exit {_x(r.lane)}: request ~+{money2(ask)}/mile or pair backhaul freight. "
                               f"Impact: ~{money(abs(r.net_margin_monthly))}/mo.", s["bullet"], bulletText="•"))
    story.append(Spacer(1, 10))

    # ---- 3. fee/factoring/fuel ----
    f = res.fees
    P("3. Fee, Factoring &amp; Fuel Audit", "h")
    story.append(_hrule())
    story.append(Spacer(1, 6))
    P("Factoring", "sub")
    P(f"Your blended effective factoring rate over the period was <b>{pct(f.blended_rate)}</b> — against a market "
      f"benchmark of {pct(f.benchmark_rate)} for fleets of your size and invoice quality. Recurring wire and "
      f"invoice-processing charges add {money(f.wire_fees_monthly)}/mo on top.", "body")
    story.append(_table(
        [["Item", "Your current", "Market", "Monthly gap"],
         ["Factoring rate (blended effective)", pct(f.blended_rate), pct(f.benchmark_rate), money(f.factoring_rate_gap_monthly)],
         ["Wire / processing fees", money(f.wire_fees_monthly), "$0–150", money(f.wire_fees_monthly)]],
        [2.9, 1.4, 1.2, 1.3], right_cols={1, 2, 3}))
    story.append(Spacer(1, 6))
    d = res.detention
    P("Unbilled detention &amp; accessorials", "sub")
    P(f"Cross-referencing ELD dwell time against settlement data: <b>{d.flagged_loads} loads</b> exceeded "
      f"{d.free_hours:.0f} hours at dock with no detention billed — an average of <b>{money(d.unbilled_detention_monthly)}/month</b> "
      f"earned but never invoiced (avg dwell {d.avg_dwell_hours:.1f} hrs at ${d.rate_per_hour:.0f}/hr after the free "
      f"window). Root cause: no automated dwell-to-invoice check between dispatch and billing.", "body")
    units = ", ".join(str(u) for u in f.high_burn_units["unit"].tolist()) or "none"
    P("Fuel", "sub")
    P(f"Fuel card data shows <b>{money(f.fuel_leak_monthly)}/mo</b> of leakage: out-of-network purchases forfeiting your "
      f"negotiated discount ({money(f.fuel_oon_penalty_monthly)}/mo across {f.out_of_network_gallons:,.0f} gallons), plus "
      f"{len(f.high_burn_units)} unit(s) [{_x(units)}] burning fuel above fleet average on comparable mileage — flagged for "
      f"maintenance review ({money(f.fuel_high_burn_monthly)}/mo).", "body")

    # ---- 4. cash flow ----
    P("4. Cash Flow &amp; Payment Behavior", "h")
    story.append(_hrule())
    story.append(Spacer(1, 6))
    P("Who actually pays you on time — and what slow payers cost you in factoring dependence.", "body")
    crows = [["Customer / Broker", "Avg days to pay", "% of revenue", "Note"]]
    for r in res.cashflow.by_customer.head(6).itertuples():
        dtp = "—" if r.avg_days_to_pay != r.avg_days_to_pay else f"{r.avg_days_to_pay:.0f}"
        crows.append([r.customer, dtp, pct(r.revenue_share, 0), Paragraph(_x(r.note or ""), s["body"])])
    story.append(_table(crows, [1.8, 1.3, 1.2, 2.4], right_cols={1, 2}))
    story.append(Spacer(1, 6))
    P("Findings", "sub")
    if res.cashflow.direct_bill_candidate:
        cand = res.cashflow.direct_bill_candidate
        row = res.cashflow.by_customer.set_index("customer").loc[cand]
        story.append(Paragraph(
            f"Your fastest material payer (<b>{_x(cand)}</b>, {row['avg_days_to_pay']:.0f} days) represents "
            f"{pct(row['revenue_share'],0)} of revenue — moving them to direct billing would remove "
            f"~{money(res.cashflow.direct_bill_saving_monthly)}/mo of factoring cost from your best freight.",
            s["bullet"], bulletText="•"))
    if res.cashflow.pinch_weeks:
        pw = res.cashflow.pinch_weeks
        rng = f"weeks {pw[0]}–{pw[1]}" if len(pw) > 1 else f"week {pw[0]}"
        story.append(Paragraph(
            f"The 13-week cash forecast (delivered as cash_forecast_13wk.csv) shows a recurring pinch around {rng} of "
            f"each month, driven by insurance and truck-payment timing colliding with slow-payer cycles.",
            s["bullet"], bulletText="•"))
    story.append(PageBreak())

    # ---- 5. recovery plan ----
    P("5. Recovery Plan", "h")
    story.append(_hrule())
    story.append(Spacer(1, 6))
    rrows = [["Action (in priority order)", "Owner", "Monthly impact"]]
    for i, c in enumerate(res.recovery_plan, start=1):
        rrows.append([Paragraph(f"{i}. {c.action}", s["body"]), c.owner, money(c.monthly)])
    story.append(_table(rrows, [3.7, 1.9, 1.2], right_cols={2}))
    story.append(Spacer(1, 12))
    P("KEEPING IT FIXED: FLEETVAULT COMMAND", "sub")
    P("This audit is a snapshot. Leaks reopen: rates drift, detention goes unbilled again, new lanes slip below "
      "breakeven. FleetVault Command monitors every load, every fee, and every payer — continuously.", "body")
    for b in [
        "Monday Margin Report: per-lane and per-customer profit, every week",
        "Real-time alerts to your dispatcher when a load falls below breakeven",
        "Automated detention, factoring, and fuel-fee audits — every settlement",
        "13-week rolling cash forecast + annual vendor renegotiation",
        "Running 'Recovered Value' ledger — every dollar we save, tracked",
    ]:
        story.append(Paragraph(b, s["bullet"], bulletText="•"))
    story.append(Spacer(1, 6))
    P("$10,000 / month &middot; your $1,500 audit fee is credited to month one &middot; cancel anytime", "gold")
    caveats = [c for c in (res.tcpm.period_warning, res.detention.caveat, res.fees.fuel_note) if c]
    if caveats:
        P("Notes on this run", "sub")
        for c in caveats:
            story.append(Paragraph(c, s["bullet"], bulletText="•"))
    P("Methodology &amp; data sources: settlements, fuel card exports, factoring statements, and ELD dwell data provided "
      f"by the client. Figures are generated from the client's actual {res.tcpm.period_days}-day data; every figure is "
      "traceable in audit_trail.csv. FleetVault provides financial analysis, not accounting, legal, or investment advice.", "fine")

    doc = SimpleDocTemplate(pdf_path, pagesize=letter, topMargin=0.7 * inch, bottomMargin=0.7 * inch,
                            leftMargin=0.85 * inch, rightMargin=0.85 * inch, title="FleetVault Margin Leak Audit")
    doc.build(story)
    return pdf_path
