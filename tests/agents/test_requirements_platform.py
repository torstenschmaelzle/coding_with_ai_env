"""P1 knows what the environment can build (ADR 0003: the platform comes from the language adapter).

Live run 2026-12-01: a to-do app "in plain HTML, CSS and JavaScript with localStorage" was accepted as is, the
working instructions ("README first", "tests first") became product requirements, and the generated pytest
tests could never pass. These tests pin the platform description, the deterministic backstop question and
the prompts that carry the platform into clarify and draft.
"""

import pytest

from env.adapters.python import ALLOWED_THIRD_PARTY, PythonAdapter, platform_conflicts
from env.agents.requirements import MAX_ROUNDS, Clarification, RequirementsAgent
from env.artefacts.model import ProjectModel
from env.artefacts.ops import apply_patch
from tests.fakes import NO_QUESTIONS, QUESTIONS, scripted_llm

TODO = ("Build a small to-do list web app. Add, complete and delete tasks. Tasks persist in the browser "
        "(localStorage). One page, plain HTML, CSS and JavaScript. No frameworks, no build step. Work in this "
        "order: 1. Write a short README with goals and non-goals. 2. Write the tests first and show them "
        "failing. 3. Implement the app until the tests pass.")


def asked(text: str) -> set[str]:
    return {c.asked for c in platform_conflicts(text)}


# ---------------------------------------------------------------- the platform description
@pytest.mark.req("ENV-11", "ENV-13")
def test_the_platform_is_described_by_the_adapter_from_its_real_constraints():
    p = PythonAdapter().platform
    assert p == PythonAdapter.platform
    for lib in ALLOWED_THIRD_PARTY:
        assert lib in p, f"allowed library {lib} missing from the platform description"
    for must in ("Python", "FastAPI", "command-line", "pytest", "JSON file", "SQLite", "localStorage",
                 "sessionStorage", "IndexedDB", "React", "mobile", "build step"):
        assert must in p, must


@pytest.mark.req("ENV-11")
def test_code_agent_uses_the_same_allowlist_as_the_platform_description():
    from env.agents import code
    assert code.ALLOWED_THIRD_PARTY is ALLOWED_THIRD_PARTY


# ---------------------------------------------------------------- deterministic conflict scan
@pytest.mark.req("ENV-11", "ENV-13")
@pytest.mark.parametrize("text, label", [
    ("Tasks are saved in localStorage.", "browser localStorage"),
    ("Keep the cart in sessionStorage", "browser sessionStorage"),
    ("Use IndexedDB for offline data", "IndexedDB"),
    ("Tasks persist in the browser.", "data kept in the browser"),
    ("The session state is stored only in cookies.", "state kept only in cookies"),
    ("A React front end with a list view", "a JavaScript framework (React, Vue, Angular, Svelte, …)"),
    ("Build it with Vue.js", "a JavaScript framework (React, Vue, Angular, Svelte, …)"),
    ("An Angular dashboard", "a JavaScript framework (React, Vue, Angular, Svelte, …)"),
    ("A Svelte app", "a JavaScript framework (React, Vue, Angular, Svelte, …)"),
    ("A Node.js backend", "Node.js / npm"),
    ("an Express server for the API", "Node.js / npm"),
    ("written in TypeScript", "TypeScript"),
    ("One page, plain HTML, CSS and JavaScript.", "app logic in JavaScript"),
    ("Use vanilla JS for the logic", "app logic in JavaScript"),
    ("A Java backend", "another programming language"),
    ("Implement it in Kotlin", "another programming language"),
    ("A Swift app", "another programming language"),
    ("An iOS app for runners", "a mobile app"),
    ("An Android app for runners", "a mobile app"),
    ("A mobile app to track water intake", "a mobile app"),
    ("A desktop app built with Electron", "a desktop application"),
    ("A desktop GUI to manage invoices", "a desktop application"),
    ("A Chrome extension that blocks ads", "a browser extension"),
    ("bundle it with webpack", "a build step"),
])
def test_platform_conflicts_are_found(text, label):
    assert label in asked(text)


@pytest.mark.req("ENV-11")
@pytest.mark.parametrize("text", [
    "A Python CLI that converts temperatures.",
    "An app where HSG students can book study rooms.",
    "A web app with plain HTML and CSS pages for the room list.",
    "No frameworks, no build step.",
    "Use Python, not Java.",
    "A web app without React or Vue.",
    "A cookie shop: customers order cookies online.",
    "Students react to posts; the server stores them in a JSON file.",
    "A departure board web page served by FastAPI.",
])
def test_no_false_positives(text):
    assert platform_conflicts(text) == []


@pytest.mark.req("ENV-11")
def test_the_live_todo_description_conflicts_on_storage_and_javascript():
    found = asked(TODO)
    assert {"browser localStorage", "data kept in the browser", "app logic in JavaScript"} <= found
    assert "a build step" not in found, "'no build step' is a negation"
    c = {c.asked: c for c in platform_conflicts(TODO)}["browser localStorage"]
    assert c.found.lower() == "localstorage" and "JSON file" in c.instead


# ---------------------------------------------------------------- clarify: platform, backstop, limits
@pytest.mark.req("ENV-11", "NFR-06")
def test_rounds_are_capped_in_code_but_the_questions_of_a_round_are_not():
    """2026-12-11: at most three rounds, like every loop; a round carries every question the agent has."""
    assert MAX_ROUNDS == 3


@pytest.mark.req("ENV-11")
def test_clarify_prompt_carries_the_platform_and_the_limits(tmp_path):
    llm, t = scripted_llm(tmp_path, {"requirements.clarify": [NO_QUESTIONS]})
    RequirementsAgent(llm).clarify("A Python CLI that converts temperatures.", answered=[], round=1)
    system, user = (m["content"] for m in t.calls[0]["messages"])
    assert PythonAdapter.platform in user
    assert "round 1 of at most 3" in user
    for rule in ("Ask EVERY open question", "I can only build", "working instructions", "coverage checklist",
                 "ready = true only when"):
        assert rule in system, rule


@pytest.mark.req("ENV-11", "ENV-13")
def test_round_one_starts_with_a_platform_question_when_the_model_missed_it(tmp_path):
    llm, _ = scripted_llm(tmp_path, {"requirements.clarify": [QUESTIONS]})
    out = RequirementsAgent(llm).clarify(TODO, answered=[], round=1).value
    first = out.questions[0]
    assert first.question.startswith("I can only build")
    assert "localStorage" in first.question and "instead" in first.question and first.question.endswith("OK?")
    assert "JSON file" in first.assumption_if_unanswered
    assert len(first.options) >= 2
    assert [q.question for q in out.questions[1:]] == [q["question"] for q in QUESTIONS["questions"]]
    assert out.ready is False


@pytest.mark.req("ENV-11")
def test_the_platform_question_is_added_even_when_the_model_says_ready(tmp_path):
    llm, _ = scripted_llm(tmp_path, {"requirements.clarify": [NO_QUESTIONS]})
    out = RequirementsAgent(llm).clarify(TODO, answered=[], round=1).value
    assert len(out.questions) == 1 and out.questions[0].question.startswith("I can only build")
    assert out.ready is False


@pytest.mark.req("ENV-11")
def test_no_duplicate_when_the_model_already_raised_the_platform(tmp_path):
    raised = {"questions": [{"question": "I can only build Python web apps; localStorage is not possible, I "
                                         "will store tasks in a JSON file on the server instead — OK?",
                             "why": "platform", "options": ["OK", "No"], "assumption_if_unanswered": "JSON file"}],
              "ready": False}
    llm, _ = scripted_llm(tmp_path, {"requirements.clarify": [raised]})
    out = RequirementsAgent(llm).clarify(TODO, answered=[], round=1).value
    assert [q.question for q in out.questions] == [raised["questions"][0]["question"]]


@pytest.mark.req("ENV-11")
def test_no_platform_question_without_a_conflict_or_after_round_one(tmp_path):
    llm, _ = scripted_llm(tmp_path, {"requirements.clarify": [NO_QUESTIONS]})
    agent = RequirementsAgent(llm)
    assert agent.clarify("A Python CLI that converts temperatures.", [], round=1).value.questions == []
    answered = [Clarification(question="I can only build …", answer="OK")]
    assert agent.clarify(TODO, answered, round=2).value.questions == []


@pytest.mark.req("ENV-11")
def test_every_question_of_a_round_is_kept_and_the_platform_one_first(tmp_path):
    many = {"questions": [{"question": f"Q{i}?", "why": "", "options": [], "assumption_if_unanswered": "x"}
                          for i in range(12)], "ready": False}
    llm, _ = scripted_llm(tmp_path, {"requirements.clarify": [many]})
    out = RequirementsAgent(llm).clarify(TODO, answered=[], round=1).value
    assert len(out.questions) == 13 and out.questions[0].question.startswith("I can only build")


# ---------------------------------------------------------------- draft: platform and the "adapted" flag
ADAPTED = {"requirements": [
    {"key": "R1", "name": "Keep tasks between visits",
     "description": "Asked: tasks persist in the browser (localStorage). Built instead: tasks are stored on the "
                    "server in a JSON file, because this environment builds Python apps only.",
     "kind": "functional", "priority": "must", "nfr_category": None,
     "acceptance": [{"given": "a saved task", "when": "the app restarts", "then": "the task is still listed"}],
     "flags": ["adapted"], "based_on_questions": [0]}]}


@pytest.mark.req("ENV-10", "ENV-13")
def test_draft_prompt_carries_the_platform_and_the_adapted_rule(tmp_path):
    llm, t = scripted_llm(tmp_path, {"requirements.draft": [ADAPTED]})
    RequirementsAgent(llm).draft(TODO, [])
    system, user = (m["content"] for m in t.calls[0]["messages"])
    assert PythonAdapter.platform in user
    for rule in ('"adapted"', "Asked:", "Built instead:", "working instructions", "never requirements"):
        assert rule in system, rule


@pytest.mark.req("ENV-10", "ENV-13")
def test_an_adapted_requirement_keeps_its_flag_in_the_model(tmp_path):
    llm, _ = scripted_llm(tmp_path, {"requirements.draft": [ADAPTED]})
    clar = [Clarification(question="I can only build Python apps … OK?", answer="OK")]
    m = apply_patch(ProjectModel.empty("todo"), RequirementsAgent(llm).draft(TODO, clar).patch).model
    r = m.requirements["REQ-001"]
    assert r.flags == ["adapted"] and "Built instead:" in r.description
