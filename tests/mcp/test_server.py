"""`env mcp` (ADR 0019): the read-only env-tools served to an outside client, e.g. Claude Code."""

import anyio
import pytest

from env.mcp.server import build_server
from env.tools import TOOLS, ToolContext


@pytest.mark.req("NFR-01", "NFR-02")
def test_the_server_serves_exactly_the_tools_it_was_started_with(tmp_path):
    from mcp import types
    server = build_server(ToolContext(tmp_path), ("read_element",))
    listed = anyio.run(server.request_handlers[types.ListToolsRequest], types.ListToolsRequest(method="tools/list"))
    assert [t.name for t in listed.root.tools] == ["read_element"]
    with pytest.raises(ValueError):
        build_server(ToolContext(tmp_path), ("no_such_tool",))
    assert "write_file" not in TOOLS, "the served tools only read"
