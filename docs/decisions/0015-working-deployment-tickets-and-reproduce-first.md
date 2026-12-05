# 0015 — Only a working app is deployed; maintenance runs on tickets; bugs are reproduced first

- **Status:** Accepted
- **Amended by:** [ADR 0016](0016-change-sets.md) (change sets: transitive impact, requirement tickets)
- **Amended by:** [ADR 0026](0026-repair-until-green.md) (repair until green in P5 and P6, several files per round)
- **Date:** 2026-11-19
- **Deciders:** Torsten, Valeria (to confirm)
- **Discussion:** [2026-11-19 first local run](../discussions/2026-11-19-first-local-run.md) (section "Maintenance")
- **Affects criteria:** C1, C2, C7; P6, P7; ENV-42, ENV-43, ENV-51, ENV-60, ENV-62, ENV-04
- **Builds on:** [ADR 0014](0014-review-queue-and-change-propagation.md) (change requests, impact analysis),
  [ADR 0008](0008-agent-roster-and-orchestration.md) (FailureAnalyst), [plan §2.3](../implementation-plan.md)
  (bug report = short path)

## Context

Valeria's second local run produced an app that crashed when she ran it, although it had passed P6. Two
reasons: the smoke test is shallow (a CLI only has to answer `--help`, a web app its health path and `/`),
and the P6 gate offers "Approve deployment" even when a check failed. So the pipeline can end with an app
that does not work.

The course asks for maintenance: change requests, bug reports and new requirements must propagate through
all artefacts (P7, C2). The lecturer's rule for a bug: **reproduce it first, then write a test that would
catch it again, then fix it.** We need to decide

1. whether a deployment that does not run is "done" (and its fix is maintenance) or not done yet;
2. what a ticket is, who writes it, to whom, and how it is worked off;
3. how bug fixes follow the reproduce-first rule — and how we test that without a demo "inject bug" button;
4. whether the turning points of a run are logged well enough to reconstruct what happened.

## Options considered

1. **Deploy whatever comes out; every problem afterwards is a ticket.** Simple, but the pipeline's main
   promise ("phases connected, artefacts that work", C1) is broken at the end of the first pass, and the
   first thing maintenance does is repair the pipeline's own output.
2. **No tickets: every problem restarts the phase.** What we had before ADR 0014. Ignores the maintenance
   requirement and loses all approvals.
3. **P6 is only done when the app really runs (own repair loop); maintenance starts after a working
   deployment and runs on tickets; every bug ticket is reproduced by a failing test first.**

## Decision

Option 3.

### 1. P6: deployed means "it runs"

- **A stronger check.** Besides starting the app: exercise every use case once against the running app (web:
  every GET route of the entry point and the home page; CLI: each top-level command with the example
  inputs from the use case's main flow), then run the generated test suite against the deployed code.
  Every check names the use case or test it comes from.
- **No approval while it fails.** The P6 gate offers "Approve" only when all checks pass. Otherwise it
  offers "Repair", "Ship anyway" and "Reject". "Ship anyway" is allowed, but it opens a bug ticket with
  the failure, so a broken app is never silently "done".
- **Repair loop inside P6, bounded.** The FailureAnalyst (ADR 0008) reads the failure output, maps the
  traceback's file and line to design elements through the `# trace:` comments, classifies the failure
  (`CODE_BUG`, `ENV_OR_DRIFT`, `SPEC_AMBIGUITY`) and proposes a fix; the CodeAgent changes only the affected
  class or the entry point; the developer approves the change like any P4 file; P6 checks again. At most
  two repair rounds (NFR-06), then an error gate. `SPEC_AMBIGUITY` does not loop: it becomes a ticket of
  kind `requirement`.

So the line between P6 and P7 is the **first deployment that passes its checks**. Before it, a failing
app is P6's problem; after it, every problem or change is a ticket.

### 2. Tickets (P7)

- **What a ticket is.** The existing `ChangeRequest` element (`CR-…`) in the project model, extended with
  `source` (developer · smoke test · test run · FailureAnalyst), `status` (`open → reproduced → fixing →
  verified → closed`, or `rejected` / `cannot_reproduce`), the `seeds` (affected IDs), the evidence (error
  output, the failing test), and the history of its status changes. Tickets live in the project, versioned
  in its git with everything else — **not** an external system. Exporting to GitHub Issues can come later.
- **Who writes them.** The developer, in a "Tickets" view (kinds `bug`, `requirement`, `design`, `code`),
  and the environment itself: a failed check after deployment, "Ship anyway", a `SPEC_AMBIGUITY`. For
  automatic tickets the FailureAnalyst writes the text: what was observed, the error, the suspected
  elements (from the traceback), a proposed next step.
- **To whom.** To the project's ticket queue, which the orchestrator works off with the developer: one
  ticket at a time, chosen by the developer.
- **How a ticket is worked off.** Through the ADR 0014 machinery: `requirement` / `design` tickets are a
  change request on that element (back to P1/P2, impact analysis, only suspect items reopen); `code`
  tickets go to P4 for the affected files; `bug` tickets take the short path below. A ticket closes only
  when the tests are green, the deployment check passes and drift is clean; its commit is recorded in the
  ticket.

### 3. Bugs: reproduce first, keep the test

1. **Reproduce.** The TestAgent writes a regression test from the ticket (observed vs. expected behaviour,
   the requirement's acceptance criteria as the oracle). As in P5 it sees the designed interface, never the
   code.
2. **It must fail on the current code.** The red test is the proof of reproduction (`reproduced`). If it
   passes, the ticket goes back to the developer as `cannot_reproduce` with a request for more detail —
   no fix is attempted on a guess.
3. **Fix.** The FailureAnalyst locates the failing class through the traceback and `# trace:`; the CodeAgent
   changes only that class; the developer approves.
4. **Verify.** The regression test passes and every other test still passes (`verified`).
5. **Keep it.** The test stays in `04-tests/regression/` as a `TestCase` that `verifies` the requirement and
   names the ticket, so the bug is caught if it ever comes back.

A crash on start is reproduced by the failed start itself; its regression test starts the app (web: request
the home page through the ASGI test client; CLI: run the main command in a subprocess).

**No "inject bug" button.** The demo shows what the environment does with real failures (DeepSeek produces
them) and with code the developer edits in the P4 review — that already satisfies ENV-43 ("the developer
can inject a bug and see a generated test catch it"). The workflow itself is proven by automated tests of
the environment: scripted projects with a known bug (e.g. a 3 h booking is accepted) assert that the
regression test is red before the fix, that an unreproducible ticket goes back to the developer, that the
fix turns it green with all old tests still green, and that the test stays. They run in CI without an LLM.

### 4. Logging of turning points

Already in place: the activity feed per run (`events.jsonl`: agent, phase, message, level, tokens), the LLM
ledger (every call, cached or live), the patch log per project (`model/patches/`, every model change with its
reason), one git commit per approved phase with the element IDs as a trailer, and the review notes per item.

Missing, and part of this decision:

- **Typed events.** Every turning point gets a `kind` next to the free-text message: `phase_started`,
  `gate_opened`, `item_approved`, `item_changed`, `change_request`, `impact`, `conflict`, `check_failed`,
  `repair_round`, `ticket_opened`, `ticket_status`, `deployed`, `error`. The UI can then filter the feed, and
  the report's cost/failure tables can be generated instead of copied.
- **History in the project.** The run's events are copied into the project folder (`history/events.jsonl`)
  at every commit, so a showcase in `showcases/` carries its own history — today it stays in `.env-home/`,
  which is git-ignored.
- **Errors of the environment itself** (an exception in a node) are logged with their traceback to a server
  log file, not only as one line in the feed.

## Consequences

- C1: the first pass ends with an app that runs, or with an honest open ticket saying why not.
- C2: the demo has two visibly different maintenance paths — a requirement ticket going back through
  P1/P2 with impact analysis, and a bug ticket taking the short reproduce → fix → verify path.
- C7: every fixed bug leaves a regression test traced to the requirement and the ticket.
- New: FailureAnalyst (planned for W3), the use-case smoke checks, the ticket fields and their view, the
  regression-test step in the TestAgent, typed events. The ticket machinery reuses ADR 0014 for everything
  except the bug path.
- The P6 gate gets stricter: a run that used to "finish" may now stop at P6. That is the point, but it costs
  LLM calls for repair rounds; the loop cap keeps it bounded.
- Wrong if: the use-case smoke checks are too brittle (false failures on correct apps). We would see it as
  repair rounds that change nothing; then the checks fall back to start + health and the use-case calls
  become warnings.
- Order of work: (1) P6 gate without approval on failure + stronger check; (2) typed events + history in
  the project; (3) tickets with the developer as source; (4) FailureAnalyst + repair loop in P6;
  (5) reproduce-first bug path with its automated tests; (6) automatic tickets.

## Addendum 2026-12-04: a wrong regression test is corrected, not obeyed

Live run (Kaffeekasse): the regression test of a bug ticket could not pass for a reason unrelated to the bug
(it built its own `TestClient`, so the app's database never existed). Red-first held — the test failed — but
every fix was then judged by a test that no code could satisfy, and two right fixes were thrown away.

- The regression test uses the conftest's `client` fixture like every generated test (prompt v2); the
  fixtures its body names become its parameters.
- When the FailureAnalyst classifies the failure as TEST_BUG, the TestAgent corrects that one test in place
  (`fix_tests`, still without the code), once per ticket. It must fail again on the current code; if it now
  passes, the ticket is "cannot reproduce" as before. The correction is not a fix attempt.
- A fix attempt that does not work is recorded on the ticket, and the next attempt's analysis gets it (the
  same prompt had returned the same cached answer). It stays in the code when no test that passed broke —
  the next attempt builds on it — and is put back when one did; the record says which, in capitals, because
  an analyst that assumed a put-back change was still there fixed only the other half of the bug. When the
  last attempt fails, the code goes back to the deployed version. An attempt that changed nothing says so.
- The regression test and the in-place correction get the web app's HTTP routes, as the P5 system tests do:
  without them the test guessed `/tick`, got a 404, and no fix of the real bug could make it pass.
- Rejecting a bug ticket that no deployment fixed removes its regression test: it never proved a fix, and the
  agents may not change a regression test in P5, so a wrong one blocked every later deployment.
