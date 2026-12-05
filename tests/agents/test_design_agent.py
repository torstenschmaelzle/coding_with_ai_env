import pytest

from env.agents.design import VIEWS, DesignAgent, context
from env.agents.requirements import RequirementsAgent
from env.artefacts.ops import apply_patch
from env.artefacts.store import ArtefactStore
from tests.fakes import DRAFT, scripted_llm
from tests.fakes_design import ALL


@pytest.fixture
def store(tmp_path):
    """A project whose P1 (requirements of tests.fakes.DRAFT) is approved."""
    s = ArtefactStore(tmp_path / "proj")
    s.init("Room booking")
    from env.agents.requirements import RequirementsDraft
    patch, _ = RequirementsAgent(None).to_patch(RequirementsDraft(**DRAFT), [])
    applied = s.apply(patch)
    s.commit("P1", list(applied.resolved.values()))
    return s


def run_all_views(store, tmp_path):
    llm, t = scripted_llm(tmp_path, ALL)
    agent, results = DesignAgent(llm), {}
    for view in VIEWS:
        r = agent.generate(view, store.load(), "Students book rooms.")
        store.apply(r.patch)
        results[view] = r
    return results, t


@pytest.mark.req("ENV-20", "ENV-24")
def test_all_views_build_a_valid_connected_model(store, tmp_path):
    results, t = run_all_views(store, tmp_path)
    m = store.load()
    prompts = [c["prompt"] for c in t.calls]
    assert prompts == ["design.use_cases", "design.domain", "design.classes", "design.sequences",
                       "design.sequences", "design.states", "design.deployment"]  # one view per call, sequences per UC
    focus = sorted(c["messages"][1]["content"].split("\n", 1)[0] for c in t.calls if c["prompt"] == "design.sequences")
    assert focus == ["Model the sequence diagram for: ONLY use case UC-001 (Book room)",
                     "Model the sequence diagram for: ONLY use case UC-002 (Cancel booking)"]
    assert {a.name for a in m.actors.values()} == {"Student", "Staff"}
    assert [c.name for c in m.classes.values()] == ["Room", "Booking", "BookingService"]
    booking = m.classes["CLS-002"]
    assert booking.realises_concept == "DOM-002" and booking.component == "CMP-001"
    status = next(a for a in booking.attributes if a.name == "status")
    assert status.type.ref == "ENM-001", "enum key in a type becomes a model reference"
    assert next(a for a in booking.attributes if a.name == "room").type.ref == "CLS-001"
    assert booking.operations[0].rule_refs == ["BR-001"]
    seq = m.sequences["SEQ-001"]
    book = next(o for o in m.classes["CLS-003"].operations if o.name == "book")
    assert seq.messages[0].op_ref == book.id, "sequence messages point at the class operation by ID"
    assert seq.messages[1].rule_ref == "BR-001" and seq.messages[1].alt_group == "g1"
    sm = m.state_machines["SM-001"]
    assert [s.literal for s in sm.states] == ["ACTIVE", "CANCELLED"] and sm.transitions[0].guard_rule == "BR-001"
    links = {(tl.source, tl.target, tl.type) for tl in m.traces}
    assert ("UC-001", "REQ-001", "realises") in links and ("UC-001", "REQ-002", "realises") in links
    assert (book.id, "REQ-002", "realises") in links, "operation-level trace for C5 navigation"
    assert ("ART-001", "CMP-001", "deploys") in links


@pytest.mark.req("ENV-20", "ENV-05")
def test_wrong_references_are_dropped_and_reported_not_applied(store, tmp_path):
    results, _ = run_all_views(store, tmp_path)
    w = {v: " | ".join(r.warnings) for v, r in results.items()}
    assert "unknown requirement 'REQ-777'" in w["use_cases"] and "duplicate use case 'U1'" in w["use_cases"]
    assert "REQ-003" not in w["use_cases"], "non-functional requirements need no use case"
    assert "unknown concept, dropped" in w["domain"]
    assert "unknown participants" in w["sequences"] and "'check duration'" not in w["sequences"]  # self-call: no warning
    # the fixture now has a sequence for every use case; a missing one is the consistency pass's COV-UC (ADR 0017)
    assert "has no sequence diagram" not in w["sequences"]
    assert len(store.load().use_cases) == 2


@pytest.mark.req("ENV-20")
def test_context_shows_ids_for_the_next_view(store, tmp_path):
    run_all_views(store, tmp_path)
    text = context(store.load())
    assert "REQ-002 [functional] Booking lasts at most 2 h" in text
    assert "CLS-003 BookingService <<service>>" in text and "book(room, start, end)" in text
    assert "ENM-001 BookingStatus = ACTIVE, CANCELLED" in text


@pytest.mark.req("ENV-20", "ENV-22", "ENV-05")
def test_an_alt_group_label_that_looks_like_an_id_is_not_a_reference(store, tmp_path):
    # live run 1 Dec: DeepSeek named its alt blocks "ALT-001"; the validator took the label for a reference to a
    # missing element and refused the whole sequence revision
    import copy
    from env.artefacts.validate import validate
    import tests.fakes_design as fd
    seqs = copy.deepcopy(fd.SEQUENCES)
    for msg in seqs["sequences"][0]["messages"]:
        if msg.get("alt_group"):
            msg["alt_group"] = "ALT-001"
    script = {**ALL, "design.sequences": [lambda m: seqs if "UC-001" in m[1]["content"].split("\n", 1)[0]
                                          else fd.CANCEL]}
    llm, _ = scripted_llm(tmp_path, script)
    agent = DesignAgent(llm)
    for view in VIEWS:
        store.apply(agent.generate(view, store.load(), "Students book rooms.").patch)
    m = store.load()
    groups = {x.alt_group for x in m.sequences["SEQ-001"].messages if x.alt_group}
    assert len(groups) == 1 and not any(g.startswith("ALT-") for g in groups), "one group, not an ID"
    assert not [f for f in validate(m) if "ALT-001" in f.message]


def _every_use_case(messages):
    """Live run 2026-12-01: asked for ONLY one use case, with the whole view in the revise prompt, DeepSeek answered
    with the sequences of every use case."""
    from tests.fakes_design import CANCEL, SEQUENCES
    return {"sequences": SEQUENCES["sequences"] + CANCEL["sequences"]}


@pytest.mark.req("ENV-20", "ENV-22")
@pytest.mark.parametrize("scoped", [False, True])
def test_a_revision_keeps_only_the_focused_use_case_per_call(store, tmp_path, scoped):
    run_all_views(store, tmp_path)
    before = store.load()
    assert len(before.sequences) == 2
    llm, _ = scripted_llm(tmp_path / "revise", {**ALL, "design.sequences": [_every_use_case]})
    scope = set(before.sequences) if scoped else None
    r = DesignAgent(llm).revise("sequences", before, "Students book rooms.", "add a log line", scope)
    store.apply(r.patch)
    after = store.load()
    assert sorted((s.use_case, s.name) for s in after.sequences.values()) == \
        [("UC-001", "Book room"), ("UC-002", "Cancel booking")], "no near-duplicate sequences"
    assert any("other use case" in w for w in r.warnings)


@pytest.mark.req("ENV-20", "ENV-24")
def test_a_class_may_point_at_an_enumeration_and_a_bad_end_says_what_it_is():
    """Live run 2026-12-03: `association C1–E1: unknown class, dropped` — E1 was the Category enumeration, and a
    class → enum line was refused although enums are drawn in the same diagram."""
    from env.agents.design import ClassDraft, DAssoc, DClass, DEnum, build_classes
    from env.artefacts.model import ProjectModel
    d = ClassDraft(enums=[DEnum(key="E1", name="Category", literals=["FOOD", "FUN"])],
                   classes=[DClass(key="C1", name="Expense"), DClass(key="C2", name="CategoryTotal")],
                   associations=[DAssoc(source="C1", target="E1", kind="dependency"),
                                 DAssoc(source="CategoryTotal", target="Category"),
                                 DAssoc(source="C1", target="X9")])
    b = build_classes(d, ProjectModel.empty("x"))
    ends = [(o.fields["source"], o.fields["target"]) for o in b.ops if o.kind == "association"]
    assert ends == [("$cls_C1", "$enm_E1"), ("$cls_C2", "$enm_E1")]
    assert b.warnings == ["association C1–X9: X9 is no class or enumeration of the draft, dropped"]


@pytest.mark.req("ENV-20", "ENV-22")
def test_a_revision_never_deletes_the_sequence_of_a_use_case_that_still_exists(store, tmp_path):
    """Live run 2026-12-03 (CR-004): asked to add the missing sequence of a new use case, the DesignAgent rewrote the
    whole view; "View expenses" and "Delete expense" did not come back and were deleted."""
    from tests.fakes_design import SEQUENCES
    run_all_views(store, tmp_path)
    before = store.load()
    llm, _ = scripted_llm(tmp_path / "r", {**ALL, "design.sequences": [lambda m: SEQUENCES if "UC-001" in m[1][
        "content"].split("\n", 1)[0] else {"sequences": []}]})  # the call for UC-002 answers nothing
    r = DesignAgent(llm).revise("sequences", before, "Students book rooms.", "add a log line")
    store.apply(r.patch)
    assert set(store.load().sequences) == set(before.sequences), "Cancel booking keeps its sequence"
    assert any("Cancel booking" in w and "kept" in w for w in r.warnings)


@pytest.mark.req("ENV-20", "ENV-22")
def test_a_missing_sequence_is_added_without_touching_the_others(store, tmp_path):
    """The consistency repair "use case X has no sequence diagram" generates ONLY X's sequence."""
    run_all_views(store, tmp_path)
    m = store.load()
    sid = next(s for s, x in m.sequences.items() if x.use_case == "UC-002")
    keep = m.sequences[next(s for s in m.sequences if s != sid)]
    del m.sequences[sid]  # UC-002 lost its sequence
    asked = []
    llm, _ = scripted_llm(tmp_path / "r", {**ALL, "design.sequences": [
        lambda msgs: asked.append(msgs[1]["content"]) or _every_use_case(msgs)]})
    r = DesignAgent(llm).revise("sequences", m, "Students book rooms.", "use case Cancel booking has no sequence",
                                use_cases=["UC-002"])
    after = apply_patch(m, r.patch).model
    assert len(asked) == 1 and "ONLY use case UC-002" in asked[0], "one call, for the missing use case only"
    assert sorted(x.use_case for x in after.sequences.values()) == ["UC-001", "UC-002"]
    assert after.sequences[keep.id] == keep, "the other sequence is untouched"


@pytest.mark.req("ENV-20", "ENV-24")
def test_a_controller_operation_keeps_the_route_the_design_gives_it():
    """ADR 0032: the web API is designed; the route goes from the draft into the operation."""
    from env.agents.design import ClassDraft, DClass, DOperation, build_classes
    from env.artefacts.model import ProjectModel
    d = ClassDraft(classes=[DClass(key="C1", name="RoomController", stereotype="controller", operations=[
        DOperation(name="get_rooms", route=" get /api/rooms "), DOperation(name="helper")])])
    ops = next(o for o in build_classes(d, ProjectModel.empty("x")).ops if o.kind == "design_class").fields["operations"]
    assert [o.get("route") for o in ops] == ["GET /api/rooms", None]
