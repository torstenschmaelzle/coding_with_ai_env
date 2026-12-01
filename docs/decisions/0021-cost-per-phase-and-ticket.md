# 0021 — Cost per phase and per ticket: the ledger books every call to its run and ticket

- **Status:** Proposed
- **Date:** 2026-12-01
- **Deciders:** Torsten, Valeria (to confirm)
- **Discussion:** [2026-12-01 W4 plan](../discussions/2026-12-01-w4-plan.md)
- **Affects criteria:** C3, C6; ENV-05; extends [ADR 0009](0009-llm-client-cache-and-budget.md)

## Context

ADR 0009 gave us a token ledger per agent and phase, but it is global: it does not know which run or which ticket a
call belonged to, and nobody sees it. W4 #4 asks the gate and the ticket to show tokens and USD. The LLM client is
shared by all runs (one `RunManager`), agents fan out over thread pools (sequences per use case, code per file,
tests per requirement), and a ticket can be opened in the middle of a node (P3 apply, change requests).

## Options considered

1. **Sum the `tokens` of the run's activity events.** No new plumbing, but not every call is logged as an event
   (repairs, tool rounds are folded in or missing), events have no input/output split (USD needs it), and no ticket.
2. **Pass run and ticket explicitly** to every agent and into `LLMClient.call`. Explicit, but touches every agent
   signature and every call site for bookkeeping that agents do not care about.
3. **A context variable (`env.llm.usage`) read by the ledger.** The orchestrator sets run and ticket around each
   work node; a ticket going to `fixing` switches the ticket for the rest of the node; agent thread pools copy the
   context (`ScopedPool`). Like a tracing span: agents stay unchanged.

## Decision

Option 3.

- The `calls` table gets `run` and `ticket` columns; older cache files get them on open (rows kept).
- **Phase** is the phase of the agent that made the call (as in ADR 0009): the design work for a P3 finding counts
  as P2, and also as the finding's ticket. A ticket's cost spans phases; phase totals and ticket totals overlap.
- **USD** = tokens × price, computed when shown, never stored. Price per million tokens in `LLM_PRICE_IN` /
  `LLM_PRICE_OUT`; default OpenRouter's list price of `deepseek-v4.1-flash-1017` on 2026-12-01 ($0.02 / $0.20).
- **Replayed calls** count at the tokens they cost when recorded, and the label says *replayed* / *partly
  replayed*. The plan said "replayed calls cost 0" — true for the bill, but a replay-strict demo would then show $0
  for every phase; this shows what the work costs and says honestly that it was not paid again.
- UI: cost under every phase of the phase bar and a run total; the ticket banner shows the ticket's cost so far; the
  P7 ticket list shows each ticket's cost. Computed at render time, so it is current (the P7 gate keeps a snapshot
  of the tickets, not of their cost).

## Consequences

- Only calls made inside a guarded work node are booked to a run (those are the nodes that call the LLM); a test
  checks that every call of a run is booked to it.
- New agent code that fans out must use `ScopedPool`, or its calls lose run and ticket (a test shows the difference).
- The cost table for the report (C6: small / medium / large) can be read per run from the ledger.
- Prices are list prices, not OpenRouter's billed amount (which can differ with provider routing and caching).
