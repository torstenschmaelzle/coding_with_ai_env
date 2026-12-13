"""Lean mode: the whole design in ONE call (run 2026-12-05: per-view calls, a sequence per use case and a repair
cascade cost 2.6 M tokens before the design was even approved; the first draft itself was about 0.1 M)."""
import pytest

from env.agents.design import VIEWS, DesignAgent
from tests.agents.test_design_agent import store  # noqa: F401  (fixture)
from tests.fakes import scripted_llm
from tests.fakes_design import FULL


def build_all(store, tmp_path, answer=FULL, revise=False):
    llm, t = scripted_llm(tmp_path, {"design.all": [answer]})
    agent = DesignAgent(llm)
    r = agent.design_all(store.load(), "Students book rooms.")
    results = {}
    for view in VIEWS:
        vr = agent.build_view(view, r.value, store.load(), r, revise)
        store.apply(vr.patch)
        results[view] = vr
    return results, t


@pytest.mark.req("ENV-20", "ENV-24")
def test_one_call_builds_every_view_with_references_by_key(store, tmp_path):
    results, t = build_all(store, tmp_path)
    m = store.load()
    assert [c["prompt"] for c in t.calls] == ["design.all"], "one call for the whole design"
    assert [c.name for c in m.classes.values()] == ["Room", "Booking", "BookingService"]
    booking = m.classes["CLS-002"]
    assert booking.realises_concept == "DOM-002", "a concept key becomes the concept's ID"
    assert booking.component == "CMP-001", "component class keys become class IDs"
    seq = next(iter(m.sequences.values()))
    assert seq.use_case == "UC-001" and [p.ref for p in seq.participants] == ["ACT-001", "CLS-003", "CLS-002"]
    book = next(o for o in m.classes["CLS-003"].operations if o.name == "book")
    assert seq.messages[0].op_ref == book.id
    sm = next(iter(m.state_machines.values()))
    assert sm.context_class == "CLS-002" and sm.status_enum == "ENM-001"
    assert not any("has no sequence diagram" in w for r in results.values() for w in r.warnings), \
        "one main sequence is the design, not a gap"


@pytest.mark.req("ENV-20", "ENV-24")
def test_a_change_in_one_call_keeps_the_ids_of_what_stays(store, tmp_path):
    build_all(store, tmp_path)
    before = store.load()
    import copy
    changed = copy.deepcopy(FULL)
    changed["classes"]["classes"][2]["operations"].append({"name": "cancel_booking", "params": []})
    build_all(store, tmp_path / "2", changed, revise=True)
    m = store.load()
    assert set(before.classes) == set(m.classes) and set(before.use_cases) == set(m.use_cases)
    assert "cancel_booking" in [o.name for o in m.classes["CLS-003"].operations]
    assert len(m.sequences) == len(before.sequences), "the change did not duplicate a sequence"
