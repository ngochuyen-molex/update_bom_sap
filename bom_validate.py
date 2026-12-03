"""Validation: compare created / changed BOMs with SAP (Snowflake, read only).

    python bom_validate.py create [file]   CREATE_BOM sheet (default config.CHAIN_FILE)
    python bom_validate.py change [file]   CS02 change list (default config.CHANGE_BOM_FILE)

Only STATUS = SUCCESS rows are checked. Result sheet "Validation Result" in the same file
(source sheet untouched). Snowflake is ~20 min behind SAP: validate after that.

create  full BOM: every Excel component must be in SAP with the same qty / unit / scrap,
        no extra components in SAP, header base qty equal.
change  only the requested lines (people send just the line they edit): the line must now
        hold the "after" values. Other lines of the BOM are not checked.
"""
import sys
from datetime import datetime, timedelta
import pandas as pd
from config import CHAIN_FILE, CHANGE_BOM_FILE
from bom_sf import gui_unit, load_bom_items
from utils import clean_component, clean_item, clean_number, clean_text, numbers_equal
from workbook import (PARENT_COL, ALT_BOM_COL, CREATED_ALT_BOM_COL, STATUS_COL,
                      UPDATED_AT_COL, now, read_sheet, save_sheets)

RESULT_SHEET = "Validation Result"
LAG = timedelta(minutes=20)         # MLX_DATALAKE behind SAP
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


def recent(updated_at):
    try:
        return datetime.now() - datetime.strptime(clean_text(updated_at), "%Y-%m-%d %H:%M:%S") < LAG
    except ValueError:
        return False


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


# ---------- create ----------

def validate_create(df, sap):
    results = []
    boms = {}
    for idx, row in df.iterrows():
        if row.get(STATUS_COL, "") != "SUCCESS" or not clean_component(row.get("Component after", "")):
            continue
        parent = clean_component(row[PARENT_COL])
        alt = clean_text(row.get(CREATED_ALT_BOM_COL, "")) or clean_text(row[ALT_BOM_COL])
        boms.setdefault((parent, alt), []).append((idx + 2, row))

    for (parent, alt), rows in boms.items():
        bom_sap = sap[(sap.MATERIAL == parent) & (sap.ALT_BOM == alt)] if not sap.empty else sap
        first_row = rows[0][1]
        if bom_sap.empty:
            check = NOT_VISIBLE if recent(first_row.get(UPDATED_AT_COL, "")) else MISSING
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


# ---------- change ----------

def validate_change(df, sap):
    results = []
    headers_done = set()
    for idx, row in df.iterrows():
        if row.get(STATUS_COL, "") != "SUCCESS":
            continue
        excel_row = idx + 2
        parent = clean_component(row[PARENT_COL])
        alt = clean_text(row[ALT_BOM_COL])
        item = clean_item(row.get("Item", ""))
        expected = expected_line(row, "after", fallback_suffix="before")
        bom_sap = sap[(sap.MATERIAL == parent) & (sap.ALT_BOM == alt)] if not sap.empty else sap
        if bom_sap.empty:
            results.append(result_row(excel_row, parent, alt, item, expected["component"], MISSING, expected,
                                      message=f"BOM {parent} alt {alt} not found in SAP (Snowflake)"))
            continue

        if item:        # line found by item number in CS02: same item must now hold the after values
            sap_line = next(bom_sap[bom_sap.ITEM == item].itertuples(index=False), None)
            result = line_result(excel_row, parent, alt, expected, sap_line, MISSING, f"item {item} not in SAP BOM")
            if sap_line is not None and sap_line.COMPONENT != expected["component"]:
                result["CHECK"] = MISMATCH
                result["MESSAGE"] = "; ".join(filter(None, [
                    f"component {expected['component']} <> SAP {sap_line.COMPONENT}", result["MESSAGE"]]))
        else:           # ADD, or CHANGE found by Component before: look up the after component
            sap_line = next(bom_sap[bom_sap.COMPONENT == expected["component"]].itertuples(index=False), None)
            result = line_result(excel_row, parent, alt, expected, sap_line, MISSING, "component not in SAP BOM")
        results.append(result)

        before = clean_component(row.get("Component before", ""))
        if before and before != expected["component"] and (bom_sap.COMPONENT == before).any():
            results.append(result_row(excel_row, parent, alt, "", before, EXTRA,
                                      message=f"old component {before} still in SAP BOM"))

        base = clean_number(row.get("Base Qty after", ""))
        if base is not None and (parent, alt) not in headers_done:
            headers_done.add((parent, alt))
            results.append(header_result(excel_row, parent, alt, base, bom_sap))
    return results


def main():
    args = sys.argv[1:]
    mode = args[0].lower() if args else ""
    if mode not in ("create", "change"):
        print(__doc__)
        return
    path = args[1] if len(args) > 1 else (CHAIN_FILE if mode == "create" else CHANGE_BOM_FILE)
    print(f"Validate {mode}, file: {path}")

    df = read_sheet(path)
    done = df[df.get(STATUS_COL, "") == "SUCCESS"] if STATUS_COL in df.columns else df.iloc[0:0]
    if done.empty:
        print("No SUCCESS rows to validate.")
        return
    sap = load_bom_items(done[PARENT_COL].tolist())

    results = (validate_create if mode == "create" else validate_change)(df, sap)
    out = pd.DataFrame(results, columns=RESULT_COLUMNS)
    counts = out["CHECK"].value_counts().to_dict()
    print(f"{len(out)} checks: {counts}")
    for r in out[out["CHECK"] != OK].itertuples(index=False):
        print(f"  {r.CHECK:<16} {r[1]} alt {r[2]} item {r[3]} {r[4]}: {r.MESSAGE}")
    if save_sheets(path, {RESULT_SHEET: out}):
        print(f"Saved sheet '{RESULT_SHEET}' in {path}")


if __name__ == "__main__":
    main()
