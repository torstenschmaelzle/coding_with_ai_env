"""Maintenance tickets (ADR 0015): `ChangeRequest` elements in the project model, versioned with it.

A ticket is opened by the developer or by the environment (a failed check, the FailureAnalyst), moves
`open → reproduced → fixing → verified → closed` (or `rejected` / `cannot_reproduce`), and keeps every state
change with its reason in `history`. All changes go through `ModelPatch`, like every other change.
"""

# implements: ENV-60, ENV-62

import datetime as dt

from env.artefacts.ids import is_id
from env.artefacts.ops import ModelOp, ModelPatch
from env.artefacts.store import ArtefactStore
from env.llm import usage

OPEN_STATES = ("open", "reproduced", "fixing", "verified")


class UndoRefused(Exception):
    """The change set cannot be undone on its own; the message says why, in words for the developer."""


def _now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def open_ticket(store: ArtefactStore, kind: str, text: str, target: str | None = None, source: str = "developer",
                evidence: str = "", seeds: list[str] | None = None, state: str = "open") -> str:
    """A new ticket. `state="suggested"` (spec D9): filed by the system or an agent where no step waits on it — it
    is listed for the developer to accept or dismiss and is not part of the queue (not in OPEN_STATES)."""
    model = store.load()
    ids = [s for s in (seeds or ([target] if target else [])) if is_id(s)]
    ids = [i for i in ids if any(i in getattr(model, c) for c in ("requirements", "classes", "use_cases", "sequences",
                                                                    "state_machines", "components", "nodes", "tests"))]
    patch = ModelPatch(agent=source, phase="P7", summary=f"ticket: {text[:60]}", ops=[ModelOp(
        op="add", kind="change_request", id="$t", reason=f"opened by {source}", fields={
            "name": text.strip().splitlines()[0][:80] or kind, "kind": kind, "text": text, "target": target,
            "source": source, "evidence": evidence[-4000:], "seeds": ids, "state": state,
            "history": [{"ts": _now(), "state": state, "note": f"opened by {source}"}]})])
    return store.apply(patch).resolved["$t"]


def set_state(store: ArtefactStore, cid: str, state: str, note: str = "", **fields) -> None:
    t = store.load().changes[cid]
    history = [h.model_dump() for h in t.history] + [{"ts": _now(), "state": state, "note": note}]
    store.apply(ModelPatch(agent="orchestrator", phase="P7", summary=f"{cid} → {state}", ops=[ModelOp(
        op="update", kind="change_request", id=cid, reason=note or state,
        fields={"state": state, "history": history, **fields})]))
    if state == "fixing":
        usage.set_ticket(cid)  # the calls made from here on in this node fix this ticket (ADR 0021)


def rows(store: ArtefactStore) -> list[dict]:
    """Tickets for the P7 view: open ones first, newest first."""
    out = []
    for cid, t in store.load().changes.items():
        out.append({"id": cid, "kind": t.kind, "state": t.state, "source": t.source, "title": t.name,
                    "text": t.text, "target": t.target, "evidence": t.evidence, "regression_test": t.regression_test,
                    "commit": t.commit, "history": [h.model_dump() for h in t.history],
                    "open": t.state in OPEN_STATES, "fundamental": t.fundamental, "impact_summary": t.impact_summary,
                    "marks": dict(t.marks), "blocked_by": t.blocked_by, "suggested_kind": t.suggested_kind,
                    "suggestion": t.suggestion, "suggested": t.state == "suggested"})
    return sorted(out, key=lambda r: (not r["open"], r["id"]), reverse=False)


def clear_marks(store: ArtefactStore, cid: str, ids: list[str], reason: str) -> None:
    """Drop marks an agent disputed with a reason (spec D8), so they do not travel on to P4 and P5; the history
    says which and why."""
    t = store.load().changes.get(cid)
    gone = [i for i in ids if t is not None and i in t.marks]
    if not gone:
        return
    history = [h.model_dump() for h in t.history] + [
        {"ts": _now(), "state": t.state, "note": f"marks cleared: {', '.join(gone)} — {reason}"}]
    store.apply(ModelPatch(agent="orchestrator", phase="P7", summary=f"{cid}: marks cleared", ops=[ModelOp(
        op="update", kind="change_request", id=cid, reason=reason,
        fields={"marks": {k: v for k, v in t.marks.items() if k not in gone}, "history": history})]))


def add_marks(store: ArtefactStore, cid: str | None, marks: dict[str, str], **fields) -> None:
    """Record what a ticket touched (ADR 0016): ID or file -> new / changed / removed / suspect. A stronger mark
    is never weakened (new and changed stay, suspect does not overwrite them)."""
    if not cid or (not marks and not fields):
        return
    t = store.load().changes.get(cid)
    if t is None:
        return
    rank = {"suspect": 0, "changed": 1, "removed": 2, "new": 3}
    merged = dict(t.marks)
    for key, kind in marks.items():
        if rank.get(kind, 0) >= rank.get(merged.get(key, ""), -1):
            merged[key] = kind
    store.apply(ModelPatch(agent="orchestrator", phase="P7", summary=f"{cid}: marks", ops=[ModelOp(
        op="update", kind="change_request", id=cid, reason="what the ticket touched",
        fields={"marks": merged, **fields})]))


def active_marks(store: ArtefactStore, cid: str | None) -> dict[str, str]:
    t = store.load().changes.get(cid or "")
    return dict(t.marks) if t and t.state in OPEN_STATES else {}


def undo_base(store: ArtefactStore, cid: str) -> str:
    """The commit the project goes back to when `cid` is undone: the one before its first commit. Commits of
    tickets already undone are passed over (their content is gone already); any other commit on top builds on
    `cid` and refuses the undo — undo the later change first."""
    model = store.load()
    undone = {k for k, t in model.changes.items() if t.state == "undone"}
    mine = False
    for sha, subject, tks in store.history():
        if cid in tks:
            mine = True
            continue
        if tks and set(tks) <= undone:
            if mine:
                raise UndoRefused(f"{cid}'s commits are interleaved with {', '.join(tks)}")
            continue
        if mine:
            return sha
        raise UndoRefused(f"“{subject}” ({sha[:7]}) came after {cid} and builds on it — undo that change first")
    raise UndoRefused(f"{cid} has no recorded commits (worked on before tickets were recorded in commits)")


def undo(store: ArtefactStore, cid: str) -> str:
    """Undo a change set (W4 #5): the project goes back to the commit before the ticket's first commit, as a NEW
    commit (history is kept). Tickets are kept as they are now — they are the record — and `cid` becomes `undone`."""
    t = store.load().changes.get(cid)
    if t is None or t.state != "closed":
        raise UndoRefused(f"only a closed ticket can be undone; {cid} is {t.state if t else 'unknown'}")
    base = undo_base(store, cid)
    changes = store.load().changes
    store.restore(base)
    model = store.load()
    model.changes = changes
    store.save(model)
    set_state(store, cid, "undone", f"change set undone: back to {base[:7]}")
    return store.record(f"P7: undo {cid} — back to {base[:7]}", {"Gate": "P7", "Ticket": cid, "Undoes": cid})
