from enum import Enum


class Action(str, Enum):
    CREATE = "Create"               # CS01, the create file (one row per component, grouped per BOM)
    CHANGE = "Change"               # CS02, the change file (one row per BOM line)
    WORK_CENTER = "Work center"     # CR02, the work center file (efficiency / utilization)

    @classmethod
    def parse(cls, value):
        """'Create' / 'create ' / 'Add' -> Action.CREATE; None when unknown."""
        text = str(value or "").strip().lower()
        text = ACTION_ALIASES.get(text, text)
        return next((a for a in cls if a.value.lower() == text), None)


ACTION_ALIASES = {"add": "create", "update": "change"}      # other wording, still accepted


class Change(str, Enum):
    """What a change-file row does to its BOM line / header."""
    ADD = "add line"                # Component before + Item blank: new line
    COMPONENT = "component"
    QTY = "qty"
    SCRAP = "scrap"
    BASE_QTY = "base qty"           # BOM header


class Status(str, Enum):
    DONE = "Done"
    SKIPPED = "Skipped"
    FAILED = "Failed"


# Only phase today; kept as a tuple like ROUTING so more phases can follow (e.g. "validate")
PHASES = ("bom",)
