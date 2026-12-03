"""SAP GUI scripting element ids, one place (same idea as ROUTING sap/elements.py).

Taken from the SAP_automation/change_bom recordings (bom.py, bom_create.py,
update_workcenter_efficiency.py). `NOT RECORDED` = written by hand, the step checks the screen
after using it and fails before Save if it is wrong.
"""

# ------------------------------------------------------------ common
OKCODE = "wnd[0]/tbar[0]/okcd"
STATUS_BAR = "wnd[0]/sbar"
BTN_ENTER = "tbar[0]/btn[0]"            # relative to a window: f"wnd[1]/{BTN_ENTER}"
BTN_SAVE = "wnd[0]/tbar[0]/btn[11]"
POPUP_YES = "wnd[1]/usr/btnSPOP-OPTION1"     # standard SAP confirmation popup, first button
POPUP_NO = "wnd[1]/usr/btnSPOP-OPTION2"      # second button
VKEY_ENTER, VKEY_CHOOSE, VKEY_BACK = 0, 2, 3  # sendVKey: Enter, F2 (= double-click), F3

# ------------------------------------------------------------ CS01 / CS02 initial screen
INIT_MATERIAL = "wnd[0]/usr/ctxt[0]"
INIT_PLANT = "wnd[0]/usr/ctxt[1]"
INIT_USAGE = "wnd[0]/usr/ctxt[2]"
INIT_ALT_BOM = "wnd[0]/usr/txt[3]"           # CS02 only (CS01 assigns the alt BOM itself)

# ------------------------------------------------------------ item list (CS01 + CS02)
BOM_TABLE = "wnd[0]/usr/tabsTS_ITOV/tabpTCMA/ssub/2/3/tblSAPLCSDITCMAT"
COL_ITEM = "txt[0,{row}]"
COL_ICT = "ctxt[1,{row}]"                    # item category, e.g. "L"
COL_COMPONENT = "ctxt[2,{row}]"
COL_DESCRIPTION = "txt[3,{row}]"             # component description (double-click -> item detail)
COL_QUANTITY = "txt[4,{row}]"
COL_UNIT = "ctxt[5,{row}]"
CREATED_ALT_BOM = "wnd[0]/usr/ssub/1/txt[2]"   # CS01: alt BOM number SAP assigned

# ------------------------------------------------------------ item detail (CS02)
ITEM_DETAIL = "wnd[0]/usr/tabsTS_ITEM"                                   # NOT RECORDED (checked)
ITEM_SCRAP = "wnd[0]/usr/tabsTS_ITEM/tabpPHPT/ssub/2/3/txt[7]"           # Basic data: Component scrap (%)

# ------------------------------------------------------------ header (CS01 + CS02)
BTN_HEADER = "wnd[0]/tbar[1]/btn[6]"
BASE_QTY = "wnd[0]/usr/tabsTS_HEAD/tabpKHPT/ssub/2/3/txt[2]"            # CS01: NOT RECORDED (checked)

# ------------------------------------------------------------ CR02 work center
CR02_WORK_CENTER = "wnd[0]/usr/ctxt[1]"
CR02_TAB_CAPACITY = "wnd[0]/usr/tabsTAXI_TABSTRIP_OVERVIEW/tabpKAUE"
CR02_BTN_CAPACITY = "wnd[0]/usr/tabsTAXI_TABSTRIP_OVERVIEW/tabpKAUE/ssub/2/3/sub/2/3/2/btn[5]"
CR02_EFFICIENCY = "wnd[1]/usr/txt[3]"
CR02_UTILIZATION = "wnd[1]/usr/txt[5]"
CR02_POPUP_OK = "wnd[1]/tbar[0]/btn[0]"
