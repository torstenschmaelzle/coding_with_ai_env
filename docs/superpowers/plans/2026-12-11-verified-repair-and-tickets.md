# Verified repair, seeded-fault loop and reliable tickets — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Agents get real evidence and one shared playbook, the system checks their answers, surviving seeded faults
lead to proven fault-catching tests, and every ticket path is exercised on a test bed before the showcases.

**Architecture:** ADR 0035 stays: one LLM call per agent step, and the system runs every check. New deterministic
modules gather evidence: `testing/evidence.py` (failing tests), `testing/pagemap.py` (the running app's pages and
forms) and `testing/kill.py` (fault-killing tests). Their output goes into the existing agent calls through new
prompt slots. The orchestrator (`orchestrator/graph.py`) only wires them in. Nothing deterministic changes an
agent's output without a stated reason that the next call sees.

**Tech Stack:** Python 3.13, pytest, FastAPI/Starlette `TestClient`, httpx, pydantic, LangGraph, stdlib
`html.parser`.

**Spec:** `docs/superpowers/specs/2026-12-10-verified-repair-and-tickets-design.md`, sections D1–D10, 8, and Torsten's
answers. Read it before any task.

## Global Constraints

- One LLM call per agent step; no tool loops (ADR 0035). The D2 follow-up is a second, separate, logged call.
- DeepSeek through the lab key stays the default. No new provider or dependency.
- **Running the tests:** `PYTHONPATH=src ../coding_with_ai_env/.venv/bin/python -m pytest -q -p no:cacheprovider`.
  `PYTHONPATH=src` is needed because the venv's editable install points at the main checkout.
- **The suite must be green after every task.** Never skip or delete a test to get there (zero failing tests).
- **Tagging:**
  - Every new module starts with `# implements: ENV-xx`.
  - Every new test carries `@pytest.mark.req("ENV-xx")`.
  - Use ENV-41/42 for repair, ENV-43/44 for test strength, ENV-40 for test generation, ENV-51 for deploy checks,
    ENV-22/23 for P3, and ENV-60–64 for tickets.
- **Commits:** `type(scope): summary` (72 characters at most), then a body saying why, then the trailers
  `Refs: ADR-0036`, `AI-Tool: Claude Code (agentic)` and `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
  `scripts/check_commits.py` must pass. Commit only on `feat/one-pipeline`, never on `main`.
- **A deterministic step may refuse what an agent wrote only with a stated reason.** The reason goes into the next
  call's input and the gate (lesson 2026-12-06).
- **Restoring a saved state is for testing the environment only,** never for a final showcase run.
- Prompts keep their front matter (`version:`). Bump the version of every prompt you change.

## Review Focus

1. **A failing test that hangs during the evidence re-run:** the pack says "timed out after N s", and the repair
   round still runs. (Task 3)
2. **The app does not start when the page map is built:** the map reads "(the app did not start: <first error
   line>)", and the TestAgent call still happens. (Task 6)
3. **A form whose submission deletes data or logs the user out:** later forms are still submitted, and only a 5xx
   or a traceback fails the check. A 404 after a delete is not a failure. (Task 7)
4. **A kill test that times out on the faulted code:** it counts as NOT verified. A timeout proves nothing about
   the test. (Task 5)
5. **An `environment_fault` that cites text not in the evidence, or names a file the agent may write:** it is
   treated as `unsolved`, and the series continues. (Task 2)

---

### Task 1: Playbook and a known-good reference app (D5)

**Files:**
- Create: `src/env/agents/prompts/playbook.md`
- Create: `src/env/agents/prompts/reference/app/{__init__.py,clock.py,main.py}` and
  `src/env/agents/prompts/reference/app/templates/{base.html,index.html}`
- Create: `src/env/agents/prompts/reference/tests/test_reference.py`
- Modify: `src/env/agents/prompts.py` (add `playbook()`)
- Modify: `src/env/agents/prompts/{code.all,test.all,test.regression,repair.oneshot}.md` (add the `{playbook}` slot;
  delete the rules the playbook now holds)
- Modify: `src/env/agents/{code,test,repair}.py` (pass `playbook=playbook()` into those calls)
- Test: `tests/agents/test_playbook.py`

**Interfaces:**
- Produces: `env.agents.prompts.playbook() -> str`. It returns `playbook.md` followed by the reference app's
  `main.py` and `tests/test_reference.py`, each under a `--- path ---` header, at most 9 000 characters in total.
  Tasks 5 and 6 add `{playbook}` to `test.kill`.

**What goes in.**
- The playbook has about 10 numbered rules, two lines each plus a snippet. The spec's D5 lists them; take the wording
  from the matching failure-log rows.
- The reference app is a FastAPI page app:
  - `GET /` lists items;
  - `POST /items` adds one, then redirects 303 to `/`;
  - `POST /items/{id}/delete`;
  - a login with a cookie: `POST /login` with a seeded user `demo`/`demo123`;
  - a `clock.now()`, and `TemplateResponse(request, name, ctx)`.
- Its tests use only the `client` and `other_client` fixtures, the clock patch on `app.clock`, and a boundary value
  that is the next valid value beyond the limit.

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.req("ENV-40")
@pytest.mark.parametrize("name", ["code.all", "test.all", "test.regression", "repair.oneshot"])
def test_prompt_has_playbook_slot(name):
    p = load_prompt(name)
    assert "{playbook}" in p.system + p.user

@pytest.mark.req("ENV-40")
def test_playbook_text_holds_rules_and_reference():
    text = playbook()
    assert "TemplateResponse(request" in text and "--- reference/app/main.py ---" in text
    assert len(text) <= 9000

@pytest.mark.req("ENV-40")
def test_reference_app_tests_pass_with_generated_conftest(tmp_path):
    # copy reference/app -> tmp/03-code/app, reference/tests -> tmp/04-tests, write env.agents.test.CONFTEST
    # to tmp/04-tests/conftest.py, then run env.testing.runner.run_tests(tmp)
    run = run_tests(tmp_path)
    assert run.returncode == 0 and run.counts.get("passed", 0) >= 5
```

- [ ] **Step 2:** Run `pytest tests/agents/test_playbook.py -v`. Expected: FAIL (no `playbook`).
- [ ] **Step 3:** Write `playbook.md`, the reference app, its tests and `playbook()`. Add the `{playbook}` slot to the
  four prompts, and remove the rules they duplicate (bump each prompt's version). Pass `playbook=playbook()` in
  every `llm.call` for those prompts. Prompt fixtures in `tests/fakes*.py` that assert on exact prompt text may need
  the new slot; update them, and keep every assertion.
- [ ] **Step 4:** Run the whole suite. Expected: green.
- [ ] **Step 5:** Commit: `feat(prompts): one playbook and a tested reference app for code, test and repair calls`.

### Task 2: "The environment is wrong", a new module allowed, refusals shown (D3)

**Files:**
- Modify: `src/env/agents/repair.py` (`Remaining`, new `environment_fault_accepted`)
- Modify: `src/env/agents/prompts/repair.oneshot.md` (document the new kind)
- Modify: `src/env/agents/code.py:233` (allowed paths)
- Modify: `src/env/orchestrator/graph.py`: `_repair_round` (around 2155–2300) and `_round_history` (around 2140)
- Test: `tests/orchestrator/test_environment_fault.py` and `tests/agents/test_code_whole_file.py` (one new case)

**Interfaces:**
- Produces:
  - `Remaining.kind` gains `"environment_fault"`. `Remaining` gains `file: str = ""` and `evidence: str = ""`.
  - `environment_fault_accepted(r: Remaining, shown: str) -> bool` in `repair.py`. `shown` is the failure text the
    agent was given.
  - A round entry may carry `entry["environment_fault"] = {"file", "reason", "evidence"}` and
    `entry["refusals"]: list[str]`.

**The rules:**
- **The claim is accepted only if two things hold:**
  - `r.file` is not writable by the agent: writable means it starts with `03-code/` or `04-tests/` and is not
    `04-tests/conftest.py`;
  - and at least 30 consecutive characters of `r.evidence`, whitespace-normalised, occur in `shown`.
- **When accepted:**
  - set `entry["waits"] = "environment problem in <file>: <reason>"`;
  - append one JSON line `{"ts", "phase", "round", "file", "reason", "evidence"}` to
    `<project>/.env-run/environment-faults.jsonl`;
  - log at warning level with `kind="environment_fault"`.
- **When not accepted:** treat the claim as `unsolved`, with the note "environment fault not accepted: <why>".
- **A refusal is never silent:** every warning the merge or the path filter produced in this round (the
  `notes`/`gaps` returned by `RepairAgent.repair`, and `CodeAgent` warnings) goes into `entry["refusals"]`.
  `_round_history` prints them under "refused by the system:".
- **`code.py:233`:** a path under `03-code/app/` that ends in `.py` and that no class owns is written. It gets a
  warning `"module app/x.py is not in the design (written; shown as drift)"` instead of being dropped.

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.req("ENV-42")
def test_fault_in_conftest_with_cited_evidence_is_accepted():
    shown = "E   AssertionError: booking in the past\n  clock.now() returned 2026-12-11 (stale module copy)"
    r = Remaining(kind="environment_fault", file="04-tests/conftest.py", reason="fixture re-imports app.clock",
                  evidence="clock.now() returned 2026-12-11 (stale module copy)")
    assert environment_fault_accepted(r, shown)

@pytest.mark.req("ENV-42")
def test_fault_naming_writable_file_or_uncited_evidence_is_refused():
    shown = "E   KeyError: 'room'"
    assert not environment_fault_accepted(Remaining(kind="environment_fault", file="03-code/app/x.py",
                                                    evidence="E   KeyError: 'room'"), shown)
    assert not environment_fault_accepted(Remaining(kind="environment_fault", file="04-tests/conftest.py",
                                                    evidence="something the agent invented"), shown)

@pytest.mark.req("ENV-42")
def test_accepted_fault_stops_the_series_and_is_logged(tmp_path, monkeypatch):
    # drive to P5 with p5_with_agent (tests/orchestrator/test_repair_agent.py) and a repair answer whose
    # remaining holds an environment_fault citing a line of the failure; then:
    #   the P5 gate is reached after 1 round, its repair entry has "environment_fault" and a "waits" text that
    #   starts with "environment problem in 04-tests/conftest.py",
    #   and <project>/.env-run/environment-faults.jsonl has exactly one line
```

Add to `test_code_whole_file.py` a case where the CodeAgent returns `03-code/app/db.py`. Assert that it is written
and that its warning contains "not in the design".

- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3:** Implement as above. In `repair.oneshot.md`, add `"environment_fault"` to the `remaining` kinds. Tell
  the agent to use it only when the cause is in a file it may not change, and to quote the failing line it saw in
  `evidence`.
- [ ] **Step 4:** Run the whole suite. Expected: green.
- [ ] **Step 5:** Commit: `feat(repair): agents can name an environment fault; the system checks the claim`.

### Task 3: Evidence pack for failing tests (D1)

**Files:**
- Create: `src/env/testing/evidence.py`
- Modify: `src/env/testing/runner.py` (`run_tests(..., extra_args: list[str] = (), env_extra: dict | None = None)`)
- Modify: `src/env/agents/test.py` (`CONFTEST`: the HTTP recorder)
- Modify: `src/env/agents/repair.py` (`failures_text` uses `g["evidence"]` when present)
- Modify: `src/env/orchestrator/graph.py`: `tests_repair` (around 1656) and the P7 fix call sites that pass
  `t.evidence`
- Test: `tests/testing/test_evidence.py`

**Interfaces:**
- Produces:
  - `failure_site(message: str) -> str`: `"<ExceptionType> at <file>:<line>"`, using the innermost frame under
    `03-code/`, else the innermost frame under `04-tests/`, else `"<ExceptionType>"`.
  - `clip_middle(text: str, limit: int) -> str`: keeps the first 60 % and the last 40 % of `limit`, joined by
    `"\n… (cut) …\n"`.
  - `evidence_pack(project_root: Path, groups: list[dict], budget: int = 4000, timeout: int = 60) -> list[dict]`:
    returns the same groups, unchanged keys, each with an added `"evidence": str`.
- Consumes: `run_tests` from `testing/runner.py`.

**What the pack holds, per group:**
- The distinct `failure_site` values of its tests, with counts.
- One re-run of the group's first test: `run_tests(root, select=[tst], extra_args=["--tb=long", "--showlocals"],
  env_extra={"ENV_EVIDENCE_DIR": <tmp dir>})`. From it, the clipped message.
- The HTTP log the conftest wrote for that test, if any.

**The recorder in `CONFTEST`:**
- The `client` fixture wraps `c.request`, so each call appends `"<METHOD> <path> data=<form or json, 200 chars> →
  <status>"` to a list.
- In `pytest_runtest_makereport`, on a failed call, if `ENV_EVIDENCE_DIR` is set, the last 10 lines are written to
  `<dir>/<test name>.http.txt`.
- What tests see does not change.

**Grouping keys stay as they are,** so the ratchet, `_signature` and the gate are untouched; the sites live inside
the evidence.

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.req("ENV-42")
def test_failure_site_prefers_app_frame():
    msg = ('04-tests/test_req_001.py:12: in test_x\n    svc.book(...)\n'
           '03-code/app/booking_service.py:40: in book\n    raise ValueError("past")\nE   ValueError: past')
    assert failure_site(msg) == "ValueError at 03-code/app/booking_service.py:40"

@pytest.mark.req("ENV-42")
def test_clip_middle_keeps_head_and_tail():
    out = clip_middle("H" * 3000 + "T" * 3000, 1000)
    assert out.startswith("H" * 600) and out.endswith("T" * 400) and "(cut)" in out

@pytest.mark.req("ENV-42")
def test_pack_contains_http_log_and_locals(tmp_path):
    # a tiny project (FastAPI app with POST /items returning 500 on empty name) + one failing system test
    # written with the client fixture; failure_groups → evidence_pack
    g = evidence_pack(tmp_path, groups)[0]
    assert "POST /items" in g["evidence"] and "→ 500" in g["evidence"] and len(g["evidence"]) <= 4000

@pytest.mark.req("ENV-42")
def test_pack_survives_a_hanging_test(tmp_path):
    # the test sleeps 5 s; evidence_pack(..., timeout=1)
    assert "timed out" in evidence_pack(tmp_path, groups, timeout=1)[0]["evidence"]
```

- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3:** Implement. In `tests_repair`, call
  `summary["failures"] = evidence_pack(root, summary["failures"])` before `_repair_round`. Do the same for the P6
  groups that are not `"deployment"`. In the P7 fix calls, pass the pack's evidence instead of `t.evidence[-2500:]`
  when a regression test fails.
- [ ] **Step 4:** Run the whole suite. Expected: green.
- [ ] **Step 5:** Commit: `feat(p5): the repair sees an evidence pack per failing test, not a cut tail`.

### Task 4: Fault details survive the strength check; the UI shows them again

**Files:**
- Modify: `src/env/testing/mutants.py` (`check_strength`: each fault dict gains `"fault": dataclasses.asdict(f)`)
- Modify: `src/env/ui/templates/_tests.html` (revert the uncommitted removal with `git checkout -- <file>`; Torsten
  confirmed 2026-12-11)
- Test: `tests/testing/test_mutants.py`

**Interfaces:**
- Produces: `check_strength(...)[rid]["faults"][i] == {"label", "caught", "fault": {file, op, site, kind, line,
  before, after}}`, and `Fault(**d["fault"])` round-trips. Task 5 relies on this.

- [ ] **Step 1:** Write `test_strength_keeps_fault_details`, asserting
  `Fault(**s["REQ-001"]["faults"][0]["fault"]).label == s["REQ-001"]["faults"][0]["label"]`.
- [ ] **Step 2:** Run it. Expected: FAIL (`KeyError: 'fault'`).
- [ ] **Step 3:** Implement, then revert `_tests.html`.
- [ ] **Step 4:** Run the whole suite, including `tests/ui`. Expected: green.
- [ ] **Step 5:** Commit: `feat(p5): seeded faults keep their details and show again per requirement`.

### Task 5: The seeded-fault loop (D4)

**Files:**
- Create: `src/env/testing/kill.py`
- Create: `src/env/agents/prompts/test.kill.md`
- Modify: `src/env/agents/test.py` (`TestAgent.kill`)
- Modify: `src/env/artefacts/model.py:271` (`level` gains `"strength"`)
- Modify: `src/env/orchestrator/graph.py`: a new `_kill_survivors(state, summary) -> dict`, called where P5 has just
  become green
- Modify: `src/env/ui/templates/_tests.html` (new tests and judged faults)
- Test: `tests/testing/test_kill.py`, `tests/orchestrator/test_kill_loop.py`

**Interfaces:**
- Consumes: the `"fault"` dicts from Task 4, `apply_fault` and `run_tests`, and `playbook()` from Task 1.
- Produces:
  - `survivors(strength: dict[str, dict], rids: set[str], per_req: int = 2, total: int = 12) -> list[dict]`
    returns `{"rid", "label", "fault"}` items, `compare` and `boolop` kinds first.
  - `verify_kill(project_root: Path, fault: Fault, module: str, test_name: str, module_text: str, timeout: int = 30)
    -> tuple[bool, str]`. It checks the test in a scratch copy, with `module_text` as `04-tests/<module>`. It is
    verified only if the test passes on the real code and fails or errors with the fault applied. A timeout on
    either side means not verified, with the reason "timed out".
  - Schema `KillAnswer(tests: list[KillTest], judged: list[Judged])`:
    - `KillTest(fault: str, requirement: str, criterion: str, name: str, body: str, imports: list[str])`;
    - `Judged(fault: str, verdict: Literal["equivalent", "beyond_requirements"], reason: str)`.
  - `TestAgent.kill(model, items: list[dict], tests_of: dict[str, str], pages: str = "") -> LLMResult[KillAnswer]`.
    `tests_of` maps each requirement to its module's current text.
  - `summary["kill"] = {"added": [{"tst", "fault", "rid"}], "dropped": [{"fault", "reason"}], "judged": [...],
    "before": {"caught", "total"}, "after": {"caught", "total", "equivalent"}}`.

**The rules:**
- **When it runs:** once per P5 pass, when the pass has no failing tests and `summary.get("kill")` is unset.
- **Which requirements:** those passing in `summary["rows"]`. Inside a ticket, only those whose module the ticket
  marked; otherwise all of them.
- **Writing a verified test:**
  - it is appended to the requirement's module with the same header layout as generated tests;
  - a TST element with `level="strength"` and `verifies=[rid]` is added through a `ModelPatch`;
  - the module keeps its approval.
- **Verdicts:** faults judged `equivalent` or `beyond_requirements` leave the denominator.
- **The cap:** strength tests do not count toward the cap of 3 tests per requirement.
- **Never blocking:** if the call fails, it is logged and P5 continues.

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.req("ENV-44")
def test_verify_kill_accepts_test_that_fails_only_on_fault(tmp_path):
    # project: app/rules.py `def ok(n): return n <= 4`; fault flips <= to <; test asserts ok(4) is True
    assert verify_kill(tmp_path, fault, "test_req_001.py", "test_tst900_limit", text) == (True, "")

@pytest.mark.req("ENV-44")
def test_verify_kill_refuses_test_that_passes_on_fault_or_fails_on_code(tmp_path):
    ok, why = verify_kill(tmp_path, fault, "test_req_001.py", "test_tst900_limit", weak_text)  # asserts ok(1)
    assert not ok and "passes with the fault" in why

@pytest.mark.req("ENV-44")
def test_survivors_caps_and_orders():
    assert [s["fault"]["kind"] for s in survivors(strength, {"REQ-001"}, per_req=2)] == ["compare", "boolop"]

@pytest.mark.req("ENV-44")
def test_kill_loop_adds_verified_test_and_raises_score(tmp_path, monkeypatch):
    # p5 flow with seeded_faults=4 and a scripted "test.kill" answer: one good test, one that does not catch,
    # one judged equivalent → summary["kill"]["added"] has 1, ["dropped"] has 1, after.equivalent == 1,
    # after.caught == before.caught + 1, and the P5 gate is still reached without failures
```

- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3:** Implement `kill.py`, the prompt and `TestAgent.kill`.
  - The prompt's slots are `{playbook}`, `{pages}`, `{faults}` and `{tests}`. Each fault is written as
    `rid · criterion list · file:line · before → after · the function's source`.
  - The prompt tells the agent to write one test per fault that a criterion justifies, otherwise a verdict.
  - Then wire in `_kill_survivors` and the UI: under the chip, "new tests: TST-x catches <label>", and "judged
    equivalent: <label> — <reason>".
- [ ] **Step 4:** Run the whole suite. Expected: green.
- [ ] **Step 5:** Commit: `feat(p5): surviving seeded faults get tests proven to catch them`.

### Task 6: The TestAgent sees the running app (D6)

**Files:**
- Create: `src/env/testing/pagemap.py`
- Modify: `src/env/agents/test.py` (`generate(..., pages: str = "")`, `regression(..., pages: str = "")`)
- Modify: `src/env/agents/prompts/{test.all,test.regression,test.kill}.md` (the `{pages}` slot)
- Modify: `src/env/orchestrator/graph.py` (build the map before those three calls)
- Test: `tests/testing/test_pagemap.py`

**Interfaces:**
- Consumes: `start_app(project_root, entry) -> RunningApp` from `deploy/verify.py`, with the same `Entry` P6 uses.
- Produces:
  - `parse_page(html: str) -> dict`: `{"text": str, "forms": [{"action", "method", "fields": [{"name", "type",
    "value", "options"}]}], "links": [str]}`, using stdlib `html.parser`.
  - `login_candidates(code_dir: Path) -> list[dict]`: dict literals in `03-code` (found with `ast`) that have both a
    `username`/`user`/`name` key and a `password` key, with string values.
  - `page_map(project_root: Path, entry, first: list[str] | None = None, budget: int = 6000) -> str`.

**What `page_map` does:**
- It gets every page route from `_route_info` (GET routes without path parameters, `page` true).
- It fetches each route anonymously. If a page has a form with a password field and `login_candidates` found
  credentials, it logs in once per distinct role (or once) through that form, then fetches each route again.
- It renders the result as `== GET /path (as <user|anonymous>) ==`, then the text (400 characters), the forms and
  the links. Routes in `first` come first, and the whole map is cut at `budget`.
- If the app does not start, it returns `"(the app did not start: <first line of the log>)"`.
- It always stops the app. For a CLI entry it returns `""`.

**Where it goes:**
- `test.all` and `test.kill` get it after P4.
- `test.regression` gets it with `first` set to the routes whose path appears in the ticket text.

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.req("ENV-40")
def test_parse_page_reads_forms_with_preset_values():
    p = parse_page('<form action="/bookings" method="post"><input name="start" type="time" value="08:00">'
                   '<select name="room"><option value="1">A</option></select></form><a href="/rooms">Rooms</a>')
    assert p["forms"][0]["fields"][0] == {"name": "start", "type": "time", "value": "08:00", "options": []}
    assert p["forms"][0]["fields"][1]["options"] == ["1"] and p["links"] == ["/rooms"]

@pytest.mark.req("ENV-40")
def test_login_candidates_from_seed_literal(tmp_path):
    (tmp_path / "app").mkdir(); (tmp_path / "app/seed.py").write_text(
        'USERS = [{"username": "staff1", "password": "pw123456", "role": "staff"}]')
    assert login_candidates(tmp_path)[0]["username"] == "staff1"

@pytest.mark.req("ENV-40")
def test_page_map_of_reference_app_and_of_app_that_crashes(tmp_path):
    # reference app from Task 1 → map contains "== GET / (as anonymous) ==" and "POST /items";
    # an app whose main.py raises at import → map starts with "(the app did not start:"
```

- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3:** Implement, and wire it in. In the prompts, say that values, field names and routes must come from
  the map, never be guessed.
- [ ] **Step 4:** Run the whole suite. Expected: green.
- [ ] **Step 5:** Commit: `feat(tests): the TestAgent sees the running app's pages and forms`.

### Task 7: P6 submits every form; the JavaScript syntax check (D7)

**Files:**
- Modify: `src/env/deploy/verify.py` (two new checks, added in `_local`'s web branch after `form_check`)
- Test: `tests/orchestrator/test_form_reach.py` (new cases), or `tests/testing/test_form_submit.py`

**Interfaces:**
- Consumes: `parse_page` and `login_candidates` from Task 6.
- Produces:
  - `form_submit_check(base: str, pages: list[str], timeout: float = 5) -> Check`, named `"every form submits
    without a server error"`.
  - `js_syntax_check(code: Path) -> Check`, named `"page scripts parse"`.

**`form_submit_check`:**
- One `httpx.Client(follow_redirects=True)` with cookies, used for every page in order.
- **Defaults for empty fields:**
  - preset values are kept;
  - `select` → its first option;
  - `checkbox` → on;
  - `date` → tomorrow, as an ISO date;
  - `time` → `10:00`, `datetime-local` → tomorrow at `T10:00`;
  - `number` → `1`, `email` → `test@example.com`, `password` → `secret123`;
  - anything else → `test`.
- **Failure:** a status of 500 or more, or `Traceback (most recent call last)` in the body. The detail names
  `METHOD action → status`. Anything else passes.

**`js_syntax_check`:** writes each inline `<script>` without `src` from the templates to a temp file and runs
`node --check` on it. Without Node it returns `Check(name, True, "skipped: Node.js is not installed")`.

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.req("ENV-51")
def test_form_submit_flags_500(tmp_path):
    # TestServer-free: start a small FastAPI app in a thread (uvicorn) whose POST /items raises → check fails
    assert not c.ok and "POST /items → 500" in c.detail

@pytest.mark.req("ENV-51")
def test_form_submit_passes_reference_app_and_accepts_404_after_delete(tmp_path):
    assert form_submit_check(base, ["/"]).ok

@pytest.mark.req("ENV-51")
def test_js_check_finds_await_outside_async(tmp_path):
    # template with <script>function f(){ await g(); }</script>
    c = js_syntax_check(tmp_path)
    assert (not c.ok) if shutil.which("node") else c.detail.startswith("skipped")
```

- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3:** Implement, and add both checks in `_local`.
- [ ] **Step 4:** Run the whole suite. Expected: green.
- [ ] **Step 5:** Commit: `feat(p6): submit every page form like a browser; check page scripts parse`.

### Task 8: P3 remembers decisions; disputed marks are cleared (D8)

**Files:**
- Modify: `src/env/agents/critic.py` (`finding_key`, `critique(..., decided: set[str] = frozenset())`)
- Modify: `src/env/agents/prompts/design.critique.md` (the `{decided}` slot)
- Modify: `src/env/orchestrator/graph.py`: `p3_gate` and `p3_apply` (around 2640–2690) and `critique` (around 2586)
- Modify: `src/env/orchestrator/tickets.py` (`clear_marks`)
- Modify: `graph.py`, where the DesignAgent's answer for suspect items is handled in a design change set (search for
  `suspect` in `_design_change_set` / `_record_change_set`)
- Test: `tests/agents/test_critic.py`, `tests/orchestrator/test_p3_flow.py`, `tests/orchestrator/test_tickets.py`

**Interfaces:**
- Produces:
  - `finding_key(f: CritiqueFinding | dict) -> str`, defined as
    `f"{kind}:{','.join(sorted(set(elements) | set(requirements)))}"`.
  - The state key `p3_decided: list[str]`.
  - `tickets.clear_marks(store, cid: str, ids: list[str], reason: str) -> None`. It removes those marks and adds a
    history note `"marks cleared: <ids> — <reason>"`.

**The rules:**
- **Recording decisions:**
  - `p3_apply` adds the applied findings' keys to `p3_decided`;
  - `approve` at `p3_gate` adds the keys of every finding shown and not applied (dismissed).
- **Using them:** `critique` drops a finding whose key is in `decided`, logs "already decided: <key>", and lists the
  decided findings in the prompt.
- **Disputed marks:** a suspect item the DesignAgent answers with "no change needed" is cleared with its reason, so
  P4 and P5 do not treat it as changed.

- [ ] **Step 1:** Write the tests:
  - `test_finding_key_is_order_independent`;
  - `test_critique_drops_decided_finding` (scripted `design.critique` answer that repeats a decided finding; it is
    dropped);
  - `test_dismissed_findings_not_raised_in_next_round` (P3 flow: approve with 2 shown, later round repeats one;
    gate shows 0);
  - `test_disputed_mark_is_cleared` (design ticket in which the DesignAgent disputes a suspect class; the ticket's
    marks no longer hold it, and its history has "marks cleared").
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run the whole suite. Expected: green.
- [ ] **Step 5:** Commit: `feat(p3): decided findings are not raised again; disputed marks are cleared`.

### Task 9: Side tickets start as suggestions; `blocked_by` is proven (D9)

**Files:**
- Modify: `src/env/artefacts/model.py:287` (`TicketState` gains `"suggested"`)
- Modify: `src/env/orchestrator/tickets.py` (`open_ticket(..., state: str = "open")`; `OPEN_STATES` does not include
  `"suggested"`)
- Modify: `graph.py` call sites for the sources `smoke_test`, `test_run` and `code_agent` (pass
  `state="suggested"`); `p7_gate` options gain `"accept_suggestion"` and `"dismiss_suggestion"`
- Modify: the UI P7 template (a "Suggested by the system" list with two buttons)
- Test: `tests/orchestrator/test_tickets.py`, `tests/orchestrator/test_change_request.py`, `tests/ui/test_app.py`

**Interfaces:**
- Produces: `accept_suggestion` with `{"ticket": cid}` sets the state to `open` (history "accepted by the
  developer"). `dismiss_suggestion` sets it to `rejected` (history "dismissed by the developer").

**The rule:** the RepairAgent's `spec_ambiguity` / `design_conflict` tickets and `_upstream` design-gap tickets stay
`open`.

- [ ] **Step 1:** Write the tests:
  - `test_smoke_ticket_starts_suggested_and_not_in_queue`;
  - `test_accept_and_dismiss_suggestion`;
  - `test_ui_posts_accept_suggestion` (the form as a browser sends it);
  - `test_code_ticket_waits_for_upstream_design_ticket_and_is_requeued`. Drive a bug fix whose repair answer reports
    a `design_gaps` entry: the bug gets `blocked_by=<CR design>`. Deploy the design ticket, and the bug is back in
    the queue as open.
- [ ] **Step 2:** Run them. Expected: FAIL, and the `blocked_by` test may already pass. If it fails, fix the
  re-queue, not the test.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run the whole suite. Expected: green.
- [ ] **Step 5:** Commit: `feat(p7): system-found tickets are suggestions; the developer accepts or dismisses`.

### Task 10: Predict and verify inside a repair round (D2, should-have)

**Files:**
- Modify: `src/env/agents/repair.py` (`NewFile.predicts: list[str] = []`, new `RepairAgent.follow_up`)
- Modify: `src/env/agents/prompts/repair.oneshot.md` (ask for `predicts`)
- Create: `src/env/agents/prompts/repair.followup.md`
- Modify: `graph.py` `_repair_round` (after the agent's files are written)
- Test: `tests/orchestrator/test_repair_agent.py` (new cases)

**Interfaces:**
- Consumes: `evidence_pack` from Task 3.
- Produces:
  - `RepairAgent.follow_up(model, project_root, missed: list[dict], phase: str, history: str) -> LLMResult[OneShotRepair]`.
    Each item in `missed` is `{"test", "predicted": "pass", "actual": outcome, "evidence"}`.
  - `entry["follow_ups"]: int` and `entry["missed"]: list[str]`.

**The loop:**
1. After the round's files are written in place (the snapshot already taken by `save_before_repair` stays the undo
   point), the system runs the whole suite.
2. A predicted test that did not pass, and any test that passed before the round but fails now, is a miss.
3. For the misses, it builds `evidence_pack` and makes one `follow_up` call, whose files are written through the
   same checks as the round's.
4. It does this at most 2 times. The round is then judged exactly as today.

(Spec D2 says "scratch copy". In-place with the existing snapshot is the "small version" the spec allows. Record
this in ADR 0036.)

- [ ] **Step 1:** Write the tests:
  - `test_missed_prediction_gets_one_follow_up` (scripted `repair.oneshot` predicts TST-001 but changes nothing
    useful; `repair.followup` fixes it; the round has `follow_ups == 1` and P5 ends green);
  - `test_follow_ups_capped_at_two` (three wrong answers; exactly 2 follow-up calls, then normal judging).
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run the whole suite. Expected: green.
- [ ] **Step 5:** Commit: `feat(repair): a repair states what it will fix; a missed prediction gets one follow-up`.

### Task 11: Ticket-path driver on the Kaffeekasse test bed (D10)

**Files:**
- Create: `scripts/ticket_paths.py`, `scripts/ticket_paths/kaffeekasse.md` (the description from the earlier runs),
  `scripts/ticket_paths/tickets.json`
- Modify: `.gitignore` (`.env-testbeds/`)
- Test: `scripts/tests/test_ticket_paths.py`

**Interfaces:**
- Produces:
  - `gate_problems(gate: dict) -> list[str]`, a pure function. At P4 it returns a problem for every failed blocking
    check (imports, design names, routes). At P5 it returns one for any failure or `blocked`. At P6 it returns one
    for any failed check. At P2/P3 it returns nothing.
  - The CLI:

    ```
    ticket_paths.py build --save kaffeekasse-p6
    ticket_paths.py run --from kaffeekasse-p6 --path <name>|all
    ```

    - `build` runs the description to P6, approving only gates with no problems; otherwise it stops and prints them.
    - `--save` / `--from` copy `<home>/{checkpoints.sqlite*,projects/<run>,runs.json}` to and from
      `.env-testbeds/<name>/`, and refuse while a server uses that home (check with `lsof` on the sqlite file).
    - `run` drives each path from `tickets.json` and writes `.env-testbeds/<name>/report.md`, with one row per path:
      the gates passed, the end state, the rounds, the cost, and the problems.
- **The paths in `tickets.json`:**
  - `requirement`: "coffee with milk costs CHF 1.00";
  - `design`: "move the money calculations into a BalanceService";
  - `code`: "the debt list shows amounts with two decimals";
  - `bug` (vague): "the monthly overview shows 0 for someone who had coffee";
  - `drift-design-from-code` and `drift-code-from-design`: edit `app/` by hand (add a public method), then
    `repair_drift` in each direction;
  - `reject` and `undo`.

- [ ] **Step 1:** Write `test_gate_problems_refuses_failed_import_check`, `test_gate_problems_passes_clean_p5` and
  `test_save_refuses_when_home_in_use`, using dict fixtures modelled on the real gate payloads in
  `orchestrator/graph.py`.
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3:** Implement. It drives the same HTTP or `RunManager` API the UI uses (follow
  `orchestrator/headless.py`); no autopilot that approves blindly.
- [ ] **Step 4:** Run `pytest scripts/tests -q` and the whole suite. Expected: green.
- [ ] **Step 5:** Commit: `feat(scripts): drive every ticket path on a saved Kaffeekasse test bed`.
- [ ] **Step 6 (live, with Torsten):** Start the server with `with-key.sh` (one server, checked with `lsof`). Run
  `build --save kaffeekasse-p6`, then `run --from kaffeekasse-p6 --path all`. Every problem found is fixed in the
  environment, with a failure-log row and a regression test. Agents fix the app; never hand-edit generated code.
  Re-run the failing path from the saved state.

### Task 12: Docs and ADR

**Files:**
- Create: `docs/decisions/0036-verified-repair-and-tickets.md` (Proposed). It covers context from the spec's section
  1, the decisions D1–D10, the in-place follow-up of Task 10, and the consequences.
- Modify: `docs/code-structure.md` (`testing/evidence.py`, `testing/kill.py`, `testing/pagemap.py`, the prompts
  `playbook.md` and `reference/`, and `scripts/ticket_paths.py`)
- Modify: `docs/report-notes/failure-log.md` (one row per problem found in Task 11)
- Modify: `README.md` (fix the stale claim that analysis agents use MCP tools: since ADR 0035 the env-tools serve
  outside clients only)
- Regenerate: `python scripts/trace_report.py`

- [ ] **Step 1:** Write the ADR and the doc changes.
- [ ] **Step 2:** Run `python scripts/trace_report.py`, `python scripts/check_docs.py`,
  `python -m pytest scripts/tests -q` and the whole suite. Expected: all pass, and `docs/criteria-evidence.md` no
  longer names `agents/failure.py`.
- [ ] **Step 3:** Commit: `docs(adr): 0036 verified repair, seeded-fault loop and reliable tickets`.

## Order

The tasks run in the order 1 → 2 → 3 → 4 → 5 → 6 → 7 → 11 (build and live run) → 8 → 9 → 10 → 12. This follows the
spec's day plan. If time runs short, Tasks 8, 9 and 10 are the should-haves to drop, and are named as future work in
ADR 0036.
