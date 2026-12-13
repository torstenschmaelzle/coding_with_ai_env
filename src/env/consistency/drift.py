"""Drift between the design model and the code (P7, C2) — v0: structural, deterministic, two-way.

Code symbols are matched to design elements by their `# trace:` comment, then by name. Findings say which
side has something the other lacks; the repair direction is the developer's choice (later: three-way with
the last sync as baseline, plan §2.3). Used right after code generation as a self-check: a freshly
generated project must have zero drift.
"""

# implements: ENV-63, ENV-31, ENV-65

import re
from dataclasses import dataclass
from pathlib import Path

from env.adapters.base import CodeStructure, LanguageAdapter
from env.artefacts.model import ProjectModel


@dataclass
class DriftFinding:
    kind: str  # missing_in_code | missing_in_design | stale_trace | renamed | signature | unparsable
    design_id: str | None
    code: str | None
    message: str
    severity: str = "error"
    confidence: str = "deterministic"  # "llm": read by an LLM for a language without an adapter (ENV-65)


def _norm(s: str) -> str:
    """Compare names the way the adapter writes them: `Check-In Desk` is `CheckInDesk`, `check in` is
    `check_in` — only letters and digits count, so spaces, hyphens and underscores never look like a rename."""
    return re.sub(r"[^a-z0-9]", "", s.lower())


# The entry point is glue the design deliberately does not model (plan §2.1, CodeAgent): web request
# schemas, CLI parsers. Its classes are traced to components by the file header, not to design classes,
# so they are never "missing in the design" (live run 2026-11-16: OpenRequest, CellClickRequest, …).
GLUE = re.compile(r"^(app/)?(main\.py|__main__\.py|clock\.py|web/[^/]+\.py)$")


def detect_drift(model: ProjectModel, code: CodeStructure) -> list[DriftFinding]:
    findings: list[DriftFinding] = []
    traced = code.by_trace()
    by_name = {_norm(s.qualname): s for s in code.symbols}
    expected: dict[str, tuple[str, str, list[str] | None]] = {}  # design ID -> (qualname, kind, params)
    for cid, c in model.classes.items():
        cname = c.name.replace(" ", "")
        expected[cid] = (cname, "class", None)
        for a in c.attributes:
            expected[a.id] = (f"{cname}.{a.name}", "attribute", None)
        for o in c.operations:
            expected[o.id] = (f"{cname}.{o.name}", "method", [p.name for p in o.params])
    for eid, e in model.enums.items():
        expected[eid] = (e.name.replace(" ", ""), "class", None)

    seen: set[int] = set()
    for did, (qual, kind, params) in expected.items():
        sym = traced.get(did) or by_name.get(_norm(qual))
        if sym is None:
            findings.append(DriftFinding("missing_in_code", did, None, f"{qual} ({did}) is in the design but not in the code"))
            continue
        seen.add(id(sym))
        if _norm(sym.qualname.split(".")[-1]) != _norm(qual.split(".")[-1]):
            findings.append(DriftFinding("renamed", did, sym.qualname,
                                         f"{did} is {qual} in the design but {sym.qualname} in the code"))
        if params is not None and sym.kind == "method" and [_norm(p) for p in sym.params] != [_norm(p) for p in params]:
            findings.append(DriftFinding("signature", did, sym.qualname,
                                         f"{sym.qualname}({', '.join(sym.params)}) differs from the design "
                                         f"{qual}({', '.join(params)})"))
    for sym in code.symbols:
        if (id(sym) in seen or sym.kind == "function" or sym.qualname.split(".")[-1].startswith("_")
                or GLUE.match(sym.file.replace("\\", "/"))):
            continue
        if sym.trace_id is not None and sym.trace_id not in expected:
            # the design element was removed (or the comment edited): the code still claims to realise it
            findings.append(DriftFinding("stale_trace", sym.trace_id, sym.qualname,
                                         f"{sym.qualname} ({sym.file}:{sym.line}) traces to {sym.trace_id}, "
                                         "which is not in the design"))
        elif sym.trace_id is None and sym.kind in ("class", "method"):
            findings.append(DriftFinding("missing_in_design", None, sym.qualname,
                                         f"{sym.qualname} ({sym.file}:{sym.line}) is in the code but not in the design",
                                         severity="warning"))
    for f in code.unparsable:
        findings.append(DriftFinding("unparsable", None, f, f"{f} has a syntax error"))
    return findings


def check_code(model: ProjectModel, adapter: LanguageAdapter, root: Path) -> list[DriftFinding]:
    """Drift of the code under `root`. With a language adapter the structure is parsed and the result is
    deterministic; with an LLM reader (no adapter for the language) every finding is a lower-confidence warning."""
    findings = detect_drift(model, adapter.extract_structure(root))
    if getattr(adapter, "confidence", "deterministic") == "llm":
        for f in findings:
            f.confidence, f.severity = "llm", "warning"
            f.message += " (read by an LLM: lower confidence)"
    return findings
