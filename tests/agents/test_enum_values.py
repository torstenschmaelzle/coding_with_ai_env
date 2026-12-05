"""Enums carry the values users and requirements write ("Food"), accept every spelling, and the CodeAgent sees their
member names (live runs 2026-12-03 / 2026-12-05: "Unknown category" for "Food"; `EntryStatus.Eingetragen`)."""

from types import SimpleNamespace

import pytest

from env.adapters.python import PythonAdapter, enum_member


@pytest.mark.req("ENV-31")
def test_a_generated_enum_keeps_the_display_value_and_parses_any_spelling():
    src = PythonAdapter()._enum("ENM-001", SimpleNamespace(name="Category", literals=["Food", "In progress"]))
    ns: dict = {}
    exec(src, ns)
    c = ns["Category"]
    assert c.FOOD.value == "Food" and c.IN_PROGRESS.value == "In progress"
    assert c("food") is c("FOOD") is c("Food") is c.FOOD and c("in_progress") is c.IN_PROGRESS
    with pytest.raises(ValueError):
        c("Drinks")


@pytest.mark.req("ENV-31")
def test_the_code_agent_sees_member_names_and_values(tmp_path):
    from env.agents.code import interfaces
    from env.artefacts.model import Enumeration
    from env.artefacts.store import ArtefactStore
    ArtefactStore(tmp_path / "p").init("Demo")
    model = ArtefactStore(tmp_path / "p").load()
    model.enums["ENM-001"] = Enumeration(id="ENM-001", name="Entry status", literals=["Eingetragen", "In progress"])
    text = interfaces(model, PythonAdapter())
    assert 'EINGETRAGEN = "Eingetragen"' in text and 'IN_PROGRESS = "In progress"' in text
