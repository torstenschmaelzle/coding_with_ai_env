"""LanguageAdapter: everything language-specific behind one interface (ADR 0003, ADR 0007).

The core (orchestrator, agents, drift detection) never imports a concrete adapter. A code structure is
extracted into language-neutral records so the design model and the code can be compared directly.
"""

# implements: ENV-32

from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from env.artefacts.model import ProjectModel


@dataclass
class CodeSymbol:
    """One class, method or attribute found in the code, with the design ID its `# trace:` comment names."""
    qualname: str  # "Booking", "Booking.cancel", "Booking.status"
    kind: str  # class | method | attribute | function
    file: str  # relative to the code root
    line: int
    end_line: int
    trace_id: str | None = None
    params: list[str] = field(default_factory=list)
    implemented: bool = True  # False while the body only raises NotImplementedError


@dataclass
class CodeStructure:
    symbols: list[CodeSymbol] = field(default_factory=list)
    unparsable: list[str] = field(default_factory=list)  # files with syntax errors

    def by_trace(self) -> dict[str, CodeSymbol]:
        return {s.trace_id: s for s in self.symbols if s.trace_id}


@dataclass
class CheckResult:
    ok: bool
    output: str


@dataclass(frozen=True)
class PlatformConflict:
    """Something a description asks for that the adapter's platform cannot build (P1 asks about it first)."""
    found: str  # the words in the description, e.g. "localStorage"
    asked: str  # what kind of thing that is, e.g. "browser localStorage"
    instead: str  # the platform equivalent that is built instead


class LanguageAdapter(Protocol):
    language: str
    platform: str  # what this adapter can build — the only platform knowledge P1 gets (ADR 0003)

    def platform_conflicts(self, text: str) -> list[PlatformConflict]:
        """What `text` asks for that the platform cannot build (deterministic, no LLM)."""

    def scaffold(self, model: ProjectModel) -> dict[str, str]:
        """Path (relative to the code root) → file content, generated deterministically from the design."""

    def extract_structure(self, root: Path) -> CodeStructure: ...

    def replace_body(self, source: str, qualname: str, body: str) -> str:
        """Return `source` with the body of function/method `qualname` replaced (signature untouched)."""

    def check(self, root: Path) -> CheckResult:
        """Compile and import every module (no tests)."""
