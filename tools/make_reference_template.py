"""Generate FleetVault-Margin-Leak-Audit-Template.docx — the reference template
the audit report replicates.

This reproduces the structure and illustrative sample values from the original
template (cover with total $/month, exec-summary table, lane P&L, fee audit,
cash flow, recovery plan) with [bracketed] placeholders where a real report
substitutes client data. Drop in your own polished Word file to replace it; the
engine generates reports programmatically, so this file is a reference/spec.

Run:  python tools/make_reference_template.py
"""

from __future__ import annotations

import os
import sys

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Inches, Pt

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fleetvault.report.builder import (  # noqa: E402
    GOLD, GREEN, GREY, NAVY, _bullet, _para, _section_heading, _table,
)

OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                   "FleetVault-Margin-Leak-Audit-Template.docx")


def build_template(path: str = OUT) -> str:
    doc = Document()
    for section in doc.sections:
        section.top_margin = Inches(0.8)
        section.bottom_margin = Inches(0.8)
        section.left_margin = Inches(0.9)
        section.right_margin = Inches(0.9)
    doc.styles["Normal"].font.name = "Calibri"
    doc.styles["Normal"].font.size = Pt(11)

    C = WD_ALIGN_PARAGRAPH.CENTER

    # ---- cover ----
    doc.add_paragraph(); doc.add_paragraph()
    _para(doc, "FLEETVAULT", size=34, bold=True, color=NAVY, align=C, space_after=0)
    _para(doc, "Know every mile. Keep every dollar.", size=12, italic=True, color=GOLD, align=C, space_after=24)
    _para(doc, "MARGIN LEAK AUDIT", size=22, bold=True, color=NAVY, align=C, space_after=2)
    _para(doc, "Prepared for [Client Fleet Name]", size=13, color=GREY, align=C, space_after=28)
    _para(doc, "RECOVERABLE MARGIN IDENTIFIED", size=11, bold=True, color=GREY, align=C, space_after=0)
    _para(doc, "$12,400 / month", size=40, bold=True, color=GREEN, align=C, space_after=2)
    _para(doc, "$148,800 annualized · based on 90 days of your operating data", size=11, color=GREY, align=C, space_after=28)
    _para(doc, "Audit period: [Mar 1 – May 31, 2026]  ·  Fleet size: [46 trucks]", size=11, bold=True, color=NAVY, align=C, space_after=4)
    _para(doc, "Prepared by [Your Name], FleetVault  ·  [date]  ·  Confidential", size=9.5, italic=True, color=GREY, align=C)
    doc.add_page_break()

    # ---- 1. Executive Summary ----
    _section_heading(doc, "1. Executive Summary")
    _para(doc,
          "Over the 90-day audit period, [Client Fleet Name] generated [$2.9M] in gross revenue across [3,120] "
          "loads. Our analysis of your settlements, fuel card data, factoring statements, and load history "
          "identified $12,400 per month in recoverable margin across four categories:",
          size=10.5, color=GREY, space_after=8)
    _table(doc, ["Leak Category", "Monthly Impact", "Recoverability"],
           [["Unprofitable lanes (2 lanes below breakeven)", "$4,900", "High — repriceable or replaceable"],
            ["Unbilled detention & accessorials", "$3,100", "High — process fix"],
            ["Factoring fee inefficiency", "$2,600", "Medium — renegotiation"],
            ["Fuel card leakage & routing variance", "$1,800", "Medium — policy + monitoring"],
            ["TOTAL", "$12,400", ""]],
           widths=[3.4, 1.4, 2.1], total_row=True, right_cols={1})
    _para(doc, "What this means", size=12, bold=True, color=NAVY, space_after=3)
    _para(doc,
          "Your fleet is operationally sound — trucks are moving and revenue is steady. The leaks are financial, "
          "not operational: money earned but never collected, lanes that look busy but lose money after deadhead "
          "and detention, and fees that have drifted above market. None of these are visible in a standard P&L. "
          "All of them are fixable.",
          size=10.5, color=GREY)

    # ---- 2. Lane & Customer Profitability ----
    _section_heading(doc, "2. Lane & Customer Profitability")
    _para(doc,
          "True profit per lane after fuel, driver pay, deadhead, detention, and allocated fixed cost. Your all-in "
          "breakeven for the audit period was $2.04 / mile.",
          size=10.5, color=GREY, space_after=6)
    _table(doc, ["Lane", "Loads (90d)", "Rev / mile", "True cost / mile", "Net margin / mo"],
           [["[Dallas – Memphis]", "214", "$2.61", "$1.98", "+$9,200"],
            ["[Memphis – Atlanta]", "188", "$2.44", "$2.01", "+$5,700"],
            ["[Atlanta – Jacksonville]", "121", "$2.12", "$2.19", "–$1,600"],
            ["[Houston – Laredo]", "96", "$1.96", "$2.31", "–$3,300"]],
           widths=[2.3, 1.0, 1.1, 1.5, 1.4], right_cols={1, 2, 3, 4})
    _para(doc, "Findings", size=12, bold=True, color=NAVY, space_after=3)
    _bullet(doc, "is your highest-volume losing lane: heavy deadhead on the return leg (61% loaded ratio) puts true "
                 "cost at $2.31/mile against $1.96 revenue. Every load on this lane costs you money.",
            bold_prefix="[Houston – Laredo] ")
    _bullet(doc, "is marginally underwater due to chronic detention at [receiver name] — 3.4 hrs average, largely "
                 "unbilled (see Section 3).", bold_prefix="[Atlanta – Jacksonville] ")
    _bullet(doc, "pays rates 8–11% below your other brokers on comparable lanes and accounts for 22% of your "
                 "volume. Rebalancing this mix is the single largest lever in this report.", bold_prefix="[Broker ABC] ")
    _para(doc, "Recommended actions", size=12, bold=True, color=NAVY, space_after=3)
    _bullet(doc, "Reprice or exit [Houston – Laredo]: request +$0.40/mile or replace with backhaul-paired freight. "
                 "Impact: ~$3,300/mo.")
    _bullet(doc, "Enforce detention billing at [receiver name] or reprice the lane. Impact: ~$1,600/mo.")
    doc.add_page_break()

    # ---- 3. Fee, Factoring & Fuel Audit ----
    _section_heading(doc, "3. Fee, Factoring & Fuel Audit")
    _para(doc, "Factoring", size=12, bold=True, color=NAVY, space_after=3)
    _para(doc,
          "Your blended effective factoring rate over the period was 3.4% — against a market range of 2.25–2.75% "
          "for fleets of your size and invoice quality. Drivers of the gap: a legacy rate locked in [2023], plus "
          "recurring wire fees and invoice-processing charges totaling [$640/mo].",
          size=10.5, color=GREY, space_after=6)
    _table(doc, ["Item", "Your current", "Market", "Monthly gap"],
           [["Factoring rate (blended effective)", "3.4%", "2.5%", "$1,960"],
            ["Wire / processing fees", "$640", "$0–150", "$640"]],
           widths=[2.9, 1.4, 1.2, 1.4], right_cols={1, 2, 3})
    _para(doc, "Unbilled detention & accessorials", size=12, bold=True, color=NAVY, space_after=3)
    _para(doc,
          "Cross-referencing ELD dwell time against settlement data: 41 loads in the period exceeded 2 hours at "
          "dock with no detention billed — an average of $3,100/month earned but never invoiced. Root cause: no "
          "automated dwell-to-invoice check between dispatch and billing.",
          size=10.5, color=GREY, space_after=6)
    _para(doc, "Fuel", size=12, bold=True, color=NAVY, space_after=3)
    _para(doc,
          "Fuel card data shows [$1,800/mo] of leakage: out-of-network purchases forfeiting your negotiated "
          "discount ([$1,100/mo]), and two units with fuel burn 14% above fleet average on comparable lanes — "
          "flagged for maintenance review ([$700/mo]).",
          size=10.5, color=GREY)

    # ---- 4. Cash Flow & Payment Behavior ----
    _section_heading(doc, "4. Cash Flow & Payment Behavior")
    _para(doc, "Who actually pays you on time — and what slow payers cost you in factoring dependence.",
          size=10.5, color=GREY, space_after=6)
    _table(doc, ["Customer / Broker", "Avg days to pay", "% of revenue", "Note"],
           [["[Customer A]", "24", "31%", "Candidate for direct-bill (skip factoring)"],
            ["[Broker ABC]", "39", "22%", "Slow + below-market rates (Sec. 2)"],
            ["[Broker XYZ]", "47", "14%", "47-day pay forces factoring of every invoice"]],
           widths=[1.9, 1.3, 1.2, 2.6], right_cols={1, 2})
    _para(doc, "Findings", size=12, bold=True, color=NAVY, space_after=3)
    _bullet(doc, "Your fastest payer ([Customer A], 24 days) represents 31% of revenue — moving them to direct "
                 "billing would immediately remove ~$2,200/mo of factoring cost from your best freight.")
    _bullet(doc, "13-week cash forecast (delivered with this audit as a working spreadsheet) shows a recurring "
                 "pinch in weeks [3–4] of each month driven by insurance and truck-payment timing colliding with "
                 "[Broker XYZ]'s pay cycle.")
    doc.add_page_break()

    # ---- 5. Recovery Plan ----
    _section_heading(doc, "5. Recovery Plan")
    _table(doc, ["Action (in priority order)", "Owner", "Monthly impact"],
           [["1. Reprice or exit [Houston–Laredo]; pair backhaul", "Dispatch + FleetVault", "$3,300"],
            ["2. Implement dwell-to-invoice detention check", "Billing + FleetVault", "$3,100"],
            ["3. Renegotiate factoring rate & fees (benchmark pack provided)", "FleetVault", "$2,600"],
            ["4. Move [Customer A] to direct billing", "Owner + FleetVault", "$2,200"],
            ["5. Fuel network policy + flag 2 high-burn units", "Ops", "$1,800"]],
           widths=[3.7, 1.9, 1.3], right_cols={2})
    doc.add_paragraph()
    _para(doc, "KEEPING IT FIXED: FLEETVAULT COMMAND", size=13, bold=True, color=NAVY, space_after=3)
    _para(doc,
          "This audit is a snapshot. Leaks reopen: rates drift, detention goes unbilled again, new lanes slip below "
          "breakeven. FleetVault Command monitors every load, every fee, and every payer — continuously.",
          size=10.5, color=GREY, space_after=4)
    for b in [
        "Monday Margin Report: per-lane and per-customer profit, every week",
        "Real-time alerts to your dispatcher when a load falls below breakeven",
        "Automated detention, factoring, and fuel-fee audits — every settlement",
        "13-week rolling cash forecast + annual vendor renegotiation",
        "Running 'Recovered Value' ledger — every dollar we save, tracked",
    ]:
        _bullet(doc, b)
    _para(doc, "$10,000 / month · your $1,500 audit fee is credited to month one · cancel anytime",
          size=10.5, bold=True, color=GOLD, space_after=10)
    _para(doc,
          "Methodology & data sources: settlements ([source]), fuel card exports ([provider]), factoring "
          "statements ([provider]), ELD dwell data ([provider]), bank feed. Figures in this template are "
          "illustrative sample values; each client report is generated from their actual 90-day data. FleetVault "
          "provides financial analysis, not accounting, legal, or investment advice.",
          size=8.5, italic=True, color=GREY)

    doc.save(path)
    return path


if __name__ == "__main__":
    out = build_template(sys.argv[1] if len(sys.argv) > 1 else OUT)
    print(f"Wrote {out}")
