"""`python -m env.mcp --project <path> [--tools a,b] [--run-output file.json]` — how the Toolbox starts the server
(the same interpreter, so it works without the `env` script on PATH)."""

import argparse

from .server import main

if __name__ == "__main__":
    p = argparse.ArgumentParser(prog="env mcp", description="Serve a project's env-tools over MCP (stdio).")
    p.add_argument("--project", required=True)
    p.add_argument("--tools", default="", help="comma-separated tool names (default: all)")
    p.add_argument("--run-output", default="", help="JSON file with the last run output")
    a = p.parse_args()
    main(a.project, a.tools, a.run_output)
