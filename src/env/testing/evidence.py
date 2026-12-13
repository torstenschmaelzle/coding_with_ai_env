"""Evidence for a repair (spec D1): what a failing test really did, gathered by the system before the agent is asked.

The RepairAgent used to see the last 2 500 characters of each failure. The start of the traceback (where it was
raised), the values in the failing assertion and the page the app answered were often cut away, and the agent
guessed. Here each group's first test runs once more with `--tb=long --showlocals`, the generated conftest writes
the HTTP requests it made, and the text keeps its head. Group keys stay as they are: the repair ratchet compares
them between rounds.
"""

# implements: ENV-42

import re
import tempfile
from collections import Counter
from pathlib import Path

from .runner import run_tests

FRAME = re.compile(r"(?:^|[\s/])((?:03-code|04-tests)/[\w./-]+?\.py):(\d+)")
EXCEPTION = re.compile(r"^E\s+((?:[A-Za-z_]\w*\.)*[A-Z]\w*(?:Error|Exception|Exit|Interrupt|Warning))\b", re.M)
TST = re.compile(r"^TST-\d+$")
CUT = "\n… (cut) …\n"


def failure_site(message: str) -> str:
    """`"<ExceptionType> at <file>:<line>"`: the innermost frame in the app's code, else in the test, else the type
    alone. Two failures with the same site usually have one cause."""
    found = EXCEPTION.search(message)
    kind = found.group(1).rsplit(".", 1)[-1] if found else ("AssertionError" if "assert" in message else "Failure")
    frames = FRAME.findall(message)
    app = [f for f in frames if f[0].startswith("03-code/")]
    test = [f for f in frames if f[0].startswith("04-tests/")]
    where = (app or test or [None])[-1]
    return f"{kind} at {where[0]}:{where[1]}" if where else kind


def clip_middle(text: str, limit: int) -> str:
    """Keep the first 60 % and the last 40 % of `limit`: where it was raised AND how it ended."""
    if len(text) <= limit:
        return text
    head = limit * 6 // 10
    return text[:head] + CUT + text[len(text) - (limit - head):]


def _sites(output: str) -> str:
    chunks = re.split(r"\n(?=\S+ — )", output or "")
    counts = Counter(failure_site(c) for c in chunks if c.strip())
    return "\n".join(f"- {site}" + (f" ({n}×)" if n > 1 else "") for site, n in counts.most_common())


_APP_FRAME = re.compile(r"(^|[\s\"/])(03-code/)?app/[\w/]+\.py[\":]")


def _app_frames(output: str, limit: int = 1500) -> str:
    """The traceback lines in the app's own files (03-code/app/…) with the line after each, and the `E` lines: the
    junit message is cut at 3000 characters, which framework frames fill for a server exception (review
    2026-12-11)."""
    lines, keep = (output or "").splitlines(), []
    for i, line in enumerate(lines):
        if _APP_FRAME.search(line) and "site-packages" not in line:
            keep += lines[i:i + 2]
        elif line.startswith("E "):
            keep.append(line)
    return clip_middle("\n".join(dict.fromkeys(keep)), limit)


def _rerun(root: Path, tst: str, timeout: int) -> str:
    with tempfile.TemporaryDirectory(prefix="env-evidence-") as tmp:
        run = run_tests(root, select=[tst], timeout=timeout, extra_args=["--tb=long", "--showlocals"],
                        env_extra={"ENV_EVIDENCE_DIR": tmp})
        if run.timed_out:
            return f"Re-run of {tst}: timed out after {timeout} s (the test hangs or waits)."
        case = next((c for c in run.cases if c.tst == tst), None)
        if case is None or case.outcome == "passed":
            return f"Re-run of {tst}: {'it passed this time (flaky?)' if case else 'it did not run'}."
        http = "\n".join(p.read_text(encoding="utf-8", errors="replace") for p in sorted(Path(tmp).glob("*.http.txt")))
    frames = _app_frames(run.output)
    text = (f"Re-run of {tst} ({case.outcome})" + (f" — where it failed in the app:\n{frames}\n" if frames else "")
            + f"\nWith locals:\n{case.message.strip()}")
    return text + (f"\nHTTP requests the test made (last 10):\n{http.strip()}" if http.strip() else "")


def evidence_pack(project_root: Path | str, groups: list[dict], budget: int = 4000, timeout: int = 60) -> list[dict]:
    """The same groups, each with `"evidence"`: its failure sites, then one re-run of its first test (locals, the
    HTTP requests it made), at most `budget` characters with the head kept."""
    root = Path(project_root)
    out = []
    for g in groups:
        first = next((t for t in g.get("tests") or [] if TST.match(t or "")), None)
        said = (g.get("failure") or "").strip()  # what the system says about the group (P7: the bug, its test)
        parts = [clip_middle(said, 900), f"Failure sites:\n{_sites(g.get('output') or said)}"]
        parts.append(_rerun(root, first, timeout) if first else (g.get("output") or g.get("failure") or ""))
        out.append({**g, "evidence": clip_middle("\n\n".join(p for p in parts if p), budget - len(CUT))})
    return out
