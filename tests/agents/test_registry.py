"""The registry is the single source of who may call which tool (ADR 0018, NFR-01/02)."""

import pytest

from env.agents.registry import DEFAULT_MAX_ROUNDS, REGISTRY, tool_step, toolbox
from env.tools import TOOLS, ToolContext


@pytest.mark.req("NFR-01")
def test_every_agent_of_the_environment_is_registered():
    from env.agents.code import CodeAgent
    from env.agents.critic import DesignCritic
    from env.agents.design import DesignAgent
    from env.agents.failure import FailureAnalyst
    from env.agents.change import ChangeAnalyst
    from env.agents.repair import RepairAgent
    from env.agents.requirements import RequirementsAgent
    from env.agents.test import TestAgent
    assert {a.name for a in (ChangeAnalyst, CodeAgent, DesignAgent, DesignCritic, FailureAnalyst, RepairAgent,
                             RequirementsAgent, TestAgent)} == set(REGISTRY)


@pytest.mark.req("NFR-02")
def test_generation_steps_get_no_tools_and_every_granted_tool_exists():
    assert REGISTRY["CodeAgent"].tools == () and REGISTRY["TestAgent"].tools == ()
    for spec in REGISTRY.values():
        assert set(spec.tools) <= set(TOOLS), spec.name
        for _, step in spec.steps:
            writes = {t for t in step.tools if TOOLS[t].writes}
            if spec.name == "RepairAgent":  # the one step that works like a developer at a terminal (ADR 0028)
                assert writes == {"write_file", "set_aside_test"} and step.max_rounds <= 150 and step.timeout
                assert step.usd_budget and step.usd_budget <= 5.0, "a session is bounded in dollars"
            else:
                assert not writes, f"{spec.name} may not change the project"
                assert 0 < step.max_rounds <= DEFAULT_MAX_ROUNDS


@pytest.mark.req("NFR-02")
def test_no_step_gets_a_tool_it_was_not_granted(tmp_path):
    box, rounds = toolbox("FailureAnalyst", "analyse", ToolContext(tmp_path))
    assert set(box.allowed) == set(tool_step("FailureAnalyst", "analyse").tools) and rounds == DEFAULT_MAX_ROUNDS
    assert "what_if" not in box.allowed
    assert toolbox("CodeAgent", "generate", ToolContext(tmp_path)) == (None, 0)
    assert toolbox("FailureAnalyst", "analyse", None) == (None, 0), "no project: no tools"
