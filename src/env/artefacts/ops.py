"""ModelPatch: the only way anything changes the model (implementation plan §1).

Agents never rewrite the model; they emit a `ModelPatch` of flat `ModelOp`s. `apply_patch` is a pure
function: it allocates IDs for `$handles`, substitutes them everywhere, applies the ops to a copy and
validates the result against the schema. The developer approves exactly these ops in the diff dialog,
and every op carries the `reason` shown there and logged in the patch file.
"""

# implements: ENV-06, ENV-12

from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, ValidationError

from .ids import IdAllocator, is_handle
from .model import FIELD_PREFIX, KINDS, NESTED_KINDS, Provenance, ProjectModel


class ModelOp(BaseModel):
    model_config = ConfigDict(extra="forbid")

    op: Literal["add", "update", "remove", "rename", "link", "unlink"]
    kind: str  # a key of KINDS / NESTED_KINDS, or "trace" for link/unlink
    id: str  # existing ID, or a `$handle` for add
    fields: dict[str, Any] = {}
    reason: str


class ModelPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    agent: str
    phase: str
    ops: list[ModelOp]
    summary: str = ""
    provenance: Provenance = "LIVE"


class PatchError(ValueError):
    """The patch cannot be applied; the message is shown to the developer / fed back to the agent."""


@dataclass
class Change:
    op: str
    kind: str
    id: str
    reason: str
    before: dict | None = None
    after: dict | None = None

    @property
    def substantive(self) -> bool:
        """More than reworded prose: a design rewritten in one call words every description a little differently,
        and each such element counted as changed — a TWINT payment change regenerated ten unrelated classes
        (Kaffeekasse, 2026-12-05). Adds and removes always count."""
        if self.op != "update" or self.before is None or self.after is None:
            return True
        return _without_prose(self.before) != _without_prose(self.after)


PROSE = {"description", "pre", "post", "notes", "rationale", "status", "provenance", "summary"}


def _without_prose(value):
    """The substance of an element: no prose, and no field left at its empty default (a patch may leave out
    `static: false` that the stored element spells out)."""
    if isinstance(value, dict):
        return {k: _without_prose(v) for k, v in value.items()
                if k not in PROSE and v not in (None, False, "", [], {})}
    if isinstance(value, list):
        return [_without_prose(v) for v in value]
    return value


@dataclass
class PatchResult:
    model: ProjectModel
    changes: list[Change] = field(default_factory=list)
    resolved: dict[str, str] = field(default_factory=dict)


def _index(data: dict) -> dict[str, tuple]:
    """ID -> location: ("top", collection) or ("nested", collection, parent_id, list_field)."""
    where: dict[str, tuple] = {}
    for kind, (coll, _) in KINDS.items():
        for eid, element in data[coll].items():
            where[eid] = ("top", coll, kind)
            for fname in FIELD_PREFIX:
                for item in element.get(fname) or []:
                    if isinstance(item, dict) and "id" in item:
                        where[item["id"]] = ("nested", coll, eid, fname)
    return where


def _allocate(patch: ModelPatch, alloc: IdAllocator) -> dict[str, str]:
    resolved: dict[str, str] = {}

    def define(handle: str, prefix: str) -> None:
        if handle in resolved:
            raise PatchError(f"handle {handle} is defined twice")
        resolved[handle] = alloc.next(prefix)

    def scan(value: Any) -> None:  # handles used as `id` of items in nested lists
        if isinstance(value, dict):
            for key, v in value.items():
                if key in FIELD_PREFIX and isinstance(v, list):
                    for item in v:
                        if isinstance(item, dict) and is_handle(item.get("id")):
                            define(item["id"], FIELD_PREFIX[key])
                scan(v)
        elif isinstance(value, list):
            for v in value:
                scan(v)

    for op in patch.ops:
        if op.op == "add":
            if not is_handle(op.id):
                raise PatchError(f"add {op.kind}: id must be a $handle, IDs are assigned by code (got {op.id!r})")
            if op.kind in KINDS:
                define(op.id, KINDS[op.kind][1])
            elif op.kind in NESTED_KINDS:
                define(op.id, NESTED_KINDS[op.kind][2])
            else:
                raise PatchError(f"unknown kind {op.kind!r}")
        scan(op.fields)
    return resolved


def _substitute(value: Any, resolved: dict[str, str]) -> Any:
    if isinstance(value, str) and is_handle(value):
        if value not in resolved:
            raise PatchError(f"unknown handle {value}")
        return resolved[value]
    if isinstance(value, dict):
        return {k: _substitute(v, resolved) for k, v in value.items()}
    if isinstance(value, list):
        return [_substitute(v, resolved) for v in value]
    return value


def _touch(element: dict, provenance: str) -> None:
    if element.get("status") == "approved":
        element["status"] = "draft"  # a changed approved element needs re-approval
    element["provenance"] = provenance


def apply_patch(model: ProjectModel, patch: ModelPatch) -> PatchResult:
    data = model.model_dump(mode="json")
    alloc = IdAllocator(data["meta"]["counters"])
    resolved = _allocate(patch, alloc)
    data["meta"]["counters"] = alloc.counters
    prov = patch.provenance
    changes: list[Change] = []

    for raw in patch.ops:
        op = ModelOp(**_substitute(raw.model_dump(), resolved))
        where = _index(data)
        fields = dict(op.fields)

        if op.op == "add" and op.kind in KINDS:
            coll = KINDS[op.kind][0]
            element = {**fields, "id": op.id, "status": "draft", "provenance": prov}
            data[coll][op.id] = element
            changes.append(Change("add", op.kind, op.id, op.reason, None, element))
            continue
        if op.op == "add":
            parent_kind, list_field, _ = NESTED_KINDS[op.kind]
            parent_id = fields.pop("parent", None)
            loc = where.get(parent_id)
            if not loc or loc[0] != "top" or loc[2] != parent_kind:
                raise PatchError(f"add {op.kind}: parent {parent_id!r} is not an existing {parent_kind}")
            parent = data[loc[1]][parent_id]
            item = {**fields, "id": op.id}
            parent.setdefault(list_field, []).append(item)
            _touch(parent, prov)
            changes.append(Change("add", op.kind, op.id, op.reason, None, item))
            continue

        if op.op in ("link", "unlink"):
            link = {"source": op.id, "target": fields.get("target"), "type": fields.get("type")}
            if op.op == "link":
                data["traces"].append({**link, "origin": fields.get("origin", "llm")})
            else:
                keep = [t for t in data["traces"] if {k: t[k] for k in link} != link]
                if len(keep) == len(data["traces"]):
                    raise PatchError(f"unlink: no trace {link}")
                data["traces"] = keep
            changes.append(Change(op.op, "trace", op.id, op.reason, None, link))
            continue

        loc = where.get(op.id)
        if loc is None:
            raise PatchError(f"{op.op} {op.kind}: {op.id} does not exist")
        if loc[0] == "top":
            container, element = data[loc[1]], data[loc[1]][op.id]
        else:
            parent = data[loc[1]][loc[2]]
            container, element = parent[loc[3]], next(i for i in parent[loc[3]] if i["id"] == op.id)
        before = dict(element)

        if op.op == "remove":
            if loc[0] == "top":
                del container[op.id]
            else:
                container.remove(element)
                _touch(parent, prov)
            changes.append(Change("remove", op.kind, op.id, op.reason, before, None))
            continue

        if op.op == "rename":
            if set(fields) != {"name"}:
                raise PatchError(f"rename {op.id}: only 'name' may change")
        if "id" in fields:
            raise PatchError(f"{op.op} {op.id}: the id cannot be changed")
        if fields.get("status") == "approved":  # only the developer approves, through a gate (store.commit)
            raise PatchError(f"{op.op} {op.id}: a patch cannot approve an element; approval happens at a gate")
        element.update(fields)
        _touch(element if loc[0] == "top" else parent, prov)
        if loc[0] == "top" and "status" in fields:
            element["status"] = fields["status"]
        changes.append(Change(op.op, op.kind, op.id, op.reason, before, dict(element)))

    try:
        new_model = ProjectModel.model_validate(data)
    except ValidationError as e:
        raise PatchError(f"patch produces an invalid model: {e}") from e
    return PatchResult(new_model, changes, resolved)
