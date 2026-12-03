"""The request workbook: read rows, write results in place, Plan + Run log sheets, save after every
request (same idea as ROUTING pipelines/workbook.py).

Result columns are the ones the old scripts wrote, so other tools keep working
(routing_main.py newbom reads STATUS + Created Alt BOM of the create file):
    STATUS      SUCCESS / SKIPPED / FAILED / PENDING (dry run)
    MESSAGE     what was done, or why not
    Updated At  when the row's result was written
openpyxl edits the file in place (other sheets, columns, formatting kept). Every save goes to a
temp copy first and replaces the file only when complete, so a crash can't corrupt it.
"""
import os
import time
from datetime import datetime
from pathlib import Path

from openpyxl import load_workbook

from change_bom.core.excel import clean_path
from change_bom.model.enums import Status
from change_bom.model.result import StepResult

PLAN_SHEET = "Plan"
LOG_SHEET = "Run log"
STATUS_COL, MESSAGE_COL, UPDATED_AT_COL = "STATUS", "MESSAGE", "Updated At"
RESULT_COLUMNS = (STATUS_COL, MESSAGE_COL, UPDATED_AT_COL)
PENDING = "PENDING"
# StepResult <-> STATUS cell
STATUS_TEXT = {Status.DONE: "SUCCESS", Status.SKIPPED: "SKIPPED", Status.FAILED: "FAILED"}
TEXT_STATUS = {v: k for k, v in STATUS_TEXT.items()}


def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


class WorkbookLocked(RuntimeError):
    """The file is open in Excel and the user chose to stop: no more SAP work may be done."""


class RequestWorkbook:
    def __init__(self, path, sheet=None, ask=True):
        self.path = Path(clean_path(path))
        self.ask = ask                                  # False: never prompt (tests / unattended)
        self.book = load_workbook(self.path)
        self.sheet = self.book[sheet] if sheet else self.book.worksheets[0]
        self.columns = {}
        for cell in self.sheet[1]:
            if cell.value is not None and str(cell.value).strip():
                self.columns.setdefault(str(cell.value).strip(), cell.column)

    # ---------------------------------------------------------------- read
    def rows(self):
        """[(sheet row number, {column: value})], fully empty rows left out."""
        result = []
        for number in range(2, self.sheet.max_row + 1):
            values = {name: self.sheet.cell(number, col).value for name, col in self.columns.items()}
            if any(v is not None and str(v).strip() for v in values.values()):
                result.append((number, values))
        return result

    def value(self, row_number, name):
        col = self.columns.get(name)
        value = self.sheet.cell(row_number, col).value if col else None
        return "" if value is None else str(value).strip()

    def previous_result(self, row_number):
        """StepResult from the STATUS / MESSAGE columns of a row; None if not run yet (blank / PENDING)."""
        status = TEXT_STATUS.get(self.value(row_number, STATUS_COL).upper())
        return None if status is None else StepResult(status, self.value(row_number, MESSAGE_COL))

    # ---------------------------------------------------------------- write
    def column(self, name):
        if name not in self.columns:
            col = self.sheet.max_column + 1
            self.sheet.cell(1, col, name)
            self.columns[name] = col
        return self.columns[name]

    def write(self, row_number, name, value):
        self.sheet.cell(row_number, self.column(name), value)

    def write_status(self, row_numbers, status_text, message, extra=None):
        stamp = now()
        for number in row_numbers:
            self.write(number, STATUS_COL, status_text)
            self.write(number, MESSAGE_COL, message)
            self.write(number, UPDATED_AT_COL, stamp)
            for name, value in (extra or {}).items():
                self.write(number, name, value)

    def write_result(self, row, result):
        self.write_status(row.excel_rows, STATUS_TEXT[result.status], result.message, row.output)

    def write_plan(self, states, invalid, step_names):
        """Plan sheet (replaced each run): what will happen to every request, before SAP."""
        if PLAN_SHEET in self.book.sheetnames:
            del self.book[PLAN_SHEET]
        sheet = self.book.create_sheet(PLAN_SHEET)
        sheet.append(["Excel rows", "Action", "BOM", "Changes", "Steps", "Already done", "Skip", "Warnings",
                      "Errors"])
        for row in states:
            r, p = row.request, row.plan
            changes = ", ".join(sorted(c.value for c in getattr(r, "changes", ()))) or \
                (f"{len(r.items)} items" if hasattr(r, "items") else "")
            sheet.append([_rows_text(r.excel_rows), r.action.value, r.key, changes, ", ".join(p.steps),
                          ", ".join(s for s in step_names if row.done(s)),
                          "; ".join(f"{k}: {v}" for k, v in p.skip.items()), "; ".join(p.warnings),
                          "; ".join(f"{k}: {v}" for k, v in p.errors.items())])
        for bad in invalid:
            sheet.append([_rows_text(bad.excel_rows), "", "", "", "", "", "", "", f"input: {bad.message}"])

    def log(self, row, step_name, result):
        sheet = self.book[LOG_SHEET] if LOG_SHEET in self.book.sheetnames else self._new_log()
        sheet.append([now(), _rows_text(row.excel_rows), row.request.key, step_name,
                      STATUS_TEXT[result.status], result.message])

    def _new_log(self):
        sheet = self.book.create_sheet(LOG_SHEET)
        sheet.append(["Time", "Excel rows", "BOM", "Step", "Status", "Message"])
        return sheet

    def replace_sheet(self, name, df):
        """Sheet `name` (replaced, same position) with the DataFrame; the request sheet is never touched."""
        index = None
        if name in self.book.sheetnames:
            index = self.book.sheetnames.index(name)
            del self.book[name]
        sheet = self.book.create_sheet(name, index)
        sheet.append(list(df.columns))
        for values in df.itertuples(index=False):
            sheet.append([None if isinstance(v, float) and v != v else v for v in values])   # NaN -> blank

    def has_sheet(self, name):
        return name in self.book.sheetnames

    # ---------------------------------------------------------------- save
    def save(self):
        """Temp copy + replace; while the file is open in Excel: [s] save+close it / [r] retry / [q]
        stop (-> WorkbookLocked). # from SAP_automation/change_bom/workbook.py:_save_or_ask"""
        while True:
            try:
                self._write()
                return self.path
            except PermissionError:
                if not (self.ask and ask_when_locked(self.path)):
                    raise WorkbookLocked(f"Cannot save {self.path} - close it in Excel. The run stopped "
                                         f"so no SAP work is left unrecorded.")

    def _write(self):
        temp = self.path.with_name(self.path.stem + "_temp" + self.path.suffix)
        try:
            self.book.save(temp)
            os.replace(temp, self.path)
        finally:
            if temp.exists():
                try:
                    temp.unlink()
                except OSError:
                    pass


def _rows_text(rows):
    rows = sorted(rows)
    if not rows:
        return ""
    return str(rows[0]) if len(rows) == 1 else f"{rows[0]}-{rows[-1]}"


# ---------------------------------------------------------------- file open in Excel
def close_in_excel(path, attempts=3):
    """Saves (your edits) + closes `path` in the running Excel. True if it was found and closed.
    # from SAP_automation/change_bom/workbook.py:close_in_excel"""
    import pythoncom
    import win32com.client
    name = os.path.basename(path)
    target = os.path.normcase(os.path.abspath(path))
    try:
        excel = win32com.client.GetActiveObject("Excel.Application")
    except pythoncom.com_error:
        print(f"Excel is not running here, so {name} is locked by something else (another user / OneDrive).")
        return False
    for attempt in range(1, attempts + 1):
        try:
            for wb in excel.Workbooks:
                full = wb.FullName
                if os.path.normcase(full) == target or os.path.basename(full).lower() == name.lower():
                    wb.Save()
                    wb.Close(SaveChanges=False)
                    print(f"Saved your changes and closed {name} in Excel.")
                    return True
            print(f"{name} is not open in this Excel (maybe another user / OneDrive / a second Excel).")
            return False
        except pythoncom.com_error as e:
            print(f"Excel did not respond (attempt {attempt}/{attempts}): "
                  f"leave cell edit mode (press Enter or Esc in Excel). {e}")
            time.sleep(3)
    return False


def ask_when_locked(path):
    """The file is open/locked. True = try the save again, False = stop."""
    while True:
        print(f"\n{os.path.basename(path)} is open in Excel, results can't be saved.")
        try:
            choice = input("  [s] save your edits + close it in Excel and continue\n"
                           "  [r] I closed it myself, retry\n"
                           "  [q] stop the run\n  > ").strip().lower()
        except EOFError:                # no keyboard (unattended run) -> stop
            choice = "q"
        if choice == "s":
            close_in_excel(path)
            return True
        if choice == "r":
            return True
        if choice == "q":
            return False
