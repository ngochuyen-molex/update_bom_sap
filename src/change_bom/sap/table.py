"""SAP GUI table controls: read cells, scroll, visit every row once (docs/change_bom_rate.md 2-3).

SAP redraws the table after every scroll, so a table / scrollbar object must never be reused
across a scroll: every call here looks the table up again (sap.find).
"""
from change_bom.sap.session import SapError


def cell_text(sap, table_id, col, row):
    """Cells are txt or ctxt depending on the field; try both.
    # from SAP_automation/change_bom/routing.py:get_cell_text (same as ROUTING sap/table.py)"""
    for kind in ("txt", "ctxt"):
        element_id = f"{table_id}/{kind}[{col},{row}]"
        if sap.exists(element_id):
            return sap.get_text(element_id)
    return ""


def scroll(sap, table_id, position):
    """Scroll to `position`; returns where SAP really landed (it aligns the last page).
    # from SAP_automation/change_bom/bom.py:scroll_bom_table"""
    sap.find(table_id).VerticalScrollbar.Position = position
    return int(sap.find(table_id).VerticalScrollbar.Position)


def size(sap, table_id):
    """(total rows, visible rows)."""
    table = sap.find(table_id)
    total, visible = int(table.RowCount), int(table.VisibleRowCount)
    if visible <= 0:
        raise SapError(f"Table {table_id} has no visible rows")
    return total, visible


def page_starts(total, visible):
    """Scroll positions that show every row once: 0, visible, 2*visible, ..., last page."""
    last_start = max(0, total - visible)
    starts = list(range(0, last_start + 1, visible))
    if not starts or starts[-1] != last_start:
        starts.append(last_start)
    return starts


def rows(sap, table_id):
    """Yield (visible row, absolute row, page start) for every row once, page by page; the table
    is scrolled to that page while the caller looks at the row.
    # from SAP_automation/change_bom/bom.py:find_item_row / find_component_row (paging part)"""
    total, visible = size(sap, table_id)
    seen = set()
    for requested in page_starts(total, visible):
        first = scroll(sap, table_id, requested)
        for visible_row in range(min(visible, total - first)):
            absolute = first + visible_row
            if absolute in seen:
                continue
            seen.add(absolute)
            yield visible_row, absolute, requested


def show(sap, table_id, absolute, page_start):
    """Scroll back to the page of `absolute` and return its visible row index (section 3)."""
    _, visible = size(sap, table_id)
    visible_row = absolute - scroll(sap, table_id, page_start)
    if not 0 <= visible_row < visible:
        raise SapError(f"Row {absolute} could not be brought back into the visible table")
    return visible_row


def find_row(sap, table_id, col, target, normalize=str.strip):
    """Page through the table; VISIBLE row index whose column `col` equals `target` (after
    `normalize`), table left scrolled to that page. Stops at the first row where `col` and
    `col + 1` are both empty (end of the list). None if not found.
    # from SAP_automation/change_bom/routing.py:find_row"""
    target = normalize(target)
    total, visible = size(sap, table_id)
    position = 0
    while position < total:
        first = scroll(sap, table_id, position)
        for row in range(min(visible, total - first)):
            value = cell_text(sap, table_id, col, row)
            if value == "" and cell_text(sap, table_id, col + 1, row) == "":
                return None
            if value and normalize(value) == target:
                return row
        if first + visible >= total:
            break
        position = first + visible
    return None
