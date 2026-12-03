"""CR02 - work center capacity: efficiency (ME) and utilization (MU).

Screen code from SAP_automation/change_bom/update_workcenter_efficiency.py:update_workcenter.
"""
from change_bom.sap import elements as el
from change_bom.sap.screens.bom_common import save  # noqa: F401
from change_bom.sap.session import SapError


def open_capacity(sap, work_center):
    """CR02 -> work center -> capacity tab -> capacity header popup (wnd[1])."""
    sap.start_transaction("CR02")
    sap.set_text(el.CR02_WORK_CENTER, work_center)
    sap.enter()
    sap.raise_on_error(f"CR02 {work_center}")
    sap.find(el.CR02_TAB_CAPACITY).select()
    sap.press(el.CR02_BTN_CAPACITY)
    if not sap.has_window(1):
        raise SapError(f"CR02 {work_center}: capacity popup not shown ({sap.where()})")


def set_capacity(sap, efficiency="", utilization=""):
    """Blank value = keep what SAP has. Closes the popup with OK."""
    if efficiency:
        sap.set_text(el.CR02_EFFICIENCY, efficiency)
    if utilization:
        sap.set_text(el.CR02_UTILIZATION, utilization)
    sap.press(el.CR02_POPUP_OK)
