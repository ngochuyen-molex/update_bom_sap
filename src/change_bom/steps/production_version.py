"""pv phase: one new production version in MM02 per routing x alt BOM.

Rules from SAP_automation/change_bom/production_version.py: text = routing description + " B" +
alt BOM (max 40, else " - <material>" removed once, still too long -> Failed); new version = highest
real version (< 5000) + 1. No duplicate check in SAP (the version list has no routing / alt BOM,
docs/TODO_bug.md F1): SUCCESS rows are never run again.
"""
import re

from change_bom.model.result import StepResult
from change_bom.sap.screens import mm02
from change_bom.steps.assign import is_trial
from change_bom.steps.base import Step

MAX_REAL_VERSION = 5000     # ignore special versions like 9998 / 9999
MAX_TEXT_LENGTH = 40        # production version text field length


def version_text(description, alt_bom, material=""):
    """"MF50-08 - ... B2". Longer than 40 -> remove " - <material>" once, e.g.
    "MF15-13 - 5019400308 - L501940E 03 #03" -> "MF15-13 - L501940E 03 #03". Still too long -> ValueError."""
    description = (description or "").strip()
    text = f"{description} B{alt_bom}"
    if len(text) > MAX_TEXT_LENGTH and material and material in description:
        short = re.sub(rf"\s*-\s*{re.escape(material)}", "", description, count=1).strip()
        text = f"{short} B{alt_bom}"
    if len(text) > MAX_TEXT_LENGTH:
        raise ValueError(f"Description longer than {MAX_TEXT_LENGTH} ({len(text)}): '{text}'")
    return text


def next_version(versions):
    """Max of the real versions (< 5000) + 1, 4 digits. No versions yet -> "0001"."""
    numbers = [int(v) for v in versions if str(v).isdigit() and int(v) < MAX_REAL_VERSION]
    return f"{max(numbers, default=0) + 1:04d}"


class CreateProductionVersion(Step):
    name, phase = "CreateProductionVersion", "pv"

    def run(self, pv, ctx):
        if is_trial(pv.description):
            return StepResult.skipped("Trial routing, no production version")
        pv.text = version_text(pv.description, pv.alt_bom, pv.material)
        sap = ctx.sap
        mm02.open_versions(sap, pv.material)
        pv.version = next_version(mm02.version_numbers(sap))
        warning = mm02.enter_new_version(sap, pv.version, pv.text, pv.group, pv.counter, pv.alt_bom, pv.bom_usage)
        status = mm02.save(sap, f"MM02 {pv.key}")
        if warning:
            # The Check popup means SAP did not accept group / GrC / alt BOM: not a success. Save ran
            # anyway, so SAP may have created it - there is no duplicate check (TODO_bug.md F4).
            return StepResult.failed(f"Check warning: {warning}. Version {pv.version} not confirmed - check in "
                                     f"MM02. If it was created, set STATUS to SUCCESS by hand before continue. "
                                     f"{status}".strip())
        return StepResult.done(f"Version {pv.version} saved. {status}".strip())
