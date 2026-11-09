# Design Session Round 1: UX, Demo and Showcases

> **Status: PROPOSAL** (input for ADRs on Q7 and Q10). Area: UI technology, workflow, traceability navigation,
> error UX, showcases, 12-minute demo, report evidence. Binding constraints: ADR 0004 (DeepSeek V4.1 Flash,
> daily budget), 0005 (LangGraph, `interrupt` = approval gate), 0006 (Pydantic model is the truth, canonical
> PlantUML, round-trip edit with diff confirmation).

## 1. UI technology (Q7)

**Recommendation: FastAPI + server-rendered Jinja templates + HTMX (with the SSE extension) + a few Alpine.js islands.
PlantUML rendered server-side to SVG. No build step, no SPA.**

| Need | FastAPI + HTMX | Streamlit / Gradio | Chainlit | Notebook |
|---|---|---|---|---|
| LangGraph `interrupt` / resume | Natural: graph runs as a background task per run; interrupt payload becomes a gate partial; `POST /runs/{id}/resume` sends `Command(resume=...)` | Rerun-on-every-click model fights a long-lived graph; state juggling in `session_state` | Good for chat, awkward for multi-pane gates | Cell-by-cell, no real gate UI |
| Streaming agent progress | `graph.astream(stream_mode=["updates","custom"])` → SSE → feed partial | Possible, but blocks reruns | Good | Print output only |
| Clickable diagram elements | Full control of the SVG DOM | Images or iframes; clicks hard | Hard | Hard |
| Cross-pane highlighting (C5) | One JS function, `data-trace` attributes | Needs custom component | Needs custom component | No |
| Editing text artefacts + diff | Textarea / CodeMirror via CDN, diff rendered server-side | OK | Weak | OK |
| Effort for two students, 4 weeks | Medium, but all Python + HTML; no npm | Lowest start, highest wall in W3 | Low start | Lowest, but fails C3 |

Streamlit would get us a skeleton in a day and then block exactly the features that are graded (C3 gates, C5 click
navigation). HTMX keeps all logic in Python, which both of us already write, and every UI state is a server-rendered
partial that we can also snapshot for the report.

Concrete stack:
- **Backend:** FastAPI, one `RunManager` holding one LangGraph app per showcase run (SQLite checkpointer, `thread_id` = run id). Events from agents go through a `custom` stream writer (`{"agent","phase","msg","level","tokens"}`) into an asyncio queue → `GET /runs/{id}/events` (SSE).
- **Diagrams:** local `plantuml.jar` (or the `plantuml/plantuml-server` container) → SVG, cached by hash of the canonical text. The canonical renderer (ADR 0006) emits PlantUML hyperlinks with element IDs, e.g. `class Booking [[#CLS-Booking]]`, `UC07 [[#UC-07]]`, and for messages `Api -> BookingService : create() [[#SEQ-03.M2]]`. PlantUML turns these into `<a href>` in the SVG, so clicking works without fragile SVG id guessing.
- **Code viewer:** highlight.js with line anchors (read mode), CodeMirror 6 from CDN (edit mode). Symbol spans tagged with `data-trace` from the adapter's code-map.
- **No websockets, no auth, single user, one active run.**

## 2. Screen layout and workflow

```
+----------------------------------------------------------------------------------------------------+
| Lakeside Rooms (medium)  ▸ run r-0412   [P1 ✔]─[P2 ✔]─[P3 ●review]─[P4 ○]─[P5 ○]─[P6 ○]─[P7 ○]      |
| budget ▮▮▮▮▮▯▯▯ 61%  ·  mode: LIVE | REPLAY  ·  trace focus: REQ-007 ✕                               |
+---------------------------+------------------------------------------------------------------------+
| CHAT                      | ARTEFACTS  [Requirements][Design][Code][Tests][Deploy][Changes][Trace] |
|                           |  Design ▸ [Scenarios][Logical][Process][Development][Physical]          |
| 🤖 Requirements agent:    |          Logical ▸ (Domain model)(Design classes)(State: Booking)      |
|  3 questions before I     | +--------------------------------------------------+-------------------+ |
|  write requirements:      | |                                                  | ELEMENT           | |
|  1. Can a booking span    | |      [ rendered SVG, REQ-007 elements glow ]     | CLS-Booking       | |
|     midnight? [Yes][No]   | |                                                  | realises REQ-003, | |
|     [You decide]          | |                                                  |   REQ-007         | |
| 👤 No. Max 3 hours.       | |                                                  | code booking.py:12| |
|                           | |                                                  | tests TC-07a,b    | |
| > ask "why", request a    | +--------------------------------------------------+ [Why?][Alternat.]| |
|   change, or comment      |  [Edit PlantUML] [Show diff vs. last approved]     [Open in code]    | |
+---------------------------+------------------------------------------------------------------------+
| ACTIVITY  12:04:31 Design agent  generated 6 views (3.1k tok, 41 s)                                 |
|           12:04:33 Design critic  3 findings: 1 coverage (REQ-009 no use case), 2 notation   [open] |
|           12:04:33 ⏸ Waiting for you: approve design or request changes                             |
+----------------------------------------------------------------------------------------------------+
| GATE  P3 Design review   [Approve & continue to code]  [Request changes]  [Fix critic findings]    |
+----------------------------------------------------------------------------------------------------+
```

**Workflow rules (the "developer stays in control" contract):**
- The **phase stepper** shows status per phase: ○ not started, ◐ running, ● waiting for you, ✔ approved, ⚠ stale (an upstream artefact changed after approval). Clicking an approved phase opens its artefacts read-only with "reopen" (re-enters the gate via checkpoint fork).
- The **gate bar** is the only place where the run advances. It always appears when the graph hits an `interrupt`, and lists exactly what will be done next ("Next: code agent will generate 5 modules from 9 design classes").
- **Chat is phase-scoped**: the orchestrator routes a message to the agent of the current phase (question → explain, change → edit model). Quick-reply chips for clarifying questions; "You decide" turns a question into a recorded **assumption** (shown as an amber chip on the requirement, revisitable).
- **Requirements pane:** table (ID, type, text, acceptance criteria, source = description/answer/assumption, testability flag). Cells are inline-editable; editing marks the row and the gate shows "2 edits, will be re-validated".
- **Design pane:** tabs per 4+1 view, sub-tabs per diagram. Right sidebar = selected element (trace links, decision record, critic findings on it).
- **Code pane:** file tree + viewer; gutter markers show `# trace:` IDs.
- **Tests pane:** grid *requirement × test* with pass/fail, last run, coverage; failing test expands to assertion, agent explanation and proposed fix.
- **Deploy pane:** generated files, build log (streamed), smoke-test result, "open app" link.
- **Changes pane:** change requests (CR-nn) with impact preview, and the drift report.
- **Diff/confirm dialog** (one component, reused everywhere): left = old, right = new, grouped by artefact (requirements, each diagram, code files, tests). For model edits it shows model operations in plain language ("add attribute `cancelledAt: datetime` to Booking; add transition Confirmed→Cancelled with guard `[≥24h before start]` in State: Booking; add self-message `checkCancellationWindow()` in SEQ-03"). Buttons: Apply all / Apply selected / Discard.
- **Drift report view:** one row per mismatch (kind: missing class, extra method, signature change, missing call), with evidence on both sides and a per-row choice **[Update design from code] [Update code from design] [Ignore + note]**.

## 3. Traceability navigation (C5)

Every rendered element (table row, SVG link, code span, test row) carries `data-trace="<ID>"`. The backend answers
`GET /trace/{id}` with the closure from `trace.json`: `{reqs, ucs, classes, operations, seq_messages, files:[{path, lines}], tests}`.

- **Click REQ-007** (requirements table) → "trace focus" chip appears in the header; every pane highlights matching IDs: UC-04 in the use case diagram, `Booking` and `BookingService.cancel()` in the design class diagram, transition in the state machine, message M3 in SEQ-03, lines 40–58 of `booking_service.py`, tests TC-07a/b. Tabs with hits get a badge with the hit count, so you see *where* the requirement lives without opening everything.
- **Trace pane:** a compact horizontal chain `REQ-007 → UC-04 → CLS-Booking, OP-cancel → SEQ-03.M3 → booking_service.py:40 → TC-07a` where each hop is a link. This is the "pick a requirement and walk it" demo view.
- **Back direction:** clicking a code symbol (or selecting lines and pressing "Where does this come from?") opens the element sidebar for that symbol: design element, requirements, decision record. Code without a trace ID is shown with a grey "untraced" marker (that's a drift/vibe-coding signal, and good evidence).
- **"Why?" on a diagram element:** the sidebar shows the `DesignDecision` records linked to the element (decision, alternatives considered, rationale, requirements driving it). This is **instant, no LLM call** because it was recorded at design time. "Ask more" sends the question plus that record to the design agent; "Show alternative" asks for an alternative as a *model diff* rendered side by side, which the developer can adopt via the diff dialog. Answers that change the design become new decision records (A13).

## 4. Error handling and explainability

| Situation | What the developer sees |
|---|---|
| Agent working | Activity feed line with spinner, agent name, what it reads ("Design agent: 9 requirements, glossary"), elapsed time; long steps show sub-steps ("view 3/6: sequence diagrams") via the custom stream |
| Schema validation retry | Feed: "attempt 2/3: output invalid (`Association.multiplicity` missing), retrying with error message". Not an error dialog; it is normal behaviour, but visible |
| Retries exhausted / LLM error / timeout | Gate bar turns amber: "Design agent failed after 3 attempts." Options: **Retry**, **Retry with hint** (text box), **Edit artefact manually**, **Switch provider** (fallback per NFR-03), **Skip** (artefact marked incomplete). Raw error in a collapsible |
| Tool failure (pytest, docker, plantuml) | Same pattern; tool output shown verbatim; "Explain this" sends the log to the responsible agent |
| Budget exhausted | Banner: "Daily budget reached at 17:42. Run r-0412 is saved at P5 gate (checkpoint). Resume tomorrow, or continue in replay/manual mode." All read, navigate, edit, deterministic checks (drift, critic rules that are plain Python, tests) keep working; only LLM actions are disabled with a tooltip |
| Budget warning | Meter turns amber at 80%; before an expensive step the gate shows an estimate ("~4k tokens") |
| Stale artefacts | ⚠ on the stepper and the pane: "Design changed after code was approved. Run drift check / regenerate affected code?" |

Every artefact carries a **provenance badge**: `LIVE` (generated in this session), `REPLAY` (from LLM cache), `EDITED` (developer changed it), `ASSUMPTION`. This is our honesty mechanism for cached demo steps.

## 5. Showcase projects (Q10)

| | Small | Medium (live demo) | Large (stress) |
|---|---|---|---|
| Project | **Task CLI**: to-do list with priorities, due dates, "overdue" filter, JSON file storage | **Room booking for HSG student societies**: societies request rooms, admin confirms, no overlaps, max 3 h; FastAPI + SQLite + server-rendered web UI | **Live departure board + delay alerts**: polls the public Swiss transport API (transport.opendata.ch, no key), stores departures, pushes delays in real time to a web board |
| Stresses | Baseline; all phases must be trivially green | State machine (Booking status), business rules across views, persistence, web front end | 3 services (Python poller, Python REST API, **TypeScript WebSocket gateway**), external API, real time, time zones, rate limits |
| Diagram set | UC, domain, design classes, 1 sequence, deployment | Full 4+1 incl. state machine and activity | Full 4+1, component + deployment with 3 nodes |
| Maintenance change | Requirement: "tasks get tags; filter by tag" | Requirement: "cancellation only ≥ 24 h before start" (one business rule that must appear identically in activity guard, state transition and sequence self-message: Lakeside rule 1); plus a manual code edit for the drift demo | "Users subscribe to a station with a delay threshold" (touches all 3 services and the TS adapter) |
| Expected breakage (document!) | Probably none; over-design for a CLI is the interesting finding | Front-end templates drift from design (not modelled in UML) | TS drift detection only LLM-based (lower confidence, ENV-65) if adapter is late; real-time behaviour hard to test; external API must be mocked; cross-service sequence → code calls mapping weak |

**Live demo on medium.** The small one has diagrams too trivial to impress (C6 wants substance) and the large one is
too slow and too likely to fail live. Medium has a state machine, a real business rule and a web app that runs in
Docker. The large showcase appears on the scalability slide with its failures.

## 6. The 12-minute demo script

Setup: browser full screen at 125% zoom, two tabs (environment, slides). Run `demo-medium` prepared with checkpoints at
every gate (`make demo-reset STAGE=<gate>` restores in < 10 s). LLM cache pre-warmed; mode switch LIVE/REPLAY in the header.
Valeria drives slides and talks; Torsten drives the UI (swap for the second half to share speaking time).

| Time | What happens | Clicked / typed | Live or pre-run |
|---|---|---|---|
| 0:00–0:45 | Hook: "Vibe coding gives you code you don't understand. We keep you attached to every line." | slide | – |
| 0:45–1:45 | Architecture: agents, artefact model, gates, trace graph | slide | – |
| 1:45–3:15 | **P1.** Paste the 4-line description. Requirements agent asks 3 questions. Answer 2 with chips, third "You decide" → assumption chip. Requirements table appears; edit one acceptance criterion inline; approve | paste, 3 clicks, 1 edit, Approve | **LIVE** (1 call, ~10 s; REPLAY if slow) |
| 3:15–3:30 | "Design generation takes ~60 s; we ran it this morning from exactly these answers." Load checkpoint | `STAGE=design` button | **pre-run, announced**; badge says REPLAY |
| 3:30–5:15 | **P2/P3.** Flip 4+1 tabs (5 s each). Click `Booking` → **Why?** → decision record (instant). Chat: "Cancellations only allowed up to 24 h before start." Diff dialog shows changes in 3 diagrams + 1 requirement; Apply; diagrams re-render with changed elements glowing. Critic: "1 finding: REQ-009 not covered by any use case" → Fix → Approve | 3 tab clicks, Why?, 1 chat line, Apply, Fix, Approve | Why: instant. Change: **LIVE** (~15 s) with REPLAY backup. Critic rules: deterministic |
| 5:15–5:30 | **P4.** Code generated (pre-run): show the file tree and the code-map, nothing more | load `STAGE=code` | pre-run |
| 5:30–6:45 | **C5.** Click REQ-007 → badges on tabs; walk the trace chain UC-04 → state machine → `BookingService.cancel()` → line 44 → TC-07b. Then back: click a line in `booking_service.py` → "comes from OP-cancel, REQ-007" | ~6 clicks | deterministic, instant |
| 6:45–8:15 | **P5.** Run tests: grid fills green per requirement (pytest, ~5 s). **Inject bug** (predefined mutation `>=` → `>` in the 24 h check) → TC-07b red. "Explain" → agent names the cause, proposes fix → Apply → re-run green | Run, Inject bug, Explain, Apply, Run | tests real; explanation LIVE (~8 s) or REPLAY |
| 8:15–8:45 | **P6.** Deploy pane: compose build log (pre-built image), smoke test green, open app, show one booking page | Deploy, Open app | build cached by Docker; smoke test live |
| 8:45–10:45 | **P7.** (a) *Code change:* in the editor rename `Booking.room_id` → `room` and add `notes: str`; Save → stepper ⚠; **Check drift** → 2 findings; choose "update design from code" for `notes`, "update code from design" for the rename → diagrams/code updated. (b) *Requirement change:* CR "waitlist when room is full" → **impact preview** (deterministic over trace: 1 REQ, 2 diagrams, 2 files, 3 tests) → load pre-run CR-01 result: diff, tests green | edit 2 lines, Save, Check drift, 2 choices, Apply; type CR, Preview, load `STAGE=cr01` | drift: deterministic, live. CR propagation: **pre-run, announced** |
| 10:45–11:45 | **Scalability slide**: small/medium/large table (tokens, time, #questions, critic findings, test pass rate, drift findings, what broke on large) | slide | – |
| 11:45–12:00 | One-sentence close, "questions" | slide | – |

Timing safety: segments 5:15–5:30 and 8:15–8:45 are **cut first** if we are behind at the 5:15 mark (check a phone timer
visible to the driver). Rehearse twice with a timer; target 11:15.

**Fallback plan (tiered):**
1. LLM slow/down → toggle REPLAY (same UI, answers from cache, badge visible; say "replay"). Fallback provider configured if instructors allow (Q13).
2. App error → `make demo-reset STAGE=<current>` (< 10 s), continue.
3. Machine dead → second laptop (Valeria) with the same repo and checkpoints.
4. Nothing works → announced fallback video, **cut into chapters per segment**, so we only play the broken part.

**Likely Q&A:**
- *How much was cached?* Exactly the steps marked REPLAY; provenance badge on every artefact; run logs in repo show the original live calls.
- *Why multiple agents, not one with tools?* Different context (critic sees only rules + model, not the designer's reasoning), least privilege (tester can't edit code), separate stopping conditions; one model, different roles (ADR 0004).
- *How does drift detection work?* AST/adapter extraction into the same Pydantic types → model diff; deterministic for Python, LLM-assisted for TS (marked lower confidence).
- *What if the developer edits PlantUML outside the parsable subset?* Agent translates to model ops, shown in the diff dialog; never applied silently.
- *How do you know generated tests are meaningful?* Oracles from acceptance criteria, injected bug demo, mutation score in report.
- *Where did it break?* Large showcase: list 2–3 concrete failures with cause.
- *What does it cost?* Tokens per phase from the metrics export.
- *Would you use it yourself?* Honest answer from the report's developer-in-the-loop reflection.

## 7. Report support (evidence by construction)

- **`events.jsonl` per run** (append-only): every agent start/end, LLM call (agent, phase, prompt tokens, completion tokens, latency, cache hit, retries), tool call, gate decision (approve/edit/reject + diff size), error. `RUN-LOG.md` (A22) is rendered from it.
- **Metrics export** (`/runs/{id}/metrics` → Markdown + CSV): #clarifying questions, #answered vs assumptions, #requirements, #developer edits per phase, #critic findings by rule and how resolved, #validation retries, test pass rate first run vs after fix, coverage/mutation score, #drift findings by kind and repair direction, tokens and wall time per phase and per agent, cache hit ratio. Same table for all three showcases → the scalability comparison (C6) is a join.
- **Snapshot button** (and automatic snapshot at each gate): saves the current HTML partials + SVGs to `showcases/<name>/snapshots/<gate>.html`; screenshots for the report come from there, reproducibly.
- **Failure log hook:** "Report this" on any error appends to `docs/report-notes/failure-log.md` with run id and event reference.
- Each student can cite their own area's numbers (e.g. Torsten: usability/C3/C5 evidence and the interaction design rationale from HCI; Valeria: her area's metrics).

## 8. Differentiators, risks, scope cuts

**What will make ours feel better:**
1. **Trace focus across all panes** with hit badges: C5 in one click, both directions.
2. **Instant "Why?"** from recorded decisions instead of post-hoc LLM justification.
3. **Impact preview before a change** and one consistent diff dialog for every modification.
4. **Assumptions as first-class chips**: "you decide" is visible and revisitable, never a silent guess.
5. **Provenance badges** (LIVE/REPLAY/EDITED): honest caching that graders can see.
6. **Graceful budget mode**: everything deterministic keeps working when tokens run out.
7. **Stale markers** on the stepper: the system tells you which approvals a change invalidated.

**Risks:** PlantUML hyperlinks on sequence messages and state transitions may render inconsistently (spike in W1;
fallback: highlight via sidebar list instead of SVG glow). SSE + background graph tasks + interrupts need one solid
spike before building panes. Live LLM latency on demo day. UI scope creep eating W3/W4.

**Scope cuts (in this order if late):** CodeMirror → plain textarea; activity/state diagram round-trip editing (render-only,
change via chat); alternative-design side-by-side (text answer only); coverage/mutation in UI (report only); snapshot button
(manual screenshots); TS pane polish. **Never cut:** gates, diff dialog, trace focus, drift view, test grid, error/budget states.

**W1 UI spike (2 days):** FastAPI + one LangGraph node with `interrupt`, SSE feed, one PlantUML SVG with clickable `[[#ID]]`
link highlighting a table row. If any of the three fails, decide before W2.

## Assumptions about other areas

- **Orchestration:** one LangGraph thread per run with SQLite checkpointer; every gate is an `interrupt` whose payload is JSON `{gate, phase, summary, next_action, artefact_refs, options}`; agents emit progress via the custom stream writer; checkpoints can be listed and forked by name (`STAGE=design`) for demo reset. Chat messages are routable to the current phase's agent.
- **Artefact model / traceability:** stable IDs on every element including sequence messages and state transitions; `trace.json` supports closure queries from any ID; `DesignDecision` records link to element IDs; the canonical renderer can emit `[[#ID]]` links; model edits are expressible as a list of operations with human-readable descriptions (for the diff dialog).
- **Consistency / drift:** drift check is deterministic and fast (< 2 s) for Python, returns typed findings with evidence on both sides and supports per-finding repair direction; impact analysis is computable from the trace graph without an LLM; design-critic rules are mostly plain Python (so they run without budget).
- **Testing / deployment:** tests carry requirement/UC IDs in names or markers; pytest results parse into the requirement × test grid; a predefined "inject bug" mutation exists per demo showcase; deploy agent's build/smoke test can be streamed and the image pre-built before the demo.
- **LLM layer:** a response cache keyed by (agent, prompt hash, model) with a REPLAY mode; token usage returned per call for the budget meter.
