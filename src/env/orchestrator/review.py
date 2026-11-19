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


def _item(key: str, kind: str, group: str, title: str, ids: list[str], status: str, note: str = "") -> dict:
    return {"key": key, "kind": kind, "group": group, "title": title, "ids": ids, "status": status, "note": note}


def in_conflict(conflicts: dict, rid: str) -> list[dict]:
    """Every open conflict that involves `rid`, seen from `rid`."""
    out = [dict(c) for c in conflicts.get(rid, [])]
    for other, cs in conflicts.items():
        out += [{**c, "other": other} for c in cs if c.get("other") == rid and other != rid]
    return out


def p1_items(model: ProjectModel, conflicts: dict | None = None, notes: dict | None = None) -> list[dict]:
    conflicts, notes = conflicts or {}, notes or {}
    items = []
    for rid, r in model.requirements.items():
        st = "conflict" if in_conflict(conflicts, rid) else status_of([r.status])
        items.append(_item(rid, "requirement", "Functional" if r.kind == "functional" else "Non-functional",
                           r.name, [rid], st, notes.get(rid, "")))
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
