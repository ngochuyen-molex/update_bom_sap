"""Routing tasks that write their own result sheet: component assignment (CA02) and production
versions (MM02), each from the chain file or from a material list.

    build     work list (Snowflake / earlier sheets); SUCCESS rows of the old result sheet are kept
              (never done twice) - this is the old "fresh"
    continue  reuse the result sheet as it is (no Snowflake), process PENDING / FAILED
    dry run   write the result sheet(s) and stop (the old "check")
    execute   one entry at a time with the same safe_run as the BOM steps (error -> SAP reset without
              saving -> FAILED), result sheet saved after every entry
# from SAP_automation/change_bom/routing_main.py:main / run and production_version.py:main / run
"""
from dataclasses import dataclass, field

import pandas as pd

from change_bom.core.excel import read_input
from change_bom.model.routing import TODO_STATUSES
from change_bom.pipelines import worklists as wl
from change_bom.pipelines.run import RunAborted, safe_run
from change_bom.pipelines.workbook import STATUS_TEXT, RequestWorkbook, now
from change_bom.steps.assign import AssignComponents
from change_bom.steps.base import Context
from change_bom.steps.production_version import CreateProductionVersion


@dataclass
class Task:
    sheet: str
    columns: list
    to_row: object                      # entry -> dict
    from_sheet: object                  # DataFrame -> entries
    build: object                       # (path, ctx, book) -> (entries, preview DataFrame or None)
    step: object
    preview_sheet: str = ""


def _assign_chain(path, ctx, book):
    return wl.chain_routings(path, ctx.sf, ctx.plant), None


def _assign_materials(path, ctx, book):
    return wl.material_routings(path, ctx.sf, ctx.plant)


def _versions_chain(path, ctx, book):
    if not book.has_sheet(wl.ROUTING_SHEET):
        raise ValueError(f"Sheet '{wl.ROUTING_SHEET}' not found in {path}: run `change-bom assign` first")
    return wl.chain_versions(read_input(path, sheet_name=wl.ROUTING_SHEET, dtype=str).fillna("")), None


def _versions_materials(path, ctx, book):
    return wl.material_versions(path, ctx.sf, ctx.plant), None


TASKS = {
    ("assign", "chain"): Task(wl.ROUTING_SHEET, wl.ROUTING_COLUMNS, wl.routing_row, wl.routings_from_sheet,
                              _assign_chain, AssignComponents()),
    ("assign", "materials"): Task(wl.ALTBOM_SHEET, wl.ROUTING_COLUMNS, wl.routing_row, wl.routings_from_sheet,
                                  _assign_materials, AssignComponents(), preview_sheet=wl.PREVIEW_SHEET),
    ("versions", "chain"): Task(wl.VERSION_SHEET, wl.VERSION_COLUMNS, wl.version_row, wl.versions_from_sheet,
                                _versions_chain, CreateProductionVersion()),
    ("versions", "materials"): Task(wl.VERSION_SHEET, wl.VERSION_COLUMNS, wl.version_row, wl.versions_from_sheet,
                                    _versions_materials, CreateProductionVersion()),
}


@dataclass
class TaskSummary:
    name: str = ""
    path: str = ""
    entries: int = 0
    kept: int = 0
    counts: dict = field(default_factory=dict)          # STATUS of every entry after the run
    aborted: str = ""

    def __str__(self):
        parts = ", ".join(f"{k}: {v}" for k, v in sorted(self.counts.items())) or "no entries"
        text = f"{self.name}: {self.entries} entries ({self.kept} SUCCESS kept) - {parts}. Saved to: {self.path}"
        return f"RUN STOPPED - {self.aborted}\n{text}" if self.aborted else text


def _write(book, task, entries, preview=None):
    book.replace_sheet(task.sheet, pd.DataFrame([task.to_row(e) for e in entries], columns=task.columns))
    if preview is not None and task.preview_sheet:
        book.replace_sheet(task.preview_sheet, preview)


def run_task(path, kind, source, resume=False, dry_run=False, slow=False, ctx=None, ask=True):
    task = TASKS[(kind, source)]
    book = RequestWorkbook(path, ask=ask)
    summary = TaskSummary(name=f"{kind} ({source})")
    own_ctx = ctx is None
    ctx = ctx or Context(dry_run=dry_run, slow=slow)
    try:
        previous = []
        if book.has_sheet(task.sheet):
            previous = task.from_sheet(read_input(path, sheet_name=task.sheet, dtype=str).fillna(""))
        if resume:
            if not previous:
                raise ValueError(f"Sheet '{task.sheet}' not found in {path}: run without --continue first")
            entries, preview = previous, None
        else:
            entries, preview = task.build(path, ctx, book)
            summary.kept = wl.keep_previous_success(entries, previous)
        summary.entries = len(entries)
        _write(book, task, entries, preview)
        book.save()

        if not dry_run:
            try:
                execute(entries, task, book, ctx)
            except RunAborted as stop:
                summary.aborted = str(stop)
        for e in entries:
            summary.counts[e.status] = summary.counts.get(e.status, 0) + 1
        summary.path = str(book.path)
    finally:
        if own_ctx:
            ctx.close()
    print(summary)
    return summary


def execute(entries, task, book, ctx):
    todo = [e for e in entries if e.status in TODO_STATUSES and e.group]
    print(f"{len(entries)} entries, {len(todo)} to process in SAP")
    for e in todo:
        print(f"{e.key}: {task.step.name} ...")
        result = safe_run(task.step, e, ctx)
        e.status, e.message, e.updated_at = STATUS_TEXT[result.status], result.message, now()
        print(f"  -> {e.status} {e.message}")
        _write(book, task, entries)
        book.save()                             # after every entry; WorkbookLocked stops the run
        if ctx.sap_lost:
            raise RunAborted(f"stopped after {e.key}: SAP could not be reset ({ctx.sap_lost}); "
                             f"check SAP, then run again with --continue")
