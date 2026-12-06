"""env-tools (ADR 0018, ADR 0019): read-only lookups over a project, served to an outside client (e.g. Claude Code)
by `env mcp`. Every tool is a thin wrapper over a function the environment already has (model, trace graph, impact
analysis, consistency pass, drift, last test and run output, gate commits); tools address the project by stable ID
and never write. The pipeline's own agents get their context in the prompt instead (ADR 0035).
"""

# implements: NFR-01, NFR-02, ENV-06

from .catalog import TOOLS, ToolContext, ToolSpec

__all__ = ["TOOLS", "ToolContext", "ToolSpec"]
