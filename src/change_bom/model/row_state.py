"""What flows through the run for one request (a BOM of the create file / a line of the change file)."""
from dataclasses import dataclass, field

from change_bom.model.enums import Status
from change_bom.model.requests import ChangeRequest, CreateRequest
from change_bom.model.result import StepResult


@dataclass
class Plan:
    """Decided before SAP is touched (file + Snowflake only)."""
    steps: list[str] = field(default_factory=list)
    base_qty: bool = False                                  # ChangeBom: this row changes the header base qty
    warnings: list[str] = field(default_factory=list)
    skip: dict[str, str] = field(default_factory=dict)      # step name -> reason: written as Skipped, not run
    errors: dict[str, str] = field(default_factory=dict)    # step name -> planning error: Failed, retried next run


@dataclass
class RowState:
    request: CreateRequest | ChangeRequest
    plan: Plan = field(default_factory=Plan)
    results: dict[str, StepResult] = field(default_factory=dict)   # step name -> result
    output: dict[str, str] = field(default_factory=dict)            # extra result columns, e.g. Created Alt BOM

    @property
    def excel_rows(self):
        return self.request.excel_rows

    def done(self, step_name):
        result = self.results.get(step_name)
        return result is not None and result.status in (Status.DONE, Status.SKIPPED)

    def has_failed(self):
        return any(r.status is Status.FAILED for r in self.results.values())


@dataclass
class InvalidRow:
    """Excel row(s) that could not be read; reported, never run."""
    excel_rows: list[int]
    message: str
