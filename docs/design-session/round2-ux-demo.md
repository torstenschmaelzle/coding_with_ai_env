# Design Session Round 2: UX, Demo and Showcases (cross-review)

> **Status:** proposal, round 2. Merges round 1 of orchestration, artefact model, consistency, and testing/deployment into the UX/demo area.

## 1. Agreements (adopted)

| From | Adopted | UX consequence |
|---|---|---|
| Orchestration | `ENV_LLM_MODE=live\|record\|replay`; the token ledger | Provenance badge on each artefact: **LIVE** (cache miss), **REPLAY** (cache hit), **EDITED** (developer). For the demo I add **`replay-strict`**: a cache miss shows an error instead of silently calling the API, so we never claim "replay" for something that ran live. |
| Orchestration | `gate(reason="budget_exhausted" \| "budget_exhausted_loop")`, `GateRequest`, `Command(resume=DevMessage)`, buttons bypass the Router | The gate bar renders `GateRequest.actions` directly. Budget state is an amber gate, not an error page. |
| Orchestration | Deterministic orchestrator; change routing based on the trace graph | Stepper highlights the path a change takes (CODE→TEST only, or all phases). |
| Artefact model | Alias = ID (`as CLS_003`), `[[#CLS-003]]` links, `' @id` comments, orange highlight for `proposed` | Clicks on the SVG map to IDs without guessing. Changed elements are already coloured by the renderer. |
| Artefact model | `Element.status` with `meta.approvals[view]`; "3 approved elements need re-approval" | Same as my ⚠ stale marker. The stepper and tab badges read `meta.approvals`. |
| Artefact model | `ModelPatch` with a `reason` on each op; computed coverage matrix | Diff dialog = patch viewer with one checkbox per op. The matrix becomes the Trace tab. |
| Consistency | Three-way drift with side and confidence; protection of hand edits | Drift panel columns: severity · kind · design · code · side · confidence · direction. A three-way diff opens when a hand-edited symbol would be touched. |
| Consistency | C2 result badge "3 findings · 2 design updated · 1 code repaired · drift clean · tests n/n" and "patched x of y lines, 0 hand edits overwritten" | Shown as a result toast and recorded in the metrics. |
| Testing | Demo mutants, **`env demo check`**, a "Revert injection" safety button, per-requirement badges, oracle quote | Test grid row shows the oracle quote. Revert sits next to Apply fix. I extend `env demo check` with the stage resets (§2). |
| Testing / mine | Showcases are the same in both proposals: Task CLI · **HSG room booking (live)** · St. Gallen departure board with a TypeScript gateway | Q10 is settled. |

## 2. Conflicts and resolutions

**Business rules of the demo showcase.** I had max 3 h and cancellation ≥ 24 h; testing had max 2 h and cancellation ≥ 1 h; the artefact model uses 3-digit IDs and testing uses `TC-017`. **Resolution:** REQ-004 "a booking lasts at most 2 h", which is the target of the mutant, plus BR-002 "cancellation only ≥ 24 h before start". IDs follow the artefact model (`REQ-004`, `TST-021`). The testing area renames `TC-` to `TST-`.

**Maintenance change requests.** Consistency proposed a due date for the to-do list. For room booking, the requirement change is **CR-001 "rooms can be blocked for exams"**. It touches an enum, the state machine and a new rule, so it is good C2 material. My earlier "waitlist" change goes to the report only.

**Design change in the demo: chat or PlantUML?** A chat change needs an LLM call; a PlantUML rename is deterministic. **Resolution:** do the **PlantUML edit live** (rename an operation, then class and sequence diagrams both update through the same ID). Mention the chat path in one sentence.

**UI technology.** HTMX stays. The diff dialog, three-way diff and patch viewer are rendered as HTML partials on the server (Python `difflib` plus the op list), so the client needs no diff logic. Two JavaScript islands remain:

- **CodeMirror 6** (ESM bundle, pinned) for the PlantUML, requirements and code editors. A plain `<textarea>` is the fallback.
- **`trace.js`** (~80 lines) toggles `.hl` on every `[data-trace]` element and on the parent `<g>` of each SVG `<a href="#ID">`.

Open risk: links on sequence messages. If PlantUML won't attach them, messages are highlighted only in the sidebar list (decision in the W1 spike).

**Event streaming.** Orchestration keeps events in checkpointed state; I wanted a custom stream. **Resolution:** both. Nodes write events with `get_stream_writer()`, the reducer also appends them to `state.events` (for replay and the report), and the UI receives them over SSE.

**Test plan gate (testing) vs. gate fatigue in the demo.** The plan gate exists, but replayed phases use orchestration's "auto-approve if no findings".

## 3. Merged demo script: room booking, 11:30 plus 30 s buffer

Before the talk: `env demo check` (mutants red then green, stage resets, image built, `replay-strict` cache complete).

| Time | Segment | Clicks / typing | Mode |
|---|---|---|---|
| 0:00–0:40 | Hook | slide | — |
| 0:40–1:40 | Architecture (C4): generated graph + agent roster | slide | — |
| 1:40–3:00 | **P1** Paste the description → 3 clarifying questions → answer 2 with chips, 1 with "You decide" (assumption chip) → requirements table → Approve | paste, 3 clicks, Approve | **LIVE** (1 call), REPLAY on failure. Chips use the scripted answers. |
| 3:00–3:15 | "Design takes ~60 s; generated this morning from exactly these answers" | Stage `design` | **REPLAY, said out loud** |
| 3:15–4:45 | **P2/P3** 4+1 tabs; `Booking` → **Why?** (DEC record, instant); Edit PlantUML: `check()` → `is_available()` → diff (1 op) → class + sequence re-render; critic: "REQ-009 not covered by a use case" → Fix → Approve | ~8 clicks, 1 edit | Edit and rules deterministic, LIVE. The critic fix is REPLAY. |
| 4:45–5:00 | **P4** File tree; "drift after generation: 0" | Stage `code` | REPLAY · **cut first** |
| 5:00–6:15 | **C5** REQ-004 → tab badges → chain UC-002 → CLS-003/OP-014 → SEQ-001 message → `booking_service.py:44` → TST-021; then back from a code line | ~6 clicks | deterministic |
| 6:15–7:45 | **P5/C7** Run tests (all green per requirement) → Inject bug M-02 (`<=`→`<`) → REQ-004 turns red in every pane → Explain (oracle quote + cause) → Apply fix → green | 4 buttons | pytest real; Explain is REPLAY. **Revert injection** if the fix fails. |
| 7:45–8:05 | **P6** Smoke report green, open the app | Deploy tab | image pre-built; smoke test LIVE · **cut second** |
| 8:05–9:05 | **P7a requirement change** Type CR-001 "rooms can be blocked for exams" → **impact panel**: 1 REQ, 1 UC, 3 design elements, 2 views, 4 symbols, 3 tests; 37 untouched → Stage `cr001`: diffs, "patched 22 of 480 lines, 0 hand edits overwritten", tests green | type, Preview, Stage | impact deterministic, LIVE; propagation **REPLAY, said out loud** |
| 9:05–10:05 | **P7b code change** "Valeria edited this file before the talk" (show git diff: rename `title`, add `notes`, delete `repo.save()`) → **Check drift** → 3 findings → 2× design ← code, 1× code ← design → badge "3 findings · 2 design updated · 1 code repaired · drift clean · tests 14/14" | 4 clicks | deterministic, LIVE |
| 10:05–11:05 | Scalability: small/medium/large table (tokens, time, #questions, critic and drift findings, test pass rate, mutation score), plus what broke on the large showcase | slide | — |
| 11:05–11:30 | Close | slide | — |

The three change kinds required by C2 are covered: requirement (8:05), design (3:15), code (9:05).

**Checkpoints:** at 5:00 we must be at C5, at 8:05 at P7. If we are late, cut the P4 segment, then P6, then shorten the architecture slide to 40 s, then replace the CR diffs with only the impact panel. Stage reset takes < 10 s.

**Fallback:** REPLAY → stage reset → second laptop → announced video in chapters.

## 4. Scope reality check

**Minimal UI that still wins C3/C5:**

- stepper and gate bar
- event feed with budget meter
- requirements table
- diagram tabs with clickable SVG and sidebar (trace, Why?)
- one diff dialog
- code viewer with trace gutter
- test grid with Inject/Explain/Apply/Revert
- drift panel
- impact panel
- provenance badges
- stage reset

Everything else is a stretch goal: inline table editing (use the markdown editor instead), rendering of alternative designs, coverage/mutation views (report only), the snapshot button (manual screenshots), and the TypeScript pane.

| Week | UI deliverable |
|---|---|
| W1 | Spike: FastAPI + HTMX shell, SSE feed, P1 question gate with Approve, one SVG with a `[[#ID]]` click highlighting a table row. Go/no-go for message links. |
| W2 | Design tabs, element sidebar with Why?, patch diff dialog, PlantUML editor → parse → patch, critic findings, provenance badges |
| W3 | Code viewer with gutter, trace focus and breadcrumb, test grid and demo buttons, drift panel, impact panel, budget/error gates |
| W4 | Deploy tab, stage reset in `env demo check`, metrics export, UI freeze on **3 Dec**, 2 rehearsals, video |

## 5. Interface contract (UI ↔ backend)

Rule: **everything that changes state goes through `resume`**, so the graph stays the single source of truth. All other endpoints are read-only or preview-only.

| Endpoint / event | Payload → result |
|---|---|
| `POST /runs` | `{showcase, description}` → `run_id`; graph starts |
| `GET /runs/{id}/events` (SSE) | `agent.start\|progress\|end {agent, phase, msg}` · `llm.call {agent, tok_in, tok_out, cached, retry}` · `gate.open {GateRequest}` · `gate.closed` · `artefact.changed {keys, ids}` · `phase.status {phase, status}` · `budget {used, limit, state}` · `error {agent, kind, detail, actions}` |
| `POST /runs/{id}/resume` | `DevMessage {kind: button\|text\|edit, action, payload}` → `Command(resume=…)` |
| `GET /runs/{id}/view/{key}` | HTML partial: `requirements`, `diagram/{diagram_id}`, `code/{path}`, `tests`, `deploy`, `changes`, `trace` |
| `GET /runs/{id}/svg/{diagram_id}` | SVG (cached by `.puml` hash) |
| `GET /trace/{id}?dir=up\|down\|both` | closure `{reqs, ucs, classes, ops, msgs, symbols:[{file, lines}], tests}` |
| `GET /locate?file=&line=` | `{symbol_id, trace_ids}` |
| `POST /preview/puml/{diagram_id}`, `POST /preview/requirements` | edited text → `ModelPatch` preview (applied via `resume` with `edit`) |
| `POST /preview/impact` | CR text and seed IDs → suspect set grouped by layer (deterministic) |
| `POST /runs/{id}/stage/{name}` | demo/dev only: fork checkpoint and git checkout |
| `GET /runs/{id}/metrics` | per-phase/per-agent tokens, time, counts (CSV + MD) |
| `GET/POST /llm/mode` | `live\|record\|replay\|replay-strict` |

Buttons Run tests, Inject bug, Revert, Check drift and Submit CR send `DevMessage` actions (`run_tests`, `inject {mutant}`, `revert`, `drift_check`, `change_request {text}`), which the gate/hub routes.

**Requests to other areas:** emit events using these names; testing renames `TC-` to `TST-`; orchestration accepts `inject`, `revert` and `run_tests` at the P5 gate and the hub; the artefact model provides the `view` partial data and `meta.approvals`.
