"""Command line entry point.

    change-bom chain FILE [--from 1|2|3] [--dry-run] [--slow]    create BOM -> assign components -> versions
    change-bom create FILE [--dry-run] [--rows 5-12] [--slow]    CS01: create the BOMs of a create file
    change-bom change FILE [--dry-run] [--rows 5-12] [--slow]    CS02: change / add lines, base qty
    change-bom assign FILE [--materials] [--continue] [--dry-run] [--slow]
                                                                 CA02: assign BOM components to operations
    change-bom versions FILE [--materials] [--continue] [--dry-run] [--slow]
                                                                 MM02: create production versions
    change-bom check bom-create|bom-change|pv-report FILE        Snowflake checks (no SAP)
    change-bom unmerge FILE [-o OUT]                             prepare a source file

assign / versions: without --materials FILE is the chain file (new BOMs of Sheet1 / "Routing
Result"); with --materials the first sheet's "Material" column, everything from Snowflake.
Without --continue the work list is rebuilt (SUCCESS rows of the old result sheet are kept);
with --continue the result sheet is used as it is (no Snowflake).

FILE is optional: when missing you are asked for it (drag & drop works).
Without pip install: python -m change_bom.cli ... (from the repo root, with src on PYTHONPATH).
Exit code 0 = success, 1 = error.
"""
import argparse
import sys
import traceback

from change_bom.core.excel import ask_path, clean_path
from change_bom.model.enums import Action

RUN_COMMANDS = {"create": Action.CREATE, "change": Action.CHANGE}
TASK_COMMANDS = {"assign": "CA02: assign BOM components to routing operations",
                 "versions": "MM02: create production versions"}
CHECKS = {"bom-create": "create", "bom-change": "change", "pv-report": None}


def parse_rows(text):
    """'5-12' / '5,7,9' / '5-7,10' -> {5, 6, 7, 10}; None for all rows."""
    if not text:
        return None
    rows = set()
    for part in str(text).split(","):
        start, _, end = part.strip().partition("-")
        rows.update(range(int(start), int(end or start) + 1))
    return rows


def _sap_options(p):
    p.add_argument("--dry-run", "--check", action="store_true",
                   help="read + check + plan, write the result columns / sheets, no SAP")
    p.add_argument("--slow", action="store_true", help="wait after every SAP action")


def build_parser():
    parser = argparse.ArgumentParser(prog="change-bom", description="SAP BOM automation (CS01 / CS02 / CA02 / MM02)")
    sub = parser.add_subparsers(dest="command", required=True)

    chain = sub.add_parser("chain", help="create BOM -> assign components -> production versions")
    chain.add_argument("file", nargs="?", help="chain workbook (e.g. CREATE_BOM.xlsx)")
    chain.add_argument("--from", dest="start", type=int, choices=(1, 2, 3), default=1, help="start at this phase")
    _sap_options(chain)

    for name, action in RUN_COMMANDS.items():
        p = sub.add_parser(name, help=f"{action.value}: run the rows of FILE in SAP")
        p.add_argument("file", nargs="?", help="request Excel file (first sheet)")
        p.add_argument("--rows", help="only these Excel rows, e.g. 5-12 or 5,7,9")
        p.add_argument("--sheet", help="request sheet (default: first sheet)")
        _sap_options(p)

    for name, text in TASK_COMMANDS.items():
        p = sub.add_parser(name, help=text)
        p.add_argument("file", nargs="?")
        p.add_argument("--materials", action="store_true",
                       help="materials of the first sheet ('Material'), all from Snowflake (not the chain)")
        p.add_argument("--continue", dest="resume", action="store_true",
                       help="reuse the result sheet as it is: PENDING / FAILED rows, no Snowflake")
        _sap_options(p)

    check = sub.add_parser("check", help="Snowflake checks (no SAP)")
    check.add_argument("name", choices=sorted(CHECKS))
    check.add_argument("file", nargs="?")

    unmerge = sub.add_parser("unmerge", help="unmerge cells + fill down (prepare a source file)")
    unmerge.add_argument("file", nargs="?")
    unmerge.add_argument("-o", "--output", help="default: <file>_unmerged.xlsx")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        path = clean_path(args.file) if args.file else ask_path()
        if args.command == "chain":
            from change_bom.pipelines.chain import run_chain
            summaries = run_chain(path, start=args.start, dry_run=args.dry_run, slow=args.slow)
            return 1 if any(s.aborted for _, s in summaries) else 0
        if args.command in RUN_COMMANDS:
            from change_bom.pipelines import run as runner
            summary = runner.run(path, RUN_COMMANDS[args.command], rows=parse_rows(args.rows),
                                 dry_run=args.dry_run, slow=args.slow, sheet=args.sheet)
            return 1 if summary.aborted else 0
        if args.command in TASK_COMMANDS:
            from change_bom.pipelines.task import run_task
            summary = run_task(path, args.command, "materials" if args.materials else "chain",
                               resume=args.resume, dry_run=args.dry_run, slow=args.slow)
            return 1 if summary.aborted else 0
        if args.command == "check":
            if args.name == "pv-report":
                from change_bom.checks import pv_report
                pv_report.run(path)
            else:
                from change_bom.checks import bom_validate
                bom_validate.run(path, CHECKS[args.name])
            return 0
        if args.command == "unmerge":
            from change_bom.core.excel import unmerge_and_fill
            unmerge_and_fill(path, args.output)
            return 0
    except KeyboardInterrupt:
        print("\nStopped (Ctrl+C). Finished work is saved; run again to continue.")
        return 1
    except Exception as error:
        traceback.print_exc()
        print(f"\nERROR: {error}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
