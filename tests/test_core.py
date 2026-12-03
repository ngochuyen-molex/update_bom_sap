from openpyxl import Workbook, load_workbook

from change_bom.core.clean import clean_component, clean_item, clean_number, clean_text, numbers_equal
from change_bom.core.db import batches, placeholders, query_in_batches
from change_bom.core.excel import clean_path, unmerge_and_fill, with_suffix


def test_clean_text():
    assert clean_text("  abc ") == "abc"
    assert clean_text(None) == ""
    assert clean_text(float("nan")) == ""
    assert clean_text(12) == "12"


def test_clean_component():
    assert clean_component("  005052760489 ") == "5052760489"
    assert clean_component(5052760489.0) == "5052760489"
    assert clean_component("5052760489.000") == "5052760489"
    assert clean_component("ABC") == "ABC"
    assert clean_component(None) == ""


def test_clean_item():
    assert clean_item(10) == "0010"
    assert clean_item("10.0") == "0010"
    assert clean_item(1) == "0010"              # single digit = x10
    assert clean_item("0") == "0000"
    assert clean_item(None) == ""


def test_clean_number():
    assert clean_number("160-") == -160
    assert clean_number("1,234.5") == 1234.5
    assert clean_number(12.5) == 12.5
    assert clean_number("") is None
    assert clean_number(None) is None


def test_numbers_equal():
    assert numbers_equal(1, 1.001)
    assert numbers_equal(None, "")
    assert numbers_equal("160-", -160)
    assert not numbers_equal(1, None)
    assert not numbers_equal(1, 1.01)


def test_batches_and_placeholders():
    assert [len(b) for b in batches(range(1201), 500)] == [500, 500, 201]
    assert placeholders([1, 2, 3]) == "%s, %s, %s"


class FakeCursor:
    def __init__(self, calls):
        self.calls, self.description = calls, [("MATERIAL",)]

    def execute(self, sql, params):
        self.calls.append((sql, params))
        self.rows = [(p,) for p in params]

    def fetchall(self):
        return self.rows

    def close(self):
        pass


class FakeConn:
    def __init__(self):
        self.calls = []

    def cursor(self):
        return FakeCursor(self.calls)


def test_query_in_batches_dedupes_and_binds_params():
    conn = FakeConn()
    df = query_in_batches(conn, "SELECT x WHERE p = %s AND m IN ({placeholders})", ["1", "2", "1"],
                          params_before=["1901"])
    sql, params = conn.calls[0]
    assert "IN (%s, %s)" in sql
    assert params == ["1901", "1", "2"]
    assert df["MATERIAL"].tolist() == ["1901", "1", "2"]


def test_query_in_batches_empty_returns_columns():
    df = query_in_batches(FakeConn(), "SELECT ({placeholders})", [], columns=["MATERIAL", "ALT_BOM"])
    assert df.empty and list(df.columns) == ["MATERIAL", "ALT_BOM"]


def test_paths():
    assert clean_path(' "C:\\x\\a.xlsx" ') == "C:\\x\\a.xlsx"
    assert with_suffix("C:/x/input.xlsx", "_checked") == "C:/x/input_checked.xlsx"


def test_unmerge_and_fill(tmp_path):
    book = Workbook()
    ws = book.active
    ws.append(["Parent Material", "Alternative BOM", "Base Qty after", "Component after"])
    ws.append(["5013310308", "2", 1000, "111"])
    ws.append([None, None, None, "222"])
    ws.append(["5013310309", "1", 500, "333"])
    ws.merge_cells("A2:A3")
    source = tmp_path / "source.xlsx"
    book.save(source)

    out = unmerge_and_fill(str(source))
    rows = list(load_workbook(out).active.iter_rows(min_row=2, values_only=True))
    assert rows[1] == ("5013310308", "2", 1000, "222")     # merged + filled down + base qty in group
    assert rows[2] == ("5013310309", "1", 500, "333")
    assert out.name == "source_unmerged.xlsx"
