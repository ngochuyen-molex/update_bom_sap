import pytest

from change_bom.sap import elements as el
from change_bom.sap import table
from change_bom.sap.screens import bom_common, cs01, cs02
from change_bom.sap.session import SapError, SapSession
from fakes import FakeSap, lines


def sap_with(*components, visible=4, blank=0, **kw):
    data = lines(*components) + [{"item": "", "component": ""} for _ in range(blank)]
    fake = FakeSap(lines=data, visible=visible, **kw)
    return fake, SapSession(fake)


# ---------------------------------------------------------------- formats
def test_format_quantity_and_scrap():
    assert bom_common.format_quantity(8542.0) == "8542"
    assert bom_common.format_quantity("2.8") == "2.8"
    assert bom_common.format_quantity(-1391.0) == "1391-"          # SAP style minus
    assert bom_common.format_number(0.6) == "0.6" and bom_common.format_number(None) == "0"
    with pytest.raises(ValueError):
        bom_common.format_quantity("")


# ---------------------------------------------------------------- table paging
def test_page_starts_align_last_page():
    assert table.page_starts(10, 4) == [0, 4, 6]
    assert table.page_starts(8, 4) == [0, 4]
    assert table.page_starts(2, 4) == [0]


def test_rows_visits_every_line_once_with_visible_index():
    fake, sap = sap_with(*"ABCDEFGHIJ", visible=4)
    seen = [(v, a) for v, a, _ in table.rows(sap, el.BOM_TABLE)]
    assert [a for _, a in seen] == list(range(10))
    assert seen[-1] == (3, 9)                                       # last page starts at 6


# ---------------------------------------------------------------- CS02 find line
def test_find_item_row_scrolls_and_returns_visible_row():
    fake, sap = sap_with(*"ABCDEFGHIJ", visible=4)
    row = cs02.find_item_row(sap, "90")                             # line 9 -> page start 6, visible 2
    assert row == 2 and cs02.component(sap, row) == "I"
    with pytest.raises(SapError, match="Item 0990 not found"):
        cs02.find_item_row(sap, "990")


def test_find_component_row_scrolls_back_to_the_match():
    fake, sap = sap_with(*"ABCDEFGHIJ", visible=4)
    row = cs02.find_component_row(sap, "B")                         # whole table scanned, then back
    assert row == 1 and cs02.component(sap, row) == "B"
    assert fake.table.VerticalScrollbar.Position == 0


def test_find_component_row_duplicate_and_missing_fail():
    fake, sap = sap_with("A", "B", "C", "D", "E", "B", visible=4)
    with pytest.raises(SapError, match="multiple BOM lines"):
        cs02.find_component_row(sap, "B")
    with pytest.raises(SapError, match="not found"):
        cs02.find_component_row(sap, "Z")
    assert cs02.component_in_bom(sap, "B") and not cs02.component_in_bom(sap, "Z")


def test_component_match_ignores_leading_zeros():
    fake, sap = sap_with("005052760489", visible=4)
    assert cs02.find_component_row(sap, 5052760489.0) == 0


def test_first_empty_row_after_the_last_line():
    fake, sap = sap_with(*"ABCDE", visible=4, blank=3)
    row = cs02.first_empty_row(sap)
    assert fake.table.VerticalScrollbar.Position == 4 and row == 1  # lines 4..7 shown, line 5 empty


def test_change_line_values_use_sap_formats():
    fake, sap = sap_with("A", "B", visible=4)
    cs02.set_quantity(sap, 1, -921.0)
    cs02.set_component(sap, 0, "00777")
    assert fake.table.lines[1]["qty"] == "921-" and fake.table.lines[0]["component"] == "777"


# ---------------------------------------------------------------- open / save
def test_open_bom_types_initial_screen_and_needs_item_list():
    fake, sap = sap_with("A", texts={el.INIT_MATERIAL: "", el.INIT_PLANT: "", el.INIT_USAGE: "",
                                     el.INIT_ALT_BOM: ""})
    cs02.open_bom(sap, "005013310308", "02")
    assert fake.elements[el.OKCODE].text == "/nCS02"
    assert fake.elements[el.INIT_MATERIAL].text == "5013310308" and fake.elements[el.INIT_ALT_BOM].text == "2"
    assert fake.elements[el.INIT_PLANT].text == "1901" and fake.elements[el.INIT_USAGE].text == "1"

    no_list = FakeSap(texts={el.INIT_MATERIAL: "", el.INIT_PLANT: "", el.INIT_USAGE: "", el.INIT_ALT_BOM: ""})
    with pytest.raises(SapError, match="item list not shown"):
        cs02.open_bom(SapSession(no_list), "1", "1")


def test_open_bom_error_in_status_bar():
    fake = FakeSap(texts={el.INIT_MATERIAL: "", el.INIT_PLANT: "", el.INIT_USAGE: "", el.INIT_ALT_BOM: ""},
                   lines=[], status=("E", "Alternative 2 does not exist"))
    with pytest.raises(SapError, match="does not exist"):
        cs02.open_bom(SapSession(fake), "1", "2")


def test_save_raises_on_error_but_not_on_success():
    fake = FakeSap(texts={el.BTN_SAVE: ""}, status=("S", "BOM changed"))
    assert bom_common.save(SapSession(fake), "CS02 x") == "BOM changed"
    fake.set_status("E", "Enter a quantity")
    with pytest.raises(SapError, match="Enter a quantity"):
        bom_common.save(SapSession(fake), "CS02 x")


def test_header_base_qty_open_read_set():
    fake = FakeSap(texts={el.BTN_HEADER: "", el.BASE_QTY: "6,000"})
    sap = SapSession(fake)
    bom_common.open_header(sap)
    assert bom_common.base_qty(sap) == 6000
    bom_common.set_base_qty(sap, 10000.0)
    assert fake.elements[el.BASE_QTY].text == "10000"
    with pytest.raises(SapError, match="Base quantity field"):
        bom_common.open_header(SapSession(FakeSap(texts={el.BTN_HEADER: ""})))


# ---------------------------------------------------------------- CS01
def test_cs01_enter_items_on_empty_rows_and_too_many():
    from change_bom.model.requests import BomItem
    fake, sap = sap_with(visible=4, blank=4)
    items = [BomItem(2, "899920793", 2762, "G"), BomItem(3, "682000793", -921, "G")]
    cs01.enter_items(sap, items)
    assert fake.table.lines[0] | {} == {"item": "", "component": "899920793", "ict": "L", "qty": "2762", "unit": "G"}
    assert fake.table.lines[1]["qty"] == "921-"
    with pytest.raises(SapError, match="only 4 visible rows"):
        cs01.enter_items(sap, items * 3)
