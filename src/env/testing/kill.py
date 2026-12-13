"""The seeded-fault loop (spec D4): a fault that survives the tests of its requirement gets a test written for it,
and the system keeps that test only when it is PROVEN to catch the fault — it passes on the real code and fails
with the fault applied, each checked in a throw-away copy.

Before, the strength check only measured: 26–33 of 38–54 faults caught in the presentation run, survivors in
11–14 of 14 requirements, and nothing acted on them.
"""

# implements: ENV-43, ENV-44

import shutil
import tempfile
from pathlib import Path

from .mutants import KIND_ORDER, Fault, apply_fault
from .runner import CODE_DIR, TEST_DIR, run_tests


def survivors(strength: dict[str, dict], rids: set[str], per_req: int = 2, total: int = 12) -> list[dict]:
    """`{"rid", "label", "fault"}` for faults that survived, at most `per_req` per requirement and `total` in all,
    compare and boolean faults first (the likeliest real bugs)."""
    rank = {k: i for i, k in enumerate(KIND_ORDER)}
    out = []
    for rid in sorted(rids):
        alive = [f for f in (strength.get(rid) or {}).get("faults", []) if not f.get("caught") and f.get("fault")]
        alive.sort(key=lambda f: rank.get(f["fault"]["kind"], len(rank)))
        out += [{"rid": rid, "label": f["label"], "fault": f["fault"]} for f in alive[:per_req]]
    return out[:total]


def _norm_label(text: str) -> str:
    text = " ".join(text.replace("->", "→").split())
    return text[len("FAULT "):] if text.startswith("FAULT ") else text


def match_label(said: str, labels: list[str]) -> str | None:
    """The surviving fault an answer names, tolerant of how a model echoes the FAULT line (a leading "FAULT ", "->"
    for "→", spacing); None when it names none (review 2026-12-11: an exact match dropped every answer)."""
    want = _norm_label(said)
    return next((label for label in labels if _norm_label(label) == want), None)


def _run(root: Path, fault: Fault | None, module: str, test_name: str, module_text: str, timeout: int):
    with tempfile.TemporaryDirectory(prefix="env-kill-") as tmp:
        copy = Path(tmp)
        ignore = shutil.ignore_patterns("__pycache__", ".env-run")
        shutil.copytree(root / CODE_DIR, copy / CODE_DIR, ignore=ignore)
        shutil.copytree(root / TEST_DIR, copy / TEST_DIR, ignore=ignore)
        (copy / TEST_DIR / module).write_text(module_text, encoding="utf-8")
        if fault is not None:
            target = copy / CODE_DIR / fault.file
            target.write_text(apply_fault(target.read_text(encoding="utf-8"), fault), encoding="utf-8")
        run = run_tests(copy, paths=[f"{TEST_DIR}/{module}::{test_name}"], timeout=timeout)
    case = next((c for c in run.cases if c.name == test_name), None)
    return run.timed_out, case


def verify_kill(project_root: Path | str, fault: Fault, module: str, test_name: str, module_text: str,
                timeout: int = 30) -> tuple[bool, str]:
    """(True, "") when `test_name` in `module_text` passes on the real code and fails with `fault`; otherwise
    (False, why). A timeout on either side proves nothing, so it is not a kill."""
    root = Path(project_root).resolve()
    timed_out, case = _run(root, None, module, test_name, module_text, timeout)
    if timed_out:
        return False, f"timed out after {timeout} s on the real code"
    if case is None:
        return False, "the test did not run (it does not import or is not collected)"
    if case.outcome != "passed":
        return False, "fails on the real code: " + " ".join(case.message.split())[:300]
    timed_out, case = _run(root, fault, module, test_name, module_text, timeout)
    if timed_out:
        return False, f"timed out after {timeout} s with the fault"
    if case is not None and case.outcome in ("failed", "error"):
        return True, ""
    return False, "passes with the fault: it does not catch it"
