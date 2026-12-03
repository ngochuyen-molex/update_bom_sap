"""SAP GUI scripting element ids, one place (same idea as ROUTING sap/elements.py).

Taken from the SAP_automation/change_bom recordings (bom.py, bom_create.py). `NOT RECORDED` = written by hand, the step checks the screen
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


# ------------------------------------------------------------ CA02 (component allocation)
# from SAP_automation/change_bom/routing.py
CA02_GROUP_POPUP = "wnd[1]/usr/tblSAPLCPSLTCTRL_2110"     # "Entry Option: Group": all groups + GrC
POPUP_GROUP_COL = 0          # Group (PLNNR) = ctxt[0,row], only filled on the first row of each group
POPUP_COUNTER_COL = 1        # GrC (PLNAL) = txt[1,row]
POPUP_DESC_COL = 2           # task list description = txt[2,row]
CA02_HEADER_TABLE = "wnd[0]/usr/tblSAPLCPDITCTRL_1200"    # header overview (GrC of the selected group)
HEADER_COUNTER_COL = 0       # GrC = txt[0,row]
HEADER_DESC_COL = 1          # description = txt[1,row]
CA02_BTN_ALLOCATION = "wnd[0]/tbar[1]/btn[7]"             # component allocation
BOM_POPUP = "wnd[1]/usr/sub/1"                            # "Choose Alternative BOM": txt[<row>,<col>]
BOM_POPUP_ALT_COL = 19       # txt[row,19] = AltBOM
COMP_TABLE = "wnd[0]/usr/tblSAPLCMDITCTRL_1000"           # component allocation table
COMP_OPERATION_COL = 10      # txt[10,row] = assigned operation ("0030", ...)
COMP_DESC_COL = 13           # txt[13,row] = material description
CA02_BTN_ASSIGN = "wnd[0]/tbar[1]/btn[5]"                 # assign selected rows -> operation popup
ASSIGN_OPERATION = "wnd[1]/usr/txt[0]"

# ------------------------------------------------------------ MM02 (production versions)
# from SAP_automation/change_bom/production_version.py
MM02_BTN_VERSIONS = "wnd[0]/usr/sub/6/btn"                # MRP 4 -> production versions
VERSION_TABLE = "wnd[1]/usr/tblSAPLMDIAT_MKAL_NEW"        # overview: Version / Text / Valid from / to / Lock
VERSION_COL = 0              # ctxt[0,row] = version, e.g. "0001"
VERSION_BTN_NEW_DETAILS = "wnd[1]/tbar[0]/btn[7]"
VERSION_BTN_CONTINUE = "wnd[1]/tbar[0]/btn[0]"
PV_VERSION = "wnd[2]/usr/ctxt[0]"
PV_TEXT = "wnd[2]/usr/txt[0]"
PV_VALID_FROM = "wnd[2]/usr/ctxt[1]"
PV_VALID_TO = "wnd[2]/usr/ctxt[2]"
PV_LOT_SIZE = "wnd[2]/usr/cmb[1]"                         # key "N"
PV_GROUP = "wnd[2]/usr/ctxt[3]"
PV_COUNTER = "wnd[2]/usr/txt[4]"
PV_ALT_BOM = "wnd[2]/usr/ctxt[6]"
PV_BOM_USAGE = "wnd[2]/usr/ctxt[7]"
PV_BTN_CHECK = "wnd[2]/usr/btn"                           # validates group / GrC
PV_CHECK_POPUP_OK = "wnd[3]/tbar[0]/btn[0]"
PV_BTN_CLOSE_CHECK = "wnd[2]/tbar[0]/btn[12]"             # red cross after the check popup
PV_BTN_CONTINUE = "wnd[2]/tbar[0]/btn[0]"
