# Code Structure

How the code of the environment is organised. **Keep this file in sync with `src/`** — update it in the
same commit/PR that adds, moves or removes a module. (AI coding tools are instructed to do this too, see
[`AGENTS.md`](../AGENTS.md).)

> Status: W1 — `artefacts`, `llm`, `agents` (RequirementsAgent), `orchestrator` (P1 graph), `render` (use case + class) and `ui` exist; `env serve` runs P1 end to end. Layout from [implementation-plan §3](implementation-plan.md). CI
> (`scripts/check_docs.py`) fails if a package under `src/env/` has no section below.

## Layout

```
src/env/
  orchestrator/   LangGraph graph, state, gates, change planning
  agents/         AgentSpec registry + one module per LLM agent, prompts/*.md
  llm/            LLMClient (OpenRouter / Anthropic / OpenAI transports, cache, replay modes, token ledger, JSON repair)
  artefacts/      ProjectModel, ModelPatch ops, ID allocation, store, trace graph
  render/         PlantUML renderers, SVG cache, class-diagram parser
  consistency/    rules, drift detection, repair, impact analysis, sync baseline
  adapters/       LanguageAdapter interface; python/ (ast), llm_fallback/
  testing/        test-plan derivation, runner, results, demo mutants
  deploy/         Jinja templates, rendering, run check
  tools/          env-tools: read-only lookups by ID for the agents' tool loops (ADR 0018)
  mcp/            MCP server env-tools: serves env/tools over stdio; the agents' tool calls go through it (ADR 0019)
  ui/             FastAPI app, templates, static
  cli.py          env run | demo check | demo reset | metrics
tests/            tests of the environment itself, each marked @pytest.mark.req("ENV-xx")
scripts/          repo tooling: docs check, commit lint, changelog, traceability report (+ tests)
showcases/        small-task-cli/, medium-room-booking/, large-departure-board/
```

## Module reference

_One section per package once it exists (heading = the path in backticks, e.g. `src/env/llm`):_

### `src/env/<package>`
- **Purpose:**
- **Main types / functions:**
- **Depends on:**
- **Used by:**
- **Requirements:** ENV-xx (also as `# implements:` in the code)
- **Owner:**
- **Related ADRs:**

### `src/env/artefacts`
- **Purpose:** the project model (schema v0) — single source of truth per project; IDs; patch application; validation; storage + approval commits.
- **Main types / functions:** `model.py` `ProjectModel` + element classes, `KINDS`/`NESTED_KINDS` (kind → collection, ID prefix) · `ids.py` `IdAllocator`, `is_id`, `is_handle` · `ops.py` `ModelOp`, `ModelPatch`, `apply_patch() -> PatchResult` (pure), `PatchError` · `validate.py` `validate() -> list[Finding]` (dangling references) · `reconcile.py` `removal_ops(model, kind, ids, reason)` (remove with traces and references) · `reconcile(model, patch, kinds, scope) -> ModelPatch` (a regenerated view as a delta: matched elements keep their IDs, unchanged ones stay approved, dropped ones go with their traces and references — also a nested item an updated element no longer has, e.g. an operation moved to another class, so no message calls it any more; an update that changes nothing is dropped for every kind, so a class the deployment view places in its own component stays approved; ADR 0014, ADR 0017) · `store.py` `ArtefactStore` (`init`, `load`, `save` / `write_model` (atomic replace: the UI reads the model while a run writes it), `preview`, `apply`, `undo`, `set_status(ids, status)` (one review item approved or marked suspect, no commit), `commit(gate, ids)`, `reset`).
- **Files it owns per project:** `model/model.json` (sorted, 2-space indent), `model/patches/NNNN-<phase>-<agent>.json` (append-only log with resolved handles).
- **Depends on:** pydantic; `git` on PATH.
- **Used by:** everything (agents produce `ModelPatch`, renderers read `ProjectModel`, orchestrator calls `apply`/`commit`).
- **Requirements:** ENV-02, ENV-06, ENV-12, ENV-24, NFR-05
- **Owner:** Valeria (plan §5); v0 drafted by Torsten with Claude Code
- **Related ADRs:** [0006](decisions/0006-design-model-as-source-of-truth.md), [0003](decisions/0003-multi-language-via-adapters.md)
- **Schema notes v0:** ID prefixes from plan §1 plus `TRM DAS STA TRN PAR AN CPA DEV` for nested/omitted kinds; sequence `alt` fragments are flat (`Message.alt_group`/`alt_guard`); test-case IDs `TST-` (plan §1 wins over round-2 `TC-`). Freeze on 2026-11-20.

### `src/env/llm`
- **Purpose:** the only door to the LLM — the lab's OpenRouter key, DeepSeek V4.1 Flash, temperature 0; response cache with four modes, token ledger, JSON repair, budget stop.
- **Main types / functions:** `config.py` `LLMConfig.from_env()` (env vars override `.env`; key hidden from repr/str), `MissingApiKey` · `transport.py` `OpenRouterTransport`, `OpenAITransport`, `Completion` (`provider_content`), `LLMError`, `BudgetExhausted` · `anthropic_transport.py` `AnthropicTransport` (official SDK; `to_anthropic` translates messages, ADR 0024) · `providers.py` `PROVIDERS`, `CATALOG` (models with prices), `provider_of`, `wire_name`, `default_model(keys)`, `offered(keys, current)`; `LLMClient.use_model(model)` switches every following call · `cache.py` `ResponseCache`, `Ledger` (`summary()` per agent/phase, `tokens_today()`, `run_usage(run)` per phase and ticket) · `usage.py` (ADR 0021) `scope(run, ticket)` / `set_ticket` / `current()` — the run and ticket a call is booked to, a context variable set by the orchestrator's work nodes; `ScopedPool` (thread pool that keeps it; agents fan out with it); `usd()` · `client.py` `LLMClient.call(agent, prompt, slices, schema, phase) -> LLMResult` (`cached`, `provenance`, `repairs`, tokens; a call whose repairs still end invalid is removed from the cache, so a retry asks the model again), `Prompt`, `CacheMiss`, `LLMOutputError` · `__main__.py` `python -m env.llm` = one live ping to check the key.
- **Tool loop (ADR 0018):** `LLMClient.call(agent, prompt, slices, schema, phase, tools=Toolbox, max_rounds=n)` — tool rounds without JSON mode (DeepSeek ignores tools in JSON mode), then one structured answer without tools; stops when the model answers, at the step's round cap, `LLMConfig.tool_token_budget` (60k), `tool_timeout` (120 s) or a third identical call; `LLMResult.rounds`, `.tool_calls`, `.stop`. Tool rounds are cached (`__tool_round__` JSON) and replayed. Only transports with `supports_tools` get tool rounds.
- **Modes:** `live` (call, store nothing) · `record` (call, store) · `replay` (cache first, call + store on miss; default) · `replay-strict` (miss = `CacheMiss`).
- **Files:** `.env-cache/llm.sqlite` (git-ignored): `responses` (cache) + `calls` (ledger, with `run` and `ticket`).
- **Depends on:** httpx, pydantic.
- **Used by:** every agent (from W1: RequirementsAgent).
- **Requirements:** ENV-05, NFR-03, NFR-04, NFR-06
- **Owner:** Torsten (plan §5)
- **Related ADRs:** [0004](decisions/0004-llm-deepseek-via-openrouter.md), [0009](decisions/0009-llm-client-cache-and-budget.md), [0021](decisions/0021-cost-per-phase-and-ticket.md), [0024](decisions/0024-any-provider-switchable-models.md)

### `src/env/agents`
- **Purpose:** the LLM agents and their registry: `RequirementsAgent` (P1), `DesignAgent` (P2), `DesignCritic` (P3), `CodeAgent` (P4), `TestAgent` (P5), `FailureAnalyst` (P6 repairs, P7 bugs).
- **Main types / functions:** `registry.py` `AgentSpec` (incl. `steps`: tools and round cap per step), `REGISTRY` (all six agents; source for the C4 architecture table), `toolbox(agent, step, ctx)`; tools only for FailureAnalyst `analyse`, RequirementsAgent `assess`, DesignAgent `assess`, DesignCritic `critique` (ADR 0018) · `prompts.py` `load_prompt(name)` (versioned `prompts/*.md`; the version is part of the cache key — bump it on every edit) · `requirements.py` `RequirementsAgent.clarify(description, answered, round)` (≤ 2 rounds, cap in code), `.draft(description, clarifications, feedback, previous) -> DraftResult`, `.to_patch()` (LLM answers domain JSON, code builds the `ModelPatch`; hallucinated references are dropped and reported), `.revise_one(model, description, rid, feedback)` (one requirement, kept criteria keep their AC- IDs), `.check(model, rid) -> [Conflict]` (contradiction / duplicate with another requirement), `requirement_patch`, `form_to_revision`, `current_draft`, `assess_change` (a requirement change → `ChangeSet`: modified / new / removed requirements, questions, fundamental; ADR 0016), `change_set_patch` · `design.py` `DesignAgent.generate(view, …)`, `.revise(view, model, description, request, scope)` (current PlantUML in the prompt, answer reconciled so IDs survive), `VIEW_KINDS`, `view_diagrams`, `check_against_requirements` (a changed view: contradicts / goes beyond an approved requirement?), `assess_design_change(agent, model, view, request, changes, findings) -> ([ViewRequest], reason, LLMResult)` (which OTHER views must change for a design change, in view order; prompt `design.assess`; ADR 0017), `FIXED_IN` (consistency rule → the view where it is fixed) · `critic.py` `DesignCritic.critique(model, rule_findings, tools) -> ([CritiqueFinding], warnings, LLMResult)` (P3, ADR 0020: kind, view, element and requirement IDs, why, suggestion; unknown IDs dropped, PlantUML aliases mapped back, ≤ 8 findings; prompt `design.critique`) · `code.py` `CodeAgent.generate`, `.fill_class` (one class; may rewrite `__init__` if every attribute trace stays, and add a method with a `signature` — a public one is reported, and after a P6/P7 repair the orchestrator turns it into a design ticket via drift, `_design_gap_ticket`), `.entrypoint` (glue, dependencies, start command) · `test.py` `TestAgent.generate`, `.regression(model, ticket, text, evidence, rid)` (ONE test that must fail on the bug and pass after the fix; level `regression`), `write_test_files`, `regression_file`, `requirement_module(rid)` · `failure.py` `locate(output, root)` (traceback frames → code symbol → design element via `# trace:`, deterministic), `FailureAnalyst.analyse(…) -> FailureAnalysis` (`CODE_BUG` / `TEST_BUG` / `SPEC_AMBIGUITY` / `ENV_OR_DRIFT`, one file, the fix; only proposes).
- **Depends on:** `env.llm`, `env.artefacts.ops`.
- **Used by:** `env.orchestrator.graph`.
- **Requirements:** ENV-10, ENV-11, ENV-13, NFR-01
- **Owner:** Torsten (plan §5)
- **Related ADRs:** [0008](decisions/0008-agent-roster-and-orchestration.md)

### `src/env/tools`
- **Purpose:** the env-tools (ADR 0018): eleven read-only lookups an agent step may call in its tool loop — by stable ID, never by browsing files, never writing.
- **Main types / functions:** `catalog.py` `ToolContext(project_root, run_output)` (model and code structure loaded once), `ToolSpec.run(ctx, args) -> str` (validates arguments, clips to 3000 characters, errors as text), `TOOLS`: `read_element`, `read_view`, `search_model`, `query_trace` (why / affects), `what_if`, `locate_symbol` (ID → source, file → symbols, `file:line` → design), `run_checks`, `test_results`, `run_output`, `history` (gate commits), `tickets` · `box.py` `Toolbox(ctx, allowed, backend)` — `mcp` (default for agent steps: starts an env-tools server with exactly `allowed`, lazily, without the API key in its environment; `close()` stops it) or `inprocess` (`ENV_TOOLS=inprocess`, tests); permission check, `calls`, repeated call named, `stuck` on the third — in front of either backend.
- **Depends on:** `env.artefacts`, `env.consistency`, `env.adapters.python`, `env.testing` (junit), `env.agents.design.VIEW_KINDS` (lazily).
- **Used by:** `env.agents.registry.toolbox(agent, step, ctx)` → `LLMClient.call(..., tools, max_rounds)`; `env.mcp.server`.
- **Requirements:** NFR-01, NFR-02, ENV-06, ENV-62, ENV-63
- **Owner:** Torsten
- **Related ADRs:** [0008](decisions/0008-agent-roster-and-orchestration.md), [0018](decisions/0018-env-tools-and-tool-loop.md), [0019](decisions/0019-agents-use-env-tools-over-mcp.md)

### `src/env/mcp`
- **Purpose:** the `env-tools` MCP server (ADR 0019): one project, a fixed list of tools, read-only, over stdio. Agent steps reach their tools through it; any MCP client (Claude Code) can use it too.
- **Main types / functions:** `server.py` `build_server(ctx, allowed) -> Server` (`list_tools` = exactly `allowed`; `call_tool` refuses anything else; input validation off so tools answer bad arguments in words), `serve(ctx, allowed)`, `main(project, tools, run_output)` · `__main__.py` `python -m env.mcp --project P --tools a,b --run-output file.json` (how the Toolbox starts it) · CLI `env mcp --project P [--tools …]`.
- **Depends on:** `mcp` (official SDK, `>=1.30,<2`), `anyio`, `env.tools`.
- **Used by:** `env.tools.box._MCPConnection` (agent steps, default backend), external MCP clients.
- **Requirements:** NFR-01, NFR-02
- **Owner:** Torsten
- **Related ADRs:** [0008](decisions/0008-agent-roster-and-orchestration.md), [0019](decisions/0019-agents-use-env-tools-over-mcp.md)

### `src/env/orchestrator`
- **Purpose:** LangGraph phase state machine with approval gates (interrupts), checkpointed in SQLite; runs in background threads.
- **Review per item (ADR 0014):** every phase is generate → `*_gate` (pure interrupt with the phase's review items) → `*_apply` (approve one item / all, edit it, ask its agent for a change) → gate again, until every item is approved → `commit_pN`. Items come from `review.py` (`p1_items` requirements + rules + glossary, `p2_items` one per diagram, `p4_items` files in reading order, `p5_items` test modules); model items take their status from the elements' `status`, files are approved by content hash (`code_approvals`, `test_approvals`). P2 builds one view at a time and reviews it before building the next. Every applied change runs `consistency.impact` and marks approved dependents `suspect` (`_propagate`); `change_request` (action `change_earlier` at any later gate) changes a requirement or diagram and goes back to the earliest phase that changed; on the way the DesignAgent re-checks suspect diagrams, and P4/P5 regenerate only suspect or new files (`_code_update`, `_tests_update`).
- **Change sets (ADR 0016):** a requirement ticket (or a design ticket without a target) → `ticket_assess` (RequirementsAgent change set; `ticket_ask` for its questions) → P1 review of the marked requirements → `commit_p1` runs `_ticket_impact` (`impact_closure`, recorded on the ticket as `impact` / `impact_summary`, marked everywhere) → a fundamental change rebuilds the affected views in order (`_rebuild_views`, deltas with stable IDs), otherwise suspect diagrams are re-checked → only marked items are reviewed in P2/P4/P5 (`ChangeRequest.marks`, item `mark`, gate `ticket`) → P6 → `commit_p6` closes the ticket. A diagram change is checked against the approved requirements (`design_conflicts`); in conflict: `to_requirement` (becomes a requirement ticket), `revert` (the model before the change, `.env-run/before/`), `accept_conflict`. `_propagate` marks the transitive closure.
- **Design change sets (ADR 0017):** a diagram change that fits the requirements (in `design_apply` or `change_request`) runs `_design_change_set`: `assess_design_change` names the other views that must change, each is revised as a delta (`_revise_view`, only touched diagrams go back to draft), `_repair` sends each open consistency finding to the view where it is fixed (`FIXED_IN`), the requirements check runs over the change set, and the result is a design ticket (`kind` design, source developer) with marks, `impact_summary` and the closure into code files and test modules (`_propagate`; a test module or glue file that names a changed class is marked too). Requirements are never edited from it. `revert` restores the model, the ticket and the suspects from before the change (`.env-run/before/<key>.json` + `.state.json`; the gate lists `revertable`). Consistency findings show on their diagrams, block `approve_item` / `approve`, and `accept_finding` (with a note) stores an `AcceptedDeviation`. A diagram change that went beyond the requirements and became a requirement change (`to_requirement`) keeps `design_origin`: after the new requirement is approved, the origin view is traced to it and its change set runs. A P7 design ticket without a target goes to `design_ticket` (a design change set over the whole design). After a ticket's rebuild and re-checks, `_repair` runs too. In P4 a suspect glue file is regenerated by `CodeAgent.entrypoint`.
- **P3 design critique (ADR 0020):** `commit_p2` → `critique` (rule findings, then `DesignCritic.critique` with tools; skipped once `p3_done` or for a ticket not from P3) → `p3_gate` (findings `F1…`, round; apply ticked / approve / reject) → `p3_apply` (opens a design ticket; revises the view(s) the ticked findings name with `_revise_view`, then `_design_change_set` from the first revised view — findings without a view: over the whole design → `design_gate` reviews the changed diagrams → `commit_p2` closes the P3 ticket → `critique` again; nothing changed → ticket rejected, notice at P3). Approve → `code`. `Deps.critic` is None without `P3` in the phases: `commit_p2` → `code` as before. State: `p3_findings`, `p3_round`, `p3_done`, `p3_ticket`, `p3_notice`, `p3_next`.
- **P6/P7 (ADR 0015):** P6 can only be approved when every blocking check passes; otherwise `deploy_repair` (FailureAnalyst + CodeAgent on one file, ≤ 2 rounds), `ship_anyway` (opens a bug ticket) or reject. After `commit_p6` the run waits at `p7_gate` with the ticket queue (`tickets.py`: `open_ticket`, `set_state`, `rows`); `p7_apply` sends requirement/design tickets through `change_request`, code tickets through P4, bug tickets through `bug_reproduce` (regression test must fail, else `cannot_reproduce`) → `bug_fix` (≤ 2 attempts; regression green and no other test broken → `verified`) → P4 review → forward; `commit_p6` closes the tickets whose fix it deploys. Every commit made for a ticket carries a `Ticket:` trailer; `undo_ticket` on a closed ticket (`tickets.undo`, ADR 0023) restores the project to the commit before the ticket's first commit (`ArtefactStore.history`, `restore`, `record`) as a new commit, keeps the ticket records, marks it `undone` and re-runs `deploy`; it is refused (`UndoRefused`, shown as the P7 `notice`) when other work is on top. Every turning point is a typed event (`events.py` `kind`), every phase commit includes `history/events.jsonl`, exceptions go to `<home>/server.log`.
- **Main types / functions:** `graph.py` `build_p1_graph(deps, checkpointer)` — `clarify ⟲ ask` (questions gate) → `draft` (applied as draft elements) → `gate` ⇄ `p1_apply` → `commit_p1`; LLM failures leave their work node with `llm_error` and stop at the pure `llm_error` node (an `error` gate with retry, `budget_exhausted` / `agent_error`) that routes back to the node that failed; a draft that does not validate goes back to the agent once with the exact problems, then to a pure `draft_error` gate (revise with guidance / reject), so an approved draft always commits · `runner.py` `RunManager` (`start`, `resume`, `view` → `RunView` with status running/waiting/done/stopped/error and the open gate's `checkpoint`, `wait`, `events`, `continue_run`, `start_app` / `stop_app` / `app_status` for the generated app after P6); all state is in `checkpoints.sqlite`, so a restart loses nothing · `events.py` `EventLog` (`events.jsonl` per run) · P5: `tests` (plan → TestAgent → pytest → status per requirement) → `test_gate` → `commit_p5` · P6: `deploy` (render + verify) → `deploy_gate` (approve / verify again / reject) → `commit_p6` · `rejected` drops everything since the last approval (model, `03-code/`, `04-tests/`, `05-deploy/`) · `headless.py` `drive(manager, run_id, script)` answers gates from a JSON script through the same `resume` path as the UI (CLI runs, end-to-end tests, recording the replay cache).
- **Files under `--home` (default `.env-home/`, git-ignored):** `checkpoints.sqlite`, `runs.json`, `server.log`, `runs/<id>/events.jsonl`, `projects/<id>/` (an `ArtefactStore` with `00-input/description.md` and `history/events.jsonl`, committed with every phase).
- **Depends on:** langgraph, langgraph-checkpoint-sqlite, `env.agents`, `env.artefacts`.
- **Used by:** `env.ui`, `env.cli`.
- **Requirements:** ENV-01, ENV-02, ENV-04, ENV-05, ENV-11, ENV-12, ENV-22, ENV-23
- **Owner:** Torsten (plan §5)
- **Related ADRs:** [0008](decisions/0008-agent-roster-and-orchestration.md), [0010](decisions/0010-ui-fastapi-htmx-sse.md)

### `src/env/ui`
- **Purpose:** web UI — project start; a run page with a left sidebar (project, phases P1–P7 with the current one, done ones and per-phase cost, activity feed) and one gate frame on the right: header (phase and state), one scrollable artefact viewer, and an action bar at a fixed place below it; earlier phases can be browsed read-only from the sidebar. Inside: clarifying questions one at a time, a review list per phase with one item shown at a time (approve / edit / ask for a change; requirement cards, diagrams with their PlantUML source, files with syntax highlighting, test modules), "change something earlier", "try the app" after P6, error gate with retry, live activity feed.
- **Main types / functions:** `app.py` `create_app(manager)`; routes `GET /`, `POST /runs`, `GET /runs/{id}`, `GET /runs/{id}/panel`, `GET /runs/{id}/phase/{P1–P7}` (what that phase produced in this run, read-only, from the project files and run state: `browse_context`; a phase not reached yet → 409), `POST /runs/{id}/resume` (every developer decision), `POST /runs/{id}/continue`, `GET /runs/{id}/stream` (SSE: `activity` and `panel` events) · `POST /runs/{id}/app/start|stop`, `GET /runs/{id}/code?path=…&area=code|tests` (Pygments-highlighted, `# trace:` IDs as links, `highlight()`) · `phase_nav(view)` (per phase: current / done / browsable; a phase is done when its commit value exists, `PHASE_DONE`) · `domid(key)` (an item key as a selector-safe form id) · `templates/` (`base`, `index`, `run`, `_panel` (every gate as head / `.viewer` / `.actionbar`; bar buttons reach their form in the viewer with `form="…"`), `_stepper` (the phase sidebar, re-sent out-of-band with every panel), `_phase_view` (a browsed phase), `_event`, `_review_nav` (review list), `_req_card` (also `readonly`), `_finding`, `_ticket`, `_checks`, `_ticket_banner`, `_change_earlier`, `_app_run`, `_code`, `_codeview`, `_design`, `_diagram`, `_element`, `_tests`, `_deploy`) · `static/` `app.css`, `app.js` (review item switching, drawers, C5 element clicks, phase browsing, feed follow), vendored htmx 2.0.4 + htmx-ext-sse 2.2.2 (no CDN at demo time).
- **Depends on:** fastapi, jinja2, `env.orchestrator`.
- **Used by:** `env.cli` (`env serve`).
- **Requirements:** ENV-01, ENV-02, ENV-03, ENV-04, ENV-05, ENV-06, ENV-12
- **Owner:** Torsten (plan §5)
- **Related ADRs:** [0010](decisions/0010-ui-fastapi-htmx-sse.md)
- **Known gaps:** header token count refreshes only on page reload; a change request is a prompt (no direct edit of an earlier item from a later gate); PlantUML source edits go through the DesignAgent, not a parser.

### `src/env/render`
- **Purpose:** ProjectModel → PlantUML → SVG. Diagrams are generated, never the source of truth (ADR 0006); every element is a clickable `<a href="#ID">` around its visible label (C5 navigation).
- **Main types / functions:** `render(view, model, highlight_ids) -> str` with views `use_case`, `class` (W1; sequence, state, activity, component, deployment, domain in W2) · `plantuml/common.py` header (`!pragma layout smetana` — no Graphviz), `link(id, label)` (`[[#ID label]]`, label escaped with HTML entities), `alias`, `text` (no quote/link/newline injection) · `svg.py` `to_svg(puml, cache_dir)` via the local jar, sha256 cache in `.env-cache/svg/`, `RenderError` with the line, `find_jar()` (`PLANTUML_JAR` or `.tools/`).
- **PlantUML findings (Spike C, 1.2026.9):** use `[[#ID label]]`, not a trailing `[[#ID]]` (prints stray "#ID" text); escape `[ ] { } &` in labels as entities (`]` ends the link, `{…}` is a silently dropped tooltip); do **not** set `skinparam hyperlinkUnderline false` (NullPointerException on class diagrams) — hide the underline in the UI with `svg a text { text-decoration: none }`.
- **Tests:** golden files in `tests/render/golden/` (`UPDATE_GOLDEN=1` to accept a change after inspecting it) + real renders that check every ID is linked and visible text is verbatim. CI installs Java and the pinned jar; skipped render tests fail CI.
- **Depends on:** Java ≥ 11, `scripts/fetch_plantuml.py` (pinned 1.2026.9, sha256-checked), `env.artefacts`.
- **Requirements:** ENV-20, ENV-21
- **Owner:** Valeria (plan §5); W1 renderers drafted by Torsten with Claude Code
- **Related ADRs:** [0006](decisions/0006-design-model-as-source-of-truth.md)

`src/env/cli.py` — `env serve [--home .env-home] [--port 8000]`, `env run <description.md> [--script answers.json]` (headless run, prints the approved requirements; works in `LLM_MODE=replay-strict` without key or network), `env ping` (key check).

`scripts/spike_b.py` — Spike B: live reliability of DeepSeek with our JSON contracts (validity, repairs, dropped references, tokens, latency) on the three showcase descriptions → `docs/report-notes/spike-b-results.md`.

### `src/env/adapters`
- **Purpose:** everything language-specific behind one `LanguageAdapter` protocol (ADR 0003, ADR 0007): skeleton generation, structure extraction, body patching, import check.
- **Main types / functions:** `base.py` `LanguageAdapter` (`scaffold(model) -> {path: source}`, `extract_structure(root) -> CodeStructure`, `replace_body(source, qualname, body)`, `check(root) -> CheckResult`), `CodeSymbol` (qualname, kind, `trace` ID, implemented?), `CodeStructure` (`by_trace()`). `python/` `PythonAdapter`: every design class → `app/<snake>.py` (`module_of`, `import_of`; colliding names and the entry point's names `main`, `web`, … get the element ID appended) with exact signatures and `# trace: CLS-/OP-/ATT-` comments (entities as dataclasses, `TYPE_CHECKING` imports against cycles); `ast` extraction; the import check runs in a subprocess without secrets and without writing `__pycache__`.
- **Depends on:** `env.artefacts`. **Used by:** `env.agents.code`, `env.agents.test` (interface stubs), `env.consistency`.
- **Requirements:** ENV-30, ENV-31, ENV-32 · **Related ADRs:** [0003](decisions/0003-multi-language-via-adapters.md), [0007](decisions/0007-python-ast-tree-sitter-for-others.md)

### `src/env/consistency`
- **Purpose:** deterministic checks between the design model and the code (P4 self-check, P7 drift) and the impact analysis behind change propagation (ADR 0014).
- **Main types / functions:** `rules.py` `check(model, generated, accepted) -> [RuleFinding]` (the consistency pass, ADR 0017, deterministic, only over generated views: L1 a guard rule is enforced by an operation or message, L2 sequence classes are in a component and every component is deployed, L4 states = status enum literals, L5 every use-case actor is in a sequence; coverage COV-UC every use case has a sequence, COV-SEQ every class with operations is in a sequence (entity / dto / `technical` exempt), COV-CMP every class is in a component, COV-REQ every functional requirement is traced from a design element; `RuleFinding.key` is stable), `accepted_keys(model)` (findings accepted with a note, `AcceptedDeviation`) · `drift.py` `detect_drift(model, structure) -> list[DriftFinding]` (match by `# trace:` comment, then by name; kinds `missing_in_code`, `missing_in_design`, `stale_trace` (code traces to an ID the design no longer has), `renamed`, `signature`, `unparsable`; names compare on letters and digits only, as the adapter writes them), `check_code(model, adapter, root)` · `impact.py` `impact_closure(model, changed, code) -> Impact` (the full downstream impact, ADR 0016) · `compute_impact(model, changed, code) -> Impact` (one step downstream: elements that reference or trace to a changed ID, code files whose `# trace:` names it, test modules of an affected requirement; with reasons and the untouched count), `dependents`, `owners`. v0 drift is two-way; the three-way version with a sync baseline follows in P7 (plan §2.3).
- **Depends on:** `env.adapters`, `env.artefacts`. **Used by:** `env.orchestrator.graph` (P4 node: a freshly generated project must have drift 0; every P2 gate and design change runs `rules.check`), `env.orchestrator.review` (findings on diagrams).
- **Requirements:** ENV-63, ENV-31, ENV-61, ENV-62

### `src/env/testing`
- **Purpose:** P5 without an LLM in the loop where none is needed: what to test, how to run it, what it means per requirement.
- **Main types / functions:** `derive.py` `derive_test_plan(model) -> {REQ: [PlannedCase]}` (one case per acceptance criterion, oracle quoted verbatim) · `runner.py` `run_tests(project_root, select=None) -> TestRun` (pytest in a subprocess: `PYTHONPATH=03-code`, no secrets in the environment, timeout — isolation from secrets, not a security sandbox (NFR-02); JUnit XML → `CaseResult` per `TST-…` from the function name `test_tstNNN_…`), `req_status(model, run) -> {REQ: pass|fail|partial|untested}` · `mutants.py` (ADR 0022) `check_strength(root, model, {REQ: test module}, per_requirement)` → per requirement `caught`/`total`/`faults`: AST faults seeded into the `# trace: OP-…` functions of the operations that realise the requirement, each run against only its test module in a temporary copy (`faults_for`, `apply_fault`, `operations_of`).
- **Depends on:** `env.artefacts`. **Used by:** `env.orchestrator.graph` (P5 node), `env.agents.test` (planned cases).
- **Requirements:** ENV-40, ENV-41, ENV-43, ENV-44, NFR-02

### `src/env/deploy`
- **Purpose:** P6 — deployment artefacts (A18) from the deployment view, and proof that they run.
- **Main types / functions:** `render.py` `render_deploy(model, Entry) -> {path: content}` (`05-deploy/Dockerfile`, `compose.yaml`, `run.sh`, `README.md`; deterministic templates, no LLM; each file starts with `# trace: ART-…, NOD-…`; a web server is started with `--host 0.0.0.0` in the container; `resolve_port` gives files and smoke test one port; `command_problem` allows only `python -m app…`, `python app/….py`, `uvicorn app…:…`) · `verify.py` `verify_deploy(root, entry, mode="auto"|"docker"|"local") -> SmokeResult` (docker: build, run, probe health, remove; local fallback when no Docker daemon: start the entry point without secrets and probe the health path, the home page and every GET page without parameters (5xx or a traceback in the server output fails), or for a CLI `--help`, a start with its input already ended (still running = it never ends at EOF) and one scripted session from the CodeAgent's `smoke_input`; a traceback is a crash; the generated tests run and block too; `Check.blocking` — only blocking checks decide `ok`; uvicorn apps and Docker use a free port, so the check never reaches the environment's own UI on 8000) · `start_app(root, entry) -> RunningApp` keeps a web app running after P6 (same command rules and free-port fallback, output in `.env-run/app.log`).
- **Depends on:** `env.artefacts`. **Used by:** `env.orchestrator.graph` (P6 node; `DEPLOY_MODE` env var for `env run` / `env serve`).
- **Requirements:** ENV-50, ENV-51, NFR-02

## Conventions

- Every agent: a system prompt file, an explicit tool list (least privilege), typed input/output schema, a stopping condition.
- LLM calls only via `llm/` (so we can swap providers and log cost).
- Core modules never import a specific language adapter; they go through the `LanguageAdapter` interface (ADR 0003).
- Generated artefacts are never written outside the showcase's artefact store.
