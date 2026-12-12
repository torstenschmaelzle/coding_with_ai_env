# Findings from the final showcase runs (2026-12-11/12)

Collected while the three showcase scenarios ran (departure board, room booking, tic-tac-toe). Nothing here was
fixed during the runs; each entry names the cause class from the agent's point of view, so the fix targets the class.

| # | Where | What happened | Cause class | Possible fix |
|---|---|---|---|---|
| 1 | P4 merge (`agents/code.py`, `merge_class_file`) | Room booking CR-006 (split StudyRoomService): the CodeAgent's new `web_controller.py` and `main.py` no longer import `StudyRoomService`, but the merged files still do; the app cannot import, and asking the agent again cannot help. | Our system blocks it: in a change the merge keeps every import of the old file and only adds the agent's. | In a change, the import lines come from the agent's answer; a regression test "an import the agent removed stays removed". |
| 2 | P4 (CodeAgent) | Same ticket: the old `study_room_service.py` stayed when its class left the design (drift 15) until the developer asked for it. | Missing information: the change prompt lists files to change, not files whose class was removed. | Tell the CodeAgent which files belong to removed classes and must go. |
| 3 | P5 test fixture (`agents/test.py:389`) | The conftest `client` fixture re-imports every `app.*` module except `app.clock`; class identity breaks (StopIteration, live API data in a locked test). Hit 4 times. | Our system: the fixture template. | Re-import only `app.main`. |
| 4 | P5 locked request test | Departure board CR-006: the request test fetched live data; tic-tac-toe CR-009: the request test looks for the word "blue" in the visible text, although a colour is CSS. The RepairAgent may not change a locked test. | Answer format cannot express "this locked test is wrong". | Let the repair say "the request test is wrong" and send it back to the TestAgent once. |
| 5 | P5 repair answer | Two repair calls ran into the 64,000-token output cap (about 13 min each); a cut-off answer is applied as nothing. | Needless limit / whole files in the answer. | Smaller answers (only changed files) and report a cut-off answer as such. |
| 6 | P5 repair loop | "Made it worse" still ends the loop early, and the driver ended while round 3 was running. | Loop rule inconsistent with "3 rounds, then the developer". | Undo the worse round and continue with the next round. |
| 7 | P5 merge | A whole repair round is rejected when one part breaks a design rule (`_BoardControllerMeta`), good test fixes included. | Our system: all-or-nothing merge. | Keep the parts that pass, reject only the offending part. |
| 8 | P3 refinement | Departure board build: the DesignAgent recreated all IDs, so the re-review scope was empty and refinement ran one round. | Our system: re-review keyed on IDs. | Map recreated elements to the old ones by name before scoping. |
| 9 | P3 critic | A broken signature was marked "diagram only". | Missing information in the critic prompt. | Signatures always count as affecting the app. |
| 10 | P7 tickets | Suggested ticket tic-tac-toe CR-006: business rule BR-009 still says "no score" after the score ticket; the RequirementsAgent finds no requirement to change, and a ticket cannot change business rules. | Answer format cannot express a business-rule change. | Let requirement tickets change business rules too (same impact analysis). |
| 11 | P7 tickets | An upstream ticket stays open after its cause is gone (departure board CR-004). | Our system: no close rule. | Close it with a reason, or offer it to the developer. |
| 12 | P1 requirements | Departure board: no requirement for the start page; tic-tac-toe: criteria check absence on the whole page ("no Undo", "no score"). | Missing guidance in the RequirementsAgent prompt. | Ask for every page; phrase absence on an element. |
| 13 | P5 test strength | Many seeded faults survive (departure board 38/72, room booking 53/104 at first). | Accepted by design; tests weaker than they look. | Report it per requirement; no blocking. |
| 14 | UI | A bad form value stops the whole run, and "Continue" repeats the same error. | Our system: validation error raised as a run error. | Return it as a message at the gate. |
| 15 | LLM transport | ReadTimeouts on every attempt for 15 min (10:01-10:17) and hangs at night (Mac asleep); a call that hangs is only cut off after 30 min. | Needless limit: no way to tell a slow call from a hung one. | Stream the answer; give up on a call that produced nothing for a few minutes. |
| 16 | Driver | It cannot accept suggested tickets, and it stops at an analyst objection (correct), so those steps need the developer. | By design. | — |
| 17 | P7 drift | A hand edit while P7 waited did not show: drift was computed once, when the gate was built. | Our system: a stale view. | Read the code again whenever P7 is shown. |
| 18 | P5 repair loop | A provider failure (ReadTimeout) ended the repair loop as "repair failed". | Loop rule: a failure of the provider counted as a failure of the agent. | A failed call is a round that changed nothing; the next round goes on. |
| 19 | P5 tests | `import threading` was dropped from generated tests 20 times. | Needless limit: a hand-made list of allowed modules. | Allow the standard library, except its network modules. |
| 20 | P7 drift | "Design from code" for one hand-written method made the DesignAgent change 24 elements in 5 views. | Missing information: a free request, no scope. | Start the ticket at the drifted classes; ask for exactly the listed members. |
| 21 | P2 merge | Enum IDs listed as component members were dropped with a warning (7 times). | Our system: only classes were accepted as members. | Leave enums out of the member check. |

## Fixed in the last fix round (2026-12-12, before the final run)

| # | Fix | Commit |
|---|---|---|
| 1 | The merge drops an import the agent left out when nothing else uses it | `f8e8c66` |
| 2 | A file whose only classes left the design is removed | `8a3f324` |
| 3, 19 | The `client` fixture re-imports only `app.main`; tests may use the standard library except network modules | `bddace9`, `7eae19b` |
| 4 | A locked request test the RepairAgent shows to be wrong is written once more by the TestAgent, seeing the code | `ed01373` |
| 5 | An answer cut off at the output cap is asked for once more (the answers are still whole files) | `9ddb1e4` |
| 6, 18 | A round that made it worse is undone and the loop goes on; a failed call is a round that changed nothing | `0fbe2b1` |
| 9 | A finding about an operation, a signature or a route always counts as affecting the app | `ca2b706` |
| 11 | An upstream ticket nothing waits for is closed with a reason when a ticket goes through | `40adbfe` |
| 12 | Draft prompt v5: every page described; absence checked on its element | `a502138` |
| 13 | The seeded-fault loop runs in every ticket, over what the ticket touched | `2875090` |
| 17 | P7 reads the code again when it is shown | `a1cd468` |
| 20 | A drift repair of the design starts at the drifted classes only | `340f12e` |
| 21 | Enums are left out of the component member check | `97039c5` |

**Left open, known limits for the report:** 7 (all-or-nothing repair merge), 8 (refinement re-review keyed on IDs),
10 (a ticket cannot change business rules), 14 (a bad form value stops the run), 15 (no streaming: a hung call is
only cut off after 30 minutes), 16 (by design).

## Final run of 2026-12-12 afternoon (three scenarios in parallel)

Classified from the agent's side: why could the agent not solve it?

| # | Where | What happened | Cause class |
|---|---|---|---|
| F1 | board, bug ticket | "cannot reproduce": the regression test's local stand-in server (`http.server`) was dropped as a network import, the test crashed before its check, and the agent repeated the same import because it was not told | our system blocked it: the network rule added the same day is too broad, and a dropped import is not reported back |
| F2 | board, line-filter ticket | stopped at P4: three refinement rounds removed four classes and renamed the clock class; the code update left files importing modules that no longer exist (drift 13, then 23 after a developer revise) | refinement inside a ticket reaches beyond the ticket; the code update does not follow removed classes |
| F3 | tic-tac-toe, CR-007 | the DesignAgent found twice that BR-009 ("no score") contradicts the score requirement; the RequirementsAgent answered "0 changes" | our answer format cannot express it: a change set has no business-rule item |
| F4 | both real bugs | the ChangeAnalyst called a 500 and a wrong API query "requirement changes"; the developer kept the kind | the analyst sees neither the approved clarifications nor that a crash is always a defect |
| F5 | board and room booking, P5 | a repair round with good fixes was discarded because one new public attribute was not in the design | all-or-nothing repair merge (finding 7) |
| F6 | tic-tac-toe build, P5 | repair rounds 1–3 reported the fix (a dataclass default) but changed nothing; "repair again" applied it | not yet diagnosed |
| F7 | tic-tac-toe, drift | one hand-added method updated 12 code files and rewrote the tests of 13 requirements | the drift ticket's scope is not limited to what drifted |
| F8 | all | L6 compares a return type's class name with a class ID; `[*]` start transitions dropped as unknown states; `python-multipart` dropped | small checker and allow-list gaps |
| F9 | all | test strength after tickets 60–65 % of seeded faults caught | known limit |

What worked: a wrong request test was rewritten by the system itself (tic-tac-toe code ticket), a design change
with removed classes went through (room booking), the upstream ticket closed with its cause, and the seeded-fault
loop ran inside tickets without blocking.

Fixed on `feat/final-fixes` before the rerun: F1 `1e0d597`, F3 `2eccc4c`, F4 `12062a3`, F2 `dbc6f22` (refinement in a
ticket; the code update itself is unchanged), F5 `bf32e04`, F8 `751eab7`, F7 `0050ece`, F6 `e067021` (the merge kept
the old default of a designed field). F9 (test strength) stays a known limit.
