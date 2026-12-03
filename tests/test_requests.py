import pytest

from change_bom.model.enums import Action, Change
from change_bom.model.requests import (InputError, change_request_from_row, change_requests, check_action,
                                       create_requests)

CREATE_HEADER = {"Parent Material": "", "Alternative BOM": "", "Component after": "", "BOM rate after": "",
                 "Unit after": "", "Component Scrap after": "", "Base Qty": ""}


def create_row(number, parent="5013310308", alt="2", component="899920793", qty="3682", unit="G",
               scrap="0.6", base="10000", **extra):
    values = dict(CREATE_HEADER, **{"Parent Material": parent, "Alternative BOM": alt, "Component after": component,
                                    "BOM rate after": qty, "Unit after": unit, "Component Scrap after": scrap,
                                    "Base Qty": base}, **extra)
    return number, values


CHANGE_HEADER = {"Parent Material": "", "Alternative BOM": "", "Item": "", "Component before": "",
                 "BOM rate before": "", "Component Scrap before": "", "Base Qty before": "",
                 "Component after": "", "BOM rate after": "", "Unit after": "", "Component Scrap after": "",
                 "Base Qty after": ""}


def change_row(**values):
    row = dict(CHANGE_HEADER, **{"Parent Material": "522710469", "Alternative BOM": "1"})
    row.update({k.replace("_", " "): v for k, v in values.items()})
    return row


# ---------------------------------------------------------------- action column
def test_action_column_optional_and_must_match_command():
    check_action({}, Action.CREATE)
    check_action({"Action": ""}, Action.CHANGE)
    check_action({"Action": "add"}, Action.CREATE)                  # alias
    with pytest.raises(InputError, match="use the change command"):
        check_action({"Action": "Change"}, Action.CREATE)
    with pytest.raises(InputError, match="Unknown Action"):
        check_action({"Action": "Delete"}, Action.CHANGE)


# ---------------------------------------------------------------- create file
def test_create_groups_rows_per_bom():
    rows = [create_row(2), create_row(3, component="967500793", qty="921", scrap="0", base=""),
            create_row(4, parent="5013310309", alt="1", component="111", base="500")]
    requests, errors = create_requests(rows)
    assert errors == []
    first, second = requests
    assert (first.parent, first.alt_bom, first.base_qty, first.excel_rows) == ("5013310308", "2", 10000, [2, 3])
    assert first.items[0].scrap == 0.6 and first.items[1].quantity == 921
    assert (second.key, second.base_qty) == ("5013310309 alt 1", 500)


def test_create_negative_quantity_and_unmerged_base_qty():
    requests, _ = create_requests([create_row(2, qty="921-"), create_row(3, component="2", base="")])
    assert requests[0].items[0].quantity == -921
    assert requests[0].base_qty == 10000                            # only first row has it: fine


def test_create_rows_without_component_are_ignored():
    requests, errors = create_requests([create_row(2), create_row(3, component="")])
    assert errors == [] and requests[0].excel_rows == [2]


def test_create_row_errors_fail_only_that_row():
    rows = [create_row(2), create_row(3, component="2", unit=""), create_row(4, component="3", qty="")]
    requests, errors = create_requests(rows)
    assert requests[0].excel_rows == [2]
    assert [(e.excel_rows, str(e)) for e in errors] == [([3], "Unit after is blank"),
                                                       ([4], "BOM rate after is blank")]


def test_create_bom_rules_fail_the_whole_bom():
    dup = [create_row(2), create_row(3)]                            # same component twice
    _, errors = create_requests(dup)
    assert errors[0].excel_rows == [2, 3] and "appears twice" in str(errors[0])

    _, errors = create_requests([create_row(2, base=""), create_row(3, component="2", base="")])
    assert "base quantity is blank" in str(errors[0])

    _, errors = create_requests([create_row(2), create_row(3, component="2", base="500")])
    assert "different base quantities" in str(errors[0])


def test_create_blank_parent_and_wrong_action():
    _, errors = create_requests([create_row(2, parent=""), create_row(3, Action="Change")])
    assert "run unmerge first" in str(errors[0])
    assert "use the change command" in str(errors[1])


def test_create_missing_columns():
    with pytest.raises(InputError, match="Unit after"):
        create_requests([(2, {"Parent Material": "1", "Alternative BOM": "1", "Component after": "2",
                              "BOM rate after": "1", "Base Qty": "1"})])


# ---------------------------------------------------------------- change file
def test_change_scrap_only():
    r = change_request_from_row(4, change_row(Item="10", Component_before="501718031", BOM_rate_before="24000",
                                              Component_after="501718031", BOM_rate_after="24000",
                                              Component_Scrap_before="2.5", Component_Scrap_after="1"))
    assert r.changes == {Change.SCRAP} and r.item == "0010" and r.scrap_after == 1


def test_change_component_and_qty():
    r = change_request_from_row(2, change_row(Component_before="111", BOM_rate_before="3500",
                                              Component_after="222", BOM_rate_after="3682"))
    assert r.changes == {Change.COMPONENT, Change.QTY}


def test_change_blank_after_keeps_value():
    r = change_request_from_row(2, change_row(Component_before="111", BOM_rate_before="3500",
                                              Component_after="", BOM_rate_after=""))
    assert r.changes == frozenset()                                 # nothing to do -> Skipped later


def test_change_add_line():
    r = change_request_from_row(2, change_row(Component_after="359810000", BOM_rate_after="335-",
                                              Unit_after="G", Base_Qty_after="360"))
    assert r.changes == {Change.ADD} and r.qty_after == -335      # Base Qty after alone: no header change
    with pytest.raises(InputError, match="Unit after is blank"):
        change_request_from_row(2, change_row(Component_after="1", BOM_rate_after="1"))


def test_change_base_qty_only_header_row():
    r = change_request_from_row(2, change_row(Base_Qty_before="6000", Base_Qty_after="5000"))
    assert r.changes == {Change.BASE_QTY}
    with pytest.raises(InputError, match="both blank"):
        change_request_from_row(2, change_row(Base_Qty_before="6000", Base_Qty_after="6000"))


def test_change_blank_row_and_bad_number():
    assert change_request_from_row(2, dict(CHANGE_HEADER)) is None
    with pytest.raises(InputError, match="not a number"):
        change_request_from_row(2, change_row(Component_before="1", BOM_rate_after="abc"))


def test_change_requests_conflicting_base_qty():
    rows = [(2, change_row(Base_Qty_before="6000", Base_Qty_after="5000")),
            (3, change_row(Base_Qty_before="6000", Base_Qty_after="4000")),
            (4, change_row(Parent_Material="999", Base_Qty_before="1", Base_Qty_after="2"))]
    requests, errors = change_requests(rows)
    assert [r.excel_row for r in requests] == [4]
    assert errors[0].excel_rows == [2, 3] and "different new base quantities" in str(errors[0])


def test_change_requests_row_error_keeps_others():
    rows = [(2, change_row(Parent_Material="")),
            (3, change_row(Item="10", Component_before="1", BOM_rate_before="1", BOM_rate_after="2"))]
    requests, errors = change_requests(rows)
    assert [r.excel_row for r in requests] == [3] and errors[0].excel_rows == [2]


def test_change_existing_line_needs_component_before():
    with pytest.raises(InputError, match="Component before is blank"):
        change_request_from_row(2, change_row(Item="10", BOM_rate_before="1", BOM_rate_after="2"))
