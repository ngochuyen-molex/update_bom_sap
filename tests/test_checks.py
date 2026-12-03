import pandas as pd
import pytest
from openpyxl import Workbook, load_workbook

from change_bom.checks import bom_validate as v
from change_bom.cli import build_parser, main, parse_rows
from change_bom.data.bom import COLUMNS, bom_items, gui_unit
from change_bom.model.enums import Action
from change_bom.model.requests import work_center_requests
from change_bom.pipelines import run as runner
from change_bom.sap import elements as el
from change_bom.sap.session import SapSession
from change_bom.steps.base import Context
from fakes import FakeSap


# ---------------------------------------------------------------- data/bom.py
class FakeConn:
    def __init__(self, rows):
        self.rows, self.calls = rows, []

    def cursor(self):
        conn = self

        class Cursor:
            description = [(c,) for c in COLUMNS]

            def execute(self, sql, params):
                conn.calls.append((sql, params))

            def fetchall(self):
                return conn.rows

            def close(self):
                pass
        return Cursor()


def test_bom_items_binds_usage_plant_and_maps_units():
    conn = FakeConn([("5013310308", "2", 10000, "ST", "01", "0010", "899920793", 2762, "ST", 0.6)])
    df = bom_items(conn, ["005013310308", 5013310308.0])
    sql, params = conn.calls[0]
    assert params == ["1", "1901", "5013310308"] and "m.WERKS = %s" in sql
    assert df.iloc[0]["UNIT"] == "PC" and df.iloc[0]["BASE_UNIT"] == "PC"
    assert gui_unit("g") == "G"
    assert bom_items(conn, []).empty


# ---------------------------------------------------------------- checks/bom_validate.py
def sap_items(*lines, base=10000):
    return pd.DataFrame([dict(zip(COLUMNS, ("5013310308", "2", base, "PC", "01", item, comp, qty, unit, scrap)))
                         for item, comp, qty, unit, scrap in lines], columns=COLUMNS)


def create_df(**extra):
    rows = [{"Parent Material": "5013310308", "Alternative BOM": "2", "Component after": "899920793",
             "BOM rate after": "2762", "Unit after": "G", "Component Scrap after": "0.6", "Base Qty": "10000",
             "STATUS": "SUCCESS", "Created Alt BOM": "2", "Updated At": "2026-01-01 08:00:00"},
            {"Parent Material": "5013310308", "Alternative BOM": "2", "Component after": "682000793",
             "BOM rate after": "921-", "Unit after": "G", "Component Scrap after": "", "Base Qty": "",
             "STATUS": "SUCCESS", "Created Alt BOM": "2", "Updated At": "2026-01-01 08:00:00"}]
    for row in rows:
        row.update(extra)
    return pd.DataFrame(rows)


def checks(results):
    return [(r["Item"], r["Component"], r["CHECK"]) for r in results]


def test_validate_create_ok_mismatch_extra():
    sap = sap_items(("0010", "899920793", 2762, "G", 0.6), ("0020", "682000793", -921, "G", 0),
                    ("0030", "111", 1, "G", 0))
    out = v.validate_create(create_df(), sap)
    assert checks(out) == [("HEADER", "Base Qty", "OK"), ("0010", "899920793", "OK"),
                           ("0020", "682000793", "OK"), ("0030", "111", "EXTRA")]
    sap.loc[0, "QUANTITY"] = 2000
    assert "qty 2762 <> SAP 2000" in v.validate_create(create_df(), sap)[1]["MESSAGE"]


def test_validate_create_missing_vs_not_yet_visible():
    from datetime import datetime
    empty = sap_items()
    assert {r["CHECK"] for r in v.validate_create(create_df(), empty)} == {"MISSING"}
    at = datetime(2026, 1, 1, 8, 10)                                    # 10 min after Updated At
    assert {r["CHECK"] for r in v.validate_create(create_df(), empty, at)} == {"NOT YET VISIBLE"}


def test_validate_change_item_line_and_old_component():
    sap = sap_items(("0010", "222", 5, "G", 0), ("0020", "111", 1, "G", 0))
    df = pd.DataFrame([{"Parent Material": "5013310308", "Alternative BOM": "2", "Item": "10",
                        "Component before": "111", "Component after": "222", "BOM rate before": "1",
                        "BOM rate after": "5", "Unit after": "G", "STATUS": "SUCCESS"}])
    out = v.validate_change(df, sap)
    assert checks(out) == [("0010", "222", "OK"), ("", "111", "EXTRA")]


def test_validate_change_header_only_row_checks_base_qty():
    df = pd.DataFrame([{"Parent Material": "5013310308", "Alternative BOM": "2", "Base Qty before": "6000",
                        "Base Qty after": "10000", "STATUS": "SUCCESS"}])
    assert checks(v.validate_change(df, sap_items(("0010", "1", 1, "G", 0)))) == [("HEADER", "Base Qty", "OK")]


def test_validate_run_writes_result_sheet(tmp_path):
    path = tmp_path / "create.xlsx"
    create_df().to_excel(path, index=False)
    conn = FakeConn([("5013310308", "2", 10000, "PC", "01", "0010", "899920793", 2762, "G", 0.6),
                     ("5013310308", "2", 10000, "PC", "01", "0020", "682000793", -921, "G", 0)])
    out = v.run(path, "create", conn=conn, ask=False)
    assert set(out["CHECK"]) == {"OK"}
    book = load_workbook(path)
    assert book.sheetnames == ["Sheet1", v.RESULT_SHEET]
    assert book["Sheet1"].cell(2, 1).value == "5013310308"                # request sheet untouched


# ---------------------------------------------------------------- work center
def test_work_center_requests_and_run(tmp_path):
    rows = [(2, {"Work_Center": "MF50-10", "ME": 95.0, "MU": None}),
            (3, {"Work_Center": "MF50-03", "ME": None, "MU": None}),
            (4, {"Work_Center": None, "ME": 90, "MU": 80})]
    requests, errors = work_center_requests(rows)
    assert [(r.work_center, r.efficiency, r.utilization) for r in requests] == [("MF50-10", "95", ""),
                                                                               ("MF50-03", "", "")]
    assert errors[0].excel_rows == [4]

    book = Workbook()
    book.active.append(["Work_Center", "ME", "MU"])
    for _, values in rows:
        book.active.append([values["Work_Center"], values["ME"], values["MU"]])
    path = tmp_path / "wc.xlsx"
    book.save(path)
    texts = {el.CR02_WORK_CENTER: "", el.CR02_TAB_CAPACITY: "", el.CR02_BTN_CAPACITY: "", "wnd[1]": "",
             el.CR02_EFFICIENCY: "", el.CR02_UTILIZATION: "", el.CR02_POPUP_OK: "", el.BTN_SAVE: ""}
    fake = FakeSap(texts=texts, status=("S", "Work center changed"))
    runner.run(path, Action.WORK_CENTER, ctx=Context(sap=SapSession(fake), sf=object()), ask=False)
    sheet = load_workbook(path).worksheets[0]
    status = [sheet.cell(r, 4).value for r in range(2, 5)]
    assert status == ["SUCCESS", "SKIPPED", "FAILED"]
    assert fake.elements[el.CR02_EFFICIENCY].text == "95" and fake.elements[el.CR02_UTILIZATION].text == ""
    assert "Updated ME; left blank MU unchanged" in sheet.cell(2, 5).value


# ---------------------------------------------------------------- CLI
def test_parse_rows():
    assert parse_rows("5-7,10") == {5, 6, 7, 10}
    assert parse_rows(None) is None


def test_cli_parses_commands():
    args = build_parser().parse_args(["change", "x.xlsx", "--check", "--rows", "5-6", "--slow"])
    assert (args.command, args.file, args.dry_run, args.rows, args.slow) == ("change", "x.xlsx", True, "5-6", True)
    assert build_parser().parse_args(["check", "bom-create", "x.xlsx"]).name == "bom-create"
    with pytest.raises(SystemExit):
        build_parser().parse_args(["delete", "x.xlsx"])


def test_cli_dry_run_end_to_end(tmp_path, monkeypatch):
    path = tmp_path / "create.xlsx"
    create_df(STATUS="").to_excel(path, index=False)
    monkeypatch.setattr(runner, "Context", lambda dry_run, slow: Context(dry_run=dry_run, slow=slow, sf=object()))
    assert main(["create", str(path), "--dry-run"]) == 0
    sheet = load_workbook(path).worksheets[0]
    head = [c.value for c in sheet[1]]
    assert [sheet.cell(r, head.index("STATUS") + 1).value for r in (2, 3)] == ["PENDING", "PENDING"]


def test_cli_error_exit_code(tmp_path):
    assert main(["create", str(tmp_path / "missing.xlsx"), "--dry-run"]) == 1
