"""bom phase: create a BOM in CS01, change / add a line and the base quantity in CS02.

Flow from SAP_automation/change_bom/bom_create_main.py:create_bom and bom_update_main.py:main
(docs/change_bom_rate.md section 0). Save is pressed only as the very last action: any error
before it leaves SAP without saving (runner resets the screen).
"""
import time

from change_bom.core.clean import clean_component, numbers_equal
from change_bom.model.enums import Action, Change
from change_bom.model.result import StepResult
from change_bom.sap.screens import cs01, cs02
from change_bom.sap.screens.bom_common import format_number, format_quantity
from change_bom.sap.session import SapError
from change_bom.steps.base import Step

SAVE_WAIT = 2           # seconds before Save, as in the old scripts
CREATED_ALT_BOM = "Created Alt BOM"     # result column of the create file


class CreateBom(Step):
    """One BOM of the create file: CS01 -> items -> header base qty -> Save."""
    name = "CreateBom"

    def applies(self, row):
        return row.request.action is Action.CREATE

    def run(self, row, ctx):
        request, sap = row.request, ctx.sap
        cs01.open_new_bom(sap, request.parent, plant=ctx.plant)
        alt_bom = cs01.created_alt_bom(sap)
        cs01.enter_items(sap, request.items)
        sap.enter()                         # confirm item entries / warnings
        sap.enter()
        cs01.open_header(sap)
        cs01.set_base_qty(sap, request.base_qty)
        time.sleep(SAVE_WAIT)
        status = cs01.save(sap, f"CS01 {request.key}")
        row.output[CREATED_ALT_BOM] = alt_bom
        message = f"alt BOM {alt_bom} created, {len(request.items)} items, base qty " \
                  f"{format_quantity(request.base_qty)}. {status}".strip()
        if alt_bom != request.alt_bom:
            message += f" WARNING: SAP alt BOM {alt_bom}, Excel alt BOM {request.alt_bom}."
        return StepResult.done(message)


class ChangeBom(Step):
    """One line of the change file: add a line, or change component / qty / scrap of an existing
    line (checked against SAP first), and the header base qty; one Save."""
    name = "ChangeBom"

    def applies(self, row):
        return row.request.action is Action.CHANGE

    def prepare(self, rows, ctx):
        """A new base qty on several rows of one BOM is typed once, on its first row."""
        first = {}
        for row in sorted(rows, key=lambda r: r.request.excel_row):
            request = row.request
            if Change.BASE_QTY not in request.changes:
                continue
            key = (request.parent, request.alt_bom)
            if key in first:
                row.plan.warnings.append(f"base qty is changed on row {first[key]}")
            else:
                first[key] = request.excel_row
                row.plan.base_qty = True

    def plan(self, row, ctx):
        if set(row.request.changes) - {Change.BASE_QTY} or row.plan.base_qty:
            return
        if Change.BASE_QTY in row.request.changes:
            row.plan.skip[self.name] = "; ".join(row.plan.warnings)     # base qty done on another row
        else:
            row.plan.skip[self.name] = "Component, qty and scrap unchanged"

    def run(self, row, ctx):
        request, sap = row.request, ctx.sap
        cs02.open_bom(sap, request.parent, request.alt_bom, plant=ctx.plant)
        done = []
        if request.is_add:
            if not cs02.component_in_bom(sap, request.component_after):
                add_line(sap, request, done)
            elif not row.plan.base_qty:
                return StepResult.skipped(f"Component {request.component_after} already in BOM")
            else:
                done.append(f"component {request.component_after} already in BOM")
        elif set(request.changes) & {Change.COMPONENT, Change.QTY, Change.SCRAP}:
            change_line(sap, request, done)
        if row.plan.base_qty:
            change_base_qty(sap, request, done)

        sap.enter()                         # confirm SAP messages
        sap.enter()
        time.sleep(SAVE_WAIT)
        status = cs02.save(sap, f"CS02 {request.key}")
        return StepResult.done(f"BOM saved: {'; '.join(done)}. {status}".strip())


def add_line(sap, request, done):
    """New line on the first empty row: L / component / qty / unit, then scrap in the item detail."""
    row = cs02.first_empty_row(sap)
    cs02.enter_item(sap, row, request.component_after, request.qty_after, request.unit_after)
    sap.enter()
    done.append(f"added {request.component_after} {format_quantity(request.qty_after)} {request.unit_after}")
    if request.scrap_after:
        row = cs02.find_component_row(sap, request.component_after)     # fresh row after Enter
        cs02.open_item_detail(sap, row)
        cs02.set_item_scrap(sap, request.scrap_after)
        cs02.back_to_item_list(sap)
        done.append(f"scrap {format_number(request.scrap_after)}")


def change_line(sap, request, done):
    """Find the line (Item, else Component before), check Component before, type only what changed."""
    if request.item:
        row = cs02.find_item_row(sap, request.item)
    else:
        row = cs02.find_component_row(sap, request.component_before)
    current = cs02.component(sap, row)
    if clean_component(current) != request.component_before:
        raise SapError(f"Component mismatch. SAP={current}, Excel before={request.component_before}")

    if Change.COMPONENT in request.changes:
        cs02.set_component(sap, row, request.component_after)
        done.append(f"component {request.component_before} -> {request.component_after}")
    if Change.QTY in request.changes:
        cs02.set_quantity(sap, row, request.qty_after)
        done.append(f"qty {format_quantity(request.qty_before) if request.qty_before is not None else ''}"
                    f" -> {format_quantity(request.qty_after)}")
    if {Change.COMPONENT, Change.QTY} & request.changes:
        sap.enter()                         # SAP checks the new values

    if Change.SCRAP in request.changes:
        row = cs02.find_component_row(sap, request.component_after or request.component_before)
        cs02.open_item_detail(sap, row)
        current_scrap = cs02.item_scrap(sap)
        if not numbers_equal(current_scrap, request.scrap_before, 3):
            raise SapError(f"Scrap mismatch. SAP={format_number(current_scrap)}, "
                           f"Excel before={format_number(request.scrap_before)}. Nothing saved.")
        cs02.set_item_scrap(sap, request.scrap_after)
        cs02.back_to_item_list(sap)
        done.append(f"scrap {format_number(current_scrap)} -> {format_number(request.scrap_after)}")


def change_base_qty(sap, request, done):
    """Header: check Base Qty before against SAP, then type Base Qty after."""
    cs02.open_header(sap)
    current = cs02.base_qty(sap)
    if not numbers_equal(current, request.base_qty_before, 3):
        raise SapError(f"Base qty mismatch. SAP={current}, Excel before={request.base_qty_before}. Nothing saved.")
    cs02.set_base_qty(sap, request.base_qty_after)
    done.append(f"base qty {format_quantity(current)} -> {format_quantity(request.base_qty_after)}")
