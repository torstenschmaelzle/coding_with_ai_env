"""Schema-level validation of a whole model: every ID-shaped reference must point at an existing element.

Deterministic, cheap, run on every preview/apply. Design rules (Lakeside rules, coverage, smells) are
owned by `consistency/rules.py` and registered on top of this (implementation plan §2.3).
"""

# implements: ENV-24

from dataclasses import dataclass, field
from typing import Literal

from .ids import is_id
from .model import KINDS, ProjectModel


@dataclass
class Finding:
    severity: Literal["error", "warning"]
    code: str
    message: str
    ids: list[str] = field(default_factory=list)


def _defined(data: dict) -> set[str]:
    ids: set[str] = set()

    def walk(value):
        if isinstance(value, dict):
            if is_id(value.get("id")):
                ids.add(value["id"])
            for v in value.values():
                walk(v)
        elif isinstance(value, list):
            for v in value:
                walk(v)

    for coll, _ in KINDS.values():
        walk(data[coll])
    return ids


def _references(owner: str, value, out: list[tuple[str, str]]) -> None:
    if isinstance(value, dict):
        owner = value["id"] if is_id(value.get("id")) else owner
        for key, v in value.items():
            if key != "id":
                _references(owner, v, out)
    elif isinstance(value, list):
        for v in value:
            _references(owner, v, out)
    elif is_id(value):
        out.append((owner, value))


def validate(model: ProjectModel) -> list[Finding]:
    data = model.model_dump(mode="json")
    defined = _defined(data)
    refs: list[tuple[str, str]] = []
    for coll, _ in KINDS.values():
        for eid, element in data[coll].items():
            if coll == "changes":  # a ticket's seeds and impact record what was touched then — history, not links
                element = {k: v for k, v in element.items() if k not in ("seeds", "impact", "regression_test")}
            _references(eid, element, refs)
    for t in data["traces"]:
        refs += [(t["source"], t["target"]), (t["target"], t["source"])]
    findings, seen = [], set()
    for owner, target in refs:
        if target not in defined and (owner, target) not in seen:
            seen.add((owner, target))
            findings.append(Finding("error", "dangling_ref", f"{owner} refers to {target}, which does not exist",
                                    [owner, target]))
    return findings
