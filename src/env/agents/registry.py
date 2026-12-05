"""AgentSpec registry: the single description of every agent (ADR 0008, ADR 0018).

The architecture docs and the C4 slide are generated from this table, so it must stay truthful:
an agent may only read the slices and call the tools listed here (least privilege, NFR-01/NFR-02).
Tools are granted per STEP, not per agent: a step that must find its own context gets tools, a step whose
context the orchestrator already knows gets a curated slice (cheaper, reproducible) and no tools.
"""

# implements: NFR-01, NFR-02

import os
from dataclasses import dataclass

from env.tools import ToolContext, Toolbox

# Safety net, not the normal stop: the model normally ends the loop by answering. The industry defaults lie at
# 10-25 turns for open-ended agents; our steps are narrow, so 8 is generous. Measured rounds are logged.
DEFAULT_MAX_ROUNDS = 8


@dataclass(frozen=True)
class ToolStep:
    tools: tuple[str, ...]
    max_rounds: int = DEFAULT_MAX_ROUNDS
    token_budget: int | None = None  # None: the config's tool_token_budget
    timeout: float | None = None  # None: the config's tool_timeout
    usd_budget: float | None = None  # a dollar limit for the whole session; replaces the token budget


@dataclass(frozen=True)
class AgentSpec:
    name: str
    phase: str
    responsibility: str
    reads: tuple[str, ...]
    writes: str
    prompts: tuple[str, ...]
    steps: tuple[tuple[str, ToolStep], ...] = ()  # step name -> the tools it may call (empty: no tools)
    loop_cap: str = ""

    @property
    def tools(self) -> tuple[str, ...]:
        return tuple(sorted({t for _, s in self.steps for t in s.tools}))


REGISTRY: dict[str, AgentSpec] = {
    "RequirementsAgent": AgentSpec(
        name="RequirementsAgent",
        phase="P1, P7",
        responsibility="Description → requirements with acceptance criteria; asks clarifying questions instead of "
                       "guessing; assesses a requirement change into a change set (ADR 0016)",
        reads=("description", "clarifications", "previous draft", "developer feedback", "requirements (assess)"),
        writes="ModelPatch (REQ, AC, CLR, BR, TRM) + questions; ChangeSet",
        prompts=("requirements.clarify", "requirements.draft", "requirements.revise", "requirements.check",
                 "requirements.assess"),
        steps=(("assess", ToolStep(("search_model", "read_element", "query_trace", "what_if", "tickets"))),),
        loop_cap="≤ 4 question rounds; assess: tool rounds ≤ 8",
    ),
    "DesignAgent": AgentSpec(
        name="DesignAgent",
        phase="P2, P3",
        responsibility="Requirements → the design views (use cases, domain, classes, sequences, states, deployment) "
                       "view by view; revises a view as a delta; assesses which other views a design change needs",
        reads=("approved requirements", "earlier views", "the view's current PlantUML (revise)", "consistency findings"),
        writes="ModelPatch per view (IDs kept by reconcile); ViewRequests (assess)",
        prompts=("design.use_cases", "design.domain", "design.classes", "design.sequences", "design.states",
                 "design.deployment", "design.check", "design.assess"),
        steps=(("assess", ToolStep(("read_view", "read_element", "query_trace", "what_if", "run_checks", "tickets"))),),
        loop_cap="sequences in parallel per use case; assess: tool rounds ≤ 8",
    ),
    "DesignCritic": AgentSpec(
        name="DesignCritic",
        phase="P3",
        responsibility="Reviews the approved design before code exists: missing elements, unclear responsibilities, "
                       "uncovered requirements, inconsistencies between views, misleading names; only proposes "
                       "(ADR 0020)",
        reads=("approved requirements", "all design views (PlantUML with IDs)", "open consistency findings"),
        writes="findings (kind, view, element and requirement IDs, why, suggestion) — never the model",
        prompts=("design.critique",),
        steps=(("critique", ToolStep(("read_view", "read_element", "search_model", "query_trace", "run_checks",
                                      "what_if"))),),
        loop_cap="one critique per P3 round; tool rounds ≤ 8",
    ),
    "CodeAgent": AgentSpec(
        name="CodeAgent",
        phase="P4",
        responsibility="Method bodies for the skeleton the adapter generated from the design, one class per call, "
                       "plus the entry point",
        reads=("one design class with its operations, associations and requirements", "skeleton", "developer feedback"),
        writes="method bodies (never signatures: those come from the design)",
        prompts=("code.class", "code.entrypoint"),
        loop_cap="one call per class, in parallel",
    ),
    "TestAgent": AgentSpec(
        name="TestAgent",
        phase="P5, P7",
        responsibility="Tests per requirement from its acceptance criteria, business rules and the design: unit "
                       "tests per operation, scenario tests per sequence path, system tests per use case (never "
                       "from the code); the regression test that reproduces a bug",
        reads=("one requirement with its planned cases", "the design interface (signatures only)",
               "the web app's routes (system cases)", "bug evidence"),
        writes="TestCase elements + test files",
        prompts=("test.cases", "test.unit", "test.scenario", "test.system", "test.regression", "test.fix"),
        loop_cap="one call per requirement and case kind, at most 8 cases each, in parallel",
    ),
    "FailureAnalyst": AgentSpec(
        name="FailureAnalyst",
        phase="P6, P7",
        responsibility="Why did the generated app fail, and which ONE file must change how; only proposes (ADR 0015)",
        reads=("failure output", "traceback frames mapped to code symbols and design elements", "code around them",
               "class design and requirements"),
        writes="FailureAnalysis (classification, explanation, file, fix) — never code",
        prompts=("failure.analyse",),
        steps=(("analyse", ToolStep(("locate_symbol", "read_element", "test_results", "run_output", "history",
                                     "query_trace"))),),
        loop_cap="P7 bug fixes without a RepairAgent; tool rounds ≤ 8",
    ),
    "ChangeAnalyst": AgentSpec(
        name="ChangeAnalyst",
        phase="P1–P7",
        responsibility="Where does a change the developer asks for in their own words start: requirements, design, "
                       "code, or a bug to reproduce — and at which element; what else it affects is found by the impact "
                       "analysis (ADR 0030)",
        reads=("the request", "requirement names", "diagram keys", "code file list", "the whole model (tools)"),
        writes="ChangeAnalysis (level, target, reason) — never the model",
        prompts=("change.analyse",),
        steps=(("analyse", ToolStep(("search_model", "read_element", "read_view", "query_trace", "what_if",
                                     "locate_symbol"))),),
        loop_cap="one analysis per request; tool rounds ≤ 8",
    ),
    "RepairAgent": AgentSpec(
        name="RepairAgent",
        phase="P5, P6, P7",
        responsibility="Makes the failing tests pass the way a developer at a terminal would: reads the failing tests, "
                       "the error and every app file, changes code or tests, runs the tests itself, and repeats; sets a "
                       "test that asserts more than its criterion aside as a proposal; reports what it cannot fix "
                       "(a contradiction in the design, an unclear requirement) (ADR 0028)",
        reads=("the failures with their messages", "requirements with acceptance criteria", "design interfaces",
               "any file of 03-code, 04-tests, 05-deploy (tool)", "earlier repair rounds"),
        writes="files in 03-code/ and 04-tests/ (reviewed at the gate); set-aside proposals; RepairReport",
        prompts=("repair.session",),
        steps=(("repair", ToolStep(("list_files", "read_file", "write_file", "run_tests", "set_aside_test",
                                    "read_element", "locate_symbol", "query_trace"),
                                   max_rounds=150, usd_budget=5.0, timeout=1800.0)),),
        loop_cap="one session per repair round: ≤ $5, 30 min, 150 tool rounds as a safety net; rounds as in ADR 0026",
    ),
}


def tool_step(agent: str, step: str) -> ToolStep | None:
    return dict(REGISTRY[agent].steps).get(step)


def toolbox(agent: str, step: str, ctx: ToolContext | None, backend: str | None = None) -> tuple[Toolbox | None, int]:
    """The tools one agent step may call and its round cap, or (None, 0) for a step without tools.

    The box reaches the tools over MCP (ADR 0019): it starts an env-tools server with exactly these tools when
    the tool loop first needs them. `ENV_TOOLS=inprocess` calls the same functions directly instead."""
    spec = tool_step(agent, step)
    if spec is None or ctx is None:
        return None, 0
    return Toolbox(ctx, spec.tools, backend=backend or os.environ.get("ENV_TOOLS", "mcp")), spec.max_rounds
