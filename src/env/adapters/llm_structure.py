"""The code structure of a language WITHOUT an adapter (ENV-65, ADR 0003): an LLM reads the source and lists its
classes and methods. Drift found on such a structure is marked lower confidence; for a language with an adapter
(Python) drift stays deterministic.
"""

# implements: ENV-65, ENV-32

from pathlib import Path

from pydantic import BaseModel

from env.adapters.base import CodeStructure, CodeSymbol

EXTENSIONS = (".ts", ".tsx", ".js", ".java", ".kt", ".cs", ".go", ".rb", ".php", ".swift")
LIMIT = 60_000  # characters of source in one call


class _Symbol(BaseModel):
    qualname: str
    kind: str = "method"
    file: str = ""
    line: int = 0
    trace_id: str | None = None
    params: list[str] = []


class _Symbols(BaseModel):
    symbols: list[_Symbol] = []


class LLMStructureReader:
    """Stands in for `LanguageAdapter.extract_structure` where no adapter exists."""
    confidence = "llm"

    def __init__(self, llm, extensions: tuple[str, ...] = EXTENSIONS):
        self.llm, self.extensions = llm, extensions

    def sources(self, root: Path) -> dict[str, str]:
        out, size = {}, 0
        for f in sorted(Path(root).rglob("*")):
            if f.is_file() and f.suffix in self.extensions and "node_modules" not in f.parts:
                text = f.read_text(encoding="utf-8", errors="replace")
                if size + len(text) > LIMIT:
                    break
                out[f.relative_to(root).as_posix()] = text
                size += len(text)
        return out

    def extract_structure(self, root: Path) -> CodeStructure:
        from env.agents.prompts import load_prompt
        files = self.sources(root)
        if not files:
            return CodeStructure()
        listing = "\n\n".join(f"// file: {name}\n{text}" for name, text in files.items())
        r = self.llm.call("DriftReader", load_prompt("drift.structure"), {"files": listing}, _Symbols, phase="P7")
        return CodeStructure(symbols=[CodeSymbol(s.qualname, s.kind if s.kind in ("class", "method") else "method",
                                                 s.file, s.line, s.line, s.trace_id, s.params)
                                      for s in r.value.symbols if s.file in files])
