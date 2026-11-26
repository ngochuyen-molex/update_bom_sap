"""Create production versions in MM02 (MRP 4 -> production versions).

Usage:
    python production_version.py [check] [slow]      phase 3: routing list from sheet "Routing Result"
    python production_version.py continue [slow]     carry on with "Prod Version Result" (retry works too)
    python production_version.py fresh               rebuild from "Routing Result", keeps SUCCESS rows
    python production_version.py materials "<file.xlsx>" [check|continue|fresh] [slow]
                                                     every active routing x active alt BOM of the
                                                     materials in the file (Snowflake), results in
                                                     sheet "Prod Version Result" of that file
    python production_version.py columns <material> [slow]   read-only: show the version list columns
    python production_version.py test [slow]         one hard-coded version, no Excel

Duplicate check: before creating, the existing versions of the material are read in MM02; a
version with the same group + GrC + alt BOM is SKIPPED "Production version exists (0003)" without
saving. Deleted / trial routings are SKIPPED. A production version that is SUCCESS is never
created again. Text = routing description + " B" + alt BOM (max 40 characters).
"""
import sys
import os
from dataclasses import dataclass
from datetime import date
import re
from connect import get_session, slow_from_args, SAPConnectionError
from bom import set_text, press_enter
from models import ProductionVersion
from routing import get_cell_text, get_status_text, is_trial, clean_counter
from utils import clean_component
from workbook import (CHAIN_FILE, ROUTING_SHEET, PROD_VERSION_SHEET, CONTINUE_STATUSES,
                      has_sheet, read_sheet, save_sheet, now, cell)

RESULT_COLUMNS = ["Material", "Group", "GrC", "Description", "Alt BOM", "Version Text",
                  "New Version", "STATUS", "MESSAGE", "Updated At"]

# Production version list popup (MM02 -> MRP 4 -> production versions)
VERSION_TABLE_ID = "wnd[1]/usr/tblSAPLMDIAT_MKAL_NEW"
MAX_REAL_VERSION = 5000     # ignore special versions like 9998 / 9999

VALID_TO = "9999/12/31"
DATE_FORMAT = "%Y/%m/%d"    # same as the recording, e.g. 2026/11/03
MAX_TEXT_LENGTH = 40        # production version text field length

def version_text(description, alt_bom, material=""):
    # Production version text = routing description + " B" + alt BOM, e.g. "MF50-08 - ... B2".
    # Longer than 40 -> remove " - <material>" once, e.g.
    #   "MF15-13 - 5019400308 - L501940E 03 #03" -> "MF15-13 - L501940E 03 #03"
    # Still too long -> error, nothing is changed in SAP.
    description = description.strip()
    text = f"{description} B{alt_bom}"
    if len(text) > MAX_TEXT_LENGTH and material and material in description:
        short = re.sub(rf"\s*-\s*{re.escape(material)}", "", description, count=1).strip()
        text = f"{short} B{alt_bom}"
    if len(text) > MAX_TEXT_LENGTH:
        raise ValueError(f"Description longer than {MAX_TEXT_LENGTH} ({len(text)}): '{text}'")
    return text

# ============================================================
# NAVIGATION (MM02)
# ============================================================
def open_mm02(session):
    session.findById("wnd[0]/tbar[0]/okcd").text = "/NMM02"
    press_enter(session)
    session.findById("wnd[0]").maximize()

def open_production_versions(session, material):
    print(f"MM02 material={clean_component(material)}")
    set_text(session, "wnd[0]/usr/ctxt[0]", clean_component(material))
    press_enter(session)
    # Recording: Enter on two popups (select views, then org levels - plant defaults to 1901)
    for step in ("select views", "org levels"):
        popup = session.findById("wnd[1]", False)
        if popup is None:
            raise RuntimeError(f"Expected popup '{step}' not shown. SAP status: '{get_status_text(session)}'")
        popup.sendVKey(0)
    session.findById("wnd[0]/usr/sub/6/btn").press()
    if session.findById(VERSION_TABLE_ID, False) is None:
        raise RuntimeError(f"Production version list not shown. SAP status: '{get_status_text(session)}'")

# ============================================================
# VERSION LIST
# ============================================================
# Columns are found by their screen field name (cell.Name, e.g. "MKAL-PLNNR"), not by a fixed
# number: only the version column (0) was known from the recording. Check them with
#   python production_version.py columns <material>
VERSION_FIELDS = {"VERID": "version", "PLNNR": "group", "ALNAL": "counter", "STLAL": "alt_bom"}
OPTIONAL_FIELDS = {"MKSP": "locked", "BDATU": "valid_to"}   # only used in the message


@dataclass
class ExistingVersion:
    version: str                # "0003"
    group: str                  # "M0119621"
    counter: str                # GrC without leading zeros, "" -> "0"
    alt_bom: str                # alt BOM without leading zeros, "" -> "0"
    locked: str = ""
    valid_to: str = ""

    @property
    def note(self):
        notes = []
        if self.locked:
            notes.append("locked")
        if self.valid_to and _expired(self.valid_to):
            notes.append(f"valid to {self.valid_to}")
        return f" ({', '.join(notes)})" if notes else ""


def _expired(valid_to):
    digits = re.sub(r"\D", "", valid_to)              # "2026/11/03" / "03.11.2026" -> digits
    if len(digits) != 8:
        return False
    if valid_to[:4].isdigit():                        # yyyy first
        y, m, d = digits[:4], digits[4:6], digits[6:]
    else:                                             # dd.mm.yyyy
        d, m, y = digits[:2], digits[2:4], digits[4:]
    try:
        return date(int(y), int(m), int(d)) < date.today()
    except ValueError:
        return False


def _cell_name(session, table, col):
    # Screen field name of row 0 in this column, e.g. "MKAL-PLNNR" ("" if unknown)
    try:
        return str(table.GetCell(0, col).Name)
    except Exception:
        pass
    for kind in ("ctxt", "txt", "chk", "cmb"):       # empty list: find the cell by id instead
        cell = session.findById(f"{VERSION_TABLE_ID}/{kind}[{col},0]", False)
        if cell is not None:
            return str(cell.Name)
    return ""


def column_fields(session):
    # [(column index, field name, title)] of the version list
    table = session.findById(VERSION_TABLE_ID)
    result = []
    for col in range(int(table.Columns.Count)):
        name = _cell_name(session, table, col)
        try:
            title = str(table.Columns.ElementAt(col).Title)
        except Exception:
            title = ""
        result.append((col, name, title))
    return result


def version_columns(session):
    # {"version": 0, "group": 7, ...} - raises if a needed column is not found, so that
    # nothing is created when the duplicate check can't run
    found = {}
    for col, name, _ in column_fields(session):
        field = name.split("-")[-1].upper()
        key = VERSION_FIELDS.get(field) or OPTIONAL_FIELDS.get(field)
        if key and key not in found:
            found[key] = col
    missing = [k for k in VERSION_FIELDS.values() if k not in found]
    if missing:
        names = ", ".join(n for _, n, _ in column_fields(session))
        raise RuntimeError(f"Cannot read existing versions: columns {missing} not found "
                           f"(fields: {names}). Nothing created - run 'columns <material>'")
    return found


def read_versions(session):
    # All versions in the list with their routing + alt BOM (scrolls if longer than the screen),
    # stops at the first blank row
    cols = version_columns(session)
    table = session.findById(VERSION_TABLE_ID)
    total_rows = int(table.RowCount)
    visible_rows = int(table.VisibleRowCount)
    versions = []

    def read(col_key, row_idx):
        col = cols.get(col_key)
        return "" if col is None else get_cell_text(session, VERSION_TABLE_ID, col, row_idx)

    position = 0
    while position < total_rows:
        session.findById(VERSION_TABLE_ID).VerticalScrollbar.Position = position
        first_row = int(session.findById(VERSION_TABLE_ID).VerticalScrollbar.Position)

        for row_idx in range(min(visible_rows, total_rows - first_row)):
            version = read("version", row_idx)
            if version == "":
                return versions
            versions.append(ExistingVersion(
                version=version, group=read("group", row_idx).strip(),
                counter=clean_counter(read("counter", row_idx)),
                alt_bom=clean_counter(read("alt_bom", row_idx)),
                locked=read("locked", row_idx), valid_to=read("valid_to", row_idx)))

        if first_row + visible_rows >= total_rows:
            break
        position = first_row + visible_rows
    return versions


def find_existing(existing, pv):
    # Duplicate = same group + GrC + alt BOM (locked / expired versions count too)
    key = (pv.group.strip(), clean_counter(pv.counter), clean_counter(pv.alt_bom))
    for v in existing:
        if (v.group, v.counter, v.alt_bom) == key:
            return v
    return None


def next_version(versions):
    # Max of the real versions (< 5000) + 1, 4 digits. No versions yet -> "0001"
    numbers = [int(v.version) for v in versions if v.version.isdigit() and int(v.version) < MAX_REAL_VERSION]
    return f"{max(numbers, default=0) + 1:04d}"


def close_version_list(session):
    # Leave the list without changing anything (F12 = cancel), then back to the MM02 start screen
    for _ in range(2):
        popup = session.findById("wnd[1]", False)
        if popup is None:
            break
        popup.sendVKey(12)
    open_mm02(session)

# ============================================================
# NEW VERSION DETAILS (wnd[2])
# ============================================================
def enter_new_version(session, pv: ProductionVersion):
    session.findById("wnd[1]/tbar[0]/btn[7]").press()     # New details
    if session.findById("wnd[2]", False) is None:
        raise RuntimeError(f"New details popup not shown. SAP status: '{get_status_text(session)}'")

    today = date.today().strftime(DATE_FORMAT)
    print(f"New version {pv.version}: '{pv.text}', {today} - {VALID_TO}, "
          f"routing {pv.group}/{pv.counter}, alt BOM {pv.alt_bom}, usage {pv.bom_usage}")

    set_text(session, "wnd[2]/usr/ctxt[0]", pv.version)
    set_text(session, "wnd[2]/usr/txt[0]", pv.text)
    set_text(session, "wnd[2]/usr/ctxt[1]", today)
    set_text(session, "wnd[2]/usr/ctxt[2]", VALID_TO)
    session.findById("wnd[2]/usr/cmb[1]").key = "N"
    set_text(session, "wnd[2]/usr/ctxt[3]", pv.group)
    set_text(session, "wnd[2]/usr/txt[4]", pv.counter)
    set_text(session, "wnd[2]/usr/ctxt[6]", pv.alt_bom)
    set_text(session, "wnd[2]/usr/ctxt[7]", pv.bom_usage)

    session.findById("wnd[2]/usr/btn").press()            # Check (validates group / GrC)

    warning = ""
    if session.findById("wnd[3]", False) is not None:
        # Warning popup: group / group counter not valid -> log it and close the popup
        warning = read_popup_text(session, "wnd[3]") or "Check warning (no text)"
        print(f"WARNING: {warning}")
        session.findById("wnd[3]/tbar[0]/btn[0]").press()

    session.findById("wnd[2]/tbar[0]/btn[12]").press()    # red cross to exit after checking pop up
    session.findById("wnd[2]/tbar[0]/btn[0]").press()     # continue
    session.findById("wnd[1]/tbar[0]/btn[0]").press()
    print(f"Version entered. SAP status: '{get_status_text(session)}'")
    return warning

def save_material(session):
    # Same Save button as BOM / routing
    session.findById("wnd[0]/tbar[0]/btn[11]").press()
    if session.findById("wnd[1]", False) is not None:
        # Unknown popup after Save: stop this routing and show its text
        raise RuntimeError(f"Popup after Save: {read_popup_text(session, 'wnd[1]')}")
    return get_status_text(session)

def read_popup_text(session, window):
    # Joins all visible texts of a popup (title + labels / message lines)
    texts = []
    popup = session.findById(window)
    if popup.Text.strip():
        texts.append(popup.Text.strip())
    for element in session.findById(f"{window}/usr").Children:
        text = getattr(element, "Text", "").strip()
        if text:
            texts.append(text)
    return " | ".join(texts)

# ============================================================
# MAIN FLOW: one routing = one new production version
# ============================================================
def process_production_version(session, pv: ProductionVersion):
    print("-" * 60)
    print(f"Production version for {pv.key}: {pv.description}")
    if is_trial(pv.description):
        pv.status, pv.message = "SKIPPED", "Trial routing, no production version"
        return
    pv.text = version_text(pv.description, pv.alt_bom, pv.material)
    open_production_versions(session, pv.material)

    existing = read_versions(session)
    print("Existing versions: " + (", ".join(
        f"{v.version} {v.group}/{v.counter} alt {v.alt_bom}{v.note}" for v in existing) or "none"))
    match = find_existing(existing, pv)
    if match:
        # Same group + GrC + alt BOM already there: leave without Save
        close_version_list(session)
        pv.version = match.version
        pv.status, pv.message = "SKIPPED", f"Production version exists ({match.version}){match.note}"
        print(f"Skipped: {pv.message}")
        return

    pv.version = next_version(existing)
    print(f"New version {pv.version}")

    warning = enter_new_version(session, pv)
    status_text = save_material(session)
    pv.status = "SUCCESS"
    pv.message = f"Version {pv.version} saved. {status_text}"
    if warning:
        pv.message += f". Check warning: {warning}"
    print(f"Saved: {pv.message}")


def build_worklist(path):
    """Production versions from the "Routing Result" sheet (phase 2) - no Snowflake.

    One production version per routing x new alt BOM. Rows that were not assigned in
    phase 2 are not created yet: deleted / trial routings are SKIPPED with the same reason,
    routings still PENDING / FAILED in phase 2 are SKIPPED "Waiting for ..." and picked up
    by "fresh" after phase 2 is done.
    (Future standalone production-version task: get the routing list from Snowflake with
    routing_sf.load_routings() instead - see docs/routing.md.)
    """
    if not has_sheet(path, ROUTING_SHEET):
        raise ValueError(f"Sheet '{ROUTING_SHEET}' not found in {path}: run routing_main.py first")
    versions = []
    for _, row in read_sheet(path, ROUTING_SHEET).iterrows():
        pv = ProductionVersion(
            material=cell(row, "Material"), group=cell(row, "Group"), counter=cell(row, "GrC"),
            description=cell(row, "Description"), alt_bom=cell(row, "Alt BOM"))
        routing_status, routing_message = cell(row, "STATUS"), cell(row, "MESSAGE")
        if not pv.group:
            pv.status, pv.message = "SKIPPED", routing_message or "No routing"
        elif routing_message.startswith("Deleted routing"):
            pv.status, pv.message = "SKIPPED", "Deleted routing"
        elif is_trial(pv.description):
            pv.status, pv.message = "SKIPPED", "Trial routing, no production version"
        elif routing_status == "SUCCESS" or routing_message.startswith("No unassigned components on screen"):
            pv.status, pv.message = "PENDING", ""
        else:
            pv.status, pv.message = "SKIPPED", f"Waiting for routing assignment (STATUS {routing_status})"
        versions.append(pv)
    return versions


def build_materials_worklist(path):
    """Production versions for every active routing x active alt BOM of the materials in the
    first sheet (column "Material") of `path` - from Snowflake, same rules as pv_report.py.

    Snowflake pre-check: a version that is already in MKAL (same group + GrC + alt BOM) is
    SKIPPED here. Snowflake lags SAP ~20 min, so the SAP check in process_production_version
    still runs before every create.
    """
    from pv_report import read_materials, load, build      # here: pv_report imports this module
    materials = read_materials(path)
    print(f"{len(materials)} materials from the first sheet of {path}")
    plan = build(materials, *load(materials))[0]
    versions = []
    for _, row in plan.fillna("").iterrows():
        pv = ProductionVersion(material=row["Material"], group=row["Group"], counter=row["GrC"],
                               description=row["Description"], alt_bom=row["Alt BOM"])
        action = row["Action"]
        if action == "TO CREATE":
            pv.status, pv.text = "PENDING", row["Planned Text"]
        elif action.startswith("EXISTS"):
            pv.version = row["Existing Version"]
            pv.status, pv.message = "SKIPPED", f"Production version exists (Snowflake, {pv.version})"
        else:
            pv.status, pv.message = "SKIPPED", action.removeprefix("SKIP ").strip()
        versions.append(pv)
    return versions


def versions_from_result(df):
    # Continue: rebuild from the "Prod Version Result" sheet (no Snowflake, no Routing Result)
    versions, updated_at = [], []
    for _, row in df.iterrows():
        pv = ProductionVersion(
            material=cell(row, "Material"), group=cell(row, "Group"), counter=cell(row, "GrC"),
            description=cell(row, "Description"), alt_bom=cell(row, "Alt BOM"))
        pv.text, pv.version = cell(row, "Version Text"), cell(row, "New Version")
        pv.status, pv.message = cell(row, "STATUS"), cell(row, "MESSAGE")
        versions.append(pv)
        updated_at.append(cell(row, "Updated At"))
    return versions, updated_at


def keep_previous_success(versions, path):
    # "fresh": versions that were SUCCESS stay SUCCESS - never create a production version twice
    if not has_sheet(path, PROD_VERSION_SHEET):
        return [None] * len(versions)
    old, old_stamps = versions_from_result(read_sheet(path, PROD_VERSION_SHEET))
    done = {(p.material, p.group, p.counter, p.alt_bom): (p, old_stamps[i])
            for i, p in enumerate(old) if p.status == "SUCCESS"}
    stamps = []
    for pv in versions:
        prev = done.get((pv.material, pv.group, pv.counter, pv.alt_bom))
        if prev:
            pv.status, pv.message, pv.text, pv.version = "SUCCESS", prev[0].message, prev[0].text, prev[0].version
            stamps.append(prev[1])
        else:
            stamps.append(None)
    return stamps


def result_row(pv, updated_at=None):
    return {
        "Material": pv.material, "Group": pv.group, "GrC": pv.counter,
        "Description": pv.description, "Alt BOM": pv.alt_bom, "Version Text": pv.text,
        "New Version": pv.version, "STATUS": pv.status, "MESSAGE": pv.message,
        "Updated At": updated_at or now(),
    }


def run(session, path, versions, updated_at):
    rows = [result_row(pv, updated_at[i]) for i, pv in enumerate(versions)]
    todo = [i for i, pv in enumerate(versions) if pv.status in CONTINUE_STATUSES and pv.group]
    print(f"{len(versions)} rows, {len(todo)} production versions to create")
    if not save_sheet(path, PROD_VERSION_SHEET, rows, RESULT_COLUMNS):
        return
    if not todo:
        return
    saved = True
    try:
        open_mm02(session)
        for i in todo:
            pv = versions[i]
            try:
                process_production_version(session, pv)
            except Exception as e:
                pv.status, pv.message = "FAILED", str(e)
                try:
                    open_mm02(session)      # start the next row from a clean MM02 screen
                except Exception:
                    pass
            print(f"{pv.key}: {pv.status} {pv.message}")
            rows[i] = result_row(pv)
            saved = save_sheet(path, PROD_VERSION_SHEET, rows, RESULT_COLUMNS)    # after every version
            if not saved:
                # never create more versions than are recorded: next run would create them twice
                print(f"STOPPED. The result of {pv.key} is NOT in Excel: it was {pv.status} "
                      f"(version {pv.version}) - set its row by hand before the next run.")
                break
    finally:
        if saved and save_sheet(path, PROD_VERSION_SHEET, rows, RESULT_COLUMNS):
            print(f"Result saved to sheet '{PROD_VERSION_SHEET}' of {path}")


def source_from_args(args):
    # (file, work list builder, name of the source, command prefix for hints)
    if "materials" in args:
        i = args.index("materials")
        if i + 1 >= len(args):
            raise ValueError('Give the file: python production_version.py materials "<file.xlsx>"')
        path = args[i + 1]
        return path, build_materials_worklist, "Snowflake (materials of the first sheet)", f'materials "{path}" '
    return CHAIN_FILE, build_worklist, f"'{ROUTING_SHEET}'", ""


def main():
    args = sys.argv[1:]
    try:
        path, builder, source, prefix = source_from_args(args)
    except ValueError as e:
        print(e)
        return
    if not os.path.exists(path):
        print(f"File not found: {path}")
        return
    print(f"Production version, file: {path}")
    try:
        if "continue" in args or "retry" in args:
            versions, updated_at = versions_from_result(read_sheet(path, PROD_VERSION_SHEET))
            todo = sum(pv.status in CONTINUE_STATUSES and bool(pv.group) for pv in versions)
            print(f"Loaded {len(versions)} rows from sheet '{PROD_VERSION_SHEET}', {todo} PENDING / FAILED")
            if todo == 0:
                print("Nothing to do.")
                return
            run(get_session(slow=slow_from_args()), path, versions, updated_at)
            return

        if has_sheet(path, PROD_VERSION_SHEET) and "fresh" not in args:
            print(f"Sheet '{PROD_VERSION_SHEET}' already exists in {path}.\n"
                  f"  To carry on with it:  python production_version.py {prefix}continue\n"
                  f"  To rebuild the list:  python production_version.py {prefix}fresh  "
                  f"(from {source}, keeps SUCCESS rows)")
            return

        versions = builder(path)
        updated_at = keep_previous_success(versions, path)
        counts = {s: sum(pv.status == s for pv in versions) for s in ("PENDING", "SUCCESS", "SKIPPED", "FAILED")}
        print(f"{len(versions)} rows from {source}: {counts}")
        if "check" in args:
            save_sheet(path, PROD_VERSION_SHEET,
                       [result_row(pv, updated_at[i]) for i, pv in enumerate(versions)], RESULT_COLUMNS)
            print(f"Written to sheet '{PROD_VERSION_SHEET}' of {path}")
            return
        if counts["PENDING"] == 0:
            save_sheet(path, PROD_VERSION_SHEET,
                       [result_row(pv, updated_at[i]) for i, pv in enumerate(versions)], RESULT_COLUMNS)
            print("Nothing to do.")
            return
        run(get_session(slow=slow_from_args()), path, versions, updated_at)

    except PermissionError:
        print(f"Cannot write {path}. Close it in Excel and run again.")
    except SAPConnectionError as e:
        print(f"SAP Connection Error: {e}")


def test():
    # python production_version.py test [slow] -> one hard-coded version, no Excel / Snowflake
    pv = ProductionVersion(material="5013301000", group="M501334", counter="5",
                           description="sample description", alt_bom="2", bom_usage="1")
    try:
        session = get_session(slow=slow_from_args())
        open_mm02(session)
        process_production_version(session, pv)
    except SAPConnectionError as e:
        print(f"SAP Connection Error: {e}")
        return
    except Exception as e:
        pv.status, pv.message = "FAILED", str(e)
    print(f"{pv.key}: {pv.status} {pv.message}")


def show_columns():
    # python production_version.py columns <material> [slow] -> read-only: print the version list
    # columns (field name, title) and the versions read with them. Never saves.
    args = [a for a in sys.argv[1:] if a not in ("columns", "slow")]
    if not args:
        print("Give a material: python production_version.py columns 2011962160")
        return
    try:
        session = get_session(slow=slow_from_args())
        open_mm02(session)
        open_production_versions(session, args[0])
        print(f"Columns of {VERSION_TABLE_ID}:")
        for col, name, title in column_fields(session):
            field = name.split("-")[-1].upper()
            use = VERSION_FIELDS.get(field) or OPTIONAL_FIELDS.get(field) or ""
            print(f"  {col:>2}  {name:<28} {title:<30} {use}")
        try:
            for v in read_versions(session):
                print(f"  version {v.version}  routing {v.group}/{v.counter}  alt BOM {v.alt_bom}{v.note}")
        except RuntimeError as e:
            print(f"  {e}")
        close_version_list(session)
    except SAPConnectionError as e:
        print(f"SAP Connection Error: {e}")


if __name__ == "__main__":
    if "test" in sys.argv:
        test()
    elif "columns" in sys.argv:
        show_columns()
    else:
        main()
