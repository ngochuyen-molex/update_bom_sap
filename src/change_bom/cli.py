"""Command line entry point.

    change-bom create FILE [--dry-run] [--rows 5-12] [--slow]     CS01: create the BOMs of a create file
    change-bom change FILE [--dry-run] [--rows 5-12] [--slow]     CS02: change / add lines, base qty
    change-bom workcenter FILE [--dry-run] [--rows 5-12] [--slow] CR02: efficiency / utilization
    change-bom check bom-create FILE                              Snowflake: validate created BOMs
    change-bom check bom-change FILE                              Snowflake: validate changed lines
    change-bom unmerge FILE [-o OUT]                              prepare a source file

FILE is optional: when missing you are asked for it (drag & drop works).
Without pip install: python -m change_bom.cli ... (from the repo root, with src on PYTHONPATH).
Exit code 0 = success, 1 = error.
"""
import argparse
import sys
import traceback

from change_bom.core.excel import ask_path, clean_path
from change_bom.model.enums import Action

RUN_COMMANDS = {"create": Action.CREATE, "change": Action.CHANGE, "workcenter": Action.WORK_CENTER}
CHECKS = {"bom-create": "create", "bom-change": "change"}


def parse_rows(text):
    """'5-12' / '5,7,9' / '5-7,10' -> {5, 6, 7, 10}; None for all rows."""
    if not text:
        return None
    rows = set()
    for part in str(text).split(","):
        start, _, end = part.strip().partition("-")
        rows.update(range(int(start), int(end or start) + 1))
    return rows


def build_parser():
    parser = argparse.ArgumentParser(prog="change-bom", description="SAP BOM automation (CS01 / CS02 / CR02)")
    sub = parser.add_subparsers(dest="command", required=True)

    for name, action in RUN_COMMANDS.items():
        p = sub.add_parser(name, help=f"{action.value}: run the rows of FILE in SAP")
        p.add_argument("file", nargs="?", help="request Excel file (first sheet)")
        p.add_argument("--dry-run", "--check", action="store_true",
                       help="read + check + plan, write PENDING / SKIPPED / FAILED, no SAP")
        p.add_argument("--rows", help="only these Excel rows, e.g. 5-12 or 5,7,9")
        p.add_argument("--slow", action="store_true", help="wait after every SAP action")
        p.add_argument("--sheet", help="request sheet (default: first sheet)")

    check = sub.add_parser("check", help="Snowflake validation (no SAP)")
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
        if args.command in RUN_COMMANDS:
            from change_bom.pipelines import run as runner
            summary = runner.run(path, RUN_COMMANDS[args.command], rows=parse_rows(args.rows),
                                 dry_run=args.dry_run, slow=args.slow, sheet=args.sheet)
            return 1 if summary.aborted else 0
        if args.command == "check":
            from change_bom.checks import bom_validate
            bom_validate.run(path, CHECKS[args.name])
            return 0
        if args.command == "unmerge":
            from change_bom.core.excel import unmerge_and_fill
            unmerge_and_fill(path, args.output)
            return 0
    except KeyboardInterrupt:
        print("\nStopped (Ctrl+C). Finished requests are saved; run again to continue.")
        return 1
    except Exception as error:
        traceback.print_exc()
        print(f"\nERROR: {error}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
