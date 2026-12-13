# Findings from the showcase runs of 2026-12-12/13

Each project was saved before every ticket. When a ticket stopped, the cause was named from the agent's point of
view, fixed in the environment with a regression test, and the ticket ran again from the saved state on the fixed
environment. Nothing was fixed while a ticket ran, and no generated artefact was edited by hand.

| # | Where | What happened | Cause class | Fix | Commit |
|---|---|---|---|---|---|
| 1 | P5 (TestAgent) | Tic-tac-toe build: the one call for all tests answered with no test after 64,000 tokens of reasoning; P5 stopped | Needless limit: one call for everything, no way back when it returns nothing | An answer without any test is written again in two halves | `a1524e4` |
| 2 | P4 skeleton | Departure board design ticket (composition root): closed, but the designed `__init__` became a stray method and the classes still built their own parts | Our system: the skeleton did not know a designed constructor | A designed `__init__` is the class's constructor; a constructor needs no route | `ba81626` |
| 3 | P4 skeleton | The second pass stopped at P4: `TransportClient()` in main no longer imported | My fix of #2: every designed parameter became required, plain values too | Only a part whose type is a class of the design is required; the CodeAgent never builds a required part | `0ba2f33` |
| 4 | P4 skeleton | Tic-tac-toe rename ticket stopped at P4: `GameService.__init__(score, repository) differs from the design GameService.__init__()` | Our system: the skeleton still added attributes and collaborators as parameters to a designed constructor | A designed constructor has exactly the designed signature; what it does not name is set up inside the class | `4e4b13b` |
| 5 | P5 kept tests | Room booking weekend ticket (old bed): the repair re-created a class refinement had split away, because kept tests still imported it | Missing information: the old tests were not told the design changed | A ticket test that imports what the code no longer has is rewritten from the design first | `39c27e1` |
| 6 | P5 ticket test | Tic-tac-toe import clean-up: the ticket's test opened `app/game.py` by a relative path; every test runs in an empty folder | Missing information: the playbook never said where a test runs | Playbook rule 12: read a module through the module | `7061a0b` |
| 7 | P4/P5 merge | The same ticket: six repair rounds wrote the modules clean, the code stayed dirty ("round changed nothing") | Our system: the merge starts from the current file and kept its old import block | After the merge each name is imported once; an unused `app.` import and an empty `TYPE_CHECKING` block go | `f336c5b` |
| 8 | P7 (ChangeAnalyst) | Room booking code ticket: the analyst called delegating one designed operation to another a design change | Correct: the call shows in the sequences | The developer agreed, rejected the ticket and opened a narrower one | — |
| 9 | P1 (RequirementsAgent) | Room booking, both builds: most criteria named no current time while some named different ones | Missing guidance: nothing asks for one fixed "now" | The developer sent the draft back once; a prompt rule is still open | — |
| 10 | P5 tests after drift | Tic-tac-toe drift: rewriting five modules' tests cut test strength from 36/42 to 29/39; the seeded-fault loop brought it to 32/36 | By design: tests follow the changed classes | — | — |
