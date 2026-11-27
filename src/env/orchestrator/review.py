"""Review items (ADR 0014): the developer approves one artefact at a time, not a whole phase.

An item is what one approval covers: a requirement, a diagram, a file, a test module. Items of the model
(requirements, diagrams) take their status from the elements they show, so "approved" means the same in
the review list, in `model.json` and later in the impact analysis; files have no model status and are
approved by content hash. Items are recomputed from the project on every gate, never cached in the state.

Status of an item: `approved` · `pending` (generated or changed, not yet approved) · `suspect` (approved,
but something it depends on changed) · `conflict` (P1: contradicts or duplicates another requirement).
"""

# implements: ENV-02, ENV-12

import hashlib
from pathlib import Path

from env.artefacts.model import ProjectModel


def status_of(statuses: list[str]) -> str:
    if not statuses:
        return "approved"
    if "suspect" in statuses:
        return "suspect"
    return "approved" if all(s == "approved" for s in statuses) else "pending"


RANK = {"suspect": 0, "changed": 1, "removed": 2, "new": 3}


def mark_of(marks: dict | None, keys: list[str]) -> str | None:
    """The strongest mark an open ticket left on any of `keys` (ADR 0016): new > removed > changed > suspect."""
    found = [marks[k] for k in keys if marks and k in marks]
    return max(found, key=lambda m: RANK.get(m, 0)) if found else None


def _item(key: str, kind: str, group: str, title: str, ids: list[str], status: str, note: str = "",
          mark: str | None = None) -> dict:
    return {"key": key, "kind": kind, "group": group, "title": title, "ids": ids, "status": status, "note": note,
            "mark": mark}


def in_conflict(conflicts: dict, rid: str) -> list[dict]:
    """Every open conflict that involves `rid`, seen from `rid`."""
    out = [dict(c) for c in conflicts.get(rid, [])]
    for other, cs in conflicts.items():
        out += [{**c, "other": other} for c in cs if c.get("other") == rid and other != rid]
    return out


def p1_items(model: ProjectModel, conflicts: dict | None = None, notes: dict | None = None,
             marks: dict | None = None) -> list[dict]:
    conflicts, notes = conflicts or {}, notes or {}
    items = []
    for rid, r in model.requirements.items():
        st = "conflict" if in_conflict(conflicts, rid) else status_of([r.status])
        items.append(_item(rid, "requirement", "Functional" if r.kind == "functional" else "Non-functional",
                           r.name, [rid], st, notes.get(rid, ""), mark_of(marks, [rid])))
    if model.rules:
        items.append(_item("rules", "rules", "Rules and terms", f"{len(model.rules)} business rule(s)",
                           list(model.rules), status_of([b.status for b in model.rules.values()]), notes.get("rules", "")))
    if model.glossary:
        items.append(_item("glossary", "glossary", "Rules and terms", f"Glossary ({len(model.glossary)} terms)",
                           list(model.glossary), status_of([g.status for g in model.glossary.values()]),
                           notes.get("glossary", "")))
    return items


def complete(items: list[dict]) -> bool:
    return bool(items) and all(i["status"] == "approved" for i in items)


def first_open(items: list[dict]) -> str | None:
    return next((i["key"] for i in items if i["status"] != "approved"), items[0]["key"] if items else None)


def file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else ""


# ---------------------------------------------------------------- P2: one item per diagram, view by view
P2_GROUP = {"use_cases": "Scenarios", "domain": "Structure", "classes": "Structure", "sequences": "Behaviour",
            "states": "Behaviour", "deployment": "Architecture"}


def diagram_ids(key: str, model: ProjectModel) -> list[str]:
    """The model elements one diagram shows — what approving that diagram approves."""
    kind, _, eid = key.partition(":")
    if kind in ("sequence", "state"):
        return [eid]
    return {"use_case": [*model.actors, *model.use_cases], "domain": [*model.concepts, *model.domain_assocs],
            "class": [*model.classes, *model.associations, *model.enums], "component": [*model.components],
            "deployment": [*model.nodes, *model.artifacts, *model.comm_paths]}[kind]


def element_status(model: ProjectModel, ids: list[str]) -> list[str]:
    found = []
    for coll in ("actors", "use_cases", "concepts", "domain_assocs", "classes", "associations", "enums",
                 "state_machines", "sequences", "components", "nodes", "artifacts", "comm_paths"):
        found += [el.status for eid, el in getattr(model, coll).items() if eid in ids]
    return found


def p2_items(model: ProjectModel, generated: list[str], notes: dict | None = None, marks: dict | None = None,
             conflicts: dict | None = None, findings: list | None = None) -> list[dict]:
    """One item per diagram. `findings` (consistency pass, ADR 0017) attach to every diagram that shows one of
    their elements — a requirement without design goes to the use case diagram — and block it like a conflict."""
    from env.agents.design import VIEWS, view_diagrams
    from env.render import diagrams
    notes, titles = notes or {}, {k: t for k, _, t in diagrams(model)}
    items = []
    for view in [v for v in VIEWS if v in generated]:
        for key in view_diagrams(view, model):
            ids = diagram_ids(key, model)
            if ids:
                mine = [f for f in findings or [] if set(f.ids) & set(ids)
                        or (key == "use_case" and any(i in model.requirements for i in f.ids))]
                status = "conflict" if (conflicts or {}).get(key) else "finding" if mine else \
                    status_of(element_status(model, ids))
                item = _item(key, "diagram", P2_GROUP[view], titles.get(key, key), ids, status, notes.get(key, ""),
                             mark_of(marks, ids))
                items.append({**item, "view": view,
                              "findings": [{"key": f.key, "rule": f.rule, "message": f.message} for f in mine]})
    return items


# ---------------------------------------------------------------- P4/P5: one item per file
P4_ORDER = ["Enumerations", "Entities", "Services", "Entry point", "Dependencies", "Package"]


def project_files(root: Path) -> list[str]:
    if not root.exists():
        return []
    skip = {"__pycache__", ".venv", ".pytest_cache"}
    return sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file() and not skip & set(p.parts))


def file_status(path: Path, rel: str, approvals: dict, suspect: dict) -> str:
    if rel in suspect:
        return "suspect"
    return "approved" if approvals.get(rel) and approvals.get(rel) == file_hash(path) else "pending"


def p4_items(model: ProjectModel, root: Path, approvals: dict, notes: dict | None = None,
             suspect: dict | None = None, marks: dict | None = None) -> list[dict]:
    """Every generated file, in the order a reader understands it: enums, entities, services, glue."""
    from env.adapters.python import PythonAdapter
    a, notes, suspect = PythonAdapter(), notes or {}, suspect or {}
    owner = {a.module_of(model, eid): eid for eid in [*model.enums, *model.classes]}

    def group(rel: str) -> str:
        eid = owner.get(rel)
        if eid in model.enums:
            return "Enumerations"
        if eid:
            return "Entities" if model.classes[eid].stereotype in ("entity", "dto") else "Services"
        if rel == "requirements.txt":
            return "Dependencies"
        return "Package" if rel.endswith("__init__.py") else "Entry point"

    items = []
    for rel in project_files(root):
        eid = owner.get(rel)
        title = rel.rsplit("/", 1)[-1]
        items.append({**_item(rel, "file", group(rel), title, [eid] if eid else [],
                              file_status(root / rel, rel, approvals, suspect), suspect.get(rel) or notes.get(rel, ""),
                              mark_of(marks, [f"03-code/{rel}"])), "element": eid})
    return sorted(items, key=lambda i: (P4_ORDER.index(i["group"]), i["key"]))


def p5_items(root: Path, approvals: dict, notes: dict | None = None, suspect: dict | None = None,
             names: dict | None = None, marks: dict | None = None) -> list[dict]:
    """One item per generated test module (one per requirement), then the shared conftest."""
    notes, suspect, names = notes or {}, suspect or {}, names or {}
    items = []
    for rel in project_files(root):
        if not rel.endswith(".py"):
            continue
        group = "Shared" if rel.endswith("conftest.py") else \
            "Regression tests" if rel.startswith("regression/") else "Tests per requirement"
        rid = names.get(rel)
        items.append({**_item(rel, "test_module", group, rid or rel.rsplit("/", 1)[-1], [rid] if rid else [],
                              file_status(root / rel, rel, approvals, suspect), suspect.get(rel) or notes.get(rel, ""),
                              mark_of(marks, [f"04-tests/{rel}"])), "requirement": rid})
    order = ["Tests per requirement", "Regression tests", "Shared"]
    return sorted(items, key=lambda i: (order.index(i["group"]), i["key"]))
