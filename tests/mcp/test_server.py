"""env-tools over MCP (ADR 0019): the agents reach their tools through a real MCP server process that serves
only the tools their step was granted, read-only, without the API key in its environment."""

import json
from pathlib import Path

import pytest

from env.tools import TOOLS, ToolContext, Toolbox
from tests.tools.test_catalog import project  # noqa: F401  (module fixture: one deployed project)


@pytest.fixture
def mcp_box(project):
    ctx, _ = project
    box = Toolbox(ToolContext(ctx.project_root, run_output={"p6": "smoke log: app answered 200"}),
                  ("read_element", "run_output", "query_trace"), backend="mcp")
    yield box
    box.close()


@pytest.mark.req("NFR-01", "NFR-02")
def test_the_server_lists_exactly_the_granted_tools_with_the_same_schemas(mcp_box):
    specs = mcp_box.specs()
    assert [s["function"]["name"] for s in specs] == ["read_element", "run_output", "query_trace"]
    assert specs == [TOOLS[n].openai() for n in mcp_box.allowed], "same schemas: cache keys stay stable"


@pytest.mark.req("NFR-01", "ENV-06")
def test_a_call_over_mcp_returns_what_the_tool_returns_in_process(mcp_box, project):
    ctx, model = project
    rid = next(iter(model.requirements))
    over_mcp = mcp_box.run("read_element", json.dumps({"id": rid}))
    assert over_mcp == TOOLS["read_element"].run(ctx, {"id": rid})
    assert "smoke log" in mcp_box.run("run_output", json.dumps({"which": "p6"})), "run output reaches the server"


@pytest.mark.req("NFR-02")
def test_a_tool_outside_the_grant_is_refused_by_the_client_and_by_the_server(mcp_box):
    assert "not available to you" in mcp_box.run("what_if", json.dumps({"ids": ["REQ-001"]}))
    assert mcp_box._conn is None, "refused before any server was started"
    mcp_box.specs()
    assert "not served" in mcp_box._conn.call("what_if", {"ids": ["REQ-001"]}), "the server itself refuses it"


@pytest.mark.req("ENV-05")
def test_bad_arguments_come_back_as_text_over_mcp(mcp_box):
    assert "invalid arguments" in mcp_box.run("read_element", json.dumps({}))


@pytest.mark.req("NFR-02")
def test_the_server_process_does_not_get_the_api_key(project, monkeypatch):
    ctx, _ = project
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-must-not-leak")
    box = Toolbox(ctx, ("run_output",), backend="mcp")
    try:
        box.specs()
        env = box._conn.server_env()
        assert "OPENROUTER_API_KEY" not in env and "sk-or-must-not-leak" not in json.dumps(env)
    finally:
        box.close()


@pytest.mark.req("NFR-01")
def test_close_stops_the_server_and_a_closed_box_can_start_again(project):
    ctx, model = project
    box = Toolbox(ctx, ("read_element",), backend="mcp")
    rid = next(iter(model.requirements))
    assert rid in box.run("read_element", json.dumps({"id": rid}))
    box.close()
    assert box._conn is None
    assert rid in box.run("read_element", json.dumps({"id": rid})), "lazily started again"
    box.close()


@pytest.mark.req("NFR-01")
def test_the_registry_gives_agent_steps_an_mcp_toolbox_by_default(tmp_path, monkeypatch):
    from env.agents.registry import toolbox
    monkeypatch.delenv("ENV_TOOLS", raising=False)
    box, _ = toolbox("FailureAnalyst", "analyse", ToolContext(tmp_path))
    assert box.backend == "mcp" and box._conn is None, "started lazily, only when the loop needs it"
    monkeypatch.setenv("ENV_TOOLS", "inprocess")
    assert toolbox("FailureAnalyst", "analyse", ToolContext(tmp_path))[0].backend == "inprocess"


@pytest.mark.req("NFR-02", "NFR-06")
def test_the_server_runs_the_same_code_and_a_server_that_fails_falls_back_in_process(tmp_path, monkeypatch):
    """Live run 2026-12-05: the server imported another copy of the code (PYTHONPATH dropped with the key) that did
    not know the RepairAgent's tools, and the failed start stopped the whole run."""
    import env
    import env.tools.box as boxmod
    from env.tools import ToolContext, Toolbox
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-must-not-leak")
    src = str(Path(env.__file__).resolve().parent.parent)
    conn = boxmod._MCPConnection.__new__(boxmod._MCPConnection)
    server_env = boxmod._MCPConnection.server_env(conn)
    assert server_env["PYTHONPATH"] == src and "sk-ant-must-not-leak" not in json.dumps(server_env)

    def refuse(*a, **k):
        raise RuntimeError("env-tools MCP server did not start: boom")
    monkeypatch.setattr(boxmod, "_MCPConnection", refuse)
    (tmp_path / "03-code").mkdir()
    box = Toolbox(ToolContext(tmp_path), ("list_files",), backend="mcp")
    assert [s["function"]["name"] for s in box.specs()] == ["list_files"]
    assert "no files" in box.run("list_files", '{"folder": "03-code"}')
    assert box.backend == "inprocess" and "did not start" in box.fallback
