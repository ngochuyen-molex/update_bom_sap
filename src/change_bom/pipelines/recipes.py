"""The only place that decides which steps a request gets (same idea as ROUTING pipelines/recipes.py)."""
from change_bom.model.enums import PHASES, Action
from change_bom.steps.bom import ChangeBom, CreateBom
from change_bom.steps.workcenter import UpdateWorkCenter

RECIPES = {
    Action.CREATE: [CreateBom()],
    Action.CHANGE: [ChangeBom()],
    Action.WORK_CENTER: [UpdateWorkCenter()],
}


def all_steps(recipes=RECIPES):
    seen = {}
    for steps in recipes.values():
        for step in steps:
            seen.setdefault(step.name, step)
    return list(seen.values())


def steps_for(row, phases=PHASES, recipes=RECIPES):
    """Steps of the request's action, in phase order, limited to `phases` and Step.applies()."""
    steps = [s for s in recipes.get(row.request.action, []) if s.phase in phases and s.applies(row)]
    return sorted(steps, key=lambda s: PHASES.index(s.phase))
