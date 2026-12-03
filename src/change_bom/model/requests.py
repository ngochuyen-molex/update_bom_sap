"""One Request per BOM (create file) or per BOM line (change file), read from the Excel rows.

The command decides the action (`change-bom create FILE` / `change-bom change FILE`); an
`Action` column is optional, but a value that contradicts the command fails the row.
Rules: docs/TODO.md TODO-3, docs/change_bom_rate.md section 0.
"""
from dataclasses import dataclass, field

from change_bom.core.clean import clean_component, clean_item, clean_number, clean_text, numbers_equal
from change_bom.model.enums import Action, Change

# ---------------------------------------------------------------- columns (same template for both files)
PARENT = "Parent Material"
ALT_BOM = "Alternative BOM"
ITEM = "Item"
ACTION = "Action"                                   # optional
COMPONENT_BEFORE, COMPONENT_AFTER = "Component before", "Component after"
QTY_BEFORE, QTY_AFTER = "BOM rate before", "BOM rate after"
UNIT_AFTER = "Unit after"
SCRAP_BEFORE, SCRAP_AFTER = "Component Scrap before", "Component Scrap after"
BASE_QTY_BEFORE = "Base Qty before"
BASE_QTY_AFTER = "Base Qty after"
CREATE_BASE_QTY = ("Base Qty", "Base Qty after")    # create file: first one present wins

CREATE_COLUMNS = (PARENT, ALT_BOM, COMPONENT_AFTER, QTY_AFTER, UNIT_AFTER)
CHANGE_COLUMNS = (PARENT, ALT_BOM, ITEM, COMPONENT_BEFORE, COMPONENT_AFTER, QTY_BEFORE, QTY_AFTER)


class InputError(ValueError):
    """Excel row(s) that can't be run; reported, never sent to SAP."""

    def __init__(self, message, excel_rows=()):
        super().__init__(message)
        self.excel_rows = list(excel_rows)


@dataclass
class BomItem:
    excel_row: int
    component: str
    quantity: float
    unit: str
    scrap: float = 0.0
    item_category: str = "L"


@dataclass
class CreateRequest:
    """One BOM to create in CS01 (several Excel rows, one per component)."""
    parent: str
    alt_bom: str                        # alt BOM in the file; SAP assigns the real number
    base_qty: float
    items: list[BomItem] = field(default_factory=list)
    action: Action = Action.CREATE

    @property
    def excel_rows(self):
        return [item.excel_row for item in self.items]

    @property
    def key(self):
        return f"{self.parent} alt {self.alt_bom}"


@dataclass
class ChangeRequest:
    """One line of an existing BOM to change (or add) in CS02, plus an optional header base qty."""
    excel_row: int
    parent: str
    alt_bom: str
    item: str = ""                      # "0010"; blank -> find the line by component_before
    component_before: str = ""
    component_after: str = ""
    qty_before: float | None = None
    qty_after: float | None = None
    unit_after: str = ""
    scrap_before: float = 0.0
    scrap_after: float = 0.0
    base_qty_before: float | None = None
    base_qty_after: float | None = None
    changes: frozenset = frozenset()    # Change values; empty = nothing to do (Skipped)
    action: Action = Action.CHANGE

    @property
    def excel_rows(self):
        return [self.excel_row]

    @property
    def key(self):
        return f"{self.parent} alt {self.alt_bom}"

    @property
    def is_add(self):
        return Change.ADD in self.changes


# ---------------------------------------------------------------- helpers
def _text(values, column):
    return clean_text(values.get(column))


def _number(values, column, label=None, required=False):
    raw = values.get(column)
    try:
        number = clean_number(raw)
    except ValueError:
        raise InputError(f"{label or column} is not a number: '{clean_text(raw)}'")
    if required and number is None:
        raise InputError(f"{label or column} is blank")
    return number


def missing_columns(columns, required):
    return [c for c in required if c not in columns]


def is_blank(values):
    """No parent, alt BOM, item and component: an empty row in the middle of the list."""
    return not any(clean_text(values.get(c)) for c in (PARENT, ALT_BOM, ITEM, COMPONENT_BEFORE, COMPONENT_AFTER))


def check_action(values, action):
    """An Action column that says something else than the command -> InputError."""
    text = _text(values, ACTION)
    if not text:
        return
    found = Action.parse(text)
    if found is None:
        raise InputError(f"Unknown Action '{text}' (use {Action.CREATE.value} or {Action.CHANGE.value})")
    if found is not action:
        raise InputError(f"Action '{text}' in a {action.value.lower()} run: use the {found.value.lower()} command")


def _parent_and_alt(values):
    parent, alt_bom = clean_component(values.get(PARENT)), clean_component(values.get(ALT_BOM))
    if not parent or not alt_bom:
        raise InputError("Parent Material or Alternative BOM is blank (run unmerge first)")
    return parent, alt_bom


# ---------------------------------------------------------------- create file
def _create_base_qty_column(columns):
    return next((c for c in CREATE_BASE_QTY if c in columns), None)


def create_requests(rows):
    """[(excel row, {column: value})] -> ([CreateRequest], [InputError]).
    Rows without a Component after are not BOM lines (skipped silently, as before)."""
    columns = set(rows[0][1]) if rows else set()
    base_col = _create_base_qty_column(columns)
    missing = missing_columns(columns, CREATE_COLUMNS) + ([] if base_col else [CREATE_BASE_QTY[0]])
    if missing:
        raise InputError(f"Missing Excel columns: {missing}", [n for n, _ in rows])

    boms, base_values, errors, bad_keys = {}, {}, [], set()
    for number, values in rows:
        if is_blank(values) or not clean_component(values.get(COMPONENT_AFTER)):
            continue
        try:
            check_action(values, Action.CREATE)
            parent, alt_bom = _parent_and_alt(values)
            item = BomItem(
                excel_row=number,
                component=clean_component(values.get(COMPONENT_AFTER)),
                quantity=_number(values, QTY_AFTER, required=True),
                unit=_text(values, UNIT_AFTER),
                scrap=_number(values, SCRAP_AFTER) or 0.0)
            if not item.unit:
                raise InputError(f"{UNIT_AFTER} is blank")
            base_qty = _number(values, base_col)
        except InputError as error:
            errors.append(InputError(str(error), [number]))
            continue
        key = (parent, alt_bom)
        boms.setdefault(key, CreateRequest(parent=parent, alt_bom=alt_bom, base_qty=base_qty)).items.append(item)
        base_values.setdefault(key, set()).add(base_qty)

    requests = []
    for key, bom in boms.items():
        problems = bom_problems(bom, base_values[key])
        if problems:
            errors.append(InputError(f"{bom.key}: " + "; ".join(problems), bom.excel_rows))
        else:
            requests.append(bom)
    return requests, errors


def bom_problems(bom, base_values):
    """BOM-level rules of the create file (all rows of one BOM fail together)."""
    problems = []
    filled = {b for b in base_values if b is not None}
    if not filled:
        problems.append("base quantity is blank")
    elif len(filled) > 1:
        problems.append(f"different base quantities {sorted(filled)}")
    else:
        bom.base_qty = filled.pop()
    seen = set()
    for item in bom.items:
        if item.component in seen:
            problems.append(f"component {item.component} appears twice (row {item.excel_row})")
        seen.add(item.component)
    return problems


# ---------------------------------------------------------------- change file
def change_request_from_row(number, values):
    """One change-file row -> ChangeRequest; None for a blank row. Raises InputError.
    ADD = Component before and Item blank (Component after filled). Otherwise only what differs
    is changed: a blank "after" keeps the value (component / qty), scrap blank = 0, base qty only
    when both Base Qty before and after are filled and differ. A row with only the base qty
    columns filled changes just the header."""
    if is_blank(values):
        return None
    check_action(values, Action.CHANGE)
    parent, alt_bom = _parent_and_alt(values)
    request = ChangeRequest(
        excel_row=number, parent=parent, alt_bom=alt_bom,
        item=clean_item(values.get(ITEM)),
        component_before=clean_component(values.get(COMPONENT_BEFORE)),
        component_after=clean_component(values.get(COMPONENT_AFTER)),
        qty_before=_number(values, QTY_BEFORE),
        qty_after=_number(values, QTY_AFTER),
        unit_after=_text(values, UNIT_AFTER),
        scrap_before=_number(values, SCRAP_BEFORE) or 0.0,
        scrap_after=_number(values, SCRAP_AFTER) or 0.0,
        base_qty_before=_number(values, BASE_QTY_BEFORE),
        base_qty_after=_number(values, BASE_QTY_AFTER))

    changes = set()
    if request.base_qty_before is not None and request.base_qty_after is not None and \
            not numbers_equal(request.base_qty_before, request.base_qty_after, 3):
        changes.add(Change.BASE_QTY)
    header_only = not (request.component_before or request.item or request.component_after)
    if header_only:
        if not changes:
            raise InputError("Component before and Component after are both blank")
    elif not request.component_before and not request.item:
        if not request.component_after:
            raise InputError("Component before and Component after are both blank")
        if request.qty_after is None:
            raise InputError(f"{QTY_AFTER} is blank (new line)")
        if not request.unit_after:
            raise InputError(f"{UNIT_AFTER} is blank (new line)")
        changes.add(Change.ADD)
    else:
        if request.component_after and request.component_after != request.component_before:
            changes.add(Change.COMPONENT)
        if request.qty_after is not None and not numbers_equal(request.qty_before, request.qty_after):
            changes.add(Change.QTY)
        if SCRAP_BEFORE in values and SCRAP_AFTER in values and \
                not numbers_equal(request.scrap_before, request.scrap_after, 3):
            changes.add(Change.SCRAP)
        if changes - {Change.BASE_QTY} and not request.component_before:
            raise InputError(f"{COMPONENT_BEFORE} is blank: needed to check the line in SAP before changing it")
    request.changes = frozenset(changes)
    return request


def change_requests(rows):
    """[(excel row, {column: value})] -> ([ChangeRequest], [InputError]).
    Cross-row rule: one BOM can't get two different new base quantities."""
    columns = set(rows[0][1]) if rows else set()
    missing = missing_columns(columns, CHANGE_COLUMNS)
    if missing:
        raise InputError(f"Missing Excel columns: {missing}", [n for n, _ in rows])

    requests, errors = [], []
    for number, values in rows:
        try:
            request = change_request_from_row(number, values)
        except InputError as error:
            errors.append(InputError(str(error), [number]))
            continue
        if request is not None:
            requests.append(request)

    base_targets = {}
    for r in requests:
        if Change.BASE_QTY in r.changes:
            base_targets.setdefault((r.parent, r.alt_bom), []).append(r)
    for (parent, alt_bom), group in base_targets.items():
        if len({round(r.base_qty_after, 3) for r in group}) > 1:
            values = sorted({r.base_qty_after for r in group})
            message = f"{parent} alt {alt_bom}: different new base quantities {values}"
            errors.append(InputError(message, [r.excel_row for r in group]))
            requests = [r for r in requests if r not in group]
    return requests, errors


# ---------------------------------------------------------------- work center file (CR02)
WORK_CENTER, EFFICIENCY, UTILIZATION = "Work_Center", "ME", "MU"
WORK_CENTER_COLUMNS = (WORK_CENTER, EFFICIENCY, UTILIZATION)


@dataclass
class WorkCenterRequest:
    """One work center: new efficiency (ME) and / or utilization (MU); blank = keep."""
    excel_row: int
    work_center: str
    efficiency: str = ""
    utilization: str = ""
    action: Action = Action.WORK_CENTER

    @property
    def excel_rows(self):
        return [self.excel_row]

    @property
    def key(self):
        return self.work_center


def _plain(value):
    """95.0 -> "95", " 87.5 " -> "87.5", None -> "". # from update_workcenter_efficiency.py:excel_value"""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return clean_text(value)


def work_center_requests(rows):
    """[(excel row, {column: value})] -> ([WorkCenterRequest], [InputError]).
    Rows with ME and MU both blank are kept (Skipped while planning, as before)."""
    columns = set(rows[0][1]) if rows else set()
    missing = missing_columns(columns, WORK_CENTER_COLUMNS)
    if missing:
        raise InputError(f"Missing Excel columns: {missing}", [n for n, _ in rows])
    requests, errors = [], []
    for number, values in rows:
        request = WorkCenterRequest(number, _plain(values.get(WORK_CENTER)), _plain(values.get(EFFICIENCY)),
                                    _plain(values.get(UTILIZATION)))
        if not (request.work_center or request.efficiency or request.utilization):
            continue
        try:
            check_action(values, Action.WORK_CENTER)
            if not request.work_center:
                raise InputError("Work center is blank")
        except InputError as error:
            errors.append(InputError(str(error), [number]))
            continue
        requests.append(request)
    return requests, errors
