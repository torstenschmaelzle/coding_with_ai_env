"""Toolbox: the tools ONE agent step may call, and how the call reaches them (ADR 0018, ADR 0019).

Backends:
- `mcp` (default for agent steps): the box starts an env-tools MCP server process that serves only the granted
  tools for this project, and sends every call over MCP. The server runs without the API key in its environment.
- `inprocess`: the same functions called directly — for tests and as a fallback (`ENV_TOOLS=inprocess`).

The permission check, the repeated-call notice and the stuck detection happen here, in front of either backend.
"""

# implements: NFR-01, NFR-02

import asyncio
import json
import os
import sys
import tempfile
import threading
from pathlib import Path

from .catalog import TOOLS, ToolContext

START_TIMEOUT = 30.0  # seconds to start the server and finish the MCP handshake
CALL_TIMEOUT = 60.0


class Toolbox:
    def __init__(self, ctx: ToolContext, allowed: tuple[str, ...], backend: str = "inprocess"):
        unknown = [t for t in allowed if t not in TOOLS]
        if unknown:
            raise ValueError(f"unknown tool(s): {', '.join(unknown)}")
        if backend not in ("inprocess", "mcp"):
            raise ValueError(f"unknown tool backend {backend!r}")
        self.ctx, self.allowed, self.backend = ctx, tuple(allowed), backend
        self.calls: list[str] = []  # "name(args)" in call order, for the event log and the report
        self._seen: dict[str, int] = {}
        self._conn: _MCPConnection | None = None
        self.fallback = ""  # why the MCP server is not used (it did not start), else empty

    # ------------------------------------------------------------ what the tool loop uses
    def specs(self) -> list[dict]:
        if self.backend == "mcp" and self._connection() is None:
            self.backend = "inprocess"  # the server did not start: the same functions, called directly
        if self.backend == "inprocess":
            return [TOOLS[n].openai() for n in self.allowed]
        listed = self._connection().list_tools()
        if [t["function"]["name"] for t in listed] != list(self.allowed):
            raise RuntimeError(f"env-tools server serves {[t['function']['name'] for t in listed]}, "
                               f"expected {list(self.allowed)}")
        return listed

    @property
    def stuck(self) -> bool:
        """The same call a third time: the model is going in circles, end the loop. A step that changes files
        (the RepairAgent) re-reads more: it gets five (live run 2026-12-05: stopped right after its diagnosis,
        before the fix, for reading one test file a third time)."""
        limit = 5 if any(TOOLS[n].writes for n in self.allowed) else 3
        return any(n >= limit for n in self._seen.values())

    def run(self, name: str, arguments: str) -> str:
        try:
            args = json.loads(arguments or "{}")
        except json.JSONDecodeError:
            args = None
        sig = f"{name}({json.dumps(args, sort_keys=True, ensure_ascii=False) if args is not None else arguments})"
        self.calls.append(sig)
        self._seen[sig] = self._seen.get(sig, 0) + 1
        if name not in self.allowed:
            return f"tool {name!r} is not available to you; available: {', '.join(self.allowed)}"
        if not isinstance(args, dict):
            return f"invalid arguments for {name}: expected a JSON object"
        if self.backend == "mcp" and self._connection() is None:
            self.backend = "inprocess"
        result = TOOLS[name].run(self.ctx, args) if self.backend == "inprocess" else self._connection().call(name, args)
        if TOOLS[name].writes:  # the project changed: the same read or test run may now answer differently
            self._seen = {}
            return result
        if self._seen[sig] > 1:  # the project did not change during this call: say so instead of looping silently
            return f"You already called {sig} in this task; the answer is unchanged. Use it and move on.\n{result}"
        return result

    def close(self) -> None:
        """Stop the server (if one runs). The box can be used again: it starts a new one lazily."""
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    # ------------------------------------------------------------ MCP backend
    def _connection(self) -> "_MCPConnection | None":
        """The server connection, started on first use. If the server does not start, None: the step goes on with
        the same tools in-process instead of failing the whole run (live run 2026-12-05: a server that could not
        import the new tools stopped the run). `fallback` says why, for the log."""
        if self._conn is None and not self.fallback:
            try:
                self._conn = _MCPConnection(self.ctx, self.allowed)
            except RuntimeError as e:
                self.fallback = f"{e} — the tools run in-process instead"
        return self._conn


class _MCPConnection:
    """One env-tools server process and its MCP client session, driven from synchronous code.

    The MCP SDK is asynchronous and its stdio client must be opened and closed in the same task, so one coroutine
    owns the whole session on a private event loop in a background thread; calls are handed to that loop.
    """

    def __init__(self, ctx: ToolContext, allowed: tuple[str, ...]):
        self._outputs = None
        args = ["-m", "env.mcp", "--project", str(ctx.project_root), "--tools", ",".join(allowed)]
        if ctx.run_output:
            fd, path = tempfile.mkstemp(prefix="env-tools-", suffix=".json")
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(ctx.run_output, f)
            self._outputs = Path(path)
            args += ["--run-output", path]
        self._args = args
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._loop.run_forever, name="env-tools-mcp", daemon=True)
        self._thread.start()
        self._ready, self._closing, self._error = threading.Event(), None, None
        self._session = None
        self._main = asyncio.run_coroutine_threadsafe(self._run(), self._loop)
        if not self._ready.wait(START_TIMEOUT) or self._error:
            self.close()
            raise RuntimeError(f"env-tools MCP server did not start: {self._error or 'timeout'}")

    def server_env(self) -> dict[str, str]:
        """HOME, LOGNAME, PATH, SHELL, TERM, USER — never the API key — plus PYTHONPATH pointing at the code that
        starts the server, so it serves the same tools (a checkout run with PYTHONPATH imported another copy)."""
        from mcp.client.stdio import get_default_environment
        import env
        src = str(Path(env.__file__).resolve().parent.parent)
        return {**get_default_environment(), "PYTHONPATH": src}

    async def _run(self) -> None:
        from mcp import ClientSession
        from mcp.client.stdio import StdioServerParameters, stdio_client
        self._closing = asyncio.Event()
        params = StdioServerParameters(command=sys.executable, args=self._args, env=self.server_env())
        try:
            async with stdio_client(params, errlog=_devnull()) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    self._session = session
                    self._ready.set()
                    await self._closing.wait()
        except Exception as e:  # start failures surface in __init__; later ones in the next call
            self._error = f"{type(e).__name__}: {e}"
            self._ready.set()

    def _submit(self, coro, timeout: float):
        return asyncio.run_coroutine_threadsafe(coro, self._loop).result(timeout)

    def list_tools(self) -> list[dict]:
        result = self._submit(self._session.list_tools(), CALL_TIMEOUT)
        return [{"type": "function", "function": {"name": t.name, "description": t.description or "",
                                                  "parameters": t.inputSchema}} for t in result.tools]

    def call(self, name: str, args: dict) -> str:
        if self._error or self._session is None:
            return f"{name} failed: the env-tools server is not running ({self._error or 'closed'})"
        try:
            result = self._submit(self._session.call_tool(name, args), CALL_TIMEOUT)
        except Exception as e:
            return f"{name} failed over MCP: {type(e).__name__}: {e}"[:500]
        text = "\n".join(c.text for c in result.content if getattr(c, "type", "") == "text")
        return f"{name} failed: {text}" if result.isError else text

    def close(self) -> None:
        if self._closing is not None:
            self._loop.call_soon_threadsafe(self._closing.set)
        try:
            self._main.result(10)
        except Exception:
            pass
        self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join(5)
        if self._outputs is not None:
            self._outputs.unlink(missing_ok=True)


def _devnull():
    return open(os.devnull, "w")  # the server's stderr (startup noise) must not end up in the run's log
