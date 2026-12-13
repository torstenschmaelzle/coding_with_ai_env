"""Scripted LLM for tests: answers by prompt name, records every call. No network, no key."""

import json

from env.llm.client import LLMClient
from env.llm.config import LLMConfig
from env.llm.transport import Completion

NO_TESTS = {"imports": [], "tests": []}


REQUEST_TEST = {"name": "the_request_holds", "imports": [], "body": "assert True  # bug check"}
NO_REPAIR = {"summary": "nothing found to change", "files": [], "set_aside": [], "remaining": []}


def agree(messages) -> dict:
    """Unscripted triage (ADR 0035): the ChangeAnalyst agrees with the kind the developer chose (a bug before a
    deployment is code); flows that test a disagreement script change.analyse themselves."""
    import re
    m = re.search(r"^The kind the developer chose: (\w+)", messages[1]["content"], flags=re.M)
    kind = m.group(1) if m and m.group(1) in ("requirements", "requirement", "design", "code", "bug") else "code"
    return {"level": "requirements" if kind == "requirement" else kind, "target": None, "seeds": [],
            "reason": "as the developer said"}


class ScriptedTransport:
    def __init__(self, script: dict[str, list]):
        # script: prompt marker (found in the system message) -> list of responses (dict or str), used in order
        self.script = {k: list(v) for k, v in script.items()}
        self.calls: list[dict] = []

    def complete(self, model, messages, temperature, json_mode, reasoning=None):
        system = messages[0]["content"]
        for marker, responses in self.script.items():
            if f"[prompt:{marker}]" in system:
                self.calls.append({"prompt": marker, "messages": messages})
                r = responses.pop(0) if len(responses) > 1 else responses[0]
                if callable(r):  # answer depending on the request (calls may run in parallel)
                    r = r(messages)
                return Completion(r if isinstance(r, str) else json.dumps(r), 50, 10)
        if "[prompt:change.analyse]" in system and "change.analyse" not in self.script:
            self.calls.append({"prompt": "change.analyse", "messages": messages})
            return Completion(json.dumps(agree(messages)), 50, 10)
        if "[prompt:repair.followup]" in system and "repair.followup" not in self.script:  # unscripted: no change
            self.calls.append({"prompt": "repair.followup", "messages": messages})
            return Completion(json.dumps(NO_REPAIR), 50, 10)
        if "[prompt:test.kill]" in system and "test.kill" not in self.script:  # unscripted: nothing to add
            self.calls.append({"prompt": "test.kill", "messages": messages})
            return Completion(json.dumps({"tests": [], "judged": []}), 50, 10)
        if "[prompt:test.regression]" in system and "test.regression" not in self.script:  # unscripted: a test
            self.calls.append({"prompt": "test.regression", "messages": messages})  # of a code ticket's request
            return Completion(json.dumps(REQUEST_TEST), 50, 10)
        if "[prompt:repair.oneshot]" in system and "repair.oneshot" not in self.script:
            self.calls.append({"prompt": "repair.oneshot", "messages": messages})
            return Completion(json.dumps(NO_REPAIR), 50, 10)
        for marker in ("code.all", "test.all"):  # unscripted: the room-booking app and its tests (tests.fakes_code)
            if f"[prompt:{marker}]" in system:
                from tests.fakes_code import whole_app, whole_tests
                from tests.fakes_tests import answer
                self.calls.append({"prompt": marker, "messages": messages})
                user = messages[1]["content"]
                out = whole_app(user) if marker == "code.all" else whole_tests(user, answer)
                return Completion(json.dumps(out), 50, 10)
        raise AssertionError(f"no scripted response for system prompt: {system[:80]}")


def scripted_llm(tmp_path, script, mode="live") -> tuple[LLMClient, ScriptedTransport]:
    t = ScriptedTransport(script)
    return LLMClient(LLMConfig(api_key="test", mode=mode, cache_path=tmp_path / "llm.sqlite"), t), t


QUESTIONS = {"questions": [
    {"question": "How long may a single booking last?", "why": "Needed for a testable limit",
     "options": ["1 h", "2 h", "no limit"], "assumption_if_unanswered": "2 h"},
    {"question": "Until when can a booking be cancelled?", "why": "Cancellation rule",
     "options": [], "assumption_if_unanswered": "any time"},
], "ready": False}
NO_QUESTIONS = {"questions": [], "ready": True}
DRAFT = {
    "requirements": [
        {"key": "R1", "name": "Book a room", "description": "A student books a free room for a time slot.",
         "kind": "functional", "priority": "must", "nfr_category": None,
         "acceptance": [{"given": "a free room", "when": "a student books 10:00-11:00", "then": "the booking is confirmed"}],
         "flags": [], "based_on_questions": []},
        {"key": "R2", "name": "Booking lasts at most 2 h", "description": "Longer bookings are rejected.",
         "kind": "functional", "priority": "must", "nfr_category": None,
         "acceptance": [{"given": "a free room", "when": "a student books 3 h", "then": "the booking is rejected"}],
         "flags": [], "based_on_questions": [0]},
        {"key": "R3", "name": "Fast", "description": "The system should be fast.", "kind": "non_functional",
         "priority": "should", "nfr_category": "performance", "acceptance": [], "flags": ["untestable"],
         "based_on_questions": [7]},
    ],
    "business_rules": [{"key": "B1", "name": "Cancel 24 h before", "condition": "start - now >= 24 h",
                        "requirement_keys": ["R1", "R9"]}],
    "glossary": [{"term": "Booking", "description": "A reservation of one room for one slot", "synonyms": ["reservation"]}],
}
