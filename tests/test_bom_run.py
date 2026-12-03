import pytest
from openpyxl import Workbook, load_workbook

from change_bom.model.enums import Action
from change_bom.pipelines import run as runner
from change_bom.pipelines.workbook import LOG_SHEET, PLAN_SHEET, WorkbookLocked
from change_bom.sap import elements as el
from change_bom.sap.session import SapError, SapSession
from change_bom.steps import bom as bom_steps
from change_bom.steps.base import Context
from fakes import FakeSap, lines

HEADER = ["Parent Material", "Alternative BOM", "Item", "Component before", "BOM rate before",
          "Component Scrap before", "Base Qty before", "Component after", "BOM rate after", "Unit after",
          "Component Scrap after", "Base Qty", "Base Qty after"]
INITIAL = {el.INIT_MATERIAL: "", el.INIT_PLANT: "", el.INIT_USAGE: "", el.INIT_ALT_BOM: ""}


@pytest.fixture(autouse=True)
def no_wait(monkeypatch):
    monkeypatch.setattr(bom_steps, "SAVE_WAIT", 0)


def workbook(tmp_path, rows, name="requests.xlsx"):
    book = Workbook()
    sheet = book.active
    sheet.append(HEADER)
    for values in rows:
        sheet.append([values.get(h) for h in HEADER])
    path = tmp_path / name
    book.save(path)
    return path


def results(path):
    sheet = load_workbook(path).worksheets[0]
    head = [c.value for c in sheet[1]]
    return [dict(zip(head, r)) for r in sheet.iter_rows(min_row=2, values_only=True)]


def create_sap(blank=6, alt_bom="2"):
    texts = {**INITIAL, el.CREATED_ALT_BOM: alt_bom, el.BTN_HEADER: "", el.BASE_QTY: "", el.BTN_SAVE: ""}
    fake = FakeSap(texts=texts, lines=[{"item": "", "component": ""} for _ in range(blank)],
                   status=("S", "BOM created"))
    return fake


def change_sap(*components, scrap="2.5", base="6000"):
    texts = {**INITIAL, el.BTN_HEADER: "", el.BASE_QTY: base, el.BTN_SAVE: "", el.ITEM_DETAIL: "",
             el.ITEM_SCRAP: scrap}
    data = lines(*components) + [{"item": "", "component": ""} for _ in range(3)]
    return FakeSap(texts=texts, lines=data, status=("S", "BOM changed"))


def run(path, action, fake, **kw):
    return runner.run(path, action, ctx=Context(sap=SapSession(fake), sf=object()), ask=False, **kw)


CREATE_ROWS = [
    {"Parent Material": "5013310308", "Alternative BOM": 2, "Component after": 899920793, "BOM rate after": 2762,
     "Unit after": "G", "Component Scrap after": 0.6, "Base Qty": 10000},
    {"Parent Material": "5013310308", "Alternative BOM": 2, "Component after": 682000793, "BOM rate after": "921-",
     "Unit after": "G", "Component Scrap after": 0},
]


# ---------------------------------------------------------------- create
def test_create_bom_end_to_end_and_never_twice(tmp_path):
    path = workbook(tmp_path, CREATE_ROWS)
    fake = create_sap()
    summary = run(path, Action.CREATE, fake)

    assert summary.counts == {"Done": 1}
    rows = results(path)
    assert [r["STATUS"] for r in rows] == ["SUCCESS", "SUCCESS"]
    assert [r["Created Alt BOM"] for r in rows] == ["2", "2"] and rows[0]["Updated At"]
    assert fake.table.lines[0]["component"] == "899920793" and fake.table.lines[1]["qty"] == "921-"
    assert fake.elements[el.BASE_QTY].text == "10000"
    assert ("press", el.BTN_SAVE) in fake.actions
    sheets = load_workbook(path).sheetnames
    assert PLAN_SHEET in sheets and LOG_SHEET in sheets

    again = create_sap()
    summary = run(path, Action.CREATE, again)                       # SUCCESS: never created again
    assert summary.counts == {} and summary.already_done == 1
    assert ("press", el.BTN_SAVE) not in again.actions


def test_create_alt_bom_differs_is_a_warning(tmp_path):
    path = workbook(tmp_path, CREATE_ROWS)
    run(path, Action.CREATE, create_sap(alt_bom="3"))
    assert "WARNING: SAP alt BOM 3, Excel alt BOM 2" in results(path)[0]["MESSAGE"]


def test_create_error_is_failed_reset_and_retried_next_run(tmp_path):
    path = workbook(tmp_path, CREATE_ROWS)
    fake = create_sap()
    fake.set_status("E", "Material 5013310308 not maintained in plant")
    run(path, Action.CREATE, fake)
    rows = results(path)
    assert rows[0]["STATUS"] == "FAILED" and "not maintained" in rows[0]["MESSAGE"]
    assert ("press", el.BTN_SAVE) not in fake.actions                # never saved
    assert fake.elements[el.OKCODE].text == "/n"                     # reset: left without saving

    summary = run(path, Action.CREATE, create_sap())                # FAILED is retried
    assert summary.counts == {"Done": 1} and results(path)[0]["STATUS"] == "SUCCESS"


def test_invalid_rows_fail_without_sap_and_others_run(tmp_path):
    rows = CREATE_ROWS + [{"Parent Material": "999", "Alternative BOM": 1, "Component after": 1,
                           "BOM rate after": 1, "Unit after": "", "Base Qty": 1}]
    path = workbook(tmp_path, rows)
    summary = run(path, Action.CREATE, create_sap())
    assert summary.invalid == 1 and summary.counts == {"Done": 1}
    assert results(path)[2]["STATUS"] == "FAILED" and results(path)[2]["MESSAGE"] == "input: Unit after is blank"


def test_dry_run_writes_pending_and_never_uses_sap(tmp_path):
    path = workbook(tmp_path, CREATE_ROWS)
    summary = runner.run(path, Action.CREATE, dry_run=True, ctx=Context(dry_run=True, sf=object()), ask=False)
    assert summary.counts == {}
    assert [r["STATUS"] for r in results(path)] == ["PENDING", "PENDING"]


def test_missing_columns_stop_before_anything(tmp_path):
    book = Workbook()
    book.active.append(["Parent Material", "Component after"])
    book.active.append(["1", "2"])
    path = tmp_path / "bad.xlsx"
    book.save(path)
    with pytest.raises(Exception, match="Missing Excel columns"):
        run(path, Action.CREATE, create_sap())


# ---------------------------------------------------------------- change
def change(**values):
    base = {"Parent Material": "522710469", "Alternative BOM": 1}
    base.update({k.replace("_", " "): v for k, v in values.items()})
    return base


def test_change_scrap_checks_before_and_saves(tmp_path):
    path = workbook(tmp_path, [change(Item=20, Component_before="B", BOM_rate_before=1, Component_after="B",
                                      BOM_rate_after=1, Component_Scrap_before=2.5, Component_Scrap_after=1)])
    fake = change_sap("A", "B", "C")
    run(path, Action.CHANGE, fake)
    row = results(path)[0]
    assert row["STATUS"] == "SUCCESS" and "scrap 2.5 -> 1" in row["MESSAGE"]
    assert fake.elements[el.ITEM_SCRAP].text == "1"


def test_change_component_mismatch_fails_and_next_row_runs(tmp_path):
    path = workbook(tmp_path, [
        change(Item=20, Component_before="X", BOM_rate_before=1, Component_after="Y", BOM_rate_after=1),
        change(Item=10, Component_before="A", BOM_rate_before=1, Component_after="A", BOM_rate_after=5)])
    fake = change_sap("A", "B")
    summary = run(path, Action.CHANGE, fake)
    first, second = results(path)
    assert first["STATUS"] == "FAILED" and "Component mismatch. SAP=B" in first["MESSAGE"]
    assert second["STATUS"] == "SUCCESS" and "qty 1 -> 5" in second["MESSAGE"]
    assert fake.table.lines[0]["qty"] == "5" and fake.table.lines[1]["component"] == "B"     # B untouched
    assert summary.counts == {"Done": 1, "Failed": 1}


def test_change_add_line_and_already_there(tmp_path):
    path = workbook(tmp_path, [change(Component_after="359810000", BOM_rate_after="335-", Unit_after="G"),
                               change(Component_after="A", BOM_rate_after=1, Unit_after="G")])
    fake = change_sap("A", "B")
    run(path, Action.CHANGE, fake)
    added, there = results(path)
    assert added["STATUS"] == "SUCCESS" and "added 359810000 335- G" in added["MESSAGE"]
    assert fake.table.lines[2]["component"] == "359810000" and fake.table.lines[2]["qty"] == "335-"
    assert there["STATUS"] == "SKIPPED" and there["MESSAGE"] == "Component A already in BOM"


def test_change_unchanged_is_skipped_without_sap(tmp_path):
    path = workbook(tmp_path, [change(Item=10, Component_before="A", BOM_rate_before=1, Component_after="A",
                                      BOM_rate_after=1)])
    fake = change_sap("A")
    run(path, Action.CHANGE, fake)
    assert results(path)[0]["STATUS"] == "SKIPPED" and fake.elements[el.OKCODE].text == ""


def test_change_base_qty_typed_once_per_bom_and_checked(tmp_path):
    path = workbook(tmp_path, [change(Base_Qty_before=6000, Base_Qty_after=5000),
                               change(Base_Qty_before=6000, Base_Qty_after=5000)])
    fake = change_sap("A")
    run(path, Action.CHANGE, fake)
    first, second = results(path)
    assert first["STATUS"] == "SUCCESS" and "base qty 6000 -> 5000" in first["MESSAGE"]
    assert second["STATUS"] == "SKIPPED" and second["MESSAGE"] == "base qty is changed on row 2"
    assert [a for a in fake.actions if a[:2] == ("set", el.BASE_QTY)] == [("set", el.BASE_QTY, "5000")]

    wrong = workbook(tmp_path, [change(Base_Qty_before=7000, Base_Qty_after=5000)], name="wrong.xlsx")
    run(wrong, Action.CHANGE, change_sap("A"))
    assert "Base qty mismatch. SAP=6000.0" in results(wrong)[0]["MESSAGE"]


# ---------------------------------------------------------------- stop conditions
class BrokenReset(SapSession):
    def reset(self):
        raise SapError("popup 'Exit editing?' has no buttons")


def test_run_stops_when_sap_cannot_be_reset(tmp_path):
    path = workbook(tmp_path, [
        change(Item=20, Component_before="X", BOM_rate_before=1, Component_after="Y", BOM_rate_after=1),
        change(Item=10, Component_before="A", BOM_rate_before=1, Component_after="A", BOM_rate_after=5)])
    fake = change_sap("A", "B")
    summary = runner.run(path, Action.CHANGE, ctx=Context(sap=BrokenReset(fake), sf=object()), ask=False)
    assert summary.aborted and "SAP could not be reset" in summary.aborted
    first, second = results(path)
    assert first["STATUS"] == "FAILED" and second["STATUS"] is None    # second never touched


def test_locked_file_stops_the_run(tmp_path, monkeypatch):
    path = workbook(tmp_path, CREATE_ROWS)
    from change_bom.pipelines import workbook as wb

    def locked(self):
        raise PermissionError("open in Excel")

    monkeypatch.setattr(wb.RequestWorkbook, "_write", locked)
    with pytest.raises(WorkbookLocked):
        run(path, Action.CREATE, create_sap())
