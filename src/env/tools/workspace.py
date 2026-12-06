"""The checked writes of a repair (ADR 0028): replace a file of the app or its tests, and set a wrong test aside as a
proposal. The RepairAgent's answer reaches the project only through these; every change still reaches the developer
through a gate: changed files are review items, a test set aside is only a proposal.

Least privilege (NFR-02): paths stay inside `03-code/` and `04-tests/`; no other file, no shell.
"""

# implements: NFR-01, NFR-02, ENV-41, ENV-42

from pathlib import Path

from pydantic import BaseModel, Field

from env.testing.runner import run_tests as _run_tests, save_set_aside, set_aside

from .catalog import CODE_DIR, TEST_DIR, ToolContext

WRITABLE = (CODE_DIR, TEST_DIR)
RUN_TIMEOUT = 50  # seconds for the run that checks a test to set aside really fails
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


class WriteArg(BaseModel):
    path: str = Field(description="relative to the project, inside 03-code/ or 04-tests/")
    content: str = Field(description="the COMPLETE new content of the file")


class SetAsideArg(BaseModel):
    test: str = Field(description="the TST ID of ONE failing test, e.g. TST-117")
    criterion: str = Field(description="the AC- or BR- ID the test goes beyond")
    reason: str = Field(description="why the test asserts something its criterion does not say")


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

