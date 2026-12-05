"""Command line: `env serve` (web UI), `env run` (headless run with scripted gates), `env ping` (key check),
`env mcp` (serve a project's env-tools over MCP, ADR 0019)."""

import argparse
import os
import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="env", description="AI-assisted software engineering environment")
    sub = ap.add_subparsers(dest="cmd", required=True)
    serve = sub.add_parser("serve", help="start the web UI")
    serve.add_argument("--home", default=".env-home", help="where projects, checkpoints and logs are kept")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    serve.add_argument("--seeded-faults", type=int, default=0, help="faults seeded per passing requirement to check "
                       "test strength in P5 (0 = off)")
    sub.add_parser("ping", help="one live call to check the OpenRouter key")
    run = sub.add_parser("run", help="run a project headless, answering gates from a script")
    run.add_argument("description", help="file with the project description (e.g. showcases/x/00-input/description.md)")
    run.add_argument("--name", help="project name (default: the file's parent folder)")
    run.add_argument("--script", help="JSON gate script (see env/orchestrator/headless.py); default: approve all")
    run.add_argument("--home", default=".env-home")
    run.add_argument("--seeded-faults", type=int, default=0, help="test strength check in P5 (0 = off)")
    mcp = sub.add_parser("mcp", help="serve a project's read-only env-tools over MCP (stdio), e.g. for Claude Code")
    mcp.add_argument("--project", required=True, help="project folder, e.g. .env-home/projects/<run-id>")
    mcp.add_argument("--tools", default="", help="comma-separated tool names (default: all eleven)")
    args = ap.parse_args(argv)
    if args.cmd == "mcp":
        from env.mcp.server import main as serve_mcp
        serve_mcp(args.project, args.tools)
        return 0
    if args.cmd == "run":
        return _run(args)

    if args.cmd == "ping":
        from env.llm.__main__ import main as ping
        return ping()

    import uvicorn

    from env.llm.client import LLMClient
    from env.llm.config import LLMConfig
    from env.orchestrator.runner import RunManager
    from env.ui.app import create_app

    config = LLMConfig.from_env()
    print(f"LLM: {config}")  # never prints the key
    app = create_app(RunManager(Path(args.home), LLMClient(config), deploy_mode=os.environ.get("DEPLOY_MODE", "auto"),
                     seeded_faults=args.seeded_faults,
                     repair=os.environ.get("ENV_REPAIR", "agent")))
    uvicorn.run(app, host=args.host, port=args.port)
    return 0


def _run(args) -> int:
    import json

    from env.artefacts.store import ArtefactStore
    from env.llm.client import LLMClient
    from env.llm.config import LLMConfig
    from env.orchestrator.headless import drive
    from env.orchestrator.runner import RunManager

    desc = Path(args.description)
    name = args.name or (desc.parent.parent.name if desc.parent.name == "00-input" else desc.stem)
    script = json.loads(Path(args.script).read_text(encoding="utf-8")) if args.script else {}
    config = LLMConfig.from_env()
    print(f"LLM: {config}")
    manager = RunManager(Path(args.home), LLMClient(config), deploy_mode=os.environ.get("DEPLOY_MODE", "auto"),
                     seeded_faults=args.seeded_faults,
                     repair=os.environ.get("ENV_REPAIR", "agent"))
    run_id = manager.start(name, desc.read_text(encoding="utf-8"))
    t = drive(manager, run_id, script)
    for step in t.steps:
        print(f"  · {step}")
    root = (t.final.values if t.final else {}).get("project_root")
    if root:
        model = ArtefactStore(root).load()
        for rid, r in model.requirements.items():
            print(f"  {rid} [{r.status}] {r.name} ({len(r.acceptance)} AC)")
        for cid, c in model.classes.items():
            print(f"  {cid} [{c.status}] {c.name} ({len(c.attributes)} attributes, {len(c.operations)} operations)")
        print(f"  design: {len(model.use_cases)} use cases, {len(model.classes)} classes, "
              f"{len(model.sequences)} sequences, {len(model.state_machines)} state machines, {len(model.nodes)} nodes")
    print(f"run {run_id}: {t.status}  —  project in {root}")
    return 0 if t.status == "done" else 1


if __name__ == "__main__":
    sys.exit(main())
