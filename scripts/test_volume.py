"""Test-volume experiment: what happens when the TestAgent writes every derived case instead of the capped plan?

    test_volume.py <project> <out> [--calls 3] [--faults 8]
    test_volume.py <project> <out> --repair-only [--rounds 3]   (repair rounds on <out>/big, then measure again)

Takes a finished project (its code passes its own tests), copies it twice and measures both copies the same way:
- `base`: the tests the pipeline wrote (the plan capped at TESTS_PER_REQ per requirement);
- `big`: the whole derived plan (cap 0), written by the TestAgent in `--calls` calls over groups of requirements.

Measures, per copy: tests passing/failing on the (correct) code, by technique; acceptance criteria with a passing
test; line and branch coverage of the app (coverage.py, if importable); seeded faults caught (test strength).
Writes `<out>/report.json` and prints a table. Never touches the source project.
"""

# implements: ENV-40, ENV-43

import argparse
import json
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

CODE, TESTS = "03-code", "04-tests"


def _groups(plan: dict, n: int) -> list[list[str]]:
    """Requirements in `n` groups of about the same number of cases (largest first, into the smallest group)."""
    groups: list[list[str]] = [[] for _ in range(max(1, n))]
    size = [0] * len(groups)
    for rid in sorted(plan, key=lambda r: -len(plan[r])):
        i = size.index(min(size))
        groups[i].append(rid)
        size[i] += len(plan[rid])
    return [g for g in groups if g]


def _run(root: Path, extra_path: str) -> dict:
    """pytest under coverage (when available): per test its result and message; the app's line/branch coverage."""
    env = {"PYTHONPATH": f"{CODE}{':' + extra_path if extra_path else ''}", "PATH": "/usr/bin:/bin"}
    try:
        import coverage  # noqa: F401
        have_cov = True
    except ImportError:
        have_cov = False
    head = [sys.executable, "-m", "coverage", "run", "--branch", f"--source={CODE}/app", "-m", "pytest"] if have_cov \
        else [sys.executable, "-m", "pytest"]
    subprocess.run(head + [TESTS, "-q", "-p", "no:cacheprovider", "--junitxml=junit.xml"], cwd=root, env=env,
                   capture_output=True, text=True, timeout=900)
    results = {}
    for case in ET.parse(root / "junit.xml").getroot().iter("testcase"):
        bad = case.find("failure") if case.find("failure") is not None else case.find("error")
        results[case.get("name")] = {"ok": bad is None, "message": "" if bad is None else
                                     " ".join((bad.get("message") or "").split())[:240]}
    cov = {}
    if have_cov:
        subprocess.run([sys.executable, "-m", "coverage", "json", "-o", "coverage.json"], cwd=root, env=env,
                       capture_output=True, text=True)
        t = json.loads((root / "coverage.json").read_text())["totals"]
        cov = {"lines": round(t["percent_covered"], 1), "statements": f"{t['covered_lines']}/{t['num_statements']}",
               "branches": f"{t.get('covered_branches', 0)}/{t.get('num_branches', 0)}"}
    return {"tests": results, "coverage": cov}


def measure(root: Path, extra_path: str, faults: int) -> dict:
    from env.artefacts.store import ArtefactStore
    from env.agents.test import requirement_module
    from env.testing.mutants import check_strength
    model = ArtefactStore(root).load()
    run = _run(root, extra_path)
    tid_of = {name: f"TST-{m.group(1)}" for name in run["tests"] if (m := re.match(r"test_tst(\d+)_", name))}
    by_tech: dict[str, list[int]] = {}
    passing_refs, passing_reqs, failing = set(), set(), []
    for name, r in run["tests"].items():
        tc = model.tests.get(tid_of.get(name, ""))
        tech = (tc.technique or tc.level) if tc else "?"
        by_tech.setdefault(tech, [0, 0])[0 if r["ok"] else 1] += 1
        if r["ok"] and tc:
            passing_refs.add(tc.oracle_ref)
            passing_reqs.update(v for v in tc.verifies if v in model.requirements)
        elif not r["ok"]:
            failing.append({"test": name, "technique": tech, "message": r["message"]})
    acs = [a.id for req in model.requirements.values() for a in req.acceptance]
    # a requirement's tests count for strength only when all of them pass (as in P5)
    green = {rid for rid in model.requirements
             if (root / TESTS / requirement_module(rid)).is_file()
             and not any(f["test"] in _names_in(root / TESTS / requirement_module(rid)) for f in failing)}
    strength = check_strength(root, model, {rid: requirement_module(rid) for rid in green}, faults) if green else {}
    return {
        "tests": len(run["tests"]), "passed": sum(r["ok"] for r in run["tests"].values()),
        "failed": sum(not r["ok"] for r in run["tests"].values()),
        "by_technique": {k: {"passed": v[0], "failed": v[1]} for k, v in sorted(by_tech.items())},
        "criteria_covered": f"{len([a for a in acs if a in passing_refs])}/{len(acs)}",
        "requirements_with_a_passing_test": f"{len(passing_reqs)}/{len(model.requirements)}",
        "coverage": run["coverage"],
        "faults_caught": f"{sum(s['caught'] for s in strength.values())}/{sum(s['total'] for s in strength.values())}"
                         f" (in {len(strength)} requirement(s) whose tests all pass)",
        "failing": failing}


def _names_in(path: Path) -> set[str]:
    return set(re.findall(r"^def (test_\w+)\(", path.read_text(), re.M)) if path.is_file() else set()


def write_big(root: Path, calls: int) -> dict:
    """The whole derived plan, written in `calls` TestAgent calls; returns what the calls reported."""
    from env.agents.test import TestAgent, write_test_files
    from env.artefacts.store import ArtefactStore
    from env.deploy.render import Entry
    from env.llm.client import LLMClient
    from env.llm.config import LLMConfig
    from env.testing.derive import TestPlan, derive_test_plan
    from env.testing.pagemap import page_map
    from env.testing.webapi import web_api
    store = ArtefactStore(root)
    model = store.load()
    api = web_api(root / CODE)
    plan = derive_test_plan(model, web_api=api, cap=0)
    capped = derive_test_plan(model, web_api=api)
    for f in (root / TESTS).glob("test_req_*.py"):  # the old test cases stay in the model; the new get new IDs
        f.unlink()
    pages = page_map(root, Entry("web", "uvicorn app.main:app --host 0.0.0.0 --port 8000", 8000, "/health")) \
        if api else ""
    agent = TestAgent(LLMClient(LLMConfig.from_env()))
    info = {"planned": sum(len(v) for v in plan.values()), "planned_capped": sum(len(v) for v in capped.values()),
            "by_kind": plan.by_kind(), "calls": []}
    for group in _groups(plan, calls):
        build = agent.generate(store.load(), TestPlan({rid: plan[rid] for rid in group}), pages=pages)
        applied = store.apply(build.patch)
        model = store.load()
        for rel, content in write_test_files(build, applied.resolved, model).items():
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_text(content, encoding="utf-8")
        info["calls"].append({"requirements": group, "cases": sum(len(plan[r]) for r in group),
                              "written": len(build.functions), "warnings": build.warnings[:20],
                              "tokens": build.tokens})
    return info


def repair_rounds(root: Path, rounds: int) -> list[dict]:
    """P5's repair, outside the graph: per round run the tests, group the failures, add the evidence, ONE RepairAgent
    call with the earlier rounds in view; a removed test comes back; a round that leaves more tests failing is put
    back. Ends early when everything passes."""
    from env.agents.repair import RepairAgent
    from env.artefacts.store import ArtefactStore
    from env.llm.client import LLMClient
    from env.llm.config import LLMConfig
    from env.orchestrator.graph import failure_groups, restore_removed_tests, test_ids_in_files
    from env.testing.evidence import evidence_pack
    from env.testing.runner import run_tests, set_aside
    from env.tools import ToolContext
    agent, log = RepairAgent(LLMClient(LLMConfig.from_env())), []
    for rnd in range(1, rounds + 1):
        model = ArtefactStore(root).load()
        run = run_tests(root)
        groups = failure_groups(model, run.cases)
        before = sum(g["count"] for g in groups)
        if not groups:
            break
        snap = {p: p.read_bytes() for d in (CODE, TESTS) for p in (root / d).rglob("*.py")}
        tests_before = test_ids_in_files(root)
        todo = evidence_pack(root, groups)
        output = "\n".join(g.get("output") or g["failure"] for g in todo)[-6000:]
        history = "\n".join(f"Round {e['round']}: {e['summary'][:400]}\n  changed: {', '.join(e['changed'])}"
                            + ("\n  put back (made more tests fail)" if e["reverted"] else "") for e in log)
        res = agent.repair(model, root, todo, "P5", ToolContext(root, run_output={"tests": output}), history)
        restored = restore_removed_tests(root, tests_before, set(set_aside(root)))
        after_run = run_tests(root)
        after = sum(g["count"] for g in failure_groups(ArtefactStore(root).load(), after_run.cases))
        changed = sorted(str(p.relative_to(root)) for p, b in snap.items() if p.is_file() and p.read_bytes() != b)
        reverted = after > before
        if reverted:
            for p, b in snap.items():
                p.write_bytes(b)
        log.append({"round": rnd, "failing_before": before, "failing_after": before if reverted else after,
                    "changed": changed, "reverted": reverted, "restored": restored,
                    "set_aside": sorted(set_aside(root)), "summary": res.value.summary or "",
                    "remaining": [{"kind": r.kind, "tests": r.tests, "reason": r.reason[:300]}
                                  for r in res.value.remaining],
                    "tokens": res.prompt_tokens + res.completion_tokens})
        print(f"round {rnd}: failing {before} -> {log[-1]['failing_after']}" + (" (put back)" if reverted else ""),
              flush=True)
    return log


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("project")
    ap.add_argument("out")
    ap.add_argument("--calls", type=int, default=3)
    ap.add_argument("--faults", type=int, default=8)
    ap.add_argument("--extra-path", default="", help="added to PYTHONPATH of the test runs (e.g. coverage)")
    ap.add_argument("--repair-only", action="store_true")
    ap.add_argument("--rounds", type=int, default=3)
    a = ap.parse_args(argv)
    src, out = Path(a.project).resolve(), Path(a.out).resolve()
    if a.repair_only:
        report = json.loads((out / "report.json").read_text())
        report["repair"] = repair_rounds(out / "big", a.rounds)
        report["big_repaired"] = measure(out / "big", a.extra_path, a.faults)
        (out / "report.json").write_text(json.dumps(report, indent=1))
        r = report["big_repaired"]
        print(f"after repair: tests {r['tests']}  passed {r['passed']}  failed {r['failed']}  criteria "
              f"{r['criteria_covered']}  faults {r['faults_caught']}")
        return 0
    if out.exists():
        shutil.rmtree(out)
    for name in ("base", "big"):
        shutil.copytree(src, out / name, ignore=shutil.ignore_patterns(".env-run", "__pycache__", "app.log"))
    report = {"base": measure(out / "base", a.extra_path, a.faults)}
    report["big_plan"] = write_big(out / "big", a.calls)
    report["big"] = measure(out / "big", a.extra_path, a.faults)
    (out / "report.json").write_text(json.dumps(report, indent=1))
    for name in ("base", "big"):
        r = report[name]
        print(f"{name:5} tests {r['tests']:4}  passed {r['passed']:4}  failed {r['failed']:3}  criteria "
              f"{r['criteria_covered']:7}  lines {r['coverage'].get('lines', '-')}%  branches "
              f"{r['coverage'].get('branches', '-')}  faults {r['faults_caught']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
