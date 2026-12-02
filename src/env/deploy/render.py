"""Deployment artefacts (A18) rendered deterministically from the deployment view — no LLM, no tokens.

The deployment diagram decides what exists: every `container` node that hosts an artifact becomes a
compose service built from `05-deploy/Dockerfile`; its image, ports, environment and health check come
from the node; the start command and port come from the entry point P4 recorded. Every file starts with
`# trace:` naming the NOD-/ART- elements it realises, so P7 can check deployment against design.
"""

# implements: ENV-50

import json
import re
import shlex
from dataclasses import dataclass

from env.artefacts.model import ProjectModel

DEPLOY_DIR = "05-deploy"
DEFAULT_IMAGE = "python:3.12-slim"
DEFAULT_PORT = 8000


@dataclass(frozen=True)
class Entry:
    kind: str  # cli | web
    run: str
    port: int | None = None
    health: str | None = None
    smoke_input: tuple[str, ...] = ()  # CLI: the lines of one scripted session (P6 types them, then EOF)

    def __post_init__(self):
        object.__setattr__(self, "health", health_path(self.health))

    @classmethod
    def from_summary(cls, e: dict | None) -> "Entry":
        e = e or {}
        return cls(e.get("kind") or "cli", e.get("run") or "python -m app.main", e.get("port"), e.get("health"),
                   tuple(e.get("smoke_input") or ()))

    def as_dict(self) -> dict:
        return {"kind": self.kind, "run": self.run, "port": self.port, "health": self.health,
                "smoke_input": list(self.smoke_input)}


def health_path(value: str | None) -> str | None:
    """The path P6 probes, whatever form the CodeAgent or the deployment view gave: "GET /health", a full URL,
    a curl command or a bare "health" (live run 2026-12-02: "GET /health" became http://127.0.0.1:57939GET /health,
    and no repair of the app could ever make that check pass)."""
    text = (value or "").strip()
    url = re.search(r"https?://[^/\s]+(/\S*)?", text)
    if url:
        return url.group(1) or "/"
    token = next((t for t in text.split() if t.upper() not in ("GET", "HEAD", "POST", "CURL", "-F", "-FS", "-S")), "")
    if not token or not re.match(r"^/?[A-Za-z0-9_./?=&%-]+$", token):
        return None
    return token if token.startswith("/") else "/" + token


_PY = ("python", "python3")
_APP_MODULE = re.compile(r"^app(\.[a-z_][a-z0-9_]*)*$")
_APP_FILE = re.compile(r"^app(/[a-z_][a-z0-9_]*)*\.py$")
_ASGI = re.compile(r"^app(\.[a-z_][a-z0-9_]*)*:[A-Za-z_][A-Za-z0-9_]*$")
_ARG = re.compile(r"^[A-Za-z0-9_.:/=,@+-]+$")  # plain options and values, nothing a shell would interpret


def command_problem(run: str) -> str | None:
    """Why the start command is not allowed, or None. The LLM proposes it and the smoke test (and `run.sh`)
    execute it, so it may only start the generated app: `python -m app…`, `python app/….py` or
    `uvicorn app…:app` (also as `python -m uvicorn`), followed by plain arguments."""
    try:
        cmd = shlex.split(run)
    except ValueError as e:
        return f"cannot parse the start command ({e})"
    if cmd[:1] == ["uvicorn"] or (cmd[:1] and cmd[0] in _PY and cmd[1:3] == ["-m", "uvicorn"]):
        rest = cmd[1:] if cmd[0] == "uvicorn" else cmd[3:]
        ok = bool(rest) and bool(_ASGI.match(rest[0]))
    elif cmd[:1] and cmd[0] in _PY and cmd[1:2] == ["-m"]:
        rest = cmd[3:]
        ok = len(cmd) > 2 and bool(_APP_MODULE.match(cmd[2]))
    elif cmd[:1] and cmd[0] in _PY:
        rest = cmd[2:]
        ok = len(cmd) > 1 and bool(_APP_FILE.match(cmd[1]))
    else:
        return f"start command must run the generated app with python or uvicorn, got {run!r}"
    if not ok:
        return f"start command must start the generated `app` package, got {run!r}"
    bad = [a for a in rest if not _ARG.match(a)]
    return f"start command has arguments that are not allowed: {bad}" if bad else None


def default_command(kind: str, port: int | None = None) -> str:
    return f"uvicorn app.main:app --port {port or DEFAULT_PORT}" if kind == "web" else "python -m app.main"


def _container_target(model: ProjectModel) -> tuple[str | None, str | None]:
    """(node ID, artifact ID) of the container that runs the app; falls back to the first container."""
    for aid, a in sorted(model.artifacts.items()):
        if a.node in model.nodes and model.nodes[a.node].kind in ("container", "execution_env"):
            return a.node, aid
    nid = next((n for n, node in sorted(model.nodes.items()) if node.kind == "container"), None)
    return nid, None


def container_command(entry: Entry) -> list[str]:
    """The start command inside a container: a web server must listen on all interfaces."""
    cmd = shlex.split(entry.run)
    if entry.kind == "web" and cmd and cmd[0] == "uvicorn" and "--host" not in cmd:
        cmd += ["--host", "0.0.0.0"]
    return cmd


def command_port(run: str) -> int | None:
    """The `--port N` / `--port=N` of a start command, if it names one."""
    cmd = shlex.split(run)
    for i, arg in enumerate(cmd):
        value = cmd[i + 1] if arg == "--port" and i + 1 < len(cmd) else arg[7:] if arg.startswith("--port=") else ""
        if value.isdigit():
            return int(value)
    return None


def resolve_port(model: ProjectModel, entry: Entry) -> int | None:
    """The one port the deployment files and the smoke test both use. The start command wins (it is what
    really runs), then the entry point's port, then the container node's; a web app defaults to 8000."""
    nid, _ = _container_target(model)
    node = model.nodes.get(nid) if nid else None
    node_port = next((int(p.split(":")[-1]) for p in (node.ports if node else []) if p.split(":")[-1].isdigit()), None)
    port = command_port(entry.run) or entry.port or node_port
    return port or (DEFAULT_PORT if entry.kind == "web" else None)


def render_deploy(model: ProjectModel, entry: Entry) -> dict[str, str]:
    nid, aid = _container_target(model)
    node = model.nodes.get(nid) if nid else None
    trace = ", ".join(x for x in (aid, nid) if x) or "no deployment element"
    image = (node.image if node and node.image and node.image.startswith("python") else None) or DEFAULT_IMAGE
    port = resolve_port(model, entry)
    health = entry.health or health_path(node.healthcheck if node else None)
    cmd = container_command(entry)
    service = (node.name if node else "app").lower().replace(" ", "-") or "app"

    docker = [f"# trace: {trace}", "# Generated by the environment (P6) from the deployment view.",
              f"FROM {image}", "WORKDIR /srv", "ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1",
              "COPY 03-code/requirements.txt ./requirements.txt",
              "RUN pip install --no-cache-dir -r requirements.txt", "COPY 03-code/ ./"]
    if entry.kind == "web" and port:
        docker.append(f"EXPOSE {port}")
        if health and health.startswith("/"):
            docker.append(f'HEALTHCHECK --interval=10s --timeout=3s CMD python -c "import urllib.request; '
                          f"urllib.request.urlopen('http://localhost:{port}{health}')\"")
    docker.append("CMD " + json.dumps(cmd))  # exec form is a JSON array: quotes and backslashes escaped

    compose = [f"# trace: {trace}", "services:", f"  {service}:",
               "    build:", "      context: ..", "      dockerfile: 05-deploy/Dockerfile"]
    if entry.kind == "web" and port:
        compose += ["    ports:", f'      - "{port}:{port}"']
    if node and node.env:
        # a JSON string is a valid YAML double-quoted scalar; Python's repr is not (e.g. "it's")
        compose += ["    environment:"] + [f"      {json.dumps(k)}: {json.dumps(v)}" for k, v in sorted(node.env.items())]
    if entry.kind == "cli":
        compose += ["    stdin_open: true", "    tty: true"]

    run_sh = ["#!/usr/bin/env sh", f"# trace: {trace}",
              "# Run without Docker: a virtual environment next to the code.", "set -e",
              'cd "$(dirname "$0")/../03-code"', "python3 -m venv .venv", ". .venv/bin/activate",
              "pip install -q -r requirements.txt", f'exec {entry.run} "$@"']

    usage_docker = (f"docker compose -f 05-deploy/compose.yaml up --build\n# then open http://localhost:{port}/"
                    if entry.kind == "web" else
                    f"docker compose -f 05-deploy/compose.yaml run --rm {service} {' '.join(cmd)} --help")
    readme = [f"# Running {model.meta.name}", "",
              f"Generated in P6 from the deployment view ({trace}). Kind: **{entry.kind}**.", "",
              "## With Docker", "", "```sh", usage_docker, "```", "",
              "## Without Docker", "", "```sh", "sh 05-deploy/run.sh" + ("" if entry.kind == "web" else " --help"),
              "```", ""]
    if health:
        readme += [f"Health check: `{health}`" + (f" on port {port}" if port else ""), ""]
    return {f"{DEPLOY_DIR}/Dockerfile": "\n".join(docker) + "\n",
            f"{DEPLOY_DIR}/compose.yaml": "\n".join(compose) + "\n",
            f"{DEPLOY_DIR}/run.sh": "\n".join(run_sh) + "\n",
            f"{DEPLOY_DIR}/README.md": "\n".join(readme)}
