"""fleetvault CLI — ingest, analyze, report, run.

    fleetvault ingest   --client <name>   # load + validate raw feeds (data-quality gate)
    fleetvault analyze  --client <name>   # run the margin-leak analysis, write audit_trail.csv
    fleetvault report   --client <name>   # build the .docx + .pdf audit
    fleetvault run      --client <name>   # all three, end to end
    fleetvault gen-sample                 # (re)generate the sample fleet dataset
    fleetvault doctor                     # verify every subsystem connects
"""

from __future__ import annotations

import argparse
import os
import sys

from .config import load_client_config
from .ingest import DataQualityError
from .pipeline import run_analyze, run_ingest, run_report

BANNER = "FleetVault Engine — Margin Leak Audit"


def _c(text: str, code: str) -> str:
    if not sys.stdout.isatty():
        return text
    return f"\033[{code}m{text}\033[0m"


def _print_categories(res) -> None:
    print(_c("\n  Recoverable margin by category (monthly):", "1"))
    for cat in res.recovery_plan:
        print(f"    {cat.label:<52} ${cat.monthly:>9,.0f}")
    print("    " + "-" * 62)
    print(_c(f"    {'TOTAL':<52} ${res.total_monthly:>9,.0f}", "1;32"))
    print(f"    {'Annualized':<52} ${res.total_annual:>9,.0f}")
    print(_c(f"    {'ROI on Command ($' + format(res.command_price_monthly, ',.0f') + '/mo)':<52} "
             f"{res.roi_multiple:>8.1f}x\n", "1;33"))
    _print_warnings(res)


def _print_warnings(res) -> None:
    warnings = [w for w in (res.tcpm.period_warning, res.detention.caveat, res.fees.fuel_note) if w]
    for w in warnings:
        print(_c(f"  ! {w}", "33"))
    if warnings:
        print()


def cmd_gen_sample(args) -> int:
    from sample_data.generator import generate_sample_data
    cfg = load_client_config(args.client)
    gen = cfg.data.get("sample_data") or {}
    info = generate_sample_data(cfg.raw_dir, trucks=int(gen.get("trucks", 46)))
    print(f"Generated sample data in {info['raw_dir']}:")
    print(f"  {info['loads']:,} loads · {info['fuel_txns']:,} fuel txns · "
          f"{info['factoring_invoices']:,} factoring invoices · {info['eld_stops']:,} ELD stops")
    print(f"  ({info['unbilled_detention_loads']} loads seeded with unbilled detention)")
    return 0


def cmd_ingest(args) -> int:
    cfg = load_client_config(args.client)
    feeds = run_ingest(cfg)
    print(_c(f"\n{BANNER} — ingest [{cfg.name}]", "1"))
    for feed, rep in feeds.reports.items():
        status = "OK" if rep.get("rows_dropped", 0) == 0 else "OK (with drops)"
        print(f"  {feed:<12} {rep.get('rows_ok', 0):>6,} rows  ({rep.get('fail_pct', 0.0):.2%} failed)  {status}")
    print("  Data-quality gate passed.\n")
    return 0


def cmd_analyze(args) -> int:
    cfg = load_client_config(args.client)
    res = run_analyze(cfg)
    print(_c(f"\n{BANNER} — analyze [{cfg.name}]", "1"))
    print(f"  Period: {res.tcpm.period_days} days · Revenue: ${res.tcpm.total_revenue:,.0f} · "
          f"Loads: {len(res.tcpm.loads):,} · Breakeven: ${res.tcpm.breakeven_cpm:.2f}/mi")
    _print_categories(res)
    print(f"  Artifacts written to {cfg.output_dir}")
    print(f"    audit_trail.csv, findings_summary.csv, lane_pnl.csv, cash_forecast_13wk.csv, ...\n")
    return 0


def cmd_report(args) -> int:
    cfg = load_client_config(args.client)
    res = run_analyze(cfg)
    out = run_report(cfg, res, make_pdf=not args.no_pdf)
    print(_c(f"\n{BANNER} — report [{cfg.name}]", "1"))
    _print_categories(res)
    print(f"  DOCX: {out['docx']}")
    if out.get("pdf"):
        print(f"  PDF:  {out['pdf']}")
    elif out.get("pdf_error"):
        print(f"  PDF:  (skipped — {out['pdf_error']})")
    print()
    return 0


def cmd_run(args) -> int:
    cfg = load_client_config(args.client)
    print(_c(f"\n{BANNER}", "1"))
    print(f"  Client: {cfg.name}")
    feeds = run_ingest(cfg)
    for feed, rep in feeds.reports.items():
        print(f"  ingest  {feed:<12} {rep.get('rows_ok', 0):>6,} rows ({rep.get('fail_pct', 0.0):.2%} failed)")
    res = run_analyze(cfg, feeds)
    print(f"  analyze period {res.tcpm.period_days}d · revenue ${res.tcpm.total_revenue:,.0f} · "
          f"breakeven ${res.tcpm.breakeven_cpm:.2f}/mi")
    _print_categories(res)
    out = run_report(cfg, res, make_pdf=not args.no_pdf)
    print(f"  DOCX: {out['docx']}")
    if out.get("pdf"):
        print(f"  PDF:  {out['pdf']}")
    elif out.get("pdf_error"):
        print(f"  PDF:  (skipped — {out['pdf_error']})")
    print(f"  Audit trail: {os.path.join(cfg.output_dir, 'audit_trail.csv')}\n")
    return 0


def _analyze_only(cfg):
    """Ingest + analyze without writing the audit artifacts (for Command)."""
    from .analysis import run_analysis
    feeds = run_ingest(cfg)
    return run_analysis(cfg, feeds)


def _today() -> str:
    import datetime
    return datetime.date.today().isoformat()


def cmd_command(args) -> int:
    from .command import scan_alerts, build_monday_report, RecoveredValueLedger
    from .command.alerts import digest
    cfg = load_client_config(args.client)
    print(_c(f"\n{BANNER} — Command · {args.action} [{cfg.name}]", "1"))
    res = _analyze_only(cfg)

    if args.action == "alerts":
        alerts = scan_alerts(res)
        print()
        print(digest(alerts, cfg.name))
        print()
    elif args.action == "monday":
        out = build_monday_report(res, cfg.output_dir, os.path.join(cfg.root, "command"), _today())
        wow = "" if out["total_delta"] is None else f" ({out['total_delta']:+,.0f} WoW)"
        print(f"\n  Net lane margin: ${out['total_monthly']:,.0f}/mo{wow} · "
              f"{out['losing_lanes']} lane(s) below breakeven")
        print(f"  Report: {out['html']}")
        print(f"  CSV:    {out['csv']}\n")
    elif args.action == "ledger":
        ledger = RecoveredValueLedger(cfg.root)
        if args.record:
            ledger.record_audit(res, _today())
            print("  Recorded current findings to the ledger.")
        if args.recovered:
            ok = ledger.mark_recovered(args.recovered, _today())
            print(f"  Marked '{args.recovered}' recovered." if ok else
                  f"  No ledger entry for '{args.recovered}'.")
        s = ledger.summary()
        print(f"\n  Recovered Value ledger [{cfg.name}]")
        print(f"    Identified: ${s['identified_monthly']:>9,.0f}/mo  (${s['identified_annual']:,.0f}/yr)")
        print(f"    Recovered:  ${s['recovered_monthly']:>9,.0f}/mo  (${s['recovered_annual']:,.0f}/yr)")
        print(f"    Open:       ${s['open_monthly']:>9,.0f}/mo")
        for r in ledger.as_list():
            mark = "✓" if r["status"] == "recovered" else "·"
            print(f"    {mark} {r['category']:<10} ${r['monthly_impact']:>8,.0f}/mo  {r['status']}")
        print()
    return 0


def cmd_agents(args) -> int:
    from .agents import CREW, run_operations
    if args.action == "list":
        print(_c(f"\n{BANNER} — worker agents", "1"))
        for cls in CREW:
            print(f"  {cls.name:<16} {cls.role}")
        print()
        return 0
    only = [x.strip() for x in args.only.split(",")] if args.only else None
    print(_c(f"\n{BANNER} — operations run [{args.client}]", "1"))
    try:
        digest = run_operations(client=args.client, only=only)
    except ValueError as exc:          # e.g. a typo'd --only agent name
        print(_c(f"  error: {exc}", "31"))
        return 2
    for a in digest["agents"]:
        mark = "✓" if a["ok"] else "✗"
        color = "1;32" if a["ok"] else "1;31"
        print(_c(f"  {mark} {a['agent']:<16}", color) + a["summary"])
    print(_c(f"\n  Operations {'OK' if digest['ok'] else 'had failures'} · digest → operations/latest.json\n",
             "1" if digest["ok"] else "1;31"))
    return 0 if digest["ok"] else 1


def cmd_doctor(args) -> int:
    from .doctor import healthy, run_checks
    cfg = load_client_config(args.client)
    print(_c(f"\n{BANNER} — doctor [{cfg.name}]", "1"))
    checks = run_checks(cfg=cfg)
    marks = {"ok": ("✓", "1;32"), "warn": ("!", "1;33"), "fail": ("✗", "1;31")}
    for c in checks:
        mark, color = marks[c.status]
        print(_c(f"  {mark} {c.name:<12}", color) + c.detail)
    fails = sum(1 for c in checks if c.status == "fail")
    warns = sum(1 for c in checks if c.status == "warn")
    if healthy(checks):
        note = f" · {warns} not configured yet (inert by design)" if warns else ""
        print(_c(f"\n  Everything connects{note}\n", "1;32"))
        return 0
    print(_c(f"\n  {fails} connection(s) BROKEN — fix before shipping\n", "1;31"))
    return 1


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="fleetvault", description=BANNER)
    sub = p.add_subparsers(dest="command", required=True)

    def add_client(sp):
        sp.add_argument("--client", "-c", default="sample", help="client name under clients/ (default: sample)")

    sp = sub.add_parser("ingest", help="load & validate raw feeds")
    add_client(sp); sp.set_defaults(func=cmd_ingest)

    sp = sub.add_parser("analyze", help="run the margin-leak analysis")
    add_client(sp); sp.set_defaults(func=cmd_analyze)

    sp = sub.add_parser("report", help="build the .docx + .pdf audit")
    add_client(sp); sp.add_argument("--no-pdf", action="store_true", help="skip PDF export")
    sp.set_defaults(func=cmd_report)

    sp = sub.add_parser("run", help="ingest + analyze + report")
    add_client(sp); sp.add_argument("--no-pdf", action="store_true", help="skip PDF export")
    sp.set_defaults(func=cmd_run)

    sp = sub.add_parser("gen-sample", help="(re)generate the sample fleet dataset")
    add_client(sp); sp.set_defaults(func=cmd_gen_sample)

    sp = sub.add_parser("command", help="FleetVault Command — continuous monitoring")
    add_client(sp)
    sp.add_argument("action", choices=["alerts", "monday", "ledger"],
                    help="alerts | monday (margin report) | ledger (recovered value)")
    sp.add_argument("--record", action="store_true", help="ledger: record current findings")
    sp.add_argument("--recovered", metavar="CATEGORY",
                    help="ledger: mark a category (rates|backhaul|lanes|detention|factoring|fuel) recovered")
    sp.set_defaults(func=cmd_command)

    sp = sub.add_parser("agents", help="autonomous worker agents (daily operations)")
    add_client(sp)
    sp.add_argument("action", choices=["run", "list"], help="run the crew | list the agents")
    sp.add_argument("--only", metavar="NAMES", help="comma-separated agent names to run")
    sp.set_defaults(func=cmd_agents)

    sp = sub.add_parser("doctor", help="verify every subsystem connects (engine → portal)")
    add_client(sp); sp.set_defaults(func=cmd_doctor)
    return p


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except DataQualityError as exc:
        print(_c("\nDATA QUALITY GATE FAILED", "1;31"), file=sys.stderr)
        print(str(exc), file=sys.stderr)
        print("\nNo report was produced. Fix the input or the client column_maps and re-run.\n", file=sys.stderr)
        return 2
    except FileNotFoundError as exc:
        print(_c(f"\nError: {exc}\n", "1;31"), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
