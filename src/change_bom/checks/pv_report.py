"""Read-only report: routings + production versions per material (Snowflake only, no SAP).

    change-bom check pv-report FILE      -> <FILE>_pv_report.xlsx next to it (FILE is not changed)

Input: first sheet, column "Material". Output sheets:
    Plan          one row per active routing x active alt BOM:
                  EXISTS <version> (same group + GrC + alt BOM) / TO CREATE / SKIP <reason>
    Routings      every routing of the materials (also deleted / trial / blocked material)
    Prod Versions existing production versions (MKAL, not deleted)
    Materials     per material: routings, alt BOMs, versions, status
Snowflake lags SAP by about 20 minutes: changes of the last minutes are not in it yet.
# from SAP_automation/change_bom/pv_report.py
"""
from change_bom.core.config import PLANT
from change_bom.core.db import snowflake_session
from change_bom.core.excel import with_suffix, write_sheets
from change_bom.pipelines import worklists as wl


def run(path, conn=None, plant=PLANT):
    materials = wl.first_sheet_materials(path)
    print(f"{len(materials)} materials from {path}")
    with snowflake_session(conn) as sf:
        plan, routings, versions, material_sheet = wl.version_plan(materials, *wl.load_report(sf, materials, plant))
    out = write_sheets({"Plan": plan, "Routings": routings, "Prod Versions": versions, "Materials": material_sheet},
                       with_suffix(path, "_pv_report"))
    if not plan.empty:
        print(plan["Action"].str.split(" ").str[0].value_counts().to_string())
    print(f"Written: {out}")
    return plan
