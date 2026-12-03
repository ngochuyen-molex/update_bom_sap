"""Work lists of the routing tasks + their result sheets (same sheets / columns as before).

    assign  chain     new alt BOMs of the create file (Sheet1 SUCCESS + Created Alt BOM) x their
                      routings (Snowflake)                                  -> "Routing Result"
            materials materials of the first sheet ("Material") x every active alt BOM, current
                      allocation from Snowflake                             -> "Result" + "Preview"
    versions chain    routings of "Routing Result" that were assigned       -> "Prod Version Result"
            materials every active routing x active alt BOM (Snowflake, MKAL pre-check)
                                                                            -> "Prod Version Result"
# from SAP_automation/change_bom/routing_main.py, production_version.py, pv_report.py
"""
import pandas as pd

from change_bom.core.clean import clean_component, clean_text
from change_bom.core.excel import read_input
from change_bom.data import routing as routing_data
from change_bom.model.routing import PENDING, SKIPPED, SUCCESS, ProductionVersion, Routing
from change_bom.pipelines.workbook import STATUS_COL, now
from change_bom.steps.assign import NO_UNASSIGNED, is_trial, planned_operation, skip_reason
from change_bom.steps.bom import CREATED_ALT_BOM
from change_bom.steps.production_version import version_text

ROUTING_SHEET = "Routing Result"
ALTBOM_SHEET, PREVIEW_SHEET = "Result", "Preview"
VERSION_SHEET = "Prod Version Result"
MATERIAL_COLUMN = "Material"

ROUTING_COLUMNS = ["Material", "Group", "GrC", "Description", "Alt BOM", "Alt BOM Text",
                   "Op 0030 WC", "Unassigned (Snowflake)", "STATUS", "MESSAGE", "Updated At"]
PREVIEW_COLUMNS = ["Material", "Group", "GrC", "Alt BOM", "Op 0030 WC", "Item", "Component",
                   "Component Description", "Current Operation", "Planned"]
VERSION_COLUMNS = ["Material", "Group", "GrC", "Description", "Alt BOM", "Version Text",
                   "New Version", "STATUS", "MESSAGE", "Updated At"]


def _cell(row, column):
    value = row.get(column, "")
    return "" if pd.isna(value) else str(value).strip()


def counter(value):
    return clean_component(value) or "0"


# ---------------------------------------------------------------- result rows <-> entries
def routing_row(r):
    return {"Material": r.material, "Group": r.group, "GrC": r.counter, "Description": r.description,
            "Alt BOM": r.alt_bom, "Alt BOM Text": r.alt_bom_text, "Op 0030 WC": r.op_0030_wc,
            "Unassigned (Snowflake)": "" if r.unassigned < 0 else r.unassigned,
            "STATUS": r.status, "MESSAGE": r.message, "Updated At": r.updated_at or now()}


def routings_from_sheet(df):
    """Result sheet -> Routing entries (continue: no Snowflake). # from routing_main.py:entries_from_result"""
    with_group = df[df["Group"] != ""]
    group_sizes = with_group.groupby(["Material", "Group"])["GrC"].nunique().to_dict()
    bom_counts = with_group.groupby("Material")["Alt BOM"].nunique().to_dict()
    entries = []
    for _, row in df.iterrows():
        unassigned, alt_bom = _cell(row, "Unassigned (Snowflake)"), _cell(row, "Alt BOM")
        material, group = _cell(row, "Material"), _cell(row, "Group")
        entries.append(Routing(
            material=material, group=group, counter=_cell(row, "GrC"), description=_cell(row, "Description"),
            alt_bom=alt_bom, alt_bom_text=_cell(row, "Alt BOM Text"), op_0030_wc=_cell(row, "Op 0030 WC"),
            group_size=int(group_sizes.get((material, group), 1)),
            bom_count=max(int(bom_counts.get(material, 1)), int(alt_bom or 1) if alt_bom.isdigit() else 1),
            unassigned=int(float(unassigned)) if unassigned else -1,
            status=_cell(row, STATUS_COL), message=_cell(row, "MESSAGE"), updated_at=_cell(row, "Updated At")))
    return entries


def version_row(pv):
    return {"Material": pv.material, "Group": pv.group, "GrC": pv.counter, "Description": pv.description,
            "Alt BOM": pv.alt_bom, "Version Text": pv.text, "New Version": pv.version,
            "STATUS": pv.status, "MESSAGE": pv.message, "Updated At": pv.updated_at or now()}


def versions_from_sheet(df):
    """# from production_version.py:versions_from_result"""
    entries = []
    for _, row in df.iterrows():
        entries.append(ProductionVersion(
            material=_cell(row, "Material"), group=_cell(row, "Group"), counter=_cell(row, "GrC"),
            description=_cell(row, "Description"), alt_bom=_cell(row, "Alt BOM"),
            text=_cell(row, "Version Text"), version=_cell(row, "New Version"),
            status=_cell(row, STATUS_COL), message=_cell(row, "MESSAGE"), updated_at=_cell(row, "Updated At")))
    return entries


def keep_previous_success(entries, previous):
    """Rebuild: entries that were SUCCESS before stay SUCCESS (never done twice), with their message /
    version / timestamp. Returns how many were kept. # from routing_main / production_version keep_previous_success"""
    done = {e.match_key: e for e in previous if e.status == SUCCESS}
    kept = 0
    for e in entries:
        old = done.get(e.match_key)
        if old is not None:
            e.status, e.message, e.updated_at = SUCCESS, old.message, old.updated_at
            if isinstance(e, ProductionVersion):
                e.text, e.version = old.text, old.version
            kept += 1
    return kept


def _missing(materials, entries, message):
    found = {e.material for e in entries}
    return [Routing(material=m, group="", counter="", status=SKIPPED, message=message)
            for m in materials if m not in found]


def _set_skip_or_pending(entries, pending_message):
    for e in entries:
        reason = skip_reason(e)
        e.status, e.message = (SKIPPED, reason) if reason else (PENDING, pending_message(e))


def first_sheet_materials(path):
    df = read_input(path, dtype=str).fillna("")
    if MATERIAL_COLUMN not in df.columns:
        raise ValueError(f"Column '{MATERIAL_COLUMN}' not found in {path}. Columns: {list(df.columns)}")
    return list(dict.fromkeys(m for m in (clean_component(v) for v in df[MATERIAL_COLUMN]) if m))


def _routing_index(routings_df):
    group_sizes = routings_df.groupby(["MATERIAL", "ROUTING_GROUP"]).size().to_dict()
    return group_sizes


def _wc_index(wcs):
    return {(r.MATERIAL, r.ROUTING_GROUP, r.GROUP_COUNTER): r.WORK_CENTER for r in wcs.itertuples(index=False)}


# ---------------------------------------------------------------- assign: chain (new BOMs)
def new_boms(path):
    """[(material, created alt BOM)] of the BOMs created in phase 1 (STATUS SUCCESS in Sheet1)."""
    df = read_input(path, dtype=str).fillna("")
    if STATUS_COL not in df.columns or CREATED_ALT_BOM not in df.columns:
        raise ValueError(f"No phase 1 result columns in the first sheet of {path}: run `change-bom create` first")
    boms = []
    for _, row in df.iterrows():
        if _cell(row, STATUS_COL) != SUCCESS:
            continue
        material = clean_component(_cell(row, "Parent Material"))
        alt_bom = clean_component(_cell(row, CREATED_ALT_BOM) or _cell(row, "Alternative BOM"))
        if material and alt_bom and (material, alt_bom) not in boms:
            boms.append((material, alt_bom))
    return boms


def chain_routings(path, conn, plant):
    """Only the new alt BOM: it is not in Snowflake yet (~20 min lag), so no allocation check;
    routings existed before, so the lag does not matter for them.
    # from routing_main.py:build_newbom_worklist + routing_sf.load_routing_list"""
    boms = new_boms(path)
    materials = sorted({m for m, _ in boms})
    print(f"{len(boms)} new BOMs (STATUS SUCCESS in the first sheet), {len(materials)} materials")
    routings = routing_data.routings(conn, materials, plant)
    wcs = _wc_index(routing_data.op_0030_work_centers(conn, materials, plant))
    sizes = _routing_index(routings)
    entries = []
    for material, alt_bom in boms:
        for r in routings[routings["MATERIAL"] == material].itertuples(index=False):
            entries.append(Routing(
                material=material, group=r.ROUTING_GROUP, counter=r.GROUP_COUNTER,
                description=(r.ROUTING_DESCRIPTION or "").strip(), plant=plant,
                group_size=int(sizes.get((material, r.ROUTING_GROUP), 1)), deleted=r.ROUTING_DELETED == "X",
                alt_bom=alt_bom, bom_count=max(1, int(alt_bom)) if alt_bom.isdigit() else 1,  # alt n -> >= n BOMs
                op_0030_wc=wcs.get((material, r.ROUTING_GROUP, r.GROUP_COUNTER), "")))
    _set_skip_or_pending(entries, lambda e: "New alt BOM")
    return entries + _missing(materials, entries, "No routing in MLX_DATALAKE")


# ---------------------------------------------------------------- assign: materials (existing BOMs)
def material_routings(path, conn, plant):
    """Every routing x every active alt BOM, with the current allocation. Returns (entries, preview df).
    # from routing_main.py:build_altbom_worklist + routing_sf.load_assignment_worklist"""
    materials = first_sheet_materials(path)
    print(f"{len(materials)} materials")
    routings = routing_data.routings(conn, materials, plant)
    alt_boms = routing_data.alt_boms(conn, materials, plant)
    wcs = _wc_index(routing_data.op_0030_work_centers(conn, materials, plant))
    items = routing_data.allocation(conn, materials, plant)
    sizes = _routing_index(routings)

    boms_by_material = {}
    for b in alt_boms.itertuples(index=False):
        boms_by_material.setdefault(b.MATERIAL, []).append((b.ALT_BOM, b.ALT_BOM_TEXT))
    counts = {}
    if not items.empty:
        for key, group in items.groupby(["MATERIAL", "ROUTING_GROUP", "GROUP_COUNTER", "ALT_BOM"]):
            counts[key] = (int((group["OPERATION"] == "").sum()), len(group))

    entries = []
    for r in routings.itertuples(index=False):
        boms = sorted(boms_by_material.get(r.MATERIAL, []), key=lambda b: int(b[0]) if b[0].isdigit() else 0)
        for alt_bom, alt_text in boms:
            unassigned, total = counts.get((r.MATERIAL, r.ROUTING_GROUP, r.GROUP_COUNTER, alt_bom), (0, 0))
            entries.append(Routing(
                material=r.MATERIAL, group=r.ROUTING_GROUP, counter=r.GROUP_COUNTER,
                description=(r.ROUTING_DESCRIPTION or "").strip(), plant=plant,
                group_size=int(sizes.get((r.MATERIAL, r.ROUTING_GROUP), 1)), deleted=r.ROUTING_DELETED == "X",
                alt_bom=alt_bom, alt_bom_text=alt_text, bom_count=len(boms),
                op_0030_wc=wcs.get((r.MATERIAL, r.ROUTING_GROUP, r.GROUP_COUNTER), ""),
                unassigned=unassigned, total_items=total))
    _set_skip_or_pending(entries, lambda e: f"{e.unassigned} unassigned")
    missing = _missing(materials, entries, "No routing or no active alt BOM (usage 1) in MLX_DATALAKE")
    return entries + missing, preview(entries, items)


def preview(entries, items):
    """Planned operation per component of the PENDING entries. # from routing_main.py:preview_rows"""
    todo = {e.match_key: e for e in entries if e.status == PENDING}
    rows = []
    for it in items.itertuples(index=False):
        e = todo.get((it.MATERIAL, it.ROUTING_GROUP, it.GROUP_COUNTER, it.ALT_BOM))
        if e is None:
            continue
        if it.OPERATION:
            planned = f"already {it.OPERATION}"
        else:
            operation, reason = planned_operation(it.COMPONENT_DESCRIPTION, e.op_0030_wc)
            planned = f"{operation} ({reason})" if reason else operation
        rows.append({"Material": e.material, "Group": e.group, "GrC": e.counter, "Alt BOM": e.alt_bom,
                     "Op 0030 WC": e.op_0030_wc, "Item": it.ITEM, "Component": it.COMPONENT,
                     "Component Description": it.COMPONENT_DESCRIPTION, "Current Operation": it.OPERATION,
                     "Planned": planned})
    rows.sort(key=lambda r: (r["Material"], r["Group"], int(r["GrC"] or 0), int(r["Alt BOM"] or 0), str(r["Item"])))
    return pd.DataFrame(rows, columns=PREVIEW_COLUMNS)


# ---------------------------------------------------------------- versions: chain (Routing Result)
def chain_versions(routing_df):
    """One version per routing x new alt BOM of phase 2 - no Snowflake. Routings phase 2 did not
    finish are Skipped "Waiting for ..." and picked up by the next run.
    # from production_version.py:build_worklist (A2 fixed: "No unassigned" anywhere in MESSAGE)"""
    versions = []
    for _, row in routing_df.iterrows():
        pv = ProductionVersion(material=_cell(row, "Material"), group=_cell(row, "Group"), counter=_cell(row, "GrC"),
                               description=_cell(row, "Description"), alt_bom=_cell(row, "Alt BOM"))
        status, message = _cell(row, STATUS_COL), _cell(row, "MESSAGE")
        if not pv.group:
            pv.status, pv.message = SKIPPED, message or "No routing"
        elif message.startswith("Deleted routing"):
            pv.status, pv.message = SKIPPED, "Deleted routing"
        elif is_trial(pv.description):
            pv.status, pv.message = SKIPPED, "Trial routing, no production version"
        elif status == SUCCESS or NO_UNASSIGNED in message:
            pv.status, pv.message = PENDING, ""
        else:
            pv.status, pv.message = SKIPPED, f"Waiting for routing assignment (STATUS {status})"
        versions.append(pv)
    return versions


# ---------------------------------------------------------------- versions: materials (Snowflake)
def routing_skip_reason(r, material_status):
    """# from pv_report.py:routing_skip_reason"""
    status, deleted = material_status.get(r.MATERIAL, ("", ""))
    if status == "E3":
        return "Material status E3 (not active in this plant)"
    if deleted == "X":
        return "Material flagged for deletion"
    if r.ROUTING_DELETED == "X":
        return "Deleted routing (DELKZ)"
    if is_trial(r.ROUTING_DESCRIPTION or ""):
        return "Trial routing"
    return ""


def load_report(conn, materials, plant):
    return (routing_data.routings(conn, materials, plant), routing_data.alt_boms(conn, materials, plant),
            routing_data.production_versions(conn, materials, plant),
            routing_data.material_status(conn, materials, plant))


def version_plan(materials, routings, alt_boms, versions, status):
    """Plan / Routings / Prod Versions / Materials DataFrames. # from pv_report.py:build"""
    material_status = {r.MATERIAL: (r.MATERIAL_STATUS, r.MATERIAL_DELETED) for r in status.itertuples(index=False)}
    boms = {}
    for b in alt_boms.itertuples(index=False):
        boms.setdefault(b.MATERIAL, []).append((b.ALT_BOM, b.ALT_BOM_TEXT))
    existing = {}
    for v in versions.itertuples(index=False):
        existing.setdefault((v.MATERIAL, v.ROUTING_GROUP, v.GROUP_COUNTER, v.ALT_BOM), []).append(v.VERSION)

    routing_rows, plan_rows = [], []
    for r in routings.itertuples(index=False):
        reason = routing_skip_reason(r, material_status)
        routing_rows.append({
            "Material": r.MATERIAL, "Group": r.ROUTING_GROUP, "GrC": r.GROUP_COUNTER,
            "Description": r.ROUTING_DESCRIPTION, "Deleted (DELKZ)": r.ROUTING_DELETED,
            "Material Status": material_status.get(r.MATERIAL, ("", ""))[0],
            "Active": "N" if reason else "Y", "Reason": reason})
        material_boms = sorted(boms.get(r.MATERIAL, []), key=lambda b: int(b[0]) if b[0].isdigit() else 0)
        if not material_boms:
            plan_rows.append({"Material": r.MATERIAL, "Group": r.ROUTING_GROUP, "GrC": r.GROUP_COUNTER,
                              "Description": r.ROUTING_DESCRIPTION, "Alt BOM": "", "Alt BOM Text": "",
                              "Planned Text": "", "Existing Version": "",
                              "Action": f"SKIP {reason or 'No active alt BOM (usage 1, status 01)'}"})
            continue
        for alt_bom, alt_text in material_boms:
            found = existing.get((r.MATERIAL, r.ROUTING_GROUP, r.GROUP_COUNTER, alt_bom), [])
            try:
                text = version_text(r.ROUTING_DESCRIPTION or "", alt_bom, r.MATERIAL)
            except ValueError as e:
                text = f"(too long) {e}"
            if reason:
                action = f"SKIP {reason}"
            elif is_trial(alt_text):
                action = "SKIP Trial alt BOM"
            elif found:
                action = f"EXISTS {', '.join(found)}"
            elif text.startswith("(too long)"):
                action = "SKIP Text longer than 40"
            else:
                action = "TO CREATE"
            plan_rows.append({"Material": r.MATERIAL, "Group": r.ROUTING_GROUP, "GrC": r.GROUP_COUNTER,
                              "Description": r.ROUTING_DESCRIPTION, "Alt BOM": alt_bom, "Alt BOM Text": alt_text,
                              "Planned Text": text, "Existing Version": ", ".join(found), "Action": action})

    plan = pd.DataFrame(plan_rows, columns=["Material", "Group", "GrC", "Description", "Alt BOM",
                                            "Alt BOM Text", "Planned Text", "Existing Version", "Action"])
    known = set(routings["MATERIAL"]) if not routings.empty else set()
    material_rows = []
    for m in materials:
        st, dl = material_status.get(m, ("", ""))
        mp = plan[plan["Material"] == m]
        material_rows.append({
            "Material": m, "Material Status": st, "Material Deleted": dl,
            "Routings": int((routings["MATERIAL"] == m).sum()) if not routings.empty else 0,
            "Active Routings": sum(1 for x in routing_rows if x["Material"] == m and x["Active"] == "Y"),
            "Active Alt BOMs": len(boms.get(m, [])),
            "Existing Versions": int((versions["MATERIAL"] == m).sum()) if not versions.empty else 0,
            "To Create": int((mp["Action"] == "TO CREATE").sum()),
            "Exists": int(mp["Action"].str.startswith("EXISTS").sum()),
            "Note": "" if m in known else "No routing in MLX_DATALAKE"})
    version_sheet = versions.rename(columns={
        "MATERIAL": "Material", "VERSION": "Version", "VERSION_TEXT": "Text", "ROUTING_TYPE": "Routing Type",
        "ROUTING_GROUP": "Group", "GROUP_COUNTER": "GrC", "ALT_BOM": "Alt BOM", "BOM_USAGE": "BOM Usage",
        "VALID_FROM": "Valid From", "VALID_TO": "Valid To", "LOCKED": "Locked"})
    return plan, pd.DataFrame(routing_rows), version_sheet, pd.DataFrame(material_rows)


def material_versions(path, conn, plant):
    """Every active routing x active alt BOM; a version already in MKAL is Skipped (Snowflake lags
    ~20 min and there is no check in SAP). # from production_version.py:build_materials_worklist"""
    materials = first_sheet_materials(path)
    print(f"{len(materials)} materials from the first sheet of {path}")
    plan = version_plan(materials, *load_report(conn, materials, plant))[0]
    versions = []
    for _, row in plan.fillna("").iterrows():
        pv = ProductionVersion(material=row["Material"], group=row["Group"], counter=row["GrC"],
                               description=row["Description"], alt_bom=row["Alt BOM"])
        action = row["Action"]
        if action == "TO CREATE":
            pv.status, pv.text = PENDING, row["Planned Text"]
        elif action.startswith("EXISTS"):
            pv.version = row["Existing Version"]
            pv.status, pv.message = SKIPPED, f"Production version exists (Snowflake, {pv.version})"
        else:
            pv.status, pv.message = SKIPPED, clean_text(action.removeprefix("SKIP "))
        versions.append(pv)
    return versions
