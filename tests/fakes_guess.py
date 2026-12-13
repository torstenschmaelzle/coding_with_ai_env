"""Scripted LLM for the Number Guess scenario of Valeria's run 2026-11-19 (ADR 0016): a single-player CLI game
is built and deployed, then a P7 ticket "make it multiplayer" (no target) is worked as a change set.

Every agent answer is scripted by prompt; a change of a view returns its multiplayer version. No network."""

import json

from env.llm.transport import Completion
from tests.fakes_code import whole_tests

# ---------------------------------------------------------------- P1
DRAFT = {"requirements": [
    {"key": "R1", "name": "Guess the secret number", "description": "The player guesses until it is right.",
     "kind": "functional", "priority": "must", "nfr_category": None, "flags": [], "based_on_questions": [],
     "acceptance": [{"given": "the secret number is 42", "when": "the player guesses 50",
                     "then": 'the game displays "too high"'}]},  # ends in a quote: the docstring bug of the run
    {"key": "R2", "name": "Ask to play again", "description": "After a win the game asks to play again.",
     "kind": "functional", "priority": "must", "nfr_category": None, "flags": [], "based_on_questions": [],
     "acceptance": [{"given": "the player guessed right", "when": "the player answers no",
                     "then": "the game says goodbye and exits"}]},
    {"key": "R3", "name": "Operate as single-player CLI", "description": "One human plays in the terminal.",
     "kind": "functional", "priority": "must", "nfr_category": None, "flags": [], "based_on_questions": [],
     "acceptance": []}],
    "business_rules": [], "glossary": []}
NO_QUESTIONS = {"questions": [], "ready": True}

# ---------------------------------------------------------------- P2 (single player, then multiplayer)
USE_CASES = {"actors": [{"key": "A1", "name": "Player", "kind": "human"}], "use_cases": [
    {"key": "U1", "name": "Play a round", "primary_actor": "A1", "main_flow": ["Player guesses", "Game answers"],
     "requirement_ids": ["REQ-001", "REQ-003"]},
    {"key": "U2", "name": "Play again", "primary_actor": "A1", "main_flow": ["Game asks", "Player answers"],
     "requirement_ids": ["REQ-002"]}]}
USE_CASES_MULTI = {"actors": [{"key": "A1", "name": "Player", "kind": "human"}], "use_cases": [
    *USE_CASES["use_cases"],
    {"key": "U3", "name": "Take turn", "primary_actor": "A1", "main_flow": ["Current player guesses", "Turn passes"],
     "requirement_ids": ["REQ-003", "REQ-004", "REQ-005"]}]}
DOMAIN = {"concepts": [{"key": "D1", "name": "Game", "attributes": ["secret", "attempts"],
                        "requirement_ids": ["REQ-001", "REQ-003"]}], "associations": []}
DOMAIN_MULTI = {"concepts": [*DOMAIN["concepts"],
                             {"key": "D2", "name": "Player", "attributes": ["name", "secret", "guesses"],
                              "requirement_ids": ["REQ-003", "REQ-004"]}],
                "associations": [{"source": "D1", "target": "D2", "label": "has", "mult_source": "1", "mult_target": "2"}]}
CLASSES = {"enums": [], "classes": [
    {"key": "C1", "name": "Game", "stereotype": "entity", "concept_id": "DOM-001",
     "attributes": [{"name": "secret", "type": "int"}, {"name": "attempts", "type": "int"}]},
    {"key": "C2", "name": "GameService", "stereotype": "service", "requirement_ids": ["REQ-001", "REQ-003"],
     "operations": [{"name": "guess", "params": [{"name": "number", "type": "int"}], "returns": {"type": "str"},
                     "requirement_ids": ["REQ-001"]},
                    {"name": "play_again", "params": [{"name": "answer", "type": "str"}], "returns": {"type": "bool"},
                     "requirement_ids": ["REQ-002"]}]}],
    "associations": [{"source": "C2", "target": "C1", "kind": "dependency", "label": "runs"}]}
CLASSES_MULTI = {**CLASSES, "classes": [*CLASSES["classes"],
                                        {"key": "C3", "name": "Player", "stereotype": "entity", "concept_id": "DOM-002",
                                         "attributes": [{"name": "name", "type": "str"}, {"name": "secret", "type": "int"},
                                                        {"name": "guesses", "type": "int"}]}],
                 "associations": [*CLASSES["associations"],
                                  {"source": "C1", "target": "C3", "label": "has", "mult_source": "1", "mult_target": "2"}]}
SEQUENCES = {"sequences": [{"use_case_id": "UC-001", "name": "Guess", "participants": [
    {"key": "p", "ref": "ACT-001"}, {"key": "s", "ref": "CLS-002"}],
    "messages": [{"source": "p", "target": "s", "operation": "guess", "args": "number"}]}]}
AGAIN = {"sequences": [{"use_case_id": "UC-002", "name": "Play again", "participants": [
    {"key": "p", "ref": "ACT-001"}, {"key": "s", "ref": "CLS-002"}],
    "messages": [{"source": "p", "target": "s", "operation": "play_again", "args": "answer"}]}]}
TURN = {"sequences": [{"use_case_id": "UC-003", "name": "Take turn", "participants": [
    {"key": "p", "ref": "ACT-001"}, {"key": "s", "ref": "CLS-002"}],
    "messages": [{"source": "p", "target": "s", "operation": "guess", "args": "number of the current player"}]}]}


def sequences(messages):
    """One scenario per use case (they are generated in parallel), so every use case has a sequence."""
    focus = messages[1]["content"].split("\n", 1)[0]
    return next((seq for uc, seq in (("UC-001", SEQUENCES), ("UC-002", AGAIN), ("UC-003", TURN)) if uc in focus),
                {"sequences": []})
DEPLOYMENT = {"components": [{"key": "K1", "name": "Game core", "class_ids": ["CLS-001", "CLS-002"]}],
              "nodes": [{"key": "N1", "name": "Terminal", "kind": "device"}],
              "artifacts": [{"key": "F1", "name": "number-guess", "node": "N1", "components": ["K1"]}], "comm_paths": []}
DEPLOYMENT_MULTI = {**DEPLOYMENT, "components": [{"key": "K1", "name": "Game core",
                                                  "class_ids": ["CLS-001", "CLS-002", "CLS-003"]}]}


def _views(single, multi):
    """First answer: single player; any later one (a change or a rebuild): the multiplayer version."""
    return [single, multi]


def full(use_cases, domain, classes, deployment, seqs) -> dict:
    """The one-call design answer (ADR 0035): the per-view answers with every cross-view reference as a key."""
    import re
    keys = {"CLS": "C", "DOM": "D", "UC": "U", "ACT": "A"}
    text = json.dumps({"use_cases": use_cases, "domain": domain, "classes": classes,
                       "sequences": {"sequences": [x for sq in seqs for x in sq["sequences"]]},
                       "states": {"machines": []}, "deployment": deployment, "verdicts": []})
    return json.loads(re.sub(r'"(CLS|DOM|UC|ACT)-0*(\d+)"', lambda m: f'"{keys[m.group(1)]}{m.group(2)}"', text))


# first answer: single player; any later one (a change or a rebuild): the multiplayer version
DESIGN = {"design.all": [full(USE_CASES, DOMAIN, CLASSES, DEPLOYMENT, [SEQUENCES, AGAIN]),
                         full(USE_CASES_MULTI, DOMAIN_MULTI, CLASSES_MULTI, DEPLOYMENT_MULTI, [SEQUENCES, AGAIN, TURN])],
          "design.critique": [{"findings": []}]}

# ---------------------------------------------------------------- P4 / P5
SERVICE = {"imports": [], "methods": [
    {"name": "guess", "body": "return 'Correct!' if number == 42 else ('too high' if number > 42 else 'too low')"},
    {"name": "play_again", "body": "return answer.strip().lower() == 'yes'"}]}
MAIN = """# trace: CMP-001
import sys
from app.game_service import GameService


def main():
    svc = GameService()
    print("Guess a number between 1 and 100")
    while True:
        try:
            line = input("> ")
        except EOFError:
            print("Goodbye"); sys.exit(0)
        if not line.strip().isdigit():
            print("Invalid input"); continue
        answer = svc.guess(int(line))
        print(answer)
        if answer == "Correct!":
            try:
                again = input("Play again? ")
            except EOFError:
                again = "no"
            if not svc.play_again(again):
                print("Goodbye"); sys.exit(0)


if __name__ == "__main__":
    if "--help" in sys.argv:
        print("usage: python -m app.main"); sys.exit(0)
    main()
"""
ENTRY = {"kind": "cli", "files": [{"path": "app/main.py", "content": MAIN}], "dependencies": [],
         "run": "python -m app.main", "port": None, "health": None, "smoke_input": ["50", "42", "no"]}
TESTS = {
    "REQ-001": {"imports": ["from app.game_service import GameService"], "tests": [
        {"case": 0, "name": "too high", "body": "assert GameService().guess(50) == 'too high'"}]},
    "REQ-002": {"imports": ["from app.game_service import GameService"], "tests": [
        {"case": 0, "name": "no ends the game", "body": "assert GameService().play_again('no') is False"}]},
}
TESTS_NEW = {"imports": ["from app.game_service import GameService"], "tests": [
    {"case": 0, "name": "the game still answers", "body": "assert GameService().guess(42) == 'Correct!'"}]}

# ---------------------------------------------------------------- P7: the ticket of the run
TICKET = ("make it multiplayer: two people play in the terminal, each gets their own number to guess; the first to "
          "get it wins, but if the starting player gets it first, the other player gets one more try, so the same "
          "number of guesses means both win; once it is clear the other cannot win, ask to play again.")


def _req(name, given, when, then, ref=None):
    return {"name": name, "description": "", "kind": "functional", "priority": "must", "nfr_category": None,
            "flags": [], "acceptance": [{"ref": ref, "given": given, "when": when, "then": then}]}


CHANGE_SET = {"fundamental": True, "reason": "single player becomes multiplayer: who plays, turns and winning change",
              "questions": [], "changes": [
    {"action": "modify", "ref": "REQ-003", "reason": "two players instead of one",
     "requirement": _req("Two players take turns in the terminal", "two players", "the game starts",
                         "each player gets their own secret number")},
    {"action": "add", "reason": "turn order", "requirement": _req(
        "Players take turns", "player 1 has guessed", "the next guess is made", "it is player 2's turn")},
    {"action": "add", "reason": "the win and tie rule", "requirement": _req(
        "Equal guesses mean both win", "the starting player guessed right first", "the other player also guesses "
        "right with their extra try", "both players win")},
    {"action": "modify", "ref": "REQ-002", "reason": "play again when the outcome is decided",
     "requirement": _req("Ask to play again once the outcome is decided", "the other player can no longer win",
                         "the round ends", "the game asks to play again", ref="AC-002")}]}


def app(user: str) -> dict:
    """The whole app in one answer: each service gets the bodies of the methods its skeleton has (play_again
    moves with TurnLoop after the split), the entry point; the entity stays as designed."""
    from tests.fakes_code import _fill, skeletons_of
    sk = skeletons_of(user)
    files = []
    for rel in ("app/game_service.py", "app/turn_loop.py"):
        if rel in sk:
            mine = [x for x in SERVICE["methods"] if f"def {x['name']}(" in sk[rel]]
            files.append({"path": rel, "content": _fill(sk[rel], {"imports": [], "methods": mine})})
    entry = ENTRY_SPLIT if "app/turn_loop.py" in sk else ENTRY
    return {**entry, "files": files + entry["files"]}


def tests_for(user: str) -> dict:
    """Every test in one answer; once play_again lives in TurnLoop its test follows it."""
    table = TESTS_SPLIT if "TurnLoop" in user else TESTS
    return whole_tests(user, lambda u: table.get(u.split("\n")[1], TESTS_NEW))


class GuessTransport:
    """Answers by prompt; class code by class name, tests by requirement (they run in parallel)."""

    def __init__(self, **overrides):
        from tests.fakes import ScriptedTransport
        self.scripted = ScriptedTransport({**self._base(), **overrides})
        self.calls = self.scripted.calls

    @staticmethod
    def _base():
        return {
            "requirements.clarify": [NO_QUESTIONS], "requirements.draft": [DRAFT], "requirements.assess": [CHANGE_SET],
            "requirements.check": [{"conflicts": []}], **DESIGN}

    def complete(self, model, messages, temperature, json_mode, reasoning=None):
        system, user = messages[0]["content"], messages[1]["content"]
        for marker, answer in (("code.all", lambda: app(user)),
                               ("test.all", lambda: tests_for(user))):
            if f"[prompt:{marker}]" in system and marker in self.scripted.script:
                break  # a scenario overrides this answer
            if f"[prompt:{marker}]" in system:
                self.calls.append({"prompt": marker, "messages": messages})
                return Completion(json.dumps(answer()), 50, 10)
        return self.scripted.complete(model, messages, temperature, json_mode)


# ---------------------------------------------------------------- ADR 0017 acceptance scenarios
BEYOND = {"conflicts": [{"requirement": None, "kind": "beyond",
                         "reason": "no requirement mentions a best score"}]}
NONE = {"conflicts": []}
SCOREBOARD = {**CLASSES, "classes": [*CLASSES["classes"], {
    "key": "C3", "name": "Scoreboard", "stereotype": "service", "requirement_ids": [],
    "attributes": [{"name": "best", "type": "int"}],
    "operations": [{"name": "record", "params": [{"name": "guesses", "type": "int"}], "returns": {"type": "int"}}]}]}
SCOREBOARD_TRACED = {**SCOREBOARD, "classes": [*CLASSES["classes"], {
    **SCOREBOARD["classes"][2], "requirement_ids": ["REQ-004"],
    "operations": [{**SCOREBOARD["classes"][2]["operations"][0], "requirement_ids": ["REQ-004"]}]}]}
SCORE_CHANGE_SET = {"fundamental": False, "reason": "", "questions": [], "changes": [
    {"action": "add", "reason": "the best score the developer asked for", "requirement": {
        "name": "Keep the best guess count of the session", "description": "", "kind": "functional",
        "priority": "should", "nfr_category": None, "flags": [],
        "acceptance": [{"ref": None, "given": "two rounds took 7 and 5 guesses", "when": "the session shows the "
                        "best score", "then": "it shows 5"}]}}]}
USE_CASES_SCORE = {**USE_CASES, "use_cases": [
    {**USE_CASES["use_cases"][0], "requirement_ids": ["REQ-001", "REQ-003", "REQ-004"]}, USE_CASES["use_cases"][1]]}
SEQ_SCORE = {"sequences": [{**SEQUENCES["sequences"][0], "participants": [
    *SEQUENCES["sequences"][0]["participants"], {"key": "b", "ref": "CLS-003"}],
    "messages": [*SEQUENCES["sequences"][0]["messages"],
                 {"source": "s", "target": "b", "operation": "record", "args": "guesses"}]}]}
DEPLOY_3 = {**DEPLOYMENT, "components": [{"key": "K1", "name": "Game core",
                                          "class_ids": ["CLS-001", "CLS-002", "CLS-003"]}]}
SPLIT = {**CLASSES, "classes": [CLASSES["classes"][0],
    {**CLASSES["classes"][1], "operations": [CLASSES["classes"][1]["operations"][0]]},
    {"key": "C3", "name": "TurnLoop", "stereotype": "service", "requirement_ids": ["REQ-002"],
     "operations": [CLASSES["classes"][1]["operations"][1]]}],
    "associations": [*CLASSES["associations"], {"source": "C3", "target": "C2", "kind": "dependency", "label": "asks"}]}
SPLIT_ASSESS = {"reason": "play_again moved to TurnLoop", "views": [
    {"view": "sequences", "request": "Play again is handled by TurnLoop, not GameService"},
    {"view": "deployment", "request": "Game core also contains TurnLoop"},
    {"view": "domain", "request": "check that no new concept is needed"}]}
AGAIN_TL = {"sequences": [{**AGAIN["sequences"][0], "participants": [
    {"key": "p", "ref": "ACT-001"}, {"key": "t", "ref": "CLS-003"}],
    "messages": [{"source": "p", "target": "t", "operation": "play_again", "args": "answer"}]}]}


def sequences_after(change: str, uc: str, variant: dict):
    """The sequences view answers `variant` for use case `uc` once a request mentions `change`."""
    def answer(messages):
        user = messages[1]["content"]
        if change in user and uc in user.split("\n", 1)[0]:
            return variant
        return sequences(messages)
    return answer


MAIN_SPLIT = MAIN.replace("from app.game_service import GameService\n",
                          "from app.game_service import GameService\nfrom app.turn_loop import TurnLoop\n") \
    .replace("svc.play_again(again)", "TurnLoop().play_again(again)")
ENTRY_SPLIT = {**ENTRY, "files": [{"path": "app/main.py", "content": MAIN_SPLIT}]}
TESTS_SPLIT = {**TESTS, "REQ-002": {"imports": ["from app.turn_loop import TurnLoop"], "tests": [
    {"case": 0, "name": "no ends the game", "body": "assert TurnLoop().play_again('no') is False"}]}}


def cases_split(messages):
    """Test cases per requirement once play_again lives in TurnLoop."""
    return TESTS_SPLIT.get(messages[1]["content"].split("\n", 2)[1].split(" ")[0], TESTS_NEW)


# the split as ONE design answer (ADR 0035): TurnLoop has play_again, it is in Game core, it answers Play again
SINGLE = DESIGN["design.all"][0]
SPLIT_FULL = full(USE_CASES, DOMAIN, SPLIT, DEPLOY_3, [SEQUENCES, AGAIN_TL])
