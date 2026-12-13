# 0035 — One pipeline: one call per agent, checks run by the system, tickets triaged and sent upstream

- **Status:** Proposed
- **Date:** 2026-12-06
- **Deciders:** Torsten, Valeria (to confirm)
- **Affects criteria:** C1–C7; ENV-12, ENV-20–23, ENV-30, ENV-31, ENV-40–42, ENV-60–64, NFR-01, NFR-02, NFR-06
- **Supersedes:** ADR 0033 (lean pipeline) and ADR 0034 (one call for code, tests and repair), which it merges, and
  the parts of earlier ADRs that only the other mode used: 0014 (view-by-view generation), 0016 §5 (LLM conflict
  check after a design change), 0017 (the view-by-view change-set cascade), 0018/0028 (tool loops inside the
  pipeline), 0020 (verifying rounds over the whole design), 0025 (one test call per requirement and kind),
  0026 (four rounds of split diagnosis and fix), 0031 (one code call per class).

## Context

The environment had two modes: a "full" one (a call per view, per class and per requirement and kind; tool loops
for the critic, the ChangeAnalyst, the repair) and a "lean" one switched on by `ENV_LEAN`. Only the lean path ever
produced a working hard app (room booking run 13; club lending run 14: 48/48 tests, deployed). The full path failed
for the same reasons the literature reports for multi-agent systems: parallel writers made conflicting hidden
decisions (Cognition 2025, MAST 2025), and a cheap model in long tool loops stopped at its caps with placeholder
answers. Fixed workflows with external feedback (tests, compilers) do as well as free agents at a fraction of the
cost (Agentless 2024); LLMs are unreliable judges of code correctness (Crupi et al. 2025), and self-correction
needs outside feedback (Huang et al. 2024).

## Decision

1. **One mode.** The switch and every path only the other mode used are deleted (code, prompts, tests).
2. **Every agent is one call with its whole context in the prompt** and a typed answer. No agent calls tools;
   the read-only env-tools stay available to outside clients through `env mcp` (ADR 0019).
   - DesignAgent: the whole design in one call; every change to it is the whole design again, IDs kept by name.
   - DesignCritic: one review. A new design is reviewed whole once; every later round reviews only what a change
     touched and its direct neighbours (associated classes, the sequences and state machines it appears in), a
     finding outside that scope is dropped, a round with nothing
     found ends refinement, at most 3 rounds. P3 runs for EVERY ticket that changed the design, whatever its kind.
   - CodeAgent: the whole app in one call; every change of it (a ticket, a review comment, a changed design, a
     drift repair) is one call with the current files. Designed modules are merged into their skeleton. Before a
     change, the system itself puts each current class file into the CURRENT design's skeleton (new fields, changed
     signatures, methods moved or removed by the design); the call then sees code already in the design's shape.
   - A whole-design revision (a diagram change, a rebuild) leaves nothing in the design suspect — the one call
     already reconsidered every view; only code files and test modules are marked. A change that reached other
     views is one design ticket (reviewable, revertable), also when asked for in P2.
   - TestAgent: every test in one call, at most 3 per requirement (one through the web app); after a change the
     affected requirements' tests in one call; the regression test of a bug.
   - RepairAgent: one call per round with every failure, the whole code and the whole tests.
   - ChangeAnalyst: one call per ticket with the whole project — requirements with criteria and rules, the whole
     design, every code file, the last test results.
3. **The system runs every check, not the agents.** A check the system always runs is a guarantee; its findings
   go into the agent's next call. Blocking: model validation, the design merge (names, signatures, traces), imports,
   designed routes, templates, undefined names and unsafe code (`testing/static.py`), test guards, pytest, P6
   (health, pages, forms, routes, all tests, design and code agree, no unsafe code). Informing: consistency
   findings, P4 drift, requirements without a passing test.
4. **Rounds:** a failed check gets one fix call, then the gate. P5 test repair: up to 4 rounds, each must lower
   the failing tests, a round that makes it worse is undone. P6 (the app itself) and P7 bug fixes: 2 rounds.
5. **Tickets (P7):**
   - Every ticket is triaged by the ChangeAnalyst (kind, starting IDs, reason). The default kind is "let the
     system decide"; when the developer chose another kind, the disagreement is shown on the ticket and the
     developer confirms ("treat it as …" / "keep it"). Never applied silently.
   - What a ticket affects is found by code: the impact closure follows the trace links from the starting IDs
     (requirement → design → code via `# trace:` → tests via `verifies`), with the reason chain for every item.
   - Each path has a wrong-kind exit, once per ticket: a requirement ticket that changes no requirement suggests a
     bug; a design ticket that changes nothing suggests code; a bug that is not reproduced suggests a requirement.
   - **Upstream:** the RepairAgent's files go through the same design merge as the CodeAgent's. What a fix or code
     change needs beyond the design (a public method the class diagram lacks, a changed designed signature) is
     not written: it becomes a design ticket. The bug or code ticket waits (`blocked_by`), its code goes back to
     the deployed version, and it is picked up again when the design ticket is deployed. A RepairAgent
     "design_conflict" becomes a design ticket over the whole design, seeded by the classes it names.

## Consequences

- One P2 call, one P4 call, one P5 call, one call per repair round, one per ticket triage: the number of calls no
  longer grows with the number of classes or requirements. Run 13: 11 LLM calls, about 18 minutes.
- Design and code cannot silently drift through a repair: the design changes first, reviewed in P2 and P3.
- The whole-project context fits our scenarios (20–40 k tokens of code). A much larger app would show the
  ChangeAnalyst and RepairAgent only the files behind the trace links.
- Not measured yet: how often the ChangeAnalyst disagrees with the developer, and whether the scoped P3 rounds
  find real problems. Both are logged per ticket.
