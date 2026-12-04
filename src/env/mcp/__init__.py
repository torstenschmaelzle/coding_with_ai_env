"""MCP server `env-tools` (ADR 0008, ADR 0019): serves env/tools over the Model Context Protocol.

Our agents reach their tools through it (the Toolbox starts one server per agent step, with only that step's
tools); any MCP client such as Claude Code can use the same server for a project (`env mcp --project <path>`).
"""
