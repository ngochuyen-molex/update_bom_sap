"""Fake SAP GUI session for tests: findById on a dict of elements, plus a scrollable BOM item
table whose visible cells follow the scroll position (like SAP's table control)."""
import re

from change_bom.sap import elements as el

CELL = re.compile(r"^(?P<table>.+)/(?P<kind>txt|ctxt)\[(?P<col>\d+),(?P<row>\d+)\]$")
# item list columns -> key in a line dict
BOM_COLUMNS = {(0, "txt"): "item", (1, "ctxt"): "ict", (2, "ctxt"): "component", (3, "txt"): "description",
               (4, "txt"): "qty", (5, "ctxt"): "unit"}


class FakeElement:
    def __init__(self, sap, element_id, text=""):
        self.sap, self.id, self._text, self.selected = sap, element_id, text, False
        self.MessageType = ""

    @property
    def text(self):
        return self._text

    @text.setter
    def text(self, value):
        self._text = value
        self.sap.actions.append(("set", self.id, value))

    def press(self):
        self.sap.actions.append(("press", self.id))
        hook = self.sap.on_press.get(self.id)
        if hook:
            hook()

    def select(self):
        self.sap.actions.append(("select", self.id))

    def setFocus(self):
        self.sap.focus = self.id

    def sendVKey(self, key):
        self.sap.actions.append(("vkey", key, self.sap.focus))
        hook = self.sap.on_vkey.get(key)
        if hook:
            hook()

    def close(self):
        self.sap.actions.append(("close", self.id))
        self.sap.elements.pop(self.id, None)

    def maximize(self):
        self.sap.actions.append(("maximize", self.id))


class StaticTable(FakeElement):
    """Table whose cells are plain elements in FakeSap.elements (no scrolling); rows can be ticked."""

    def __init__(self, sap, element_id, rows, visible=10):
        super().__init__(sap, element_id)
        self.RowCount, self.VisibleRowCount = rows, visible
        self.VerticalScrollbar = type("Bar", (), {"Position": 0})()
        self.ticked = {}

    def getAbsoluteRow(self, row):
        table = self

        class Row:
            @property
            def selected(self):
                return table.ticked.get(row, False)

            @selected.setter
            def selected(self, value):
                table.ticked[row] = value
                table.sap.actions.append(("tick", row, value))
        return Row()


def static_table(sap, table_id, cells, rows=None, visible=10):
    """cells = {"txt[13,0]": "Carton box", ...} -> elements under table_id + the table itself."""
    count = rows if rows is not None else 1 + max((int(k.split(",")[1].rstrip("]")) for k in cells), default=-1)
    sap.elements[table_id] = StaticTable(sap, table_id, count, visible)
    for key, text in cells.items():
        sap.elements[f"{table_id}/{key}"] = FakeElement(sap, f"{table_id}/{key}", text)
    return sap.elements[table_id]


class Scrollbar:
    def __init__(self, table):
        self.table = table
        self._position = 0

    @property
    def Position(self):
        return self._position

    @Position.setter
    def Position(self, value):
        # SAP aligns the last page: never past total - visible
        self._position = max(0, min(int(value), max(0, len(self.table.lines) - self.table.VisibleRowCount)))
        self.table.sap.actions.append(("scroll", self._position))


class FakeTable(FakeElement):
    def __init__(self, sap, element_id, lines, visible):
        super().__init__(sap, element_id)
        self.lines, self.VisibleRowCount = lines, visible
        self.VerticalScrollbar = Scrollbar(self)

    @property
    def RowCount(self):
        return len(self.lines)


class FakeCell:
    """A visible cell of the table: reads / writes the line under it at the current scroll."""

    def __init__(self, table, key, row):
        self.table, self.key, self.row = table, key, row
        self.id = f"{table.id}/cell[{key},{row}]"

    def _line(self):
        return self.table.lines[self.table.VerticalScrollbar.Position + self.row]

    @property
    def text(self):
        return str(self._line().get(self.key, ""))

    @text.setter
    def text(self, value):
        self._line()[self.key] = value
        self.table.sap.actions.append(("set", (self.table.VerticalScrollbar.Position + self.row, self.key), value))

    def setFocus(self):
        self.table.sap.focus = (self.table.VerticalScrollbar.Position + self.row, self.key)


class FakeSap:
    def __init__(self, texts=None, lines=None, visible=4, status=("", "")):
        self.actions, self.focus = [], None
        self.on_press, self.on_vkey = {}, {}
        base = {"wnd[0]": "", el.OKCODE: "", el.STATUS_BAR: status[1]}
        self.elements = {k: FakeElement(self, k, v) for k, v in {**base, **(texts or {})}.items()}
        self.elements[el.STATUS_BAR].MessageType = status[0]
        if lines is not None:
            self.elements[el.BOM_TABLE] = FakeTable(self, el.BOM_TABLE, lines, visible)

    @property
    def table(self):
        return self.elements[el.BOM_TABLE]

    def set_status(self, kind, text):
        bar = self.elements[el.STATUS_BAR]
        bar.MessageType, bar._text = kind, text

    def findById(self, element_id, raise_error=True):
        match = CELL.match(element_id)
        if match and match["table"] == el.BOM_TABLE and el.BOM_TABLE in self.elements:
            key = BOM_COLUMNS.get((int(match["col"]), match["kind"]))
            table, row = self.table, int(match["row"])
            if key is None or row >= table.VisibleRowCount or \
                    table.VerticalScrollbar.Position + row >= len(table.lines):
                return None
            return FakeCell(table, key, row)
        return self.elements.get(element_id)


def lines(*components, qty="1"):
    """Item lines 0010, 0020, ... with these components."""
    return [{"item": f"{(n + 1) * 10:04d}", "component": c, "qty": qty, "description": f"desc {c}"}
            for n, c in enumerate(components)]
