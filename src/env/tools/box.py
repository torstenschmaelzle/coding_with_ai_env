"""Toolbox: the tools ONE agent step may call, with the stuck detection of the tool loop (ADR 0018)."""

# implements: NFR-01, NFR-02

import json

from .catalog import TOOLS, ToolContext


class Toolbox:
    def __init__(self, ctx: ToolContext, allowed: tuple[str, ...]):
        unknown = [t for t in allowed if t not in TOOLS]
        if unknown:
            raise ValueError(f"unknown tool(s): {', '.join(unknown)}")
        self.ctx, self.allowed = ctx, tuple(allowed)
        self.calls: list[str] = []  # "name(args)" in call order, for the event log and the report
        self._seen: dict[str, int] = {}

    def specs(self) -> list[dict]:
        return [TOOLS[n].openai() for n in self.allowed]

    @property
    def stuck(self) -> bool:
        """The same call a third time: the model is going in circles, end the loop."""
        return any(n >= 3 for n in self._seen.values())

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
        result = TOOLS[name].run(self.ctx, args)
        if self._seen[sig] > 1:  # the project did not change during this call: say so instead of looping silently
            return f"You already called {sig} in this task; the answer is unchanged. Use it and move on.\n{result}"
        return result
