"""components phase: assign the BOM components of one routing x alt BOM to operations in CA02.

Rules from SAP_automation/change_bom/routing.py (docs/routing.md), first match wins:
    packaging (carton, sheet, bag, silica, bubble, box)          -> 0030
    lubricant AND op 0030 work center is YMHI / YMHI-1 (exact)    -> 0030
    everything else                                               -> 0020
Pass 1 selects the rows planned for 0030, pass 2 every row still unassigned -> 0020. Saved also
when nothing was assigned (Skipped "No unassigned components on screen").
"""
from change_bom.model.result import StepResult
from change_bom.sap.screens import ca02
from change_bom.sap.session import SapError
from change_bom.steps.base import Step

DEFAULT_OPERATION = "0020"
PACKAGING_OPERATION = "0030"
PACKAGING_WORDS = ("carton", "sheet", "bag", "silica", "bubble", "box")
LUBRICANT_WORDS = ("lubricant",)
LUBRICANT_0030_WORK_CENTERS = ("YMHI", "YMHI-1")     # exact match
NO_UNASSIGNED = "No unassigned components on screen"


# ---------------------------------------------------------------- rules (one place each)
def is_trial(text):
    """Trial routing (description) / trial alt BOM (alt BOM text), covers MDTRIAL."""
    return "TRIAL" in (text or "").upper()


def is_packaging(description):
    # case-insensitive "contains", so plurals match too (box -> boxes, sheet -> sheets)
    text = (description or "").lower()
    return any(word in text for word in PACKAGING_WORDS)


def is_lubricant(description):
    text = (description or "").lower()
    return any(word in text for word in LUBRICANT_WORDS)


def is_lubricant_0030_routing(op_0030_wc):
    return (op_0030_wc or "").strip().upper() in LUBRICANT_0030_WORK_CENTERS


def planned_operation(description, op_0030_wc):
    """Operation for an unassigned component: (operation, reason)."""
    if is_packaging(description):
        return PACKAGING_OPERATION, "packaging"
    if is_lubricant(description) and is_lubricant_0030_routing(op_0030_wc):
        return PACKAGING_OPERATION, f"lubricant, op 0030 = {op_0030_wc}"
    return DEFAULT_OPERATION, ""


def skip_reason(routing):
    """Why this routing x alt BOM is not opened in SAP ("" = process it)."""
    if routing.deleted:
        return "Deleted routing"
    if is_trial(routing.description):
        return "Trial routing"
    if is_trial(routing.alt_bom_text):
        return "Trial alt BOM"
    if routing.total_items == 0:
        return "No BOM items (Snowflake)"
    if routing.unassigned == 0:
        return f"Already assigned (Snowflake): {routing.total_items} of {routing.total_items} components assigned"
    return ""


def summarize(assigned):
    """{"0030": [(row, "packaging"), (row, "lubricant, ...")], "0020": [...]} ->
    "0030: 2 rows (1 lubricant), 0020: 5 rows"."""
    parts = []
    for operation, rows in assigned.items():
        lubricant = sum(1 for _, reason in rows if reason.startswith("lubricant"))
        parts.append(f"{operation}: {len(rows)} rows" + (f" ({lubricant} lubricant)" if lubricant else ""))
    return ", ".join(parts)


# ---------------------------------------------------------------- SAP
def select_rows(sap, operation, op_0030_wc):
    """Tick the unassigned rows planned for `operation` (pass 2 = default: every unassigned row),
    untick rows still ticked from pass 1. Returns [(row, reason)] ticked.
    # from routing.py:select_components"""
    rows, more = ca02.component_rows(sap)
    selected = []
    for row, description, current in rows:
        planned, reason = planned_operation(description, op_0030_wc)
        select = current == "" and (operation == DEFAULT_OPERATION or planned == operation)
        if select or ca02.is_selected(sap, row):
            ca02.set_selected(sap, row, select)
        if select:
            selected.append((row, reason))
    if more:
        print(f"WARNING: component table has more rows than visible ({len(rows)}); rows below were not checked")
    return selected


def assign_components(sap, op_0030_wc):
    """Pass 1: planned 0030; pass 2: everything still unassigned -> 0020. {operation: [(row, reason)]}."""
    assigned = {}
    for operation in (PACKAGING_OPERATION, DEFAULT_OPERATION):
        rows = select_rows(sap, operation, op_0030_wc)
        if rows:
            ca02.assign_selected(sap, operation, rows[-1][0])
            assigned[operation] = rows
    return assigned


class AssignComponents(Step):
    name, phase = "AssignComponents", "components"

    def run(self, routing, ctx):
        sap = ctx.sap
        ca02.open_routing(sap, routing.material, routing.plant)
        if ca02.has_group_popup(sap):
            ca02.select_group(sap, routing.group)
        # no popup = material has only one group: SAP opens the header overview directly

        notes = []
        if ca02.has_header_overview(sap):
            ca02.open_header_row(sap, routing.counter)
        elif routing.group_size > 1:
            # SAP opened the only routing of the group directly: GrC can't be checked on screen
            raise SapError(f"Header overview not shown, but group {routing.group} has {routing.group_size} "
                           f"routings ({sap.where()})")
        else:
            notes.append("Single routing, no header overview.")

        ca02.open_component_allocation(sap, routing.alt_bom, routing.bom_count)
        assigned = assign_components(sap, routing.op_0030_wc)
        status = ca02.save(sap, f"CA02 {routing.key}")              # also when nothing was assigned
        note = " ".join(notes + [""])
        if not assigned:
            return StepResult.skipped(f"{note}{NO_UNASSIGNED}, saved. {status}".strip())
        return StepResult.done(f"{note}{summarize(assigned)}. {status}".strip())
