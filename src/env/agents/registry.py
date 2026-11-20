"""AgentSpec registry: the single description of every agent (ADR 0008).

The architecture docs and the C4 slide are generated from this table, so it must stay truthful:
an agent may only read the slices and call the tools listed here (least privilege, NFR-01/NFR-02).
"""

# implements: NFR-01

from dataclasses import dataclass


@dataclass(frozen=True)
class AgentSpec:
    name: str
    phase: str
    responsibility: str
    reads: tuple[str, ...]
    writes: str
    prompts: tuple[str, ...]
    tools: tuple[str, ...] = ()
    loop_cap: str = ""


REGISTRY: dict[str, AgentSpec] = {
    "RequirementsAgent": AgentSpec(
        name="RequirementsAgent",
        phase="P1",
        responsibility="Description → requirements with acceptance criteria; asks clarifying questions instead of guessing",
        reads=("description", "clarifications", "previous draft", "developer feedback"),
        writes="ModelPatch (REQ, AC, CLR, BR, TRM) + questions",
        prompts=("requirements.clarify", "requirements.draft", "requirements.revise", "requirements.check",
                 "requirements.assess"),
        tools=(),  # read_element via MCP arrives with the MCP server (W2)
        loop_cap="≤ 2 question rounds",
    ),
    "FailureAnalyst": AgentSpec(
        name="FailureAnalyst",
        phase="P6, P7",
        responsibility="Why did the generated app fail, and which ONE file must change how; only proposes (ADR 0015)",
        reads=("failure output", "traceback frames mapped to code symbols and design elements", "code around them",
               "class design and requirements"),
        writes="FailureAnalysis (classification, explanation, file, fix) — never code",
        prompts=("failure.analyse",),
        loop_cap="≤ 2 repair rounds per deployment, then the developer decides",
    ),
}
