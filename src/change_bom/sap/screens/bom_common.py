"""Screen parts that CS01 and CS02 share: typing an item line, the header base quantity, Save,
and SAP number formats."""
from change_bom.core.clean import clean_component, clean_number, clean_text
from change_bom.sap import elements as el
from change_bom.sap.session import SapError


def format_quantity(value):
    """8542.0 -> "8542", 2.8 -> "2.8", -1391.0 -> "1391-" (SAP style minus).
    # from SAP_automation/change_bom/bom_create.py:format_quantity"""
    number = clean_number(value)
    if number is None:
        raise ValueError(f"Invalid quantity: {value}")
    text = f"{abs(number):.3f}".rstrip("0").rstrip(".")
    return f"{text}-" if number < 0 else text


def format_number(value):
    """Scrap %: 0.6 -> "0.6", 2.0 -> "2" (never negative). # from bom.py:format_number"""
    number = clean_number(value) or 0.0
    return f"{number:.3f}".rstrip("0").rstrip(".")


def enter_item(sap, row, component, quantity, unit, item_category="L"):
    """Type one line on visible `row`: item category / component / qty / unit.
    # from bom_create.py:enter_item"""
    cell = f"{el.BOM_TABLE}/{{}}"
    sap.set_text(cell.format(el.COL_ICT.format(row=row)), item_category)
    sap.set_text(cell.format(el.COL_COMPONENT.format(row=row)), clean_component(component))
    sap.set_text(cell.format(el.COL_QUANTITY.format(row=row)), format_quantity(quantity))
    sap.set_text(cell.format(el.COL_UNIT.format(row=row)), clean_text(unit))


def open_header(sap):
    """Item list -> BOM header (base quantity field)."""
    sap.press(el.BTN_HEADER)
    if not sap.exists(el.BASE_QTY):
        raise SapError(f"Base quantity field not shown after opening the header ({sap.where()})")


def base_qty(sap):
    """Base quantity shown in the open header."""
    return clean_number(sap.get_text(el.BASE_QTY))


def set_base_qty(sap, new_base_qty):
    """Type the base quantity in the open header + Enter.
    # from bom_create.py:enter_base_quantity / bom.py:update_base_quantity"""
    sap.set_text(el.BASE_QTY, format_quantity(new_base_qty))
    sap.enter()


def save(sap, what):
    """Save; an error (E) in the status bar afterwards -> SapError (nothing was saved).
    Returns the status bar text. A popup after Save is NOT treated as a failure (as before):
    the BOM may already be saved, and a Failed row would be created again on the next run."""
    sap.press(el.BTN_SAVE)
    sap.raise_on_error(what)
    return sap.status()[1]
