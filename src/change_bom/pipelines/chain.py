"""`change-bom chain FILE`: create BOM -> assign components -> production versions on one workbook.

    phase 1  change-bom create FILE             (SUCCESS BOMs never created again)
    phase 2  change-bom assign FILE             (new alt BOMs x routings -> "Routing Result", SUCCESS kept)
    phase 3  change-bom versions FILE           (from "Routing Result" -> "Prod Version Result", SUCCESS kept)

Each phase only takes what the earlier one finished, so FAILED rows do not stop the chain: they are
skipped by the next phase and retried by the next run. The chain stops when a phase was aborted
(SAP could not be reset) or raised an error.
# from SAP_automation/change_bom/run_all.py
"""
from change_bom.model.enums import Action
from change_bom.pipelines import run as runner
from change_bom.pipelines.task import run_task

PHASES = (1, 2, 3)


def run_chain(path, start=1, dry_run=False, slow=False, ask=True, ctx=None):
    summaries = []
    for phase in PHASES:
        if phase < start:
            continue
        print("\n" + "#" * 80 + f"\n# Phase {phase}\n" + "#" * 80)
        if phase == 1:
            summary = runner.run(path, Action.CREATE, dry_run=dry_run, slow=slow, ask=ask, ctx=ctx)
        elif phase == 2:
            summary = run_task(path, "assign", "chain", dry_run=dry_run, slow=slow, ask=ask, ctx=ctx)
        else:
            summary = run_task(path, "versions", "chain", dry_run=dry_run, slow=slow, ask=ask, ctx=ctx)
        summaries.append((phase, summary))
        if summary.aborted:
            print(f"STOP after phase {phase}: {summary.aborted}")
            break
    print("\n" + "=" * 80 + "\nSummary")
    for phase, summary in summaries:
        print(f"  Phase {phase}: {str(summary).splitlines()[-1]}")
    return summaries
