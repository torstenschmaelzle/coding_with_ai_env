# 0028 — One RepairAgent that reads, changes and runs; tests are set aside only as a proposal

- **Status:** Superseded by [ADR 0035](0035-one-pipeline.md) (2026-12-10): no agent calls tools any more;
  each agent makes one call and the system runs every check. The MCP server stays for Claude Code (`env mcp`).
- **Amends:** [ADR 0026](0026-repair-until-green.md) (who repairs inside a round), [ADR 0018](0018-env-tools-and-tool-loop.md)
  (tools never write — except these, for this one step), [ADR 0015](0015-working-deployment-tickets-and-reproduce-first.md)
  (who fixes a reproduced bug)
- **Date:** 2026-12-05
- **Deciders:** Torsten, Valeria (to confirm)
- **Discussion:** live runs 2026-12-03 (expense tracker: 14 failures left, the same fix proposed and undone three
  times); comparison with a Claude Code session in a terminal
- **Affects criteria:** C1, C4, C7; ENV-41, ENV-42, ENV-43, ENV-60, NFR-02, NFR-04, NFR-06

## Context

The environment could not make tests pass that it had written itself, while a Claude session in a terminal fixed the
same bugs. The difference is the shape of the repair, not mainly the model:

| | A Claude Code session in a terminal | Our repair until now |
|---|---|---|
| diagnose and fix | one agent that sees the failing tests, the test files and all the code | FailureAnalyst (traceback snippets, model lookups) + CodeAgent (one class, a 1–2 sentence instruction, never the test) |
| try a fix | runs the tests after every change | only the orchestrator runs them, once per round |
| wrong test | the agent fixes the test | per failure group: code *or* a regenerated test module |
| effort | strongest model, thinking hard | one global "low" |

## Decision

1. **One RepairAgent per repair round** (P5, P6) and per bug-fix attempt (P7). It gets every failure with its
   message, the requirements with their acceptance criteria and rules (the oracle), the design interfaces, the file
   list and what earlier rounds did — and tools:
   `list_files`, `read_file`, `write_file` (03-code/ and 04-tests/ only, Python must parse), `run_tests` (as the
   orchestrator runs them: separate process, no secrets, 50 s), `set_aside_test`, plus `read_element`,
   `locate_symbol`, `query_trace`. Limits: $5 per session (priced per model, so a cheap model gets more rounds; replayed calls cost nothing), 30 minutes, 150 tool rounds as a safety net; the round caps and
   stop rules of ADR 0026 stay.
2. **Code still checks the result** after each session:
   - a test function it removed without setting it aside comes back (its file is restored from the snapshot);
   - a bug's regression test is never rewritten (put back); if the agent reports it as wrong
     (`wrong_regression_test`), its code changes are undone and the TestAgent corrects the test once, without the
     code; the corrected test must fail on the current code before the fix goes on;
   - a round with more failing tests than before is undone (ADR 0026); the per-file salvage is skipped — the agent
     ran the tests itself, its changes are judged as a whole;
   - what it reports as a design conflict or an unclear requirement becomes a ticket for the developer.
3. **Wrong tests are set aside, never deleted by the agent.** `set_aside_test` needs a failing test, the AC-/BR- it
   goes beyond and a reason; it refuses the last test of a criterion and more than a quarter of all tests at once.
   A set-aside test stops running (`.env-run/set-aside.json`, read by the runner); its requirement is never green
   while it waits. At the P5 gate the developer **drops** it (removed with the agent's reason, marked as confirmed)
   or **keeps** it (it runs again). P5 cannot be approved while a proposal waits.
4. **No hard cap on the number of tests.** Instead the TestAgent prompts say: assert only what the criterion, rule
   or interface states; one test per criterion plus the edge cases it names.
5. **Reasoning effort per agent**: RepairAgent, DesignAgent and DesignCritic "high", the rest as configured
   (`LLM_REASONING_AGENTS`, "" turns it off).
6. The split repair (FailureAnalyst + CodeAgent) stays available: `ENV_REPAIR=split`. The CLI default is `agent`.

## Consequences

- Repairs cost more tokens per round and take longer, but need fewer rounds and no developer clicks per step.
- Two tools write. Least privilege holds: one agent step, two folders, no shell; every change is a review item.
- The effort and prompt changes change cache keys: DesignAgent, DesignCritic and TestAgent steps recorded before
  are generated again on the next live run.
- Prompt-cache reads (Anthropic's automatic caching, already on) are tracked per call (`cache_read` in the ledger)
  and weighted like their price (a tenth) in the tool budget and in the cost. Before, a session of mostly cached
  reads stopped at its token limit after 12 of 40 rounds, and the cost shown was several times too high.
- The env-tools MCP server gets `PYTHONPATH` pointing at the code that starts it (still no key), and a server that
  does not start no longer stops the run: the step uses the same tools in-process and says so in the log.
- First live run (crossword app, Sonnet 5.5, 2026-12-05): 50 of 123 tests passing → 122 after round 1 → 123 after
  round 2, deployed; one test line changed (a missing hand-over of the test's repository), no test removed.
- Not solved here: the root of many failures is code generated per class without seeing the other classes, and
  return types that differ between class and sequence diagrams. Those are separate changes.

## Tests

`tests/tools/test_workspace.py` (paths, parse check, run output, set-aside rules, a write makes calls fresh),
`tests/orchestrator/test_repair_agent.py` (read–fix–run to green, a deleted test comes back, a design conflict becomes
a ticket, a failed session hands back, the developer drops or keeps a set-aside test, a P7 bug fixed without touching
its regression test), `tests/llm/test_reasoning_per_agent.py`.
