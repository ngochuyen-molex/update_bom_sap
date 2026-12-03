"""CA02 - change routing: open a routing by group + GrC, open the component allocation for an alt
BOM, select component rows and assign them to an operation, save.

Screen code from SAP_automation/change_bom/routing.py (docs/routing.md). No assignment rules here:
which rows go to which operation is decided in steps/assign.py.
"""
from change_bom.core.clean import clean_component
from change_bom.core.config import PLANT
from change_bom.sap import elements as el
from change_bom.sap import table
from change_bom.sap.screens.bom_common import save  # noqa: F401
from change_bom.sap.session import SapError


def clean_counter(value):
    """GrC / alt BOM: "022" / "22" / 22.0 -> "22", blank -> "0". # from routing.py:clean_counter"""
    return clean_component(value) or "0"


def open_routing(sap, material, plant=PLANT):
    """CA02 initial screen: material + plant -> group popup, header overview or the routing itself."""
    sap.start_transaction("CA02")
    sap.set_text(el.INIT_MATERIAL, clean_component(material))
    sap.set_text(el.INIT_PLANT, plant)
    sap.enter()
    sap.raise_on_error(f"CA02 {material}")


def has_group_popup(sap):
    return sap.exists(el.CA02_GROUP_POPUP)


def has_header_overview(sap):
    return sap.exists(el.CA02_HEADER_TABLE)


def select_group(sap, group):
    """Group popup: the group is only on its first row; double-click that row.
    # from routing.py:select_group"""
    row = table.find_row(sap, el.CA02_GROUP_POPUP, el.POPUP_GROUP_COL, group)
    if row is None:
        raise SapError(f"Group {group} not found in group popup")
    sap.double_click(f"{el.CA02_GROUP_POPUP}/txt[{el.POPUP_DESC_COL},{row}]", window=1)


def open_header_row(sap, counter):
    """Header overview: double-click the row of this GrC. Returns its description.
    # from routing.py:open_header_row"""
    row = table.find_row(sap, el.CA02_HEADER_TABLE, el.HEADER_COUNTER_COL, counter, normalize=clean_counter)
    if row is None:
        raise SapError(f"GrC {counter} not found in header overview")
    description = table.cell_text(sap, el.CA02_HEADER_TABLE, el.HEADER_DESC_COL, row)
    sap.double_click(f"{el.CA02_HEADER_TABLE}/txt[{el.HEADER_DESC_COL},{row}]")
    return description


def open_component_allocation(sap, alt_bom, bom_count):
    """btn[7] -> "Choose Alternative BOM" popup -> double-click the row with this alt BOM (found by
    value). No popup = SAP opened the only BOM: fine only if one BOM is expected.
    Returns "" or a note for the message. # from routing.py:open_component_allocation"""
    sap.press(el.CA02_BTN_ALLOCATION)
    if not sap.has_window(1):
        if bom_count > 1:
            raise SapError(f"BOM popup not shown, but material has {bom_count} active alt BOMs ({sap.where()})")
        return "single BOM opened directly"
    wanted = clean_counter(alt_bom)
    row = 0
    while True:
        cell = f"{el.BOM_POPUP}/txt[{row},{el.BOM_POPUP_ALT_COL}]"
        if not sap.exists(cell):
            break
        if clean_counter(sap.get_text(cell)) == wanted:
            sap.double_click(cell, window=1)
            return ""
        row += 1
    raise SapError(f"Alt BOM {wanted} not found in BOM popup ({row} rows)")


# ---------------------------------------------------------------- component allocation table
def component_rows(sap):
    """[(visible row, description, current operation)] of the visible rows, until the first blank
    row (no text before the operation column). No scrolling (as before).
    # from routing.py:select_components / is_blank_comp_row"""
    comp = sap.find(el.COMP_TABLE)
    visible = min(int(comp.VisibleRowCount), int(comp.RowCount))
    rows = []
    for row in range(visible):
        if all(table.cell_text(sap, el.COMP_TABLE, col, row) == "" for col in range(el.COMP_OPERATION_COL)):
            return rows, False
        rows.append((row, table.cell_text(sap, el.COMP_TABLE, el.COMP_DESC_COL, row),
                     table.cell_text(sap, el.COMP_TABLE, el.COMP_OPERATION_COL, row)))
    more = int(comp.RowCount) > visible
    return rows, more                                   # more = rows below the screen were not read


def set_selected(sap, row, selected):
    """Tick / untick a row; a row that is already in that state is left alone (no SAP action)."""
    table_row = sap.find(el.COMP_TABLE).getAbsoluteRow(row)
    if bool(table_row.selected) != selected:
        table_row.selected = selected


def is_selected(sap, row):
    return bool(sap.find(el.COMP_TABLE).getAbsoluteRow(row).selected)


def assign_selected(sap, operation, last_row):
    """Selected rows -> btn[5] -> type the operation in the popup -> Enter.
    # from routing.py:assign_to_operation"""
    sap.find(f"{el.COMP_TABLE}/chk[0,{last_row}]").setFocus()
    sap.press(el.CA02_BTN_ASSIGN)
    if not sap.exists(el.ASSIGN_OPERATION):
        raise SapError(f"btn[5] did not open the operation popup ({sap.where()})")
    sap.set_text(el.ASSIGN_OPERATION, operation)
    sap.enter(window=1)
