import pytest

from env.agents.design import context
from env.agents.requirements import RequirementsAgent
from env.artefacts.store import ArtefactStore
from tests.fakes import DRAFT, scripted_llm
from tests.fakes_design import ALL, build_design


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
    return build_design(store, llm), t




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




def _every_use_case(messages):
    """Live run 2026-12-01: asked for ONLY one use case, with the whole view in the revise prompt, DeepSeek answered
    with the sequences of every use case."""
    from tests.fakes_design import CANCEL, SEQUENCES
    return {"sequences": SEQUENCES["sequences"] + CANCEL["sequences"]}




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






@pytest.mark.req("ENV-20", "ENV-24")
def test_a_controller_operation_keeps_the_route_the_design_gives_it():
    """ADR 0032: the web API is designed; the route goes from the draft into the operation."""
    from env.agents.design import ClassDraft, DClass, DOperation, build_classes
    from env.artefacts.model import ProjectModel
    d = ClassDraft(classes=[DClass(key="C1", name="RoomController", stereotype="controller", operations=[
        DOperation(name="get_rooms", route=" get /api/rooms "), DOperation(name="helper")])])
    ops = next(o for o in build_classes(d, ProjectModel.empty("x")).ops if o.kind == "design_class").fields["operations"]
    assert [o.get("route") for o in ops] == ["GET /api/rooms", None]


@pytest.mark.req("ENV-23")
def test_start_and_end_pseudo_states_are_not_unknown_states():
    """Tic-tac-toe 2026-12-12: four `[*]→…` transitions were dropped with the warning "unknown state"."""
    from env.agents.design import DStateMachine, DTransition, StateDraft, build_states
    from env.artefacts.model import DesignClass, ProjectModel
    m = ProjectModel.empty("ttt")
    m.classes["CLS-001"] = DesignClass(id="CLS-001", name="Game", stereotype="entity")
    d = StateDraft(machines=[DStateMachine(name="Game", class_id="CLS-001", states=["PLAYING", "WON"], initial="PLAYING",
                                           transitions=[DTransition(source="[*]", target="PLAYING"),
                                                        DTransition(source="PLAYING", target="WON", trigger="win"),
                                                        DTransition(source="WON", target="[*]")])])
    b = build_states(d, m)
    assert not [w for w in b.warnings if "unknown state" in w]
