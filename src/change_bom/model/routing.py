"""Work-list entries of the routing tasks: one Routing per routing x alt BOM (component assignment),
one ProductionVersion per routing x alt BOM (MM02). They are also the rows of the result sheets.
# from SAP_automation/change_bom/models.py
"""
from dataclasses import dataclass

from change_bom.core.config import BOM_USAGE, PLANT

PENDING, SUCCESS, SKIPPED, FAILED = "PENDING", "SUCCESS", "SKIPPED", "FAILED"
TODO_STATUSES = (PENDING, FAILED)           # what a run processes


@dataclass
class Routing:
    material: str
    group: str                  # PLNNR, e.g. "M0164412" ("" = no routing found: only a result row)
    counter: str                # GrC / PLNAL without leading zeros, e.g. "22"
    description: str = ""       # KTEXT
    plant: str = PLANT
    group_size: int = 1         # number of GrC of this material + group (from Snowflake)
    deleted: bool = False       # routing header deletion indicator (PLKO.DELKZ = X)
    alt_bom: str = ""           # alt BOM without leading zeros, e.g. "2"
    alt_bom_text: str = ""      # STKO.STKTX of the latest change state
    bom_count: int = 1          # active alt BOMs of the material (BOM popup check)
    op_0030_wc: str = ""        # work center of operation 0030 (lubricant rule)
    unassigned: int = -1        # unassigned components (Snowflake); -1 = unknown
    total_items: int = -1       # BOM items of this alt BOM (Snowflake); -1 = unknown
    status: str = ""            # SUCCESS / SKIPPED / FAILED / PENDING
    message: str = ""
    updated_at: str = ""

    @property
    def key(self):
        alt = f" alt {self.alt_bom}" if self.alt_bom else ""
        return f"{self.material} {self.group}/{self.counter}{alt}"

    @property
    def match_key(self):
        return (self.material, self.group, self.counter, self.alt_bom)


@dataclass
class ProductionVersion:
    material: str
    group: str                  # routing group (PLNNR)
    counter: str                # group counter (PLNAL)
    description: str            # routing description
    alt_bom: str
    bom_usage: str = BOM_USAGE
    text: str = ""              # production version text = description + " B" + alt BOM
    version: str = ""           # new version SAP gets, e.g. "0010"
    status: str = ""            # SUCCESS / SKIPPED / FAILED / PENDING
    message: str = ""
    updated_at: str = ""

    @property
    def key(self):
        return f"{self.material} {self.group}/{self.counter} alt {self.alt_bom}"

    @property
    def match_key(self):
        return (self.material, self.group, self.counter, self.alt_bom)
