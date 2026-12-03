"""Validation: compare created / changed BOMs with SAP (Snowflake, read only).

    change-bom check bom-create FILE   create file: full BOM per SUCCESS BOM
    change-bom check bom-change FILE   change file: only the requested lines

Only STATUS = SUCCESS rows are checked. Result sheet "Validation Result" in the same file
(request sheet untouched). Snowflake is ~20 min behind SAP: a BOM saved less than that ago and
not found yet is "NOT YET VISIBLE", not MISSING.

create  every Excel component must be in SAP with the same qty / unit / scrap, no extra
        components in SAP, header base qty equal.
change  the requested line must now hold the "after" values (other lines are not checked); a
        replaced component must be gone; a new base qty must be in the header.
# from SAP_automation/change_bom/bom_validate.py
"""
from datetime import datetime, timedelta

import pandas as pd

from change_bom.core.clean import clean_component, clean_item, clean_number, clean_text, numbers_equal
from change_bom.core.config import SNOWFLAKE_LAG_MINUTES
from change_bom.core.db import snowflake_session
from change_bom.core.excel import read_input
from change_bom.data.bom import bom_items, gui_unit
from change_bom.model.requests import ALT_BOM, PARENT
from change_bom.pipelines.workbook import STATUS_COL, UPDATED_AT_COL, RequestWorkbook, now
from change_bom.steps.bom import CREATED_ALT_BOM

RESULT_SHEET = "Validation Result"
LAG = timedelta(minutes=SNOWFLAKE_LAG_MINUTES)
DECIMALS = 3

RESULT_COLUMNS = ["Excel Row", "Parent Material", "Alt BOM", "Item", "Component", "CHECK",
                  "Expected Qty", "SAP Qty", "Expected Unit", "SAP Unit",
                  "Expected Scrap", "SAP Scrap", "MESSAGE", "Checked At"]

# CHECK values
OK, MISMATCH, MISSING, EXTRA, NOT_VISIBLE = "OK", "MISMATCH", "MISSING", "EXTRA", "NOT YET VISIBLE"


def first_value(row, *columns):
    for c in columns:
        if clean_text(row.get(c, "")):
            return row[c]
    return ""


def recent(updated_at, at=None):
    try:
        saved = datetime.strptime(clean_text(updated_at), "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return False
    return (at or datetime.now()) - saved < LAG


def fmt(value):
    number = clean_number(value)
    return "" if number is None else f"{number:g}"


def compare_line(expected, sap):
    """Differences of one line, expected = dict(qty, unit, scrap), sap = Snowflake row."""
    diffs = []
    if not numbers_equal(expected["qty"], sap.QUANTITY, DECIMALS):
        diffs.append(f"qty {fmt(expected['qty'])} <> SAP {fmt(sap.QUANTITY)}")
    if gui_unit(expected["unit"]) != sap.UNIT:
        diffs.append(f"unit {expected['unit']} <> SAP {sap.UNIT}")
    if not numbers_equal(expected["scrap"] or 0, sap.SCRAP or 0, DECIMALS):
        diffs.append(f"scrap {fmt(expected['scrap'] or 0)} <> SAP {fmt(sap.SCRAP)}")
    return diffs


def result_row(excel_row, parent, alt, item, component, check, expected=None, sap=None, message=""):
    expected = expected or {}
    return {
        "Excel Row": excel_row, "Parent Material": parent, "Alt BOM": alt, "Item": item,
        "Component": component, "CHECK": check,
        "Expected Qty": fmt(expected.get("qty")), "SAP Qty": fmt(sap.QUANTITY) if sap is not None else "",
        "Expected Unit": expected.get("unit", ""), "SAP Unit": sap.UNIT if sap is not None else "",
        "Expected Scrap": fmt(expected.get("scrap")), "SAP Scrap": fmt(sap.SCRAP) if sap is not None else "",
        "MESSAGE": message, "Checked At": now(),
    }


def line_result(excel_row, parent, alt, expected, sap, not_found_check, not_found_msg):
    if sap is None:
        return result_row(excel_row, parent, alt, "", expected["component"], not_found_check,
                          expected, message=not_found_msg)
    diffs = compare_line(expected, sap)
    return result_row(excel_row, parent, alt, sap.ITEM, sap.COMPONENT, MISMATCH if diffs else OK,
                      expected, sap, "; ".join(diffs))


def header_result(excel_row, parent, alt, expected_base, sap_items):
    sap_base = sap_items.iloc[0]["BASE_QTY"]
    same = numbers_equal(expected_base, sap_base, DECIMALS)
    row = result_row(excel_row, parent, alt, "HEADER", "Base Qty", OK if same else MISMATCH,
                     message="" if same else f"base qty {fmt(expected_base)} <> SAP {fmt(sap_base)}")
    row["Expected Qty"], row["SAP Qty"] = fmt(expected_base), fmt(sap_base)
    row["SAP Unit"] = sap_items.iloc[0]["BASE_UNIT"]
    return row


def expected_line(row, suffix, fallback_suffix=None):
    def value(name):
        v = row.get(f"{name} {suffix}", "")
        if not clean_text(v) and fallback_suffix:
            v = row.get(f"{name} {fallback_suffix}", "")
        return v
    return {"component": clean_component(value("Component")),
            "qty": clean_number(value("BOM rate")),
            "unit": clean_text(value("Unit")),
            "scrap": clean_number(value("Component Scrap")) or 0.0}


def _bom(sap, parent, alt):
    return sap[(sap.MATERIAL == parent) & (sap.ALT_BOM == alt)] if not sap.empty else sap


# ---------------------------------------------------------------- create
def validate_create(df, sap, at=None):
    results = []
    boms = {}
    for idx, row in df.iterrows():
        if row.get(STATUS_COL, "") != "SUCCESS" or not clean_component(row.get("Component after", "")):
            continue
        parent = clean_component(row[PARENT])
        alt = clean_component(row.get(CREATED_ALT_BOM, "")) or clean_component(row[ALT_BOM])
        boms.setdefault((parent, alt), []).append((idx + 2, row))

    for (parent, alt), rows in boms.items():
        bom_sap = _bom(sap, parent, alt)
        first_row = rows[0][1]
        if bom_sap.empty:
            check = NOT_VISIBLE if recent(first_row.get(UPDATED_AT_COL, ""), at) else MISSING
            for excel_row, row in rows:
                results.append(result_row(excel_row, parent, alt, "", clean_component(row["Component after"]),
                                          check, expected_line(row, "after"),
                                          message=f"BOM {parent} alt {alt} not found in SAP (Snowflake)"))
            continue

        base = clean_number(first_value(first_row, "Base Qty", "Base Qty after"))
        if base is not None:
            results.append(header_result(rows[0][0], parent, alt, base, bom_sap))

        used = set()
        for excel_row, row in rows:
            expected = expected_line(row, "after")
            matches = bom_sap[(bom_sap.COMPONENT == expected["component"]) & ~bom_sap.ITEM.isin(used)]
            sap_line = next(matches.itertuples(index=False), None)
            if sap_line is not None:
                used.add(sap_line.ITEM)
            results.append(line_result(excel_row, parent, alt, expected, sap_line,
                                       MISSING, "component not in SAP BOM"))

        for sap_line in bom_sap[~bom_sap.ITEM.isin(used)].itertuples(index=False):
            results.append(result_row("", parent, alt, sap_line.ITEM, sap_line.COMPONENT, EXTRA, sap=sap_line,
                                      message="in SAP BOM but not in Excel"))
    return results


# ---------------------------------------------------------------- change
def validate_change(df, sap, at=None):
    results = []
    headers_done = set()
    for idx, row in df.iterrows():
        if row.get(STATUS_COL, "") != "SUCCESS":
            continue
        excel_row = idx + 2
        parent = clean_component(row[PARENT])
        alt = clean_component(row[ALT_BOM])
        item = clean_item(row.get("Item", ""))
        expected = expected_line(row, "after", fallback_suffix="before")
        bom_sap = _bom(sap, parent, alt)
        if bom_sap.empty:
            check = NOT_VISIBLE if recent(row.get(UPDATED_AT_COL, ""), at) else MISSING
            results.append(result_row(excel_row, parent, alt, item, expected["component"], check, expected,
                                      message=f"BOM {parent} alt {alt} not found in SAP (Snowflake)"))
            continue

        if expected["component"]:
            if item:        # line found by item number in CS02: same item must now hold the after values
                sap_line = next(bom_sap[bom_sap.ITEM == item].itertuples(index=False), None)
                result = line_result(excel_row, parent, alt, expected, sap_line, MISSING,
                                     f"item {item} not in SAP BOM")
                if sap_line is not None and sap_line.COMPONENT != expected["component"]:
                    result["CHECK"] = MISMATCH
                    result["MESSAGE"] = "; ".join(filter(None, [
                        f"component {expected['component']} <> SAP {sap_line.COMPONENT}", result["MESSAGE"]]))
            else:           # ADD, or CHANGE found by Component before: look up the after component
                sap_line = next(bom_sap[bom_sap.COMPONENT == expected["component"]].itertuples(index=False), None)
                result = line_result(excel_row, parent, alt, expected, sap_line, MISSING,
                                     "component not in SAP BOM")
            results.append(result)

            before = clean_component(row.get("Component before", ""))
            if before and before != expected["component"] and (bom_sap.COMPONENT == before).any():
                results.append(result_row(excel_row, parent, alt, "", before, EXTRA,
                                          message=f"old component {before} still in SAP BOM"))

        base_before = clean_number(row.get("Base Qty before", ""))
        base = clean_number(row.get("Base Qty after", ""))
        if base is not None and base_before is not None and (parent, alt) not in headers_done:
            headers_done.add((parent, alt))
            results.append(header_result(excel_row, parent, alt, base, bom_sap))
    return results


VALIDATORS = {"create": validate_create, "change": validate_change}


def run(path, mode, conn=None, ask=True):
    """Validate the SUCCESS rows of `path`; writes sheet RESULT_SHEET; returns the result DataFrame."""
    df = read_input(path, dtype=str).fillna("")
    done = df[df[STATUS_COL] == "SUCCESS"] if STATUS_COL in df.columns else df.iloc[0:0]
    if done.empty:
        print("No SUCCESS rows to validate.")
        return pd.DataFrame(columns=RESULT_COLUMNS)
    with snowflake_session(conn) as sf:
        sap = bom_items(sf, done[PARENT].tolist())

    out = pd.DataFrame(VALIDATORS[mode](df, sap), columns=RESULT_COLUMNS)
    counts = out["CHECK"].value_counts().to_dict()
    print(f"{len(out)} checks: {counts}")
    for r in out[out["CHECK"] != OK].itertuples(index=False):
        print(f"  {r.CHECK:<16} {r[1]} alt {r[2]} item {r[3]} {r[4]}: {r.MESSAGE}")
    book = RequestWorkbook(path, ask=ask)
    book.replace_sheet(RESULT_SHEET, out)
    print(f"Saved sheet '{RESULT_SHEET}' in {book.save()}")
    return out
