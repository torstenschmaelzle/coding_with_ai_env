"""Run the generated tests with pytest in a subprocess and map the results back to requirements.

Isolation (plan §2.4): a separate process, working directory in the project, a timeout, and an environment
without the OpenRouter key or any other secret — generated code never sees credentials. This is not a
security sandbox: the code runs with the developer's file and network access (NFR-02).
"""

# implements: ENV-41, NFR-02

import json
import os
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

from env.artefacts.model import ProjectModel

CODE_DIR, TEST_DIR = "03-code", "04-tests"
TST_IN_NAME = re.compile(r"test_tst(\d{3,})")
SAFE_ENV = ("PATH", "HOME", "LANG", "LC_ALL", "SYSTEMROOT", "TMPDIR", "TEMP", "TMP")


@dataclass
class CaseResult:
    name: str
    tst: str | None
    outcome: str  # passed | failed | error | skipped
    message: str = ""


@dataclass
class TestRun:
    cases: list[CaseResult] = field(default_factory=list)
    output: str = ""
    returncode: int = 0
    timed_out: bool = False
    set_aside: list[str] = field(default_factory=list)  # TST IDs not run: proposed for removal (ADR 0028)

    @property
    def counts(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for c in self.cases:
            out[c.outcome] = out.get(c.outcome, 0) + 1
        return out


def _parse_junit(path: Path) -> list[CaseResult]:
    if not path.exists():
        return []
    cases = []
    for tc in ET.parse(path).getroot().iter("testcase"):
        name = tc.get("name", "")
        m = TST_IN_NAME.search(name)
        outcome, message = "passed", ""
        for tag in ("failure", "error", "skipped"):
            el = tc.find(tag)
            if el is not None:
                outcome = {"failure": "failed"}.get(tag, tag)
                message = (el.get("message") or "") + "\n" + (el.text or "")
                break
        cases.append(CaseResult(name, f"TST-{m.group(1)}" if m else None, outcome, message.strip()[:3000]))
    return cases


SET_ASIDE = Path(".env-run") / "set-aside.json"  # tests the repair agent proposes to drop, until the developer decides


def set_aside(project_root: Path | str) -> dict[str, dict]:
    """TST ID -> the proposal ({reason, criterion, module}) of every test set aside (ADR 0028)."""
    path = Path(project_root) / SET_ASIDE
    try:
        data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save_set_aside(project_root: Path | str, data: dict[str, dict]) -> None:
    path = Path(project_root) / SET_ASIDE
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=1, sort_keys=True), encoding="utf-8")
    tmp.replace(path)


def run_tests(project_root: Path | str, select: list[str] | None = None, timeout: int = 180,
              paths: list[str] | None = None, extra_args: list[str] | tuple = (),
              env_extra: dict | None = None) -> TestRun:
    """Run the generated tests. `paths` (relative to the project) limits the run to those files, so one test can
    run even when another module does not import — a collection error elsewhere aborts a whole-folder run."""
    root = Path(project_root).resolve()  # pytest runs *inside* the project: relative paths would point nowhere
    report = root / ".env-run" / "junit.xml"
    report.parent.mkdir(parents=True, exist_ok=True)
    report.unlink(missing_ok=True)
    env = {k: os.environ[k] for k in SAFE_ENV if k in os.environ}
    env |= {"PYTHONPATH": str(root / CODE_DIR), "PYTHONDONTWRITEBYTECODE": "1", **(env_extra or {})}
    # one module that does not import must not hide the others (live run 2026-12-02: 1 bad import, 126 tests unrun)
    cmd = [sys.executable, "-m", "pytest", *(paths or [TEST_DIR]), "-q", "-p", "no:cacheprovider", f"--junitxml={report}",
           "-o", "junit_family=xunit2", "--continue-on-collection-errors", *extra_args]
    skip = sorted(set_aside(root))  # a test proposed for removal is not run until the developer decides
    expr = " or ".join(f"tst{t.split('-')[1]}" for t in select or [])
    if skip:
        expr = (f"({expr}) and " if expr else "") + " and ".join(f"not tst{t.split('-')[1]}" for t in skip)
    if expr:
        cmd += ["-k", expr]
    try:
        p = subprocess.run(cmd, cwd=root, env=env, capture_output=True, text=True, timeout=timeout)
        out = (p.stdout + p.stderr)[-6000:]
        cases = _parse_junit(report)
        if p.returncode not in (0, 1, 5) or (p.returncode != 0 and not any(c.tst for c in cases)):
            # 2 = collection error, 3/4 = internal/usage error: never report that as "untested"
            cases.append(CaseResult("pytest", None, "error", "pytest could not run the tests:\n" + out[-2500:]))
        return TestRun(cases, out, p.returncode, set_aside=skip)
    except subprocess.TimeoutExpired as e:
        out = (e.stdout or b"").decode(errors="replace") if isinstance(e.stdout, bytes) else (e.stdout or "")
        return TestRun(_parse_junit(report), out[-6000:] + f"\n⏱ tests stopped after {timeout} s", -1, True, skip)


def req_status(model: ProjectModel, run: TestRun) -> dict[str, str]:
    """REQ → pass | fail | partial | untested, via the TestCase elements that verify it."""
    by_tst = {c.tst: c.outcome for c in run.cases if c.tst}
    status: dict[str, str] = {}
    for rid in model.requirements:
        mine = [tid for tid, t in model.tests.items() if rid in t.verifies]
        outcomes = [o for o in (by_tst.get(tid, "missing") for tid in mine) if o != "missing"]
        if any(tid in run.set_aside for tid in mine) and outcomes:  # never green while a test waits for a decision
            status[rid] = "partial"
        elif not outcomes:
            status[rid] = "untested"
        elif all(o == "passed" for o in outcomes):
            status[rid] = "pass"
        elif any(o == "passed" for o in outcomes):
            status[rid] = "partial"
        else:
            status[rid] = "fail"
    return status
