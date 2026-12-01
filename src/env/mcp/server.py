"""The env-tools MCP server: one project, a fixed set of tools, read-only, over stdio (ADR 0019).

The tool list is fixed when the server starts: a server started for an agent step serves exactly the tools the
registry grants that step, so a tool outside the grant does not exist for the agent at all — not even if the
client-side check had a bug. The server reads the project; it never writes.
"""

# implements: NFR-01, NFR-02

import json
from pathlib import Path

import anyio
from mcp import types
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server

from env.tools import TOOLS, ToolContext

NAME = "env-tools"


def build_server(ctx: ToolContext, allowed: tuple[str, ...]) -> Server:
    unknown = [t for t in allowed if t not in TOOLS]
    if unknown:
        raise ValueError(f"unknown tool(s): {', '.join(unknown)}")
    server = Server(NAME, instructions=f"Read-only lookups by stable ID in the project {ctx.project_root.name}.")

    @server.list_tools()
    async def list_tools() -> list[types.Tool]:
        return [types.Tool(name=n, description=TOOLS[n].description,
                           inputSchema=TOOLS[n].openai()["function"]["parameters"]) for n in allowed]

    # validate_input=False: our tools answer bad arguments with a readable text the model can act on
    @server.call_tool(validate_input=False)
    async def call_tool(name: str, arguments: dict | None) -> list[types.TextContent]:
        if name not in allowed:
            text = f"tool {name!r} is not served to this step; served: {', '.join(allowed)}"
        else:  # tools are synchronous (model, git, files): keep the server's event loop free
            text = await anyio.to_thread.run_sync(TOOLS[name].run, ctx, arguments or {})
        return [types.TextContent(type="text", text=text)]

    return server


async def serve(ctx: ToolContext, allowed: tuple[str, ...]) -> None:
    server = build_server(ctx, allowed)
    async with stdio_server() as (read, write):
        await server.run(read, write, server.create_initialization_options())


def main(project: str, tools: str = "", run_output: str = "") -> None:
    """`env mcp`: serve a project's tools over stdio. `tools` is a comma list (default: all); `run_output` a JSON
    file with the last run output ({"p6": …, "tests": …}) the orchestrator hands over."""
    root = Path(project).resolve()
    if not (root / "model" / "model.json").exists():
        raise SystemExit(f"env mcp: {root} is not a project folder (no model/model.json)")
    outputs = json.loads(Path(run_output).read_text(encoding="utf-8")) if run_output else {}
    allowed = tuple(t for t in tools.split(",") if t) or tuple(TOOLS)
    anyio.run(serve, ToolContext(root, run_output=outputs), allowed)
