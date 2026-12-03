import pandas as pd
import pytest
from openpyxl import Workbook, load_workbook

from change_bom.checks import pv_report
from change_bom.data import routing as routing_data
from change_bom.model.result import StepResult
from change_bom.model.routing import PENDING, SKIPPED, SUCCESS, ProductionVersion, Routing
from change_bom.pipelines import chain, task as task_mod
from change_bom.pipelines import worklists as wl
from change_bom.sap import elements as el
from change_bom.sap.session import SapError, SapSession
from change_bom.steps.assign import AssignComponents, planned_operation, skip_reason, summarize
from change_bom.steps.base import Context
from change_bom.steps.production_version import CreateProductionVersion, next_version, version_text
from fakes import FakeElement, FakeSap, static_table


# ---------------------------------------------------------------- rules
def test_planned_operation_rules():
    assert planned_operation("Carton BOX 40x30", "") == ("0030", "packaging")
    assert planned_operation("Silica gel bags", "") == ("0030", "packaging")
    assert planned_operation("Lubricant oil", "YMHI-1") == ("0030", "lubricant, op 0030 = YMHI-1")
    assert planned_operation("Lubricant oil", "YMHI-2") == ("0020", "")          # exact work center only
    assert planned_operation("Housing", "YMHI") == ("0020", "")


def test_skip_reasons():
    base = dict(material="1", group="G", counter="1")
    assert skip_reason(Routing(**base, deleted=True)) == "Deleted routing"
    assert skip_reason(Routing(**base, description="MDTRIAL x")) == "Trial routing"
    assert skip_reason(Routing(**base, alt_bom_text="trial")) == "Trial alt BOM"
    assert skip_reason(Routing(**base, total_items=0)) == "No BOM items (Snowflake)"
    assert skip_reason(Routing(**base, unassigned=0, total_items=4)).startswith("Already assigned (Snowflake): 4 of 4")
    assert skip_reason(Routing(**base)) == ""


def test_summarize():
    assert summarize({"0030": [(0, "packaging"), (1, "lubricant, op 0030 = YMHI")], "0020": [(2, "")]}) == \
        "0030: 2 rows (1 lubricant), 0020: 1 rows"


def test_version_text_and_next_version():
    assert version_text("MF50-08 - 5013310308 - L501331C", "2") == "MF50-08 - 5013310308 - L501331C B2"
    assert version_text("MF15-13 - 5019400308 - L501940E 03 #03", "2", "5019400308") == "MF15-13 - L501940E 03 #03 B2"
    with pytest.raises(ValueError, match="longer than 40"):
        version_text("X" * 45, "1")
    assert next_version(["0001", "0002", "0003", "9999"]) == "0004"
    assert next_version([]) == "0001"


# ---------------------------------------------------------------- data
class FakeConn:
    def __init__(self):
        self.calls = []

    def cursor(self):
        conn = self

        class Cursor:
            description = [(c,) for c in routing_data.ALLOCATION_COLUMNS]

            def execute(self, sql, params):
                conn.calls.append((sql, params))

            def fetchall(self):
                return [("1", "G", "", "", "0010", "C", "Carton", "")]

            def close(self):
                pass
        return Cursor()


def test_allocation_binds_plant_usage_and_materials_twice_and_blank_counter_is_zero():
    conn = FakeConn()
    df = routing_data.allocation(conn, ["0001", 2.0])
    sql, params = conn.calls[0]
    assert params == ["1901", "1", "2", "1", "1901", "1", "2"]
    assert sql.count("IN (%s, %s)") == 2 and "'1901'" not in sql
    assert df.iloc[0]["GROUP_COUNTER"] == "0" and df.iloc[0]["ALT_BOM"] == "0"        # A5b: "" -> "0"


# ---------------------------------------------------------------- worklists
def chain_file(tmp_path, rows, sheets=None):
    book = Workbook()
    sheet = book.active
    sheet.title = "Sheet1"
    head = ["Parent Material", "Alternative BOM", "Component after", "STATUS", "Created Alt BOM"]
    sheet.append(head)
    for r in rows:
        sheet.append(r)
    for name, df in (sheets or {}).items():
        s = book.create_sheet(name)
        s.append(list(df.columns))
        for values in df.itertuples(index=False):
            s.append(list(values))
    path = tmp_path / "chain.xlsx"
    book.save(path)
    return path


def routings_df(*rows):
    return pd.DataFrame(rows, columns=routing_data.ROUTING_COLUMNS)


def test_chain_routings_only_new_alt_bom_and_rules(tmp_path, monkeypatch):
    path = chain_file(tmp_path, [["5013310308", "2", "1", "SUCCESS", "2"], ["5013310308", "2", "2", "SUCCESS", "2"],
                                 ["999", "1", "3", "FAILED", ""], ["777", "1", "4", "SUCCESS", "1"]])
    monkeypatch.setattr(routing_data, "routings", lambda conn, m, p: routings_df(
        ("5013310308", "M0133103", "21", "MF50-10 - L501331C", ""),
        ("5013310308", "M0133103", "30", "MF50-03 - L501331C", ""),
        ("5013310308", "M0133103", "40", "MDTRIAL", "")))
    monkeypatch.setattr(routing_data, "op_0030_work_centers", lambda conn, m, p: pd.DataFrame(
        [("5013310308", "M0133103", "21", "YMHI")], columns=routing_data.WC_COLUMNS))
    entries = wl.chain_routings(path, None, "1901")
    assert [(e.counter, e.alt_bom, e.status, e.message) for e in entries] == [
        ("21", "2", PENDING, "New alt BOM"), ("30", "2", PENDING, "New alt BOM"), ("40", "2", SKIPPED, "Trial routing"),
        ("", "", SKIPPED, "No routing in MLX_DATALAKE")]                       # 777 has no routing
    assert entries[0].op_0030_wc == "YMHI" and entries[0].group_size == 3 and entries[0].bom_count == 2


def test_chain_versions_from_routing_result_incl_single_routing_a2():
    df = pd.DataFrame([
        {"Material": "1", "Group": "G", "GrC": "21", "Description": "MF50-10", "Alt BOM": "2", "STATUS": "SUCCESS",
         "MESSAGE": "0020: 3 rows"},
        {"Material": "1", "Group": "G", "GrC": "22", "Description": "MF50-11", "Alt BOM": "2", "STATUS": "SKIPPED",
         "MESSAGE": "Single routing, no header overview. No unassigned components on screen, saved."},
        {"Material": "1", "Group": "G", "GrC": "23", "Description": "MF50-12", "Alt BOM": "2", "STATUS": "FAILED",
         "MESSAGE": "x"},
        {"Material": "1", "Group": "G", "GrC": "24", "Description": "x", "Alt BOM": "2", "STATUS": "SKIPPED",
         "MESSAGE": "Deleted routing"},
        {"Material": "2", "Group": "", "GrC": "", "Description": "", "Alt BOM": "", "STATUS": "SKIPPED",
         "MESSAGE": "No routing in MLX_DATALAKE"}])
    statuses = [(v.status, v.message) for v in wl.chain_versions(df)]
    assert statuses == [(PENDING, ""), (PENDING, ""), (SKIPPED, "Waiting for routing assignment (STATUS FAILED)"),
                        (SKIPPED, "Deleted routing"), (SKIPPED, "No routing in MLX_DATALAKE")]


def test_version_plan_exists_create_skip():
    routings = routings_df(("1", "G", "21", "MF50-10 - L1", ""), ("1", "G", "30", "MF50-03 - L1", "X"))
    alt = pd.DataFrame([("1", "1", ""), ("1", "2", "")], columns=routing_data.ALT_BOM_COLUMNS)
    versions = pd.DataFrame([("1", "0001", "t", "N", "G", "21", "1", "1", "", "", "")], columns=routing_data.VERSION_COLUMNS)
    status = pd.DataFrame([("1", "", "")], columns=routing_data.STATUS_COLUMNS)
    plan = wl.version_plan(["1"], routings, alt, versions, status)[0]
    assert plan["Action"].tolist() == ["EXISTS 0001", "TO CREATE", "SKIP Deleted routing (DELKZ)",
                                       "SKIP Deleted routing (DELKZ)"]


def test_keep_previous_success_and_sheet_round_trip():
    entries = [ProductionVersion("1", "G", "21", "d", "2", status=PENDING),
               ProductionVersion("1", "G", "30", "d", "2", status=PENDING)]
    old = wl.versions_from_sheet(pd.DataFrame([wl.version_row(
        ProductionVersion("1", "G", "21", "d", "2", text="d B2", version="0004", status=SUCCESS, message="saved"))]).astype(str))
    assert wl.keep_previous_success(entries, old) == 1
    assert (entries[0].status, entries[0].version, entries[1].status) == (SUCCESS, "0004", PENDING)
    routing = Routing("1", "G", "21", alt_bom="2", unassigned=3, status=PENDING)
    back = wl.routings_from_sheet(pd.DataFrame([wl.routing_row(routing)]).astype(str).replace("nan", ""))[0]
    assert (back.match_key, back.unassigned, back.status) == (routing.match_key, 3, PENDING)


# ---------------------------------------------------------------- CA02 step on a fake SAP
def ca02_sap(components, group_popup=True, header=True, bom_rows=("1", "2")):
    sap = FakeSap(texts={el.INIT_MATERIAL: "", el.INIT_PLANT: "", el.CA02_BTN_ALLOCATION: "", el.CA02_BTN_ASSIGN: "",
                         el.BTN_SAVE: ""}, status=("S", "Routing saved"))
    if group_popup:
        static_table(sap, el.CA02_GROUP_POPUP, {"ctxt[0,0]": "M0133103", "txt[1,0]": "21", "txt[2,0]": "desc"})
    if header:
        static_table(sap, el.CA02_HEADER_TABLE, {"txt[0,0]": "21", "txt[1,0]": "MF50-10", "txt[0,1]": "30",
                                                  "txt[1,1]": "MF50-03"})
    if bom_rows:
        sap.elements["wnd[1]"] = FakeElement(sap, "wnd[1]")
        for row, alt in enumerate(bom_rows):
            cid = f"{el.BOM_POPUP}/txt[{row},{el.BOM_POPUP_ALT_COL}]"
            sap.elements[cid] = FakeElement(sap, cid, alt)
    cells = {}
    for row, (desc, operation) in enumerate(components):
        cells.update({f"txt[0,{row}]": f"{(row + 1) * 10:04d}", f"txt[13,{row}]": desc, f"txt[10,{row}]": operation,
                      f"chk[0,{row}]": ""})
    comp = static_table(sap, el.COMP_TABLE, cells, rows=len(components) + 2)

    pending = {}

    def press_assign():                                     # btn[5]: popup with the operation field
        pending["rows"] = [r for r, on in comp.ticked.items() if on]
        sap.elements[el.ASSIGN_OPERATION] = FakeElement(sap, el.ASSIGN_OPERATION)

    def enter():                                            # Enter in the popup: rows get the operation
        field = sap.elements.pop(el.ASSIGN_OPERATION, None)
        if field is not None:
            for r in pending["rows"]:
                sap.elements[f"{el.COMP_TABLE}/txt[10,{r}]"]._text = field.text
                comp.ticked[r] = False
    sap.on_press[el.CA02_BTN_ASSIGN] = press_assign
    sap.on_vkey[0] = enter
    return sap, comp


def routing(**kw):
    return Routing(**{"material": "5013310308", "group": "M0133103", "counter": "30", "alt_bom": "2", "bom_count": 2,
                      "group_size": 2, **kw})


def test_assign_components_two_passes_and_save():
    sap, comp = ca02_sap([("Carton box", ""), ("Housing", ""), ("Lubricant", ""), ("Screw", "0020")])
    result = AssignComponents().run(routing(op_0030_wc="YMHI"), Context(sap=SapSession(sap), sf=object()))
    ops = [sap.elements[f"{el.COMP_TABLE}/txt[10,{r}]"].text for r in range(4)]
    assert ops == ["0030", "0020", "0030", "0020"]                         # screw was already assigned
    assert result.status.value == "Done" and result.message.startswith("0030: 2 rows (1 lubricant), 0020: 1 rows")
    assert ("press", el.BTN_SAVE) in sap.actions
    assert ("vkey", 2, f"{el.BOM_POPUP}/txt[1,{el.BOM_POPUP_ALT_COL}]") in sap.actions    # alt BOM 2 by value
    assert ("vkey", 2, f"{el.CA02_HEADER_TABLE}/txt[1,1]") in sap.actions                  # GrC 30


def test_assign_nothing_unassigned_is_skipped_but_saved():
    sap, _ = ca02_sap([("Housing", "0020")])
    result = AssignComponents().run(routing(), Context(sap=SapSession(sap), sf=object()))
    assert result.status.value == "Skipped" and "No unassigned components on screen, saved" in result.message
    assert ("press", el.BTN_SAVE) in sap.actions


def test_assign_safety_checks():
    sap, _ = ca02_sap([("Housing", "")], header=False)
    with pytest.raises(SapError, match="group M0133103 has 2 routings"):
        AssignComponents().run(routing(), Context(sap=SapSession(sap), sf=object()))
    sap, _ = ca02_sap([("Housing", "")], header=False)
    single = AssignComponents().run(routing(group_size=1), Context(sap=SapSession(sap), sf=object()))
    assert single.message.startswith("Single routing, no header overview. 0020: 1 rows")
    sap, _ = ca02_sap([("Housing", "")], bom_rows=("1", "3"))
    with pytest.raises(SapError, match="Alt BOM 2 not found in BOM popup"):
        AssignComponents().run(routing(), Context(sap=SapSession(sap), sf=object()))
    sap, _ = ca02_sap([("Housing", "")], group_popup=False, bom_rows=())     # no popup window at all
    with pytest.raises(SapError, match="BOM popup not shown, but material has 2"):
        AssignComponents().run(routing(), Context(sap=SapSession(sap), sf=object()))


# ---------------------------------------------------------------- MM02 step on a fake SAP
def mm02_sap(versions, warning=False):
    fields = [el.INIT_MATERIAL, el.MM02_BTN_VERSIONS, el.VERSION_BTN_NEW_DETAILS, el.VERSION_BTN_CONTINUE,
              el.PV_VERSION, el.PV_TEXT, el.PV_VALID_FROM, el.PV_VALID_TO, el.PV_LOT_SIZE, el.PV_GROUP, el.PV_COUNTER,
              el.PV_ALT_BOM, el.PV_BOM_USAGE, el.PV_BTN_CHECK, el.PV_CHECK_POPUP_OK, el.PV_BTN_CLOSE_CHECK,
              el.PV_BTN_CONTINUE, el.BTN_SAVE, "wnd[1]", "wnd[2]"]
    sap = FakeSap(texts={f: "" for f in fields}, status=("S", "Material changed"))
    static_table(sap, el.VERSION_TABLE, {f"ctxt[0,{r}]": v for r, v in enumerate(versions)}, rows=len(versions) + 3)
    if warning:
        sap.elements["wnd[3]"] = FakeElement(sap, "wnd[3]", "Group not valid")
    sap.on_press[el.VERSION_BTN_CONTINUE] = lambda: [sap.elements.pop(w, None) for w in ("wnd[1]", "wnd[2]", "wnd[3]")]
    return sap


def pv(**kw):
    return ProductionVersion(**{"material": "5013310308", "group": "M0133103", "counter": "21",
                                "description": "MF50-10 - 5013310308 - L501331C", "alt_bom": "2", **kw})


def test_create_production_version_types_next_number_and_text():
    sap = mm02_sap(["0001", "0002", "0003"])
    entry = pv()
    result = CreateProductionVersion().run(entry, Context(sap=SapSession(sap), sf=object()))
    assert result.status.value == "Done" and result.message.startswith("Version 0004 saved")
    assert sap.elements[el.PV_VERSION].text == "0004"
    assert sap.elements[el.PV_TEXT].text == "MF50-10 - 5013310308 - L501331C B2"
    assert (sap.elements[el.PV_GROUP].text, sap.elements[el.PV_COUNTER].text, sap.elements[el.PV_ALT_BOM].text) == \
        ("M0133103", "21", "2")
    assert sap.elements[el.PV_LOT_SIZE].key == "N" and sap.elements[el.PV_VALID_TO].text == "9999/12/31"


def test_production_version_check_warning_is_failed_and_trial_skipped():
    sap = mm02_sap(["0001"], warning=True)
    result = CreateProductionVersion().run(pv(), Context(sap=SapSession(sap), sf=object()))
    assert result.status.value == "Failed" and "Check warning: Group not valid. Version 0002 not confirmed" in result.message
    trial = CreateProductionVersion().run(pv(description="MDTRIAL"), Context(sf=object()))
    assert trial.status.value == "Skipped"


def test_production_version_popup_after_save_fails():
    sap = mm02_sap([])
    sap.on_press[el.VERSION_BTN_CONTINUE] = lambda: sap.elements.pop("wnd[2]", None)   # wnd[1] stays open
    with pytest.raises(SapError, match="popup after Save"):
        CreateProductionVersion().run(pv(), Context(sap=SapSession(sap), sf=object()))


# ---------------------------------------------------------------- task runner
class RecordingStep:
    name, phase = "Fake", "pv"

    def __init__(self, fail=()):
        self.calls, self.fail = [], set(fail)

    def run(self, entry, ctx):
        self.calls.append(entry.counter)
        if entry.counter in self.fail:
            raise SapError("boom")
        return StepResult.done(f"Version 00{entry.counter} saved")


def fake_task(monkeypatch, entries, step):
    t = task_mod.Task(wl.VERSION_SHEET, wl.VERSION_COLUMNS, wl.version_row, wl.versions_from_sheet,
                      lambda path, ctx, book: ([ProductionVersion(**vars(e)) for e in entries], None), step)
    monkeypatch.setitem(task_mod.TASKS, ("versions", "chain"), t)


class ResetOk(SapSession):
    def __init__(self):
        super().__init__(FakeSap())

    def reset(self):
        pass


def sheet_rows(path, name):
    return pd.read_excel(path, sheet_name=name, dtype=str).fillna("").to_dict("records")


def test_run_task_rebuild_keeps_success_failed_continues_and_resume(tmp_path, monkeypatch):
    path = chain_file(tmp_path, [])
    entries = [pv(counter="21", status=PENDING), pv(counter="30", status=PENDING), pv(counter="40", status=SKIPPED,
                                                                                    message="Trial")]
    step = RecordingStep(fail={"30"})
    fake_task(monkeypatch, entries, step)
    ctx = Context(sap=ResetOk(), sf=object())
    summary = task_mod.run_task(path, "versions", "chain", ctx=ctx, ask=False)
    assert step.calls == ["21", "30"] and summary.counts == {"SUCCESS": 1, "FAILED": 1, "SKIPPED": 1}
    rows = sheet_rows(path, wl.VERSION_SHEET)
    assert [r["STATUS"] for r in rows] == ["SUCCESS", "FAILED", "SKIPPED"] and rows[1]["MESSAGE"].startswith("boom")
    assert load_workbook(path).sheetnames == ["Sheet1", wl.VERSION_SHEET]

    step2 = RecordingStep()
    fake_task(monkeypatch, entries, step2)                          # rebuild: SUCCESS 21 kept, 30 retried
    summary = task_mod.run_task(path, "versions", "chain", ctx=ctx, ask=False)
    assert step2.calls == ["30"] and summary.kept == 1

    step3 = RecordingStep()
    fake_task(monkeypatch, [], step3)                               # continue: sheet as is, nothing left
    task_mod.run_task(path, "versions", "chain", resume=True, ctx=ctx, ask=False)
    assert step3.calls == []


def test_run_task_dry_run_and_missing_sheet_for_continue(tmp_path, monkeypatch):
    path = chain_file(tmp_path, [])
    step = RecordingStep()
    fake_task(monkeypatch, [pv(status=PENDING)], step)
    with pytest.raises(ValueError, match="run without --continue first"):
        task_mod.run_task(path, "versions", "chain", resume=True, ctx=Context(sf=object()), ask=False)
    task_mod.run_task(path, "versions", "chain", dry_run=True, ctx=Context(dry_run=True, sf=object()), ask=False)
    assert step.calls == [] and sheet_rows(path, wl.VERSION_SHEET)[0]["STATUS"] == "PENDING"


def test_versions_chain_needs_routing_result(tmp_path):
    path = chain_file(tmp_path, [])
    with pytest.raises(ValueError, match="run `change-bom assign` first"):
        task_mod.run_task(path, "versions", "chain", dry_run=True, ctx=Context(dry_run=True, sf=object()), ask=False)


# ---------------------------------------------------------------- chain + pv report
def test_chain_runs_phases_in_order_and_from(monkeypatch):
    calls = []

    class S:
        aborted = ""

        def __str__(self):
            return "ok"
    monkeypatch.setattr(chain.runner, "run", lambda path, action, **kw: calls.append(("create", kw["dry_run"])) or S())
    monkeypatch.setattr(chain, "run_task", lambda path, kind, source, **kw: calls.append((kind, source)) or S())
    chain.run_chain("x.xlsx", dry_run=True)
    assert calls == [("create", True), ("assign", "chain"), ("versions", "chain")]
    calls.clear()
    chain.run_chain("x.xlsx", start=3)
    assert calls == [("versions", "chain")]


def test_pv_report_writes_four_sheets(tmp_path, monkeypatch):
    src = tmp_path / "mats.xlsx"
    pd.DataFrame({"Material": ["1", "001", ""]}).to_excel(src, index=False)
    monkeypatch.setattr(wl, "load_report", lambda conn, m, p: (
        routings_df(("1", "G", "21", "MF50-10", "")), pd.DataFrame([("1", "2", "")], columns=routing_data.ALT_BOM_COLUMNS),
        pd.DataFrame(columns=routing_data.VERSION_COLUMNS), pd.DataFrame(columns=routing_data.STATUS_COLUMNS)))
    plan = pv_report.run(src, conn=object())
    assert plan["Action"].tolist() == ["TO CREATE"]
    assert load_workbook(tmp_path / "mats_pv_report.xlsx").sheetnames == ["Plan", "Routings", "Prod Versions", "Materials"]
