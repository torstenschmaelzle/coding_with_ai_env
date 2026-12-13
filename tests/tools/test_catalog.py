"""The env-tools (ADR 0018): read-only lookups over the project model, the trace graph, the code and the last runs.

One deployed room-booking project (scripted LLM) serves all tests: requirements, design, code with `# trace:`
comments, generated tests with a junit report, and one git commit per approved gate.
"""

import json
from pathlib import Path

import pytest

from env.artefacts.store import ArtefactStore
from env.tools import TOOLS, ToolContext


@pytest.fixture(scope="module")
def project(tmp_path_factory):
    from tests.orchestrator.test_tickets import deployed
    tmp = tmp_path_factory.mktemp("tools")
    m, run, view, _ = deployed(tmp)
    root = Path(view.values["project_root"])
    return ToolContext(root, run_output={"p6": "smoke: app answered GET /health with 200\n" * 400}), ArtefactStore(root).load()


def call(ctx, name, **args):
    return TOOLS[name].run(ctx, args)


@pytest.mark.req("ENV-06", "NFR-01")
def test_read_element_shows_the_element_its_status_and_its_neighbours(project):
    ctx, model = project
    rid = next(iter(model.requirements))
    out = call(ctx, "read_element", id=rid)
    assert rid in out and model.requirements[rid].name in out and "status: approved" in out
    assert "depends on it:" in out  # one step of the trace graph
    assert "no element" in call(ctx, "read_element", id="REQ-999")


@pytest.mark.req("ENV-06")
def test_read_view_lists_every_element_of_one_view_with_ids(project):
    ctx, model = project
    out = call(ctx, "read_view", view="classes")
    assert all(cid in out for cid in model.classes)
    assert "unknown view" in call(ctx, "read_view", view="nonsense")


@pytest.mark.req("ENV-06")
def test_search_model_finds_ids_by_words_in_names_and_text(project):
    ctx, model = project
    cid, cls = next(iter(model.classes.items()))
    out = call(ctx, "search_model", text=cls.name.lower())
    assert cid in out
    assert "nothing matches" in call(ctx, "search_model", text="zebra unicorn")


@pytest.mark.req("ENV-06", "ENV-62")
def test_query_trace_goes_up_to_why_and_down_to_what_it_affects(project):
    ctx, model = project
    rid = next(iter(model.requirements))
    down = call(ctx, "query_trace", id=rid, direction="affects")
    assert "affects" in down and any(uc in down for uc in model.use_cases)
    uc = next(u for u in model.use_cases if u in down)
    up = call(ctx, "query_trace", id=uc, direction="why")
    assert rid in up


@pytest.mark.req("ENV-62")
def test_what_if_previews_a_change_without_changing_anything(project):
    ctx, model = project
    before = (ctx.project_root / "model" / "model.json").read_bytes()
    rid = next(iter(model.requirements))
    out = call(ctx, "what_if", ids=[rid])
    assert "affected" in out and "unchanged" in out
    assert (ctx.project_root / "model" / "model.json").read_bytes() == before


@pytest.mark.req("ENV-06", "ENV-63")
def test_locate_symbol_maps_design_to_code_and_code_back_to_design(project):
    ctx, model = project
    cid = next(c for c in model.classes if "Service" in model.classes[c].name)
    down = call(ctx, "locate_symbol", ref=cid)
    assert ".py:" in down and "class " in down  # the traced source
    path = down.split("\n")[0].split(" ")[-1].split(":")[0]
    line = int(down.split("\n")[0].split(":")[1].split("-")[0])
    up = call(ctx, "locate_symbol", ref=f"{path}:{line + 1}")
    assert cid in up


@pytest.mark.req("ENV-63")
def test_run_checks_reports_consistency_and_drift_findings(project):
    ctx, _ = project
    out = call(ctx, "run_checks")
    assert "consistency" in out and "drift" in out


@pytest.mark.req("ENV-41", "ENV-06")
def test_test_results_shows_the_tests_of_a_requirement_and_their_last_outcome(project):
    ctx, model = project
    rid = next(r for r in model.requirements if any(r in t.verifies for t in model.tests.values()))
    out = call(ctx, "test_results", requirement=rid)
    assert "TST-" in out and ("passed" in out or "failed" in out)


@pytest.mark.req("ENV-51")
def test_run_output_is_clipped_and_says_when_nothing_ran(project):
    ctx, _ = project
    out = call(ctx, "run_output", which="p6")
    assert "health" in out and len(out) <= 3200
    assert "no output" in call(ctx, "run_output", which="tests") or "passed" in call(ctx, "run_output", which="tests")


@pytest.mark.req("ENV-60", "ENV-06")
def test_history_lists_the_gate_commits_that_touched_an_element(project):
    ctx, model = project
    rid = next(iter(model.requirements))
    out = call(ctx, "history", id=rid)
    assert "Gate: P1" in out or "P1" in out


@pytest.mark.req("ENV-60")
def test_tickets_lists_tickets_or_says_there_are_none(project):
    ctx, _ = project
    assert "no tickets" in call(ctx, "tickets")


@pytest.mark.req("NFR-01", "NFR-02")
def test_no_tool_writes_and_bad_arguments_come_back_as_text(project):
    ctx, model = project
    before = (ctx.project_root / "model" / "model.json").read_bytes()
    for name, spec in TOOLS.items():
        out = spec.run(ctx, {"bogus": 1})
        assert isinstance(out, str)
    assert (ctx.project_root / "model" / "model.json").read_bytes() == before
    assert "invalid arguments" in TOOLS["read_element"].run(ctx, {})


@pytest.mark.req("NFR-01")
def test_every_tool_has_a_json_schema_for_the_model():
    for name, spec in TOOLS.items():
        schema = spec.openai()
        assert schema["function"]["name"] == name and schema["function"]["description"]
        json.dumps(schema)


@pytest.mark.req("ENV-06")
def test_locate_symbol_lists_what_a_file_contains_with_design_ids(project):
    ctx, model = project
    cid = next(c for c in model.classes if "Service" in model.classes[c].name)
    out = call(ctx, "locate_symbol", ref="app/booking_service.py")
    assert f"→ {cid}" in out and "lines" in out
    assert "no file" in call(ctx, "locate_symbol", ref="app/missing.py")


@pytest.mark.req("ENV-42", "ENV-63")
def test_locate_symbol_shows_the_code_for_a_location_and_for_a_method_name(project):
    """Live run 2026-12-03: the FailureAnalyst asked for `app/expense_service.py:118` and `load_log` again and
    again, got only line numbers, and diagnosed the bug blind ("I could not read the code") for three rounds."""
    ctx, model = project
    cid = next(c for c in model.classes if "Service" in model.classes[c].name)
    down = call(ctx, "locate_symbol", ref=cid)
    path = down.split("\n")[0].split(" ")[-1].split(":")[0]
    line = int(down.split("\n")[0].split(":")[1].split("-")[0])
    method = next(s for s in ctx.code.symbols if s.file == path and s.kind != "class" and "." in s.qualname)
    at = call(ctx, "locate_symbol", ref=f"{path}:{method.line + 1}")
    assert cid in at or method.trace_id in at, "still says which design element it is"
    assert f"def {method.qualname.split('.')[-1]}(" in at, "and now shows the code"
    named = call(ctx, "locate_symbol", ref=method.qualname.split(".")[-1])
    assert f"def {method.qualname.split('.')[-1]}(" in named
    assert line
