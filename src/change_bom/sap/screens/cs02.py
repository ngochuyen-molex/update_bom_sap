"""CS02 - change an existing BOM: open, find a line, read / change component / qty / scrap,
add a line, header base quantity (docs/change_bom_rate.md).

Screen code from SAP_automation/change_bom/bom.py. Line search pages through the whole table
(sap/table.py) and returns a VISIBLE row index; a component found on two lines is an error so the
wrong line is never changed (change_bom_rate.md sections 1-3).
"""
from change_bom.core.clean import clean_component, clean_item, clean_number
from change_bom.core.config import BOM_USAGE, PLANT
from change_bom.sap import elements as el
from change_bom.sap import table
from change_bom.sap.screens.bom_common import (base_qty, enter_item, format_number,  # noqa: F401
                                               format_quantity, open_header, save, set_base_qty)
from change_bom.sap.session import SapError


def open_bom(sap, material, alt_bom, plant=PLANT, usage=BOM_USAGE):
    """CS02 initial screen -> item list of material / alt BOM.
    # from SAP_automation/change_bom/bom.py:open_cs02 + open_bom"""
    sap.start_transaction("CS02")
    sap.set_text(el.INIT_MATERIAL, clean_component(material))
    sap.set_text(el.INIT_PLANT, plant)
    sap.set_text(el.INIT_USAGE, usage)
    sap.set_text(el.INIT_ALT_BOM, clean_component(alt_bom))
    sap.enter()
    sap.raise_on_error(f"CS02 {material} alt {alt_bom}")
    if not sap.exists(el.BOM_TABLE):
        raise SapError(f"CS02 {material} alt {alt_bom}: item list not shown ({sap.where()})")


# ---------------------------------------------------------------- read the item list
def _cell(row, column):
    return f"{el.BOM_TABLE}/{column.format(row=row)}"


def item(sap, row):
    return sap.get_text(_cell(row, el.COL_ITEM))


def component(sap, row):
    return sap.get_text(_cell(row, el.COL_COMPONENT))


def quantity(sap, row):
    return clean_number(sap.get_text(_cell(row, el.COL_QUANTITY)))


def find_item_row(sap, target_item):
    """Visible row of item number `target_item` ("10" / "0010"). # from bom.py:find_item_row"""
    target = clean_item(target_item)
    if not target:
        raise SapError("Item number is blank")
    for visible_row, _, _ in table.rows(sap, el.BOM_TABLE):
        if clean_item(item(sap, visible_row)) == target:
            return visible_row
    raise SapError(f"Item {target} not found in the BOM")


def component_rows(sap, target_component):
    """[(absolute row, page start)] of every line with this component (whole table scanned)."""
    target = clean_component(target_component)
    return [(absolute, start) for visible_row, absolute, start in table.rows(sap, el.BOM_TABLE)
            if clean_component(component(sap, visible_row)) == target]


def find_component_row(sap, target_component):
    """Visible row of the ONE line with this component; none or two -> SapError.
    # from bom.py:find_component_row"""
    target = clean_component(target_component)
    if not target:
        raise SapError("Component before is blank")
    matches = component_rows(sap, target)
    if not matches:
        raise SapError(f"Component {target} not found in the BOM")
    if len(matches) > 1:
        raise SapError(f"Component {target} matches multiple BOM lines {[a for a, _ in matches]}: "
                       f"fill in Item")
    absolute, start = matches[0]
    visible_row = table.show(sap, el.BOM_TABLE, absolute, start)
    found = component(sap, visible_row)
    if clean_component(found) != target:
        raise SapError(f"Component {target} was at line {absolute}, but after scrolling back row "
                       f"{visible_row} holds {found!r}. No update was made.")
    return visible_row


def component_in_bom(sap, target_component):
    return bool(component_rows(sap, target_component))


def first_empty_row(sap):
    """Visible row of the first line without component (table scrolled to the end).
    # from bom.py:first_empty_row"""
    total, visible = table.size(sap, el.BOM_TABLE)
    first = table.scroll(sap, el.BOM_TABLE, max(0, total - visible))
    for row in range(min(visible, total - first)):
        if component(sap, row) == "":
            return row
    raise SapError("No empty line in the item table to add a component")


# ---------------------------------------------------------------- change a line
def set_component(sap, row, new_component):
    sap.set_text(_cell(row, el.COL_COMPONENT), clean_component(new_component))


def set_quantity(sap, row, new_quantity):
    sap.set_text(_cell(row, el.COL_QUANTITY), format_quantity(new_quantity))


# ---------------------------------------------------------------- item detail (scrap)
def open_item_detail(sap, row):
    """Double-click the component description -> item detail. NOT RECORDED: checked.
    # from bom.py:open_item_detail"""
    sap.double_click(_cell(row, el.COL_DESCRIPTION))
    if not sap.exists(el.ITEM_DETAIL):
        raise SapError(f"Item detail not opened for row {row} ({sap.where()})")


def item_scrap(sap):
    return clean_number(sap.get_text(el.ITEM_SCRAP)) or 0.0     # blank = 0


def set_item_scrap(sap, scrap):
    sap.set_text(el.ITEM_SCRAP, format_number(scrap))
    sap.enter()


def back_to_item_list(sap):
    """F3 from the item detail. NOT RECORDED: checked. # from bom.py:back_to_item_list"""
    sap.back()
    if not sap.exists(el.BOM_TABLE):
        raise SapError(f"Did not get back to the item list after the item detail ({sap.where()})")
