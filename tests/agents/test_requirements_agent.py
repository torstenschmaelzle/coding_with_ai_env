import pytest

from env.agents.requirements import MAX_ROUNDS, Clarification, RequirementsAgent
from env.artefacts.model import ProjectModel
from env.artefacts.ops import apply_patch
from tests.fakes import DRAFT, NO_QUESTIONS, QUESTIONS, scripted_llm

DESC = "An app where HSG students can book study rooms."


@pytest.mark.req("ENV-11")
def test_asks_clarifying_questions_instead_of_guessing(tmp_path):
    llm, t = scripted_llm(tmp_path, {"requirements.clarify": [QUESTIONS]})
    out = RequirementsAgent(llm).clarify(DESC, answered=[], round=1)
    assert [q.question for q in out.value.questions][0] == "How long may a single booking last?"
    assert DESC in t.calls[0]["messages"][1]["content"]


@pytest.mark.req("ENV-11")
def test_previous_answers_are_given_back_to_the_model(tmp_path):
    llm, t = scripted_llm(tmp_path, {"requirements.clarify": [NO_QUESTIONS]})
    answered = [Clarification(question="How long?", answer="2 h", why="limit")]
    RequirementsAgent(llm).clarify(DESC, answered=answered, round=2)
    assert "How long?" in t.calls[0]["messages"][1]["content"] and "2 h" in t.calls[0]["messages"][1]["content"]


@pytest.mark.req("ENV-11", "NFR-06")
def test_no_more_than_max_rounds_question_rounds(tmp_path):
    llm, t = scripted_llm(tmp_path, {"requirements.clarify": [QUESTIONS]})
    out = RequirementsAgent(llm).clarify(DESC, answered=[], round=MAX_ROUNDS + 1)
    assert out.value.questions == [] and out.value.ready is True
    assert t.calls == [], "the cap is enforced in code, without asking the model"


@pytest.mark.req("ENV-10", "ENV-13")
def test_draft_becomes_a_patch_with_ids_acceptance_criteria_and_clarifications(tmp_path):
    llm, t = scripted_llm(tmp_path, {"requirements.draft": [DRAFT]})
    agent = RequirementsAgent(llm)
    clar = [Clarification(question="How long may a single booking last?", answer="2 h", why="limit",
                          options=["1 h", "2 h"])]
    result = agent.draft(DESC, clar)
    patch = result.patch
    assert patch.agent == "RequirementsAgent" and patch.phase == "P1" and patch.provenance == "LIVE"
    m = apply_patch(ProjectModel.empty("rb"), patch).model

    assert [(r.id, r.name) for r in m.requirements.values()] == [
        ("REQ-001", "Book a room"), ("REQ-002", "Booking lasts at most 2 h"), ("REQ-003", "Fast")]
    assert m.requirements["REQ-002"].acceptance[0].then == "the booking is rejected"
    assert m.requirements["REQ-002"].source_clarifications == ["CLR-001"]
    assert m.clarifications["CLR-001"].answer == "2 h"
    assert m.requirements["REQ-003"].flags == ["untestable"]
    assert m.rules["BR-001"].condition == "start - now >= 24 h"
    assert [(l.source, l.target, l.type) for l in m.traces] == [("BR-001", "REQ-001", "derives")]
    assert m.glossary["TRM-001"].synonyms == ["reservation"]
    # hallucinated references are dropped and reported, never applied
    assert sorted(result.warnings) == ["business rule B1 refers to unknown requirement R9",
                                       "requirement R3 refers to unknown question 7"]


@pytest.mark.req("ENV-12")
def test_feedback_and_current_draft_are_sent_when_revising(tmp_path):
    llm, t = scripted_llm(tmp_path, {"requirements.draft": [DRAFT]})
    RequirementsAgent(llm).draft(DESC, [], feedback="Split R1 into book and cancel", previous=DRAFT)
    user = t.calls[0]["messages"][1]["content"]
    assert "Split R1 into book and cancel" in user and "Booking lasts at most 2 h" in user


def test_replayed_draft_is_marked_replay(tmp_path):
    llm, _ = scripted_llm(tmp_path, {"requirements.draft": [DRAFT]}, mode="replay")
    agent = RequirementsAgent(llm)
    agent.draft(DESC, [])
    assert agent.draft(DESC, []).patch.provenance == "REPLAY"
