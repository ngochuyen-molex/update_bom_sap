"""MM02 - production versions of a material: open the version list, read the version numbers,
enter a new version in "New details", save.

Screen code from SAP_automation/change_bom/production_version.py. The overview list only shows
Version / Text / Valid from / Valid to / Lock (no routing / alt BOM), so only the version numbers
are read (docs/TODO_bug.md F1).
"""
from datetime import date

from change_bom.core.clean import clean_component
from change_bom.sap import elements as el
from change_bom.sap import table
from change_bom.sap.session import SapError

VALID_TO = "9999/12/31"
DATE_FORMAT = "%Y/%m/%d"    # same as the recording, e.g. 2026/11/03


def open_versions(sap, material):
    """MM02 -> select views / org levels popups (Enter) -> MRP 4 -> production version list (wnd[1]).
    # from production_version.py:open_mm02 + open_production_versions"""
    sap.start_transaction("MM02")
    sap.find("wnd[0]").maximize()
    sap.set_text(el.INIT_MATERIAL, clean_component(material))
    sap.enter()
    for step in ("select views", "org levels"):
        if not sap.has_window(1):
            raise SapError(f"MM02 {material}: expected popup '{step}' not shown ({sap.where()})")
        sap.enter(window=1)
    sap.press(el.MM02_BTN_VERSIONS)
    if not sap.exists(el.VERSION_TABLE):
        raise SapError(f"MM02 {material}: production version list not shown ({sap.where()})")


def version_numbers(sap):
    """All version numbers in the list (scrolls if longer than the screen), up to the first blank row.
    # from production_version.py:read_version_numbers"""
    numbers = []
    total, visible = table.size(sap, el.VERSION_TABLE)
    position = 0
    while position < total:
        first = table.scroll(sap, el.VERSION_TABLE, position)
        for row in range(min(visible, total - first)):
            version = table.cell_text(sap, el.VERSION_TABLE, el.VERSION_COL, row)
            if version == "":
                return numbers
            numbers.append(version)
        if first + visible >= total:
            break
        position = first + visible
    return numbers


def enter_new_version(sap, version, text, group, counter, alt_bom, usage):
    """New details -> fill the fields -> Check -> (warning popup: read + close) -> back to the list.
    Returns the warning text ("" = none). # from production_version.py:enter_new_version"""
    sap.press(el.VERSION_BTN_NEW_DETAILS)
    if not sap.has_window(2):
        raise SapError(f"New details popup not shown ({sap.where()})")
    sap.set_text(el.PV_VERSION, version)
    sap.set_text(el.PV_TEXT, text)
    sap.set_text(el.PV_VALID_FROM, date.today().strftime(DATE_FORMAT))
    sap.set_text(el.PV_VALID_TO, VALID_TO)
    sap.find(el.PV_LOT_SIZE).key = "N"
    sap.set_text(el.PV_GROUP, group)
    sap.set_text(el.PV_COUNTER, counter)
    sap.set_text(el.PV_ALT_BOM, alt_bom)
    sap.set_text(el.PV_BOM_USAGE, usage)

    sap.press(el.PV_BTN_CHECK)
    warning = ""
    if sap.has_window(3):
        warning = sap.popup_text(3) or "Check warning (no text)"
        sap.press(el.PV_CHECK_POPUP_OK)
    sap.press(el.PV_BTN_CLOSE_CHECK)
    sap.press(el.PV_BTN_CONTINUE)
    sap.press(el.VERSION_BTN_CONTINUE)
    return warning


def save(sap, what):
    """Save the material; a popup after Save -> SapError with its text (as before: the row fails).
    Returns the status bar text. # from production_version.py:save_material"""
    sap.press(el.BTN_SAVE)
    if sap.has_window(1):
        raise SapError(f"{what}: popup after Save: {sap.popup_text(1)}")
    return sap.status()[1]
