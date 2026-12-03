"""`change-bom create|change FILE`: read + check every request, plan, then run the steps
(same backbone as ROUTING pipelines/run.py).

    1. read     create file -> one request per BOM, change file -> one per line; bad rows FAILED
    2. resume   a request whose STATUS is SUCCESS / SKIPPED is never run again; FAILED is retried
    3. plan     no SAP: skip reasons (nothing to change, base qty on another row, ...)
    4. dry run  write PENDING / SKIPPED / FAILED + Plan sheet and stop (no SAP)
    5. execute  one request at a time; an error -> SAP screen logged, SAP reset WITHOUT saving,
                FAILED, next request. Excel saved after every request. The run stops when SAP
                can't be reset or the file can't be saved (nothing left unrecorded).
"""
from dataclasses import dataclass, field

from change_bom.model.enums import PHASES, Action
from change_bom.model.requests import InputError, change_requests, create_requests, work_center_requests
from change_bom.model.result import StepResult
from change_bom.model.row_state import InvalidRow, RowState
from change_bom.pipelines import recipes as recipe_book
from change_bom.pipelines.workbook import PENDING, RequestWorkbook
from change_bom.sap.session import SapSkip
from change_bom.steps.base import Context

READERS = {Action.CREATE: create_requests, Action.CHANGE: change_requests,
           Action.WORK_CENTER: work_center_requests}


@dataclass
class RunSummary:
    path: str = ""
    planned: int = 0
    invalid: int = 0
    already_done: int = 0
    counts: dict = field(default_factory=dict)          # "Done" / "Skipped" / "Failed" -> n
    aborted: str = ""                                   # why the run stopped early ('' = it did not)

    def add(self, status):
        self.counts[status] = self.counts.get(status, 0) + 1

    def __str__(self):
        parts = ", ".join(f"{k}: {v}" for k, v in sorted(self.counts.items())) or "nothing run"
        text = (f"{self.planned} requests ({self.already_done} already done), {self.invalid} invalid. "
                f"Steps - {parts}. Saved to: {self.path}")
        return f"RUN STOPPED - {self.aborted}\n{text}" if self.aborted else text


class RunAborted(RuntimeError):
    """SAP could not be brought back to a clean screen: every next request would fail or type into
    the wrong screen, so the run stops (results so far are saved; a rerun continues from there)."""


def parse(book, action, row_numbers=None):
    """Excel rows -> (RowState list, InvalidRow list). Missing columns -> InputError (whole file)."""
    rows = [(n, v) for n, v in book.rows() if not row_numbers or n in row_numbers]
    requests, errors = READERS[action](rows)
    states = [RowState(request=r) for r in requests]
    invalid = [InvalidRow(e.excel_rows, str(e)) for e in errors]
    return states, invalid


def load_previous(states, book, step_names):
    """Results of earlier runs from the STATUS column (first row of the request)."""
    for row in states:
        previous = book.previous_result(row.excel_rows[0])
        if previous is not None:
            for name in step_names:
                row.results[name] = previous


def is_done(row, recipes=recipe_book.RECIPES):
    return all(row.done(s.name) for s in recipe_book.steps_for(row, recipes=recipes))


def plan_rows(states, ctx, phases=PHASES, recipes=recipe_book.RECIPES):
    todo = [row for row in states if not is_done(row, recipes)]
    for step in recipe_book.all_steps(recipes):
        step.prepare([r for r in todo if step in recipe_book.steps_for(r, phases, recipes)], ctx)
    for row in states:
        steps = recipe_book.steps_for(row, phases, recipes)
        row.plan.steps = [s.name for s in steps]
        for step in steps:
            if row.done(step.name):
                continue
            try:
                step.plan(row, ctx)
            except Exception as error:          # never stop the whole plan for one request
                row.plan.errors[step.name] = f"planning failed: {error}"


def _reset(ctx):
    """Leave SAP without saving so the next request starts clean; '' or the reason it failed."""
    try:
        ctx.sap.reset()
        return ""
    except Exception as error:
        ctx.sap_lost = str(error) or type(error).__name__
        return f" (SAP reset failed: {ctx.sap_lost})"


def _sap_state(ctx):
    try:
        return ctx.sap.where()
    except Exception:
        return ""


def safe_run(step, row, ctx):
    """Run one step; any error -> log the SAP screen -> SAP reset (leave WITHOUT saving) -> Failed.
    Save is never pressed for a failed step: steps press it only as their last action."""
    try:
        return step.run(row, ctx)
    except SapSkip as skip:
        return StepResult.skipped(str(skip) + _reset(ctx))
    except Exception as error:
        message = str(error) or type(error).__name__
        if ctx._sap is not None:
            state = _sap_state(ctx)
            if state and state not in message:
                message += f" [SAP: {state}]"
            message += _reset(ctx)
        return StepResult.failed(message)


def write_invalid(book, invalid):
    """Bad input -> FAILED, except rows that are already SUCCESS / SKIPPED from an earlier run."""
    for bad in invalid:
        rows = [n for n in bad.excel_rows if book.previous_result(n) is None
                or book.previous_result(n).status.value == "Failed"]
        if rows:
            book.write_status(rows, "FAILED", f"input: {bad.message}")


def write_dry_run(states, book):
    """PENDING / SKIPPED / FAILED (planning error) for every request that is not done yet."""
    for row in states:
        if all(row.done(s) for s in row.plan.steps):
            continue
        if row.plan.errors:
            book.write_status(row.excel_rows, "FAILED", "; ".join(row.plan.errors.values()))
        elif row.plan.skip and set(row.plan.skip) >= set(row.plan.steps):
            book.write_status(row.excel_rows, "SKIPPED", "; ".join(row.plan.skip.values()))
        else:
            book.write_status(row.excel_rows, PENDING, "; ".join(row.plan.warnings))


def execute(states, book, ctx, summary, phases=PHASES, recipes=recipe_book.RECIPES):
    for row in states:
        changed = False
        for step in recipe_book.steps_for(row, phases, recipes):
            if row.done(step.name):
                continue
            if step.name in row.plan.skip:
                result = StepResult.skipped(row.plan.skip[step.name])
            elif step.name in row.plan.errors:
                result = StepResult.failed(row.plan.errors[step.name])
            else:
                print(f"Rows {row.excel_rows[0]}-{row.excel_rows[-1]} {row.request.key}: {step.name} ...")
                result = safe_run(step, row, ctx)
                print(f"  -> {result.cell()}")
            row.results[step.name] = result
            book.write_result(row, result)
            book.log(row, step.name, result)
            summary.add(result.status.value)
            changed = True
            if result.status.value == "Failed":
                break                           # later steps of this request depend on it
        if changed:
            book.save()                         # after every request; WorkbookLocked stops the run
        if ctx.sap_lost:
            raise RunAborted(f"stopped after rows {row.excel_rows}: SAP could not be reset "
                             f"({ctx.sap_lost}); check SAP, then run again (finished requests are kept)")


def run(path, action, rows=None, dry_run=False, slow=False, sheet=None, ctx=None,
        recipes=recipe_book.RECIPES, ask=True):
    book = RequestWorkbook(path, sheet=sheet, ask=ask)
    step_names = [s.name for s in recipe_book.all_steps(recipes)]
    try:
        states, invalid = parse(book, action, rows)
    except InputError as error:
        print(f"Cannot read {book.path}: {error}")
        raise
    load_previous(states, book, step_names)

    own_ctx = ctx is None
    ctx = ctx or Context(dry_run=dry_run, slow=slow)
    summary = RunSummary(planned=len(states), invalid=len(invalid),
                         already_done=sum(is_done(r, recipes) for r in states))
    try:
        plan_rows(states, ctx, recipes=recipes)
        write_invalid(book, invalid)
        book.write_plan(states, invalid, step_names)
        if dry_run:
            write_dry_run(states, book)
        else:
            book.save()                         # invalid rows + Plan before the first SAP action
            try:
                execute(states, book, ctx, summary, recipes=recipes)
            except RunAborted as stop:
                summary.aborted = str(stop)
        summary.path = str(book.save())
    finally:
        if own_ctx:
            ctx.close()
    print(summary)
    return summary
