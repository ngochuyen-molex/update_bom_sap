from config import BOM_USAGE, PLANT
# Cleaning helpers live in utils.py; imported here so `from bom import *` keeps working
from utils import clean_component, clean_item, clean_number, clean_text, numbers_equal

# SAP Bom item table
BOM_TABLE_ID = (
    "wnd[0]/usr/tabsTS_ITOV/tabpTCMA/"
    "ssub/2/3/tblSAPLCSDITCMAT")

# ============================================================
# BASIC HELPERS / UTILITY
# ============================================================

def set_text(session, element_id, value):
    session.findById(element_id).text = str(value)

def press_enter(session):
    session.findById("wnd[0]").sendVKey(0)
# ============================================================
# NAVIGATION
# ============================================================
def open_cs02(session):
    session.findById("wnd[0]/tbar[0]/okcd").text = "/NCS02"
    press_enter(session)

def open_bom(
    session,
    material,
    alt_bom,
    bom_usage=BOM_USAGE,
    plant=PLANT,
    component=None,
    item=None,
):
    print(f"Material={clean_component(material)}, "
        f"Alt BOM={clean_component(alt_bom)}", 
        f"Component={component}",
        f"Item={clean_item(item)}")
    set_text(session, "wnd[0]/usr/ctxt[0]", clean_component(material))
    set_text(session, "wnd[0]/usr/ctxt[1]", plant)
    set_text(session, "wnd[0]/usr/ctxt[2]", bom_usage)
    set_text(session, "wnd[0]/usr/txt[3]", clean_component(alt_bom))

    press_enter(session)

def get_bom_item_table(session):
    return session.findById(BOM_TABLE_ID)

def scroll_bom_table(session, position):
    # SAP re-renders the table after scrolling, so old table/scrollbar
    # references become invalid. Always re-fetch them.
    # See docs/change_bom_rate.md, section 2.
    get_bom_item_table(session).VerticalScrollbar.Position = position
    return int(get_bom_item_table(session).VerticalScrollbar.Position)

def open_bom_header(session):
    session.findById("wnd[0]/tbar[1]/btn[6]").press()

# ============================================================
# ITEM DETAIL (component scrap) + ADD LINE
# ============================================================
ITEM_DETAIL_ID = "wnd[0]/usr/tabsTS_ITEM"                                 # item detail screen
ITEM_SCRAP_ID = "wnd[0]/usr/tabsTS_ITEM/tabpPHPT/ssub/2/3/txt[7]"         # Basic data: Component scrap (%)
DESCRIPTION_COL = "txt[3,{row}]"                                          # component description in the item list
SCRAP_BEFORE_COL = "Component Scrap before"
SCRAP_AFTER_COL = "Component Scrap after"

def format_number(value):
    # 0.6 -> "0.6", 2.0 -> "2" (scrap is never negative)
    number = clean_number(value) or 0.0
    return f"{number:.3f}".rstrip("0").rstrip(".")

def open_item_detail(session, row_idx):
    # Click the component description of the row, then F2 (choose = double-click).
    # Not recorded yet: if this does not open the item detail, the row FAILS before Save.
    session.findById(f"{BOM_TABLE_ID}/{DESCRIPTION_COL.format(row=row_idx)}").setFocus()
    session.findById("wnd[0]").sendVKey(2)
    if session.findById(ITEM_DETAIL_ID, False) is None:
        raise RuntimeError(f"Item detail not opened for row {row_idx}. "
                           f"SAP status: '{get_component_status_bar_text(session)}'")

def get_item_scrap(session):
    return clean_number(session.findById(ITEM_SCRAP_ID).text) or 0.0     # blank = 0

def update_item_scrap(session, scrap):
    session.findById(ITEM_SCRAP_ID).text = format_number(scrap)
    press_enter(session)

def back_to_item_list(session):
    # Back (F3) from the item detail to the item list. Not recorded yet: checked below.
    session.findById("wnd[0]").sendVKey(3)
    if session.findById(BOM_TABLE_ID, False) is None:
        raise RuntimeError("Did not get back to the item list after the item detail. "
                           f"SAP status: '{get_component_status_bar_text(session)}'")

def first_empty_row(session):
    # Visible row index of the first line without component (scrolls to the end of the table)
    table = get_bom_item_table(session)
    total_rows, visible_rows = int(table.RowCount), int(table.VisibleRowCount)
    first_row = scroll_bom_table(session, max(0, total_rows - visible_rows))
    for row_idx in range(min(visible_rows, total_rows - first_row)):
        if get_component(session, row_idx) == "":
            return row_idx
    raise RuntimeError("No empty line in the item table to add a component")

def component_in_bom(session, component):
    # True if the component is already on a line of the open BOM (scroll-safe search)
    try:
        find_component_row(session, component)
        return True
    except ValueError as e:
        return "matches multiple" in str(e)
# ============================================================
# READ CURRENT SAP VALUES
# ============================================================

def get_item(session, row_idx):
    return session.findById(
        f"{BOM_TABLE_ID}/txt[0,{row_idx}]").text.strip()

def get_component(session, row_idx):
    return session.findById(
        f"{BOM_TABLE_ID}/ctxt[2,{row_idx}]").text.strip()

def get_quantity(session, row_idx):
    value = session.findById(
        f"{BOM_TABLE_ID}/txt[4,{row_idx}]").text
    return clean_number(value)

# to get status bar of material number (component one)
# underneath the SAP window, use this function
def get_component_status_bar_text(session):
    return session.findById("wnd[0]/sbar/pane[0]").text.strip()

# ============================================================
# FIND ROW
# ============================================================

def find_item_row(session, target_item):
    # Returns a visible row index. See docs/change_bom_rate.md, sections 2-3.
    # TODO-1 (TODO.md): search current screen first, scroll only if not found.
    table = get_bom_item_table(session)

    target_item = clean_item(target_item)
    if not target_item:
        raise ValueError("Item number is blank.")

    total_rows = int(table.RowCount)
    visible_rows = int(table.VisibleRowCount)
    if visible_rows <= 0:
        raise ValueError("SAP BOM table has no visible rows to search.")

    last_start = max(0, total_rows - visible_rows)
    page_starts = list(range(0, last_start + 1, visible_rows))
    if not page_starts or page_starts[-1] != last_start:
        page_starts.append(last_start)

    scanned_rows = set()
    for requested_start in page_starts:
        first_row = scroll_bom_table(session, requested_start)
        page_row_count = min(visible_rows, total_rows - first_row)

        for visible_idx in range(page_row_count):
            absolute_idx = first_row + visible_idx
            if absolute_idx in scanned_rows:
                continue
            scanned_rows.add(absolute_idx)

            current_item = clean_item(get_item(session, visible_idx))
            if current_item == target_item:
                return visible_idx

    raise ValueError(f"Item {target_item} not found in BOM table.")

def find_component_row(session, target_component):
    # Used when Excel Item is blank. Fails on duplicates on purpose.
    # See docs/change_bom_rate.md, sections 1-3.
    # TODO-1 (TODO.md): search current screen first, scroll only if not found.
    table = get_bom_item_table(session)
    target_component = clean_component(target_component)
    if not target_component:
        raise ValueError("Component before is blank.")

    total_rows = int(table.RowCount)
    visible_rows = int(table.VisibleRowCount)
    if visible_rows <= 0:
        raise ValueError("SAP BOM table has no visible rows to search.")

    last_start = max(0, total_rows - visible_rows)
    page_starts = list(range(0, last_start + 1, visible_rows))
    if not page_starts or page_starts[-1] != last_start:
        page_starts.append(last_start)

    scanned_rows = set()
    matching_rows = []
    for requested_start in page_starts:
        first_row = scroll_bom_table(session, requested_start)
        page_row_count = min(visible_rows, total_rows - first_row)

        for visible_idx in range(page_row_count):
            absolute_idx = first_row + visible_idx
            if absolute_idx in scanned_rows:
                continue
            scanned_rows.add(absolute_idx)

            current_component = clean_component(
                get_component(session, visible_idx)
            )
            if current_component == target_component:
                matching_rows.append((absolute_idx, first_row))

    if not matching_rows:
        raise ValueError(
            f"Component {target_component} not found in BOM table."
        )
    if len(matching_rows) > 1:
        raise ValueError(
            f"Component {target_component} matches multiple BOM rows: "
            f"{matching_rows}."
        )

    # Scroll back to the matched page and convert absolute row -> visible row.
    # See docs/change_bom_rate.md, section 3.
    absolute_row, page_start = matching_rows[0]
    visible_row = absolute_row - scroll_bom_table(session, page_start)
    if not 0 <= visible_row < visible_rows:
        raise ValueError(
            f"Found component {target_component} at SAP row {absolute_row}, "
            "but could not restore that row into the visible table."
        )

    actual_component = get_component(session, visible_row)
    if clean_component(actual_component) != target_component:
        raise ValueError(
            f"Found component {target_component} at SAP row {absolute_row}, "
            f"but after restoring the table SAP row {visible_row} contains "
            f"{actual_component!r}. No update was made."
        )

    return visible_row

def is_blank_row(row):
    return (
        clean_text(row["Parent Material"]) == ""
        and clean_text(row["Alternative BOM"]) == ""
        and clean_text(row.get("Item")) == ""
    )
# ============================================================
# VALIDATION BEFORE UPDATE
# ============================================================

def what_changed(excel_row):
    # {"component", "qty", "scrap"}: what differs between the before and after columns.
    # Scrap blank = 0. Missing scrap columns (older files) -> scrap is not compared.
    changes = set()
    if clean_component(excel_row["Component before"]) != clean_component(excel_row["Component after"]):
        changes.add("component")
    if not numbers_equal(excel_row["BOM rate before"], excel_row["BOM rate after"]):
        changes.add("qty")
    if SCRAP_BEFORE_COL in excel_row.index and SCRAP_AFTER_COL in excel_row.index:
        if not numbers_equal(clean_number(excel_row[SCRAP_BEFORE_COL]) or 0,
                             clean_number(excel_row[SCRAP_AFTER_COL]) or 0, 3):
            changes.add("scrap")
    return changes

def has_changes(excel_row):
    return bool(what_changed(excel_row))

def validate_excel_row_has_required_data(excel_row):
    required_columns = [
        "Parent Material",
        "Alternative BOM",
        "Item",
        "Component before",
        "Component after",
        "BOM rate before",
        "BOM rate after",
    ]

    for col in required_columns:
        if col not in excel_row.index:
            raise ValueError(f"Missing Excel column: {col}")

    if clean_text(excel_row["Parent Material"]) == "":
        raise ValueError("Parent Material is blank.")

    if clean_text(excel_row["Alternative BOM"]) == "":
        raise ValueError("Alternative BOM is blank.")

    if clean_text(excel_row["Item"]) == "":
        raise ValueError("Item is blank.")

def check_current_bom_status(session, row_idx, excel_row):
    current_component = get_component(session, row_idx)
    current_qty = get_quantity(session, row_idx)

    expected_component = clean_component(
        excel_row["Component before"])

    expected_qty = clean_number(
        excel_row["BOM rate before"])

    if clean_component(current_component) != expected_component:
        raise ValueError(
            f"Component mismatch. "
            f"SAP={current_component}, "
            f"Excel before={expected_component}")

    # if not numbers_equal(current_qty, expected_qty):
    #     raise ValueError(
    #         f"Quantity mismatch. "
    #         f"SAP={current_qty}, "
    #         f"Excel before={expected_qty}")

# ============================================================
# UPDATE
# ============================================================

def update_component(session, row_idx, component_after):
    session.findById(
        f"{BOM_TABLE_ID}/ctxt[2,{row_idx}]").text = clean_component(component_after)

def update_quantity(session, row_idx, qty_after):
    session.findById(
        f"{BOM_TABLE_ID}/txt[4,{row_idx}]").text = clean_number(qty_after)

def save_bom(session):
    # Standard SAP Save button is usually btn[11].
    session.findById("wnd[0]/tbar[0]/btn[11]").press()

def update_base_quantity(session,base_qty):
    session.findById("wnd[0]/usr/tabsTS_HEAD/tabpKHPT/ssub/2/3/txt[2]").text = clean_number(base_qty)
    press_enter