import os
import time
from connect import get_session, slow_from_args, SAPConnectionError
from workbook import load_excel
from bom import *
from bom_create import enter_item          # same line entry as create BOM (L / component / qty / unit)

from config import CHANGE_BOM_FILE as INPUT_FILE


def add_log(df, idx, message):
    print(message)
    df.at[idx, "LOG"] += f"{message}\n"

def save_progress(df):
    temp_file = INPUT_FILE.replace(".xlsx", "_result.xlsx")
    df.to_excel(temp_file, index=False, engine="openpyxl")
    os.replace(temp_file, INPUT_FILE)

def main():
    try:
        # --------------------------------------------------
        # Connect to SAP
        # --------------------------------------------------
        session = get_session(slow=slow_from_args())     # python bom_update_main.py slow
        print(f"Connected to SAP system {session.Info.SystemName}")


        # --------------------------------------------------
        # Load Excel
        # --------------------------------------------------
        df = load_excel(INPUT_FILE)

        # Reset result columns for this run
        df["STATUS"] = ""
        df["MESSAGE"] = ""
        df["LOG"] = ""

        print(f"Loaded {len(df)} rows")

        # --------------------------------------------------
        # Loop through Excel rows
        # --------------------------------------------------
        for idx, row in df.iterrows():
            open_cs02(session)
            try:
                print("=" * 80)

                df.at[idx, "STATUS"] = "PROCESSING"
                df.at[idx, "MESSAGE"] = ""
                add_log(df, idx, f"Processing row {idx + 1}")

                # ------------------------------------------
                # Check blank row
                # ------------------------------------------
                if is_blank_row(row):
                    df.at[idx, "STATUS"] = "SKIPPED"
                    df.at[idx, "MESSAGE"] = "Blank row"
                    add_log(df, idx, f"Skipping blank row {idx + 1}")
                    continue

                # ------------------------------------------
                # What to do: ADD (no Component before / Item) or CHANGE
                # See docs/change_bom_rate.md, section 0.
                # ------------------------------------------
                component_before = clean_component(row.get("Component before"))
                component_after = clean_component(row.get("Component after"))
                is_add = not component_before and not clean_item(row.get("Item"))
                changes = what_changed(row)
                scrap_after = clean_number(row.get(SCRAP_AFTER_COL)) or 0.0

                if not is_add and not changes:
                    df.at[idx, "STATUS"] = "SKIPPED"
                    df.at[idx, "MESSAGE"] = "Component, qty and scrap unchanged"
                    add_log(df, idx, "Skip - Component, qty and scrap unchanged")
                    continue
                if is_add and not component_after:
                    raise ValueError("Component before and Component after are both blank.")

                add_log(df, idx, f"{'ADD' if is_add else 'CHANGE'}: {', '.join(sorted(changes)) or 'new line'}")

                # ------------------------------------------
                # Open BOM
                # ------------------------------------------
                add_log(df, idx, "About to open BOM")
                open_bom(
                    session=session,
                    material=row["Parent Material"],
                    alt_bom=row["Alternative BOM"],
                    component=row["Component before"],
                    item=row.get("Item"))
                add_log(df, idx, "BOM opened successfully")
                done = []

                if is_add:
                    # ------------------------------------------
                    # ADD a new line: L / component / qty / unit (+ scrap)
                    # ------------------------------------------
                    if component_in_bom(session, component_after):
                        df.at[idx, "STATUS"] = "SKIPPED"
                        df.at[idx, "MESSAGE"] = f"Component {component_after} already in BOM"
                        add_log(df, idx, f"Skip - component {component_after} already in BOM")
                        continue
                    row_idx = first_empty_row(session)
                    add_log(df, idx, f"Adding on empty visible row {row_idx}")
                    enter_item(session, row_idx, component_after,
                               row["BOM rate after"], row["Unit after"])
                    press_enter(session)
                    done.append(f"added {component_after} {clean_text(row['BOM rate after'])} "
                                f"{clean_text(row['Unit after'])}")
                    if scrap_after:
                        row_idx = find_component_row(session, component_after)   # fresh row after Enter
                        open_item_detail(session, row_idx)
                        update_item_scrap(session, scrap_after)
                        back_to_item_list(session)
                        done.append(f"scrap {format_number(scrap_after)}")
                    add_log(df, idx, "Line added")
                else:
                    # ------------------------------------------
                    # CHANGE an existing line
                    # Item filled -> find by item; Item blank -> find by
                    # Component before. See docs/change_bom_rate.md, section 1.
                    # ------------------------------------------
                    add_log(df, idx, "About to find matching item")
                    target_item = row.get("Item")
                    if clean_item(target_item):
                        match_method = "item number"
                        row_idx = find_item_row(session=session, target_item=target_item)
                    else:
                        match_method = "Component before"
                        row_idx = find_component_row(
                            session=session, target_component=row.get("Component before"))
                    add_log(df, idx, f"Matched SAP visible row {row_idx} using {match_method}")

                    check_current_bom_status(session=session, row_idx=row_idx, excel_row=row)
                    add_log(df, idx, "Component before matched")

                    # Only what changed is typed
                    if "component" in changes:
                        update_component(session=session, row_idx=row_idx,
                                         component_after=row["Component after"])
                        done.append(f"component {component_before} -> {component_after}")
                    if "qty" in changes:
                        update_quantity(session=session, row_idx=row_idx,
                                        qty_after=row["BOM rate after"])
                        done.append(f"qty {clean_text(row['BOM rate before'])} -> "
                                    f"{clean_text(row['BOM rate after'])}")
                    if "component" in changes or "qty" in changes:
                        press_enter(session)                 # SAP checks the new values
                        add_log(df, idx, "Component / qty entered")

                    if "scrap" in changes:
                        # Item detail: check scrap before, enter scrap after, back
                        row_idx = find_component_row(session, component_after or component_before)
                        open_item_detail(session, row_idx)
                        current = get_item_scrap(session)
                        expected = clean_number(row.get(SCRAP_BEFORE_COL)) or 0.0
                        if not numbers_equal(current, expected, 3):
                            back_to_item_list(session)
                            raise ValueError(f"Scrap mismatch. SAP={format_number(current)}, "
                                             f"Excel before={format_number(expected)}. Nothing saved.")
                        update_item_scrap(session, scrap_after)
                        back_to_item_list(session)
                        done.append(f"scrap {format_number(current)} -> {format_number(scrap_after)}")
                        add_log(df, idx, "Scrap entered")

                press_enter(session)
                press_enter(session)

                add_log(df, idx, "SAP changes confirmed")

                time.sleep(2)
                save_bom(session)

                df.at[idx, "STATUS"] = "SUCCESS"
                df.at[idx, "MESSAGE"] = "BOM saved: " + "; ".join(done)
                add_log(df, idx, f"BOM saved successfully: {'; '.join(done)}")

            except Exception as e:
                error_message = str(e)

                df.at[idx, "STATUS"] = "FAILED"
                df.at[idx, "MESSAGE"] = error_message
                add_log(df, idx, f"FAILED row {idx + 1}: {error_message}")

            finally:
                try:
                    save_progress(df)
                    print(f"Excel progress saved after row {idx + 1}")

                except Exception as save_error:
                    print(f"Could not save Excel after row {idx + 1}: {save_error}")
                    print("Make sure the Excel file is closed.")

    except SAPConnectionError as e:
        print(f"SAP Connection Error: {e}")

    except Exception as e:
        print(f"Unexpected Error: {e}")


if __name__ == "__main__":
    main()