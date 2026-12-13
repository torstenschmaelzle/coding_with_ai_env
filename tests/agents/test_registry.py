"""The agent registry (ADR 0008, ADR 0035): every agent of the environment, one call each, its prompts exist."""

import pytest

from env.agents.prompts import load_prompt
from env.agents.registry import REGISTRY


@pytest.mark.req("NFR-01", "NFR-02")
def test_every_agent_of_the_environment_is_registered_with_prompts_that_exist():
    assert set(REGISTRY) == {"RequirementsAgent", "DesignAgent", "DesignCritic", "CodeAgent", "TestAgent",
                             "ChangeAnalyst", "RepairAgent"}
    for spec in REGISTRY.values():
        assert spec.responsibility and spec.reads and spec.writes and spec.loop_cap, spec.name
        for name in spec.prompts:
            assert load_prompt(name).name == name
