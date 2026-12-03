"""The interface every step follows, and the shared resources of one run (same shape as ROUTING)."""
from change_bom.core.config import PLANT
from change_bom.core.db import snowflake_conn


class Context:
    """Shared resources of one run. Snowflake and SAP are opened only when first used."""

    def __init__(self, plant=PLANT, dry_run=False, slow=False, sf=None, sap=None):
        self.plant, self.dry_run, self.slow = plant, dry_run, slow
        self._sf, self._sap = sf, sap
        self._owns_sf = sf is None
        self.sap_lost = ""

    @property
    def sf(self):
        if self._sf is None:
            self._sf = snowflake_conn()
        return self._sf

    @property
    def sap(self):
        if self.dry_run:
            raise RuntimeError("dry run: SAP must not be used")
        if self._sap is None:
            from change_bom.sap.session import SapSession
            self._sap = SapSession.connect(slow=self.slow)
        return self._sap

    def close(self):
        if self._owns_sf and self._sf is not None:
            self._sf.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


class Step:
    name = ""           # used in the Plan / Run log sheets
    phase = "bom"

    def applies(self, row):
        """Does this step belong to the row at all?"""
        return True

    def prepare(self, rows, ctx):
        """Once per run, before plan(): decisions that need all rows (no SAP)."""

    def plan(self, row, ctx):
        """No SAP: put a reason in row.plan.skip[self.name] to skip, warnings in row.plan.warnings."""

    def run(self, row, ctx):
        """Do the work; return a StepResult. Raise on errors (the runner records them and resets SAP)."""
        raise NotImplementedError
