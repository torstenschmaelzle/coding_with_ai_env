"""env-tools (ADR 0018, implements ADR 0008): read-only lookups an agent may call while it works.

Every tool is a thin wrapper over a function the environment already has (model, trace graph, impact analysis,
consistency pass, drift, last test and run output, gate commits). Tools address the project by stable ID, never by
browsing files, and never write: proposals still reach the model only through a gate. Which agent may call which
tool, and for how many rounds, is decided in `env.agents.registry`.
"""

# implements: NFR-01, NFR-02, ENV-06

from .catalog import TOOLS, ToolContext, ToolSpec
from .box import Toolbox

__all__ = ["TOOLS", "ToolContext", "ToolSpec", "Toolbox"]
