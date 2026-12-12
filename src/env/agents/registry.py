"""AgentSpec registry: the single description of every agent (ADR 0008, ADR 0035).

The architecture docs and the C4 slide are generated from this table, so it must stay truthful. Every agent works
the same way: ONE call that gets its whole context in the prompt (least privilege by slice: an agent sees only what
its job needs, NFR-01/NFR-02), and code checks the answer. No agent calls tools; the read-only env-tools are served
to outside clients by `env mcp` (ADR 0019).
"""

# implements: NFR-01, NFR-02

from dataclasses import dataclass


@dataclass(frozen=True)
class AgentSpec:
    name: str
    phase: str
    responsibility: str
    reads: tuple[str, ...]
    writes: str
    prompts: tuple[str, ...]
    loop_cap: str = ""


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
        loop_cap="≤ 3 question rounds, every open question in each; one call per draft, revision or change set",
    ),
    "DesignAgent": AgentSpec(
        name="DesignAgent",
        phase="P2, P3, P7",
        responsibility="Requirements → the whole design (use cases, domain, classes, one main sequence, states, "
                       "deployment) in one call; every change to it (a review comment, P3 findings, a ticket, "
                       "consistency findings) is the whole design again, IDs kept by name; says whose fault each "
                       "finding is (design, requirement, check)",
        reads=("approved requirements and rules", "the current design as PlantUML", "the change request or findings"),
        writes="ModelPatch per view (IDs kept by reconcile); verdicts on findings",
        prompts=("design.all",),
        loop_cap="one call, then up to 3 fix calls while consistency findings are open; what is left informs",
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
        loop_cap="up to 3 review rounds; the findings that matter for the app are applied, then reviewed again",
    ),
    "CodeAgent": AgentSpec(
        name="CodeAgent",
        phase="P4, P7",
        responsibility="The whole app in one call — every designed class (merged into its skeleton, so names, "
                       "signatures and trace comments come from the design) and the entry point; every change to "
                       "the app (a ticket, a review comment, a changed design) in one call with the current files",
        reads=("requirements with criteria and rules", "use cases", "main sequence", "deployment", "interfaces",
               "skeletons of the designed files", "the current files (a change)"),
        writes="files in 03-code/ (designed modules merged into the skeleton, glue in allowed paths)",
        prompts=("code.all",),
        loop_cap="one call, then up to 3 fix calls while the checks (design names, routes, templates) find something",
    ),
    "TestAgent": AgentSpec(
        name="TestAgent",
        phase="P5, P7",
        responsibility="Every test in one call: one per acceptance criterion and one through the web app per "
                       "requirement (never from the code); a code ticket's request test; the regression test that "
                       "reproduces a bug; tests that catch surviving seeded faults (ADR 0037)",
        reads=("planned cases of every requirement", "business rules", "the design interface (signatures only)",
               "the web app's routes", "bug evidence"),
        writes="TestCase elements + test files",
        prompts=("test.all", "test.regression", "test.kill"),
        loop_cap="one call for all tests; up to 3 rounds for surviving seeded faults in the build and each ticket; a wrong request test is written once more",
    ),
    "ChangeAnalyst": AgentSpec(
        name="ChangeAnalyst",
        phase="P1–P7",
        responsibility="Where does a change the developer asks for in their own words start: requirements, design, "
                       "code, or a bug to reproduce — and at which element; what else it affects is found by the impact "
                       "analysis (ADR 0030)",
        reads=("the request", "requirements with criteria", "diagram keys", "code file list"),
        writes="ChangeAnalysis (level, target, reason) — never the model",
        prompts=("change.analyse",),
        loop_cap="one call per request",
    ),
    "RepairAgent": AgentSpec(
        name="RepairAgent",
        phase="P5, P6, P7",
        responsibility="Makes failing tests pass in one call that sees every failure, the whole code and the whole "
                       "tests: decides who is wrong (code, test, or a test beyond its criterion) and returns the "
                       "changed files whole; sets a test that asserts more than its criterion aside as a proposal; "
                       "reports what it cannot fix (a contradiction in the design, an unclear requirement)",
        reads=("the failures with their messages", "requirements with acceptance criteria", "design interfaces",
               "every file of 03-code and 04-tests", "earlier repair rounds"),
        writes="files in 03-code/ and 04-tests/ (checked writes, reviewed at the gate); set-aside proposals",
        prompts=("repair.oneshot", "repair.followup"),
        loop_cap="one call per round, up to 3 rounds, ended early only when green; a round that made it worse is put back and the next goes on; then the developer decides",
    ),
}
