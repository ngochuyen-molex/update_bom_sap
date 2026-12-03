"""Work center phase: efficiency (ME) / utilization (MU) in CR02.
# from SAP_automation/change_bom/update_workcenter_efficiency.py:main
"""
from change_bom.model.enums import Action
from change_bom.model.result import StepResult
from change_bom.sap.screens import cr02
from change_bom.steps.base import Step


class UpdateWorkCenter(Step):
    name = "UpdateWorkCenter"

    def applies(self, row):
        return row.request.action is Action.WORK_CENTER

    def plan(self, row, ctx):
        if not (row.request.efficiency or row.request.utilization):
            row.plan.skip[self.name] = "Both ME and MU are blank; no update performed"

    def run(self, row, ctx):
        request, sap = row.request, ctx.sap
        cr02.open_capacity(sap, request.work_center)
        cr02.set_capacity(sap, request.efficiency, request.utilization)
        status = cr02.save(sap, f"CR02 {request.work_center}")
        updated = [n for n, v in (("ME", request.efficiency), ("MU", request.utilization)) if v]
        kept = [n for n, v in (("ME", request.efficiency), ("MU", request.utilization)) if not v]
        message = f"Updated {', '.join(updated)}"
        if kept:
            message += f"; left blank {', '.join(kept)} unchanged"
        return StepResult.done(f"{message}. {status}".strip())
