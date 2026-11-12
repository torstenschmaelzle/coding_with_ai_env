"""Command line: `env serve` starts the web UI, `env ping` checks the lab key."""

import argparse
import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="env", description="AI-assisted software engineering environment")
    sub = ap.add_subparsers(dest="cmd", required=True)
    serve = sub.add_parser("serve", help="start the web UI")
    serve.add_argument("--home", default=".env-home", help="where projects, checkpoints and logs are kept")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    sub.add_parser("ping", help="one live call to check the OpenRouter key")
    args = ap.parse_args(argv)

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
    app = create_app(RunManager(Path(args.home), LLMClient(config)))
    uvicorn.run(app, host=args.host, port=args.port)
    return 0


if __name__ == "__main__":
    sys.exit(main())
