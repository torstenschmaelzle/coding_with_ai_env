"""Reconcile a regenerated view with the model it replaces, so a change keeps its IDs (ADR 0013, ADR 0014).

The design builders describe a view as fresh `add` ops with `$handles`. When the developer asks for a
change to an existing view, `reconcile` turns that description into a delta against the current elements:

- an element that matches an existing one (same kind and name; associations by their two ends) becomes an
  `update` of that ID — or nothing at all, if its content did not change, so it stays approved;
- nested items (attributes, operations, states, …) keep their IDs the same way;
- an existing element of the view that is not described any more is removed, together with its traces, and
  every reference to it elsewhere in the model is cleaned up (the impact analysis then marks those owners);
  the same holds for a nested item an updated element no longer has (an operation moved to another class);
- trace links that exist already are not added twice; traces of the view that were not described again
  are unlinked.

Pure: model + patch in, patch out. Nothing is written.
"""

# implements: ENV-06, ENV-22

import re
from typing import Any

from .ids import is_handle, is_id
from .model import FIELD_PREFIX, KINDS, ProjectModel
from .ops import ModelOp, ModelPatch, apply_patch
from .validate import validate

SKIP = {"id", "status", "provenance"}


def _norm(name: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(name or "").lower())


def _ends(fields: dict, mapped: dict) -> tuple:
    keys = [k for k in ("source", "target", "a", "b") if k in fields]
    return tuple(mapped.get(fields[k], fields[k]) for k in keys)


def _nested_key(field: str, item: dict, mapped: dict):
    if "name" in item:
        return ("name", _norm(item["name"]))
    if field == "participants":
        return ("ref", item.get("ref"))
    if field == "transitions":
        return ("t", mapped.get(item.get("source"), item.get("source")), mapped.get(item.get("target"), item.get("target")),
                _norm(item.get("trigger")))
    if field == "messages":
        return ("m", mapped.get(item.get("source"), item.get("source")), mapped.get(item.get("target"), item.get("target")),
                item.get("op_ref"), _norm(item.get("args")))
    return None


def _subst(value: Any, mapped: dict) -> Any:
    if isinstance(value, str):
        return mapped.get(value, value)
    if isinstance(value, dict):
        return {k: _subst(v, mapped) for k, v in value.items()}
    if isinstance(value, list):
        return [_subst(v, mapped) for v in value]
    return value


def _nested_ids(element: dict) -> set[str]:
    out = set()
    for f in FIELD_PREFIX:
        for item in element.get(f) or []:
            if isinstance(item, dict) and is_id(item.get("id")):
                out.add(item["id"])
    return out


def _strip(value: Any, gone: set[str]) -> Any:
    """`value` without references to `gone`; None for a dict that needs a removed ID in a required spot."""
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            if k == "id":
                out[k] = v
            elif isinstance(v, str) and v in gone:
                out[k] = None
            else:
                out[k] = _strip(v, gone)
        return out
    if isinstance(value, list):
        return [_strip(v, gone) for v in value if not (isinstance(v, str) and v in gone)]
    return value


def reconcile(model: ProjectModel, patch: ModelPatch, kinds: list[str], scope: set[str] | None = None) -> ModelPatch:
    """`patch` (fresh adds for the view of `kinds`) as a delta against the existing elements of those kinds.
    With `scope`, only those existing elements may be updated or removed (e.g. one sequence diagram); fresh
    elements that match an existing element outside the scope are left out — they describe a sibling."""
    data = model.model_dump(mode="json")
    colls = {k: KINDS[k][0] for k in kinds}
    existing = {k: {eid: el for eid, el in data[c].items()} for k, c in colls.items()}
    in_scope = {k: {eid for eid in els if scope is None or eid in scope} for k, els in existing.items()}
    mapped: dict[str, str] = {}
    matched: dict[str, str] = {}  # handle -> existing ID
    out_of_scope: set[str] = set()
    dropped: set[str] = set()  # nested items (an operation, a state, …) an updated element no longer has

    adds = [o for o in patch.ops if o.op == "add" and o.kind in colls]
    # named elements first (their handles are the ends of associations), then the ones matched by ends
    for named in (True, False):
        for o in adds:
            if ("name" in o.fields and "source" not in o.fields and "a" not in o.fields) != named:
                continue
            key = _norm(o.fields.get("name")) if named else _ends(o.fields, mapped)
            for eid, el in existing[o.kind].items():
                el_key = _norm(el.get("name")) if named else _ends(el, {})
                if el_key == key and eid not in matched.values():
                    if eid in in_scope[o.kind]:
                        matched[o.id], mapped[o.id] = eid, eid
                    else:
                        out_of_scope.add(o.id)
                        mapped[o.id] = eid
                    break

    ops: list[ModelOp] = []
    for o in patch.ops:
        if o.op == "add" and o.id in out_of_scope:
            continue
        if o.op == "add" and o.id in matched:
            eid = matched[o.id]
            old = existing[o.kind][eid]
            fields = {k: v for k, v in o.fields.items() if k not in SKIP}
            for f in FIELD_PREFIX:  # nested items keep their IDs
                if f not in fields or not isinstance(fields[f], list):
                    continue
                pool = {_nested_key(f, i, mapped): i["id"] for i in old.get(f) or [] if isinstance(i, dict) and "id" in i}
                for item in fields[f]:
                    if isinstance(item, dict) and is_handle(item.get("id")):
                        k = _nested_key(f, item, mapped)
                        if k in pool:
                            mapped[item["id"]] = pool.pop(k)
                dropped |= set(pool.values()) - {i.get("id") for i in fields[f] if isinstance(i, dict)}
            ops.append(ModelOp(op="update", kind=o.kind, id=eid, fields=fields, reason=o.reason))
        else:
            ops.append(o)
    ops = [ModelOp(**_subst(op.model_dump(), mapped)) for op in ops]

    # drop updates that change nothing: unchanged elements stay approved
    def same(op: ModelOp) -> bool:  # compared through the schema, so omitted defaults are not a change
        old = data[KINDS[op.kind][0]].get(op.id) if op.kind in KINDS else None
        if old is None:
            return False
        try:
            return _model_class(op.kind).model_validate({**old, **op.fields}).model_dump(mode="json") == old
        except ValueError:
            return False
    # also updates of other kinds the view sets (the deployment view places classes in components): a class
    # already in that component is not changed, and keeps its approval
    ops = [op for op in ops if not (op.op == "update" and same(op))]

    # traces: no duplicates; traces of the view's elements that were not described again go
    traces = {(t["source"], t["target"], t["type"]) for t in data["traces"]}
    emitted = set()
    kept: list[ModelOp] = []
    for op in ops:
        if op.op == "link":
            t = (op.id, op.fields.get("target"), op.fields.get("type"))
            emitted.add(t)
            if t in traces:
                continue
        kept.append(op)
    ops = kept
    removed = {eid for k in kinds for eid in in_scope[k] if eid not in matched.values()}
    view_ids = {eid for k in kinds for eid in in_scope[k]}
    view_ids |= {n for k in kinds for eid in in_scope[k] for n in _nested_ids(existing[k][eid])}
    gone = set(removed) | {n for k in kinds for eid in removed & set(existing[k]) for n in _nested_ids(existing[k][eid])}
    gone |= dropped  # e.g. an operation moved to another class: the messages that called it must not dangle
    for t in data["traces"]:
        key = (t["source"], t["target"], t["type"])
        if t.get("origin") == "developer":
            continue
        if (t["source"] in gone or t["target"] in gone) or (t["source"] in view_ids and key not in emitted):
            ops.append(ModelOp(op="unlink", kind="trace", id=t["source"], reason="no longer in the view",
                               fields={"target": t["target"], "type": t["type"]}))
    for k in kinds:
        for eid in sorted(in_scope[k] & removed):
            ops.append(ModelOp(op="remove", kind=k, id=eid, reason="not part of the revised view"))

    # references to removed elements elsewhere: clean them, visibly, as updates of their owners
    if gone:
        trial = apply_patch(model, ModelPatch(**{**patch.model_dump(), "ops": [o.model_dump() for o in ops]})).model
        tdata = trial.model_dump(mode="json")
        owners = _owners(trial, tdata, gone)
        for kind, (coll, _) in KINDS.items():
            for eid in sorted(owners & set(tdata[coll])):
                ops += _cleanup(kind, eid, tdata[coll][eid], gone)
    return ModelPatch(**{**patch.model_dump(), "ops": [o.model_dump() for o in ops]})


def _owners(trial: ProjectModel, tdata: dict, gone: set[str]) -> set[str]:
    """The top-level elements that still refer to `gone` — a reference held by a nested item (a message of a
    sequence, a transition of a state machine) belongs to the element that contains it."""
    top = {n: eid for coll, _ in KINDS.values() for eid, el in tdata[coll].items() for n in _nested_ids(el)}
    return {top.get(f.ids[0], f.ids[0]) for f in validate(trial) if f.code == "dangling_ref" and f.ids[1] in gone}


def _model_class(kind: str):
    return ProjectModel.model_fields[KINDS[kind][0]].annotation.__args__[1]  # dict[str, <Element class>]


def _required(cls, field: str) -> bool:
    info = cls.model_fields.get(field)
    return bool(info and info.is_required())


def _cleanup(kind: str, eid: str, el: dict, gone: set[str]) -> list[ModelOp]:
    """Ops that make `el` stop referring to `gone`: a list entry is dropped, an optional field is emptied, a
    nested item (or the element itself) that needs the removed element in a required field goes too."""
    cls = _model_class(kind)
    if any(isinstance(v, str) and v in gone and _required(cls, k) for k, v in el.items() if k != "id"):
        return [ModelOp(op="remove", kind=kind, id=eid, reason="needed an element that was removed")]
    fields: dict = {}
    for k, v in el.items():
        if k in SKIP:
            continue
        if k in FIELD_PREFIX and isinstance(v, list):
            item_cls = cls.model_fields[k].annotation.__args__[0]
            items = [i for i in v if not any(isinstance(x, str) and x in gone and _required(item_cls, f)
                                             for f, x in i.items() if f != "id")]
            new = [_strip(i, gone) for i in items]
        else:
            new = _strip(v, gone) if not (isinstance(v, str) and v in gone) else None
        if new != v:
            fields[k] = new
    return [ModelOp(op="update", kind=kind, id=eid, fields=fields, reason="referred to an element that was removed")] \
        if fields else []




def removal_ops(model: ProjectModel, kind: str, ids: list[str], reason: str) -> list[ModelOp]:
    """Remove top-level elements of `kind` together with their traces, and clean every reference to them (or
    to their members) elsewhere — the same rules `reconcile` uses for an element a revised view dropped."""
    data = model.model_dump(mode="json")
    coll = KINDS[kind][0]
    gone = set(ids) | {n for eid in ids if eid in data[coll] for n in _nested_ids(data[coll][eid])}
    ops = [ModelOp(op="unlink", kind="trace", id=t["source"], reason=reason,
                   fields={"target": t["target"], "type": t["type"]})
           for t in data["traces"] if t["source"] in gone or t["target"] in gone]
    ops += [ModelOp(op="remove", kind=kind, id=eid, reason=reason) for eid in ids if eid in data[coll]]
    trial = apply_patch(model, ModelPatch(agent="reconcile", phase="", ops=ops)).model
    tdata = trial.model_dump(mode="json")
    owners_ = _owners(trial, tdata, gone)
    for k, (c, _) in KINDS.items():
        for eid in sorted(owners_ & set(tdata[c])):
            ops += _cleanup(k, eid, tdata[c][eid], gone)
    return ops


def reference_cleanup(model: ProjectModel, ops: list[ModelOp], gone: set[str], reason: str) -> list[ModelOp]:
    """Ops that make every element stop referring to `gone` once `ops` are applied — e.g. the acceptance
    criteria a requirement update dropped (Kaffeekasse run 2026-12-04: "TST-108 refers to AC-015, which does not
    exist" stopped a requirement ticket). Same rules as `removal_ops`: a test keeps its requirement, loses the
    criterion."""
    trial = apply_patch(model, ModelPatch(agent="reconcile", phase="", ops=ops)).model
    tdata = trial.model_dump(mode="json")
    out = [ModelOp(op="unlink", kind="trace", id=t["source"], reason=reason,
                   fields={"target": t["target"], "type": t["type"]})
           for t in tdata["traces"] if t["source"] in gone or t["target"] in gone]
    owners_ = _owners(trial, tdata, gone)
    for k, (c, _) in KINDS.items():
        for eid in sorted(owners_ & set(tdata[c])):
            out += _cleanup(k, eid, tdata[c][eid], gone)
    return out
