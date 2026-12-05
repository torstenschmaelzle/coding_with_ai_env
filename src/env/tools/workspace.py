"""Workspace tools of the RepairAgent (ADR 0028): read and write the app's code and tests, run the tests, and set a
wrong test aside as a proposal. Unlike the env-tools in `catalog`, two of them change the project — so they are
granted to ONE step only (`RepairAgent.repair`), and every change still reaches the developer through a gate:
changed files are review items, a test set aside is only a proposal.

Least privilege (NFR-02): paths stay inside `03-code/` and `04-tests/` (reading also `05-deploy/`); no other file,
no shell. The tests run as the orchestrator runs them: a separate process without secrets, with a time limit.
"""

# implements: NFR-01, NFR-02, ENV-41, ENV-42

from pathlib import Path

from pydantic import BaseModel, Field

from env.testing.runner import run_tests as _run_tests, save_set_aside, set_aside

from .catalog import CODE_DIR, TEST_DIR, ToolContext, ToolSpec

READABLE, WRITABLE = (CODE_DIR, TEST_DIR, "05-deploy"), (CODE_DIR, TEST_DIR)
RUN_TIMEOUT = 50  # seconds per run: below the MCP call timeout (60 s), and a hang shows up as a timeout
MAX_FILE = 200_000
SET_ASIDE_SHARE = 0.25  # at most this share of all tests may wait for a decision at once


def _path(ctx: ToolContext, rel: str, roots: tuple[str, ...]) -> Path:
    rel = rel.strip().lstrip("/")
    p = (ctx.project_root / rel).resolve()
    base = ctx.project_root.resolve()
    if not any(p.is_relative_to(base / r) for r in roots):
        raise ValueError(f"{rel!r} is outside {', '.join(r + '/' for r in roots)}")
    return p


def _refresh(ctx: ToolContext) -> None:
    for cached in ("code", "model"):
        ctx.__dict__.pop(cached, None)


class PathArg(BaseModel):
    path: str = Field(description="relative to the project, e.g. 03-code/app/main.py or 04-tests/test_req_003.py")


class DirArg(BaseModel):
    folder: str = Field("", description="03-code, 04-tests or 05-deploy; empty: all of them")


class WriteArg(BaseModel):
    path: str = Field(description="relative to the project, inside 03-code/ or 04-tests/")
    content: str = Field(description="the COMPLETE new content of the file")


class RunArg(BaseModel):
    paths: list[str] = Field(default_factory=list, description="test files to run (e.g. 04-tests/test_req_003.py); "
                             "empty: all tests")


class SetAsideArg(BaseModel):
    test: str = Field(description="the TST ID of ONE failing test, e.g. TST-117")
    criterion: str = Field(description="the AC- or BR- ID the test goes beyond")
    reason: str = Field(description="why the test asserts something its criterion does not say")


def list_files(ctx: ToolContext, a: DirArg) -> str:
    roots = [a.folder] if a.folder else list(READABLE)
    rows = []
    for r in roots:
        top = _path(ctx, r, READABLE)
        rows += [f"{p.relative_to(ctx.project_root).as_posix()} ({p.stat().st_size} bytes)" for p in sorted(top.rglob("*"))
                 if p.is_file() and "__pycache__" not in p.parts] if top.exists() else []
    return "\n".join(rows) or "no files"


def read_file(ctx: ToolContext, a: PathArg) -> str:
    p = _path(ctx, a.path, READABLE)
    if not p.is_file():
        return f"no file {a.path}"
    lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
    return "\n".join(f"{i:4} {line}" for i, line in enumerate(lines, 1)) or "(empty file)"


def write_file(ctx: ToolContext, a: WriteArg) -> str:
    p = _path(ctx, a.path, WRITABLE)
    if len(a.content) > MAX_FILE:
        return f"refused: {len(a.content)} characters is more than {MAX_FILE}"
    if p.suffix == ".py":
        try:
            compile(a.content, a.path, "exec")
        except SyntaxError as e:
            return f"refused, the file does not parse: line {e.lineno}: {e.msg}. Nothing was written."
    p.parent.mkdir(parents=True, exist_ok=True)
    existed = p.exists()
    p.write_text(a.content, encoding="utf-8")
    _refresh(ctx)
    return f"{'changed' if existed else 'created'} {a.path} ({len(a.content.splitlines())} lines)"


def run_tests(ctx: ToolContext, a: RunArg) -> str:
    for rel in a.paths:
        _path(ctx, rel, (TEST_DIR,))
    run = _run_tests(ctx.project_root, timeout=RUN_TIMEOUT, paths=a.paths or None)
    counts = run.counts
    head = (f"{counts.get('passed', 0)} passed, {counts.get('failed', 0)} failed, {counts.get('error', 0)} error(s)"
            + (f"; {len(run.set_aside)} set aside, not run" if run.set_aside else "")
            + (f"; STOPPED after {RUN_TIMEOUT} s — something hangs (an endless loop, a wait, input)" if run.timed_out else ""))
    bad = [c for c in run.cases if c.outcome in ("failed", "error")]
    body = []
    for c in bad[:12]:
        msg = "\n".join(l for l in c.message.splitlines() if l.strip())[-700:]
        body.append(f"--- {c.tst or c.name} [{c.outcome}]\n{msg}")
    more = f"\n… and {len(bad) - 12} more failing" if len(bad) > 12 else ""
    return head + ("\n" + "\n".join(body) + more if body else "")


def set_aside_test(ctx: ToolContext, a: SetAsideArg) -> str:
    """A proposal to drop ONE wrong test: it is not run until the developer decides at the test gate."""
    model, tid = ctx.model, a.test.strip()
    t = model.tests.get(tid)
    if t is None:
        return f"refused: no test {tid}"
    if not a.reason.strip():
        return "refused: say why the test is wrong"
    crit = a.criterion.strip()
    owners = {r for r in t.verifies if r in model.requirements}
    known = {ac.id for r in owners for ac in model.requirements[r].acceptance} | set(model.rules)
    if crit not in known:
        return f"refused: {crit or 'no criterion'} is not a criterion or rule of {', '.join(sorted(owners)) or tid}"
    aside = set_aside(ctx.project_root)
    if tid in aside:
        return f"{tid} is already set aside"
    if len(aside) + 1 > max(1, int(len(model.tests) * SET_ASIDE_SHARE)):
        return (f"refused: {len(aside)} of {len(model.tests)} tests already wait for the developer — fix code or "
                "tests instead")
    same = [x for x, o in model.tests.items() if x != tid and x not in aside and (
        (t.oracle_ref and o.oracle_ref == t.oracle_ref) or (not t.oracle_ref and set(o.verifies) & owners))]
    if not same:
        return (f"refused: {tid} is the last test of {t.oracle_ref or ', '.join(sorted(owners))} — fix the test so it "
                "checks what the criterion says instead")
    run = _run_tests(ctx.project_root, select=[tid], timeout=RUN_TIMEOUT)
    mine = [c for c in run.cases if c.tst == tid]
    if mine and all(c.outcome == "passed" for c in mine):
        return f"refused: {tid} passes — only a failing test can be set aside"
    aside[tid] = {"criterion": crit, "reason": a.reason.strip()[:400], "name": t.name,
                  "verifies": sorted(owners)}
    save_set_aside(ctx.project_root, aside)
    return (f"{tid} set aside: it is not run any more; the developer decides at the test gate whether it is dropped. "
            f"Its requirement counts as partly tested until then.")


WORKSPACE_TOOLS = [
    ToolSpec("list_files", "The files of the app (03-code), its tests (04-tests) and its deployment (05-deploy).",
             DirArg, list_files),
    ToolSpec("read_file", "One file with line numbers.", PathArg, read_file, clip=16_000),
    ToolSpec("write_file", "Replace ONE file in 03-code/ or 04-tests/ with its complete new content (Python must "
             "parse). Do not remove a test function: set a wrong test aside instead.", WriteArg, write_file,
             writes=True),
    ToolSpec("run_tests", "Run the tests now (all, or some files) and see what fails, with the assertion lines.",
             RunArg, run_tests, clip=9_000),
    ToolSpec("set_aside_test", "Propose to drop ONE failing test that asserts something its acceptance criterion or "
             "rule does not say. It stops running; the developer decides. Never for the last test of a criterion.",
             SetAsideArg, set_aside_test, writes=True),
]
