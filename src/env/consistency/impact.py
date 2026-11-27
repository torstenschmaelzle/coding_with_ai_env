"""Impact analysis (ADR 0014, plan §2.3): what must be looked at again after something changed.

The model is a dependency graph. Element A depends on B when one of A's fields holds B's ID (a use case's
actor, a sequence message's operation, a test's acceptance criterion …) or a trace link goes from A to B
(`realises`, `refines`, `verifies`, `deploys` …). Code depends on the IDs in its `# trace:` comments, a test
module on the requirement it tests.

`compute_impact` walks ONE step downstream from the changed IDs. That is deliberate: each dependent is then
re-checked by its agent; only if that re-check changes something does the change travel further. So a
small change never flags the whole project, and the developer sees why each item is suspect.
"""

# implements: ENV-60, ENV-61, ENV-62

from dataclasses import dataclass, field

from env.adapters.base import CodeStructure
from env.artefacts.ids import is_id
from env.artefacts.model import FIELD_PREFIX, KINDS, ProjectModel


@dataclass
class Impact:
    elements: dict[str, str] = field(default_factory=dict)  # top-level ID -> why it is affected
    code_files: dict[str, str] = field(default_factory=dict)  # path in 03-code -> why
    test_modules: dict[str, str] = field(default_factory=dict)  # requirement ID -> why (its test module)
    untouched: int = 0  # top-level elements not affected (for the impact preview)

    def __bool__(self) -> bool:
        return bool(self.elements or self.code_files or self.test_modules)

    def summary(self) -> str:
        parts = [f"{len(self.elements)} element(s)", f"{len(self.code_files)} code file(s)",
                 f"{len(self.test_modules)} test module(s)"]
        return " · ".join(parts) + f" affected; {self.untouched} unchanged"


def owners(model: ProjectModel) -> dict[str, str]:
    """Every ID (top-level or nested) -> the top-level element it belongs to."""
    out: dict[str, str] = {}
    data = model.model_dump(mode="json")
    for coll, _ in KINDS.values():
        for eid, el in data[coll].items():
            out[eid] = eid
            for f in FIELD_PREFIX:
                for item in el.get(f) or []:
                    if isinstance(item, dict) and is_id(item.get("id")):
                        out[item["id"]] = eid
    return out


def _refs(value, found: set[str]) -> None:
    if isinstance(value, dict):
        for k, v in value.items():
            if k != "id":
                _refs(v, found)
    elif isinstance(value, list):
        for v in value:
            _refs(v, found)
    elif is_id(value):
        found.add(value)


def dependents(model: ProjectModel) -> dict[str, set[str]]:
    """ID -> the top-level elements that depend on it (by a field reference or a trace link)."""
    own, out = owners(model), {}
    members: dict[str, set[str]] = {}
    for i, o in own.items():
        members.setdefault(o, set()).add(i)
    data = model.model_dump(mode="json")
    for coll, _ in KINDS.values():
        for eid, el in data[coll].items():
            found: set[str] = set()
            _refs({k: v for k, v in el.items() if k != "id"}, found)
            for ref in found - members.get(eid, {eid}):
                out.setdefault(ref, set()).add(eid)
    for t in model.traces:
        src = own.get(t.source, t.source)
        if src != own.get(t.target, t.target):
            out.setdefault(t.target, set()).add(src)
    return out


def compute_impact(model: ProjectModel, changed: set[str], code: CodeStructure | None = None) -> Impact:
    """What depends directly on `changed` (IDs of the elements, or of their members, that changed)."""
    own, deps = owners(model), dependents(model)
    changed_top = {own.get(c, c) for c in changed}
    imp = Impact()
    for c in sorted(changed):
        for d in sorted(deps.get(c, set()) - changed_top):
            imp.elements.setdefault(d, f"{c} changed")
    for tid, t in model.tests.items():  # a test module belongs to its requirement
        hit = [v for v in t.verifies if v in changed or own.get(v) in changed_top]
        rid = next((v for v in t.verifies if v in model.requirements), None)
        if hit and rid:
            imp.test_modules.setdefault(rid, f"{hit[0]} changed")
    if code is not None:  # exact IDs first, so the reason names the member that changed, not its class
        for exact in (True, False):
            for sym in code.symbols:
                hit = sym.trace_id in changed if exact else own.get(sym.trace_id or "") in changed_top
                if sym.trace_id and hit:
                    imp.code_files.setdefault(sym.file, f"{sym.trace_id} changed")
    imp.untouched = len({o for o in own.values()} - changed_top - set(imp.elements))
    return imp
