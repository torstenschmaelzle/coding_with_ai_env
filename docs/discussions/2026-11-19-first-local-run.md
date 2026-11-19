# 2026-11-19 — First local run P1 → P6: usability feedback

**Participants:** Valeria (ran the environment locally on `fix/review-findings`; AI tools used: Claude
Code, cloud, agentic — turned the feedback into ADR 0014)

## Context

First complete run through the web UI by Valeria, after the review fixes of the same day
(code review log `2026-11-19-code-review.md` on branch `fix/review-findings`). The run worked up to the deployment gate. Her feedback,
phase by phase:

## Feedback

1. **P1 questions** should be displayed much more nicely and **one at a time**: answer it, then the next
   one is shown.
2. **P1 requirements** should be displayed much more nicely, and each requirement should have its own
   **approve** and **change** button: edit it directly or ask for a change. A single revise box for all
   requirements is not enough.
3. **What if one requirement interferes with another?** Does a change restart the whole requirements
   process, or do we have a mechanism that makes the planned app fit together again?
4. **P2 has many diagrams** (scenarios, logical, domain model, design classes, …). Are they more than the
   assignment asks for? They should be **grouped**, shown in a **logical order**, and each should be
   **approved on its own**, changeable right there with a prompt or by **editing the PlantUML source**.
   Some of them look thrown together.
5. Again: if I change e.g. the domain model, how does that reach **all other artefacts and the
   requirements**? We need a really good strategy.
6. **P4**: every file should be shown and approved **one after the other**, with the same question of
   how a change fits into the rest of the project, and with **syntax highlighting** like a Python editor.
7. **P6**: is the product actually deployed? There is no link to open the app. Should it be running?

## Discussion

- On 7: no. P6 renders the deployment files, **starts the app once to check it** (health check, or
  `--help` for a CLI), then stops it. Nothing keeps running and the UI shows no link. To open the app:
  `sh 05-deploy/run.sh` (or `docker compose -f 05-deploy/compose.yaml up --build`) inside the project
  folder `.env-home/projects/<run-id>/`, then `http://localhost:<port>/` for a web app. A CLI app has
  nothing to open in a browser. The UI should offer **"Start the app"** with the link after the P6
  gate → ADR 0014 stage 1.
- On 4: the assignment requires use case, class, sequence **or** activity, and component/deployment
  diagrams. Domain model (analysis-level class diagram) and state machines are extra. They serve the
  Lakeside rules (L4: states = status enum) and the lecture's two class-diagram levels, but cost review
  time → Q22.
- On 3 and 5: we already have the pieces (one model, stable IDs, ID references between elements, trace
  links, `suspect` status) but no mechanism using them; plan §2.3 planned `compute_impact` for W3. The
  strategy is written up as **ADR 0014**: per-artefact review queue; on a change, deterministic impact
  analysis over the model marks exactly the dependent approved items `suspect`; each is re-checked by its
  agent as a delta (ADR 0013) and comes back for review with the reason; conflicts within a layer (two
  requirements) are found by checks and resolved on the two items, never by restarting the phase.

## Outcomes

- ADR [0014](../decisions/0014-review-queue-and-change-propagation.md) proposed: review queue + change
  propagation, in three stages (UI review items → propagation → PlantUML source editing).
- Q22 (which P2 diagrams to keep), Q23 (accept ADR 0014) opened.

## Implementation (same day, branch `feat/review-queue`)

Valeria reviewed ADR 0014 and asked for all of it to be built. Built on top of `fix/review-findings`:

- **P1:** clarifying questions one at a time; requirement cards with approve / edit in place / ask the
  agent; a conflict check after every change, an open conflict blocks both requirements until it is
  reconciled or kept.
- **P2:** one view is generated, its diagrams reviewed (approve / ask / edit PlantUML source), then the
  next view is built from the approved ones; grouped Scenarios → Structure → Behaviour → Architecture.
  Changes go through `DesignAgent.revise` + `artefacts.reconcile`, so IDs survive.
- **P4/P5:** one file / one requirement's test module at a time, Pygments syntax highlighting; a change
  request regenerates only that class (or the entry point) or only that requirement's tests.
- **Propagation:** `consistency.impact` (one step downstream) after every change; approved dependents
  become `suspect` with the reason; "Change something earlier" from any later gate goes back to the
  earliest phase that changed; suspect diagrams are re-checked by the DesignAgent, code and tests are
  regenerated only where suspect or new.
- **P6:** "Try the app" starts the generated web app and links to it (free port if 8000 is taken).

Not built from ADR 0014: the deterministic PlantUML parser for use case / class diagrams (§5) — source
edits of every diagram go through the DesignAgent as a delta request instead; an impact *preview* before
a change is applied (the impact is shown right after, in the activity feed and as suspect items).

## Maintenance: a crashed app, tickets, reproduce-first

Valeria ran an app produced with `fix/review-findings`: it crashed although it had passed P6. The P6 gate
offers "Approve" even when a check failed, and the check is shallow (`--help` for a CLI, health + `/` for a
web app). Questions: should a non-working app count as deployed, with the fix being maintenance? How would a
ticketing system work — who writes tickets, to whom? The lecturer's rule for bugs: reproduce first, add a
test that would catch it again, then fix. Can we build that without being able to inject bugs?

- **Agreed direction:** a deployment that does not run is not done — P6 gets a stronger check, no approval
  while it fails, and its own bounded repair loop (FailureAnalyst + CodeAgent). Maintenance starts after the
  first deployment that passes, and runs on tickets (`ChangeRequest` in the project model, not an external
  system), written by the developer or by the environment (failed check, FailureAnalyst), worked off with
  the ADR 0014 machinery. Bug tickets: regression test first, it must fail, then fix, then it must pass and
  stays.
- **No "inject bug" button** (Valeria): the demo shows real behaviour; the workflow is proven by automated
  tests of the environment with scripted buggy projects. Editing a file in the P4 review already lets a
  developer introduce a bug (ENV-43).
- **Logging:** activity feed, LLM ledger, patch log and one git commit per approved phase exist. Missing:
  typed turning-point events, the run's history inside the project folder (today only in the git-ignored
  `.env-home/`), a server log for the environment's own errors.
- → ADR [0015](../decisions/0015-working-deployment-tickets-and-reproduce-first.md) proposed; Q24.

## Implementation of ADR 0015 (branch `feat/working-deployment-tickets`)

Valeria reviewed ADRs 0013–0015 ("all of the ADRs are good") and asked for 0015 to be built. Torsten still
has to confirm them (Q19, Q23, Q24), so they stay *Proposed*. Built:

- **P6:** every GET page without parameters must load, a CLI is really started (traceback = crash), the
  generated tests run against the deployed code (reported, not blocking — P5 decided on them). No approval
  while a blocking check fails — enforced in the graph, not only in the UI. Repair rounds (≤ 2):
  FailureAnalyst locates the failure through the traceback and `# trace:`, the CodeAgent fixes one file.
  "Ship anyway" opens a bug ticket; a `SPEC_AMBIGUITY` opens a requirement ticket.
- **P7:** after a running deployment the run waits at the ticket queue. Requirement/design tickets →
  change request (ADR 0014); code tickets → that file, then P4 review; bug tickets → regression test must
  fail (else `cannot_reproduce`, no fix) → fix → regression green and no other test broken → P4 review →
  forward; the deployment that contains the fix closes the ticket with its commit. Regression tests stay in
  `04-tests/regression/`.
- **Logging:** typed events, `history/events.jsonl` committed with every phase, `server.log` with
  tracebacks.
- Proven by automated tests with a scripted project that breaks the 2 h rule (red → fix → green, test
  kept) and one whose "regression test" passes (no fix attempted).

Different from the ADR text: the P6 checks are named by page or command, not by use case (there is no
deterministic mapping from a use case to a route yet); a P6 repair is accepted by approving the deployment,
not file by file in P4 (bug fixes in P7 do go through P4); no `gate_opened` event (gates are pure interrupt
nodes and would log twice on resume); tickets from a later test run (source `test_run`) are not opened
automatically yet.

## Open questions

- Q22, Q23, Q24 in [open questions](../open-questions.md).
- ADR 0013 (deltas) is a prerequisite for ADR 0014 stage 2 and is still *Proposed* (Q19).
