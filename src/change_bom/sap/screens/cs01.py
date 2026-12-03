"""CS01 - create a BOM: initial screen, items, header base quantity, save.

Screen code from SAP_automation/change_bom/bom_create.py + bom_create_main.py:create_bom.
"""
from change_bom.core.clean import clean_component
from change_bom.core.config import BOM_USAGE, PLANT
from change_bom.sap import elements as el
from change_bom.sap.screens.bom_common import enter_item, open_header, save, set_base_qty  # noqa: F401
from change_bom.sap.session import SapError


def open_new_bom(sap, material, plant=PLANT, usage=BOM_USAGE):
    """CS01 initial screen -> item list. CS01 assigns the alternative BOM itself, so it is not typed.
    # from SAP_automation/change_bom/bom_create.py:open_cs01 + open_bom_cs01"""
    sap.start_transaction("CS01")
    sap.set_text(el.INIT_MATERIAL, clean_component(material))
    sap.set_text(el.INIT_PLANT, plant)
    sap.set_text(el.INIT_USAGE, usage)
    sap.enter()
    sap.enter()                                 # recording: two Enters open the item list
    sap.raise_on_error(f"CS01 {material}")
    if not sap.exists(el.BOM_TABLE):
        raise SapError(f"CS01 {material}: item list not shown ({sap.where()})")


def created_alt_bom(sap):
    """Alternative BOM number SAP assigned (header area of the item list)."""
    return sap.get_text(el.CREATED_ALT_BOM)


def enter_items(sap, items):
    """Items on rows 0, 1, ... of the empty item list. More items than visible rows: not
    supported yet (would need scrolling), so the BOM fails before anything is typed.
    # from bom_create.py:enter_items"""
    visible = int(sap.find(el.BOM_TABLE).VisibleRowCount)
    if len(items) > visible:
        raise SapError(f"{len(items)} items but only {visible} visible rows in the item table")
    for row, bom_item in enumerate(items):
        enter_item(sap, row, bom_item.component, bom_item.quantity, bom_item.unit, bom_item.item_category)
