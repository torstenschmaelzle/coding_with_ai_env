"""Does the deployment actually run? (P6, "the artefacts work")

`docker` mode: build the image from `05-deploy/Dockerfile`, start it, probe it, remove it.
`local` mode (no Docker daemon or registry): start the entry point the same way without a container.
Probe: a web app must answer its health path over HTTP within the timeout; a CLI must answer `--help`
with exit code 0. Secrets are never passed to the started process.
"""

# implements: ENV-51, NFR-02

import os
import shlex
import json
import re
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

from .render import DEFAULT_PORT, Entry, command_problem, container_command

SAFE_ENV = ("PATH", "HOME", "LANG", "LC_ALL", "SYSTEMROOT", "TMPDIR")


@dataclass
class Check:
    name: str
    ok: bool
    detail: str = ""
    blocking: bool = True  # a failed blocking check means: not deployed (ADR 0015); others are reported


TRACEBACK = "Traceback (most recent call last)"


@dataclass
class SmokeResult:
    mode: str  # docker | local
    checks: list[Check] = field(default_factory=list)
    log: str = ""

    @property
    def ok(self) -> bool:
        return bool(self.checks) and all(c.ok for c in self.checks if c.blocking)


def docker_available() -> bool:
    if not shutil.which("docker"):
        return False
    try:
        return subprocess.run(["docker", "info"], capture_output=True, timeout=15).returncode == 0
    except (subprocess.TimeoutExpired, OSError):
        return False


def _env(extra: dict | None = None) -> dict:
    env = {k: os.environ[k] for k in SAFE_ENV if k in os.environ}
    return env | {"PYTHONDONTWRITEBYTECODE": "1"} | (extra or {})


def _probe_http(url: str, timeout: float) -> tuple[bool, str]:
    deadline, last = time.monotonic() + timeout, ""
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=2) as r:
                return 200 <= r.status < 400, f"{url} → HTTP {r.status}"
        except Exception as e:  # not up yet
            last = f"{type(e).__name__}: {e}"
            time.sleep(0.5)
    return False, f"{url} did not answer within {timeout:.0f} s ({last})"


def _port_free(port: int) -> bool:
    with socket.socket() as s:
        try:
            s.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _with_port(cmd: list[str], port: int) -> list[str]:
    """`cmd` with its `--port` set to `port` (added if missing)."""
    out, i = [], 0
    while i < len(cmd):
        if cmd[i] == "--port":
            i += 2
            continue
        if not cmd[i].startswith("--port="):
            out.append(cmd[i])
        i += 1
    return out + ["--port", str(port)]


IN_USE = ("port {port} is already in use (the environment's own web UI runs on 8000 by default) — "
          "stop what is using it, or give the app another port in the deployment view")


def _command(entry: Entry) -> list[str]:
    """The start command with this interpreter: `python` and `uvicorn` run from the environment's Python."""
    cmd = shlex.split(entry.run)
    if cmd and cmd[0] in ("python", "python3"):
        cmd[0] = sys.executable
    elif cmd and cmd[0] == "uvicorn":
        cmd = [sys.executable, "-m", "uvicorn", *cmd[1:]]
    return cmd


def _app_env(root: Path) -> dict:
    env = _env({"PYTHONPATH": str(root / "03-code"), "HOME": str(root / ".env-run" / "home")})
    Path(env["HOME"]).mkdir(parents=True, exist_ok=True)
    return env


@dataclass
class RunningApp:
    process: subprocess.Popen
    port: int | None
    log: Path

    @property
    def url(self) -> str | None:
        return f"http://127.0.0.1:{self.port}/" if self.port else None

    def alive(self) -> bool:
        return self.process.poll() is None


def start_app(project_root: Path | str, entry: Entry) -> RunningApp:
    """Start a generated web app and keep it running, so the developer can open it after P6. It runs locally
    the way the container would, without secrets, on its port — or on a free one if that port is taken (the
    environment's own UI uses 8000). Output goes to `.env-run/app.log`."""
    root = Path(project_root)
    problem = command_problem(entry.run)
    if problem:
        raise ValueError(problem)
    if entry.kind != "web":
        raise ValueError("a command-line app has nothing to open; run it in a terminal")
    cmd, port = _command(entry), entry.port or DEFAULT_PORT
    if not _port_free(port):
        if "uvicorn" not in cmd[:3]:
            raise RuntimeError(IN_USE.format(port=port))
        port = _free_port()
    if "uvicorn" in cmd[:3]:
        cmd = _with_port(cmd, port)
    log = root / ".env-run" / "app.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    with open(log, "w", encoding="utf-8") as out:  # the child keeps its own handle
        p = subprocess.Popen(cmd, cwd=root / "03-code", env=_app_env(root), stdout=out, stderr=subprocess.STDOUT)
    return RunningApp(p, port, log)


PAGE_MARKS = re.compile(r"<!doctype html|<html|HTMLResponse|TemplateResponse", re.I)


def makes_pages(code: Path) -> bool:
    """Does the app show pages to people (HTML in its code or templates)? A pure JSON API does not, and may answer
    its home page with JSON."""
    for f in Path(code).rglob("*"):
        if "__pycache__" in f.parts or not f.is_file():
            continue
        if f.suffix in (".html", ".htm", ".jinja", ".j2"):
            return True
        if f.suffix == ".py" and PAGE_MARKS.search(f.read_text(encoding="utf-8", errors="replace")):
            return True
    return False


def page_check(url: str, timeout: float = 5) -> Check:
    """What a person gets who opens the home page in a browser: an HTML page, not JSON with HTML inside it (live run
    2026-12-05: every page of the crossword app answered {"html": "<!DOCTYPE html>…"} — 151 green tests, unusable)."""
    name = "home page is a web page (HTML) in the browser"
    try:
        req = urllib.request.Request(url, headers={"Accept": "text/html,application/xhtml+xml"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            kind, body = r.headers.get("Content-Type", ""), r.read(4000).decode(errors="replace")
    except urllib.error.HTTPError as e:
        return Check(name, False, f"HTTP {e.code}")
    except Exception as e:  # noqa: BLE001
        return Check(name, False, f"{type(e).__name__}: {e}")
    if not kind.startswith("text/html"):
        return Check(name, False, f"the browser gets {kind or 'no content type'}, not a page: {body[:120]!r} — "
                                  "pages people open must answer text/html; data for tests and scripts can be JSON "
                                  "(e.g. under /api/, or when the request asks for application/json)")
    if not re.search(r"<(html|body|main|div|h1|form|table|p)\b", body, re.I):
        return Check(name, False, f"text/html, but no HTML in it: {body[:120]!r}")
    return Check(name, True, kind)


def _get(url: str, timeout: float = 5) -> tuple[int | None, str]:
    """One GET: (status, body or error). A 4xx/5xx is an answer, not an exception."""
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.status, r.read(2000).decode(errors="replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read(2000).decode(errors="replace")
    except Exception as e:  # noqa: BLE001 — connection refused, reset, timeout
        return None, f"{type(e).__name__}: {e}"


ROUTES = """import importlib, json, sys
mod, _, attr = sys.argv[1].partition(":")
app = getattr(importlib.import_module(mod), attr or "app")
paths = {r.path for r in getattr(app, "routes", []) if "GET" in (getattr(r, "methods", None) or set())}
print(json.dumps(sorted(p for p in paths if "{" not in p and p not in ("/docs", "/redoc", "/openapi.json",
                                                                    "/docs/oauth2-redirect"))))
"""


def _routes(root: Path, entry: Entry) -> list[str]:
    """The GET pages of a web app that need no parameters — every one of them must load (ADR 0015)."""
    target = next((a for a in shlex.split(entry.run) if re.match(r"^app(\.\w+)*:\w+$", a)), "app.main:app")
    try:
        r = subprocess.run([sys.executable, "-c", ROUTES, target], cwd=root / "03-code", env=_app_env(root),
                           capture_output=True, text=True, timeout=30)
        return json.loads(r.stdout.strip().splitlines()[-1]) if r.returncode == 0 and r.stdout.strip() else []
    except (subprocess.TimeoutExpired, ValueError, IndexError):
        return []


def _crashed(output: str) -> str | None:
    """Where a Python traceback in `output` ended — the exception and the last frame — unless the program only
    hit the end of its (empty) input. Server log lines after the traceback are ignored."""
    if TRACEBACK not in output:
        return None
    tail = output[output.rindex(TRACEBACK):].splitlines()
    noise = (" ", "\t", "Traceback", "INFO:", "WARNING:", "During handling", "The above exception")
    exc = [l for l in tail if l.strip() and not l.startswith(noise)]
    if not exc or exc[0].startswith(("EOFError", "KeyboardInterrupt")):
        return None
    frames = [l.strip() for l in tail if l.strip().startswith("File ")]
    return "\n".join([*frames[-1:], exc[0]])


def _session(cmd: list[str], code: Path, env: dict, stdin: str, name: str, res: SmokeResult,
             timeout: float = 15) -> Check:
    """Run the CLI with `stdin` and then end of input: it must end on its own, without a traceback."""
    try:
        r = subprocess.run(cmd, cwd=code, env=env, input=stdin, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired as e:
        out = (e.stdout or b"").decode(errors="replace") if isinstance(e.stdout, bytes) else (e.stdout or "")
        res.log += f"\n--- {name} ---\n" + out[-1500:]
        words = [l.strip(" >:$") for l in out.replace(">", "\n").splitlines() if sum(ch.isalpha() for ch in l) >= 3]
        return Check(name, False, f"still running {timeout:.0f} s after its input ended — it does not end at EOF"
                     + (f" (it keeps printing: {words[-1][:120]!r})" if words else ""))
    out = r.stdout + r.stderr
    res.log += f"\n--- {name} ---\n" + out[-1500:]
    crash = _crashed(out)
    return Check(name, crash is None, crash or f"ended with exit code {r.returncode}")


def _local(root: Path, entry: Entry, timeout: float) -> SmokeResult:
    res = SmokeResult("local")
    code = root / "03-code"
    cmd = _command(entry)
    env = _app_env(root)
    if entry.kind == "web":
        port = entry.port or DEFAULT_PORT
        if "uvicorn" in cmd[:3]:
            # the check runs on a free port of its own: on the app's port it could reach the environment's UI
            port = _free_port()
            cmd = _with_port(cmd, port)
        elif not _port_free(port):
            res.checks.append(Check("app port is free", False, IN_USE.format(port=port)))
            return res
        p = subprocess.Popen(cmd, cwd=code, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        try:
            ok, detail = _probe_http(f"http://127.0.0.1:{port}{entry.health or '/'}", timeout)
            if ok and p.poll() is not None:  # something answered, but not the app: it has already exited
                ok, detail = False, f"the app exited (code {p.returncode}) and another program answered on port {port}"
            res.checks.append(Check("app answers its health check", ok, detail))
            if ok:
                ok2, detail2 = _probe_http(f"http://127.0.0.1:{port}/", 5)
                res.checks.append(Check("home page loads", ok2, detail2))
                if ok2 and makes_pages(code):
                    res.checks.append(page_check(f"http://127.0.0.1:{port}/"))
                for path in [r for r in _routes(root, entry) if r not in ("/", entry.health)][:20]:
                    status, body = _get(f"http://127.0.0.1:{port}{path}")
                    res.checks.append(Check(f"GET {path}", status is not None and status < 500,
                                            f"HTTP {status}" if status else body[:200]))
                if p.poll() is not None:
                    res.checks.append(Check("app keeps running", False, f"it exited with code {p.returncode}"))
        finally:
            p.terminate()
            try:
                full = p.communicate(timeout=5)[0] or ""
            except subprocess.TimeoutExpired:
                p.kill()
                full = ""
        res.log = full[-3000:]
        crash = _crashed(full)
        if crash:  # a page that failed with 500 leaves its traceback in the server output
            res.checks.append(Check("no error in the app's output", False, crash))
    else:
        try:
            r = subprocess.run([*cmd, "--help"], cwd=code, env=env, capture_output=True, text=True, timeout=timeout)
            res.checks.append(Check("CLI answers --help", r.returncode == 0, f"exit code {r.returncode}"))
            res.log = (r.stdout + r.stderr)[-3000:]
        except subprocess.TimeoutExpired:
            res.checks.append(Check("CLI answers --help", False, f"no answer within {timeout:.0f} s"))
        # really start it, with its input already at the end: a traceback is a crash, and a program that is
        # still running then can never end — the Number Guess app printed "Invalid input" forever on EOF
        res.checks.append(_session(cmd, code, env, "", "CLI starts and ends at the end of its input", res))
        if entry.smoke_input:  # one scripted session (from the CodeAgent), then the input ends
            res.checks.append(_session(cmd, code, env, "\n".join(entry.smoke_input) + "\n",
                                       f"CLI plays one scripted session ({len(entry.smoke_input)} input line(s))", res))
    return res


def _docker(root: Path, entry: Entry, timeout: float) -> SmokeResult:
    res = SmokeResult("docker")
    tag = f"env-{root.name.lower()}:latest"
    b = subprocess.run(["docker", "build", "-q", "-f", "05-deploy/Dockerfile", "-t", tag, "."], cwd=root,
                       capture_output=True, text=True, timeout=900)
    res.checks.append(Check("image builds", b.returncode == 0, tag if b.returncode == 0 else b.stderr[-500:]))
    res.log = (b.stdout + b.stderr)[-2000:]
    if b.returncode != 0:
        return res
    if entry.kind == "web":
        port = entry.port or DEFAULT_PORT
        host_port = port if _port_free(port) else _free_port()  # never collide with the environment's UI
        name = f"env-smoke-{root.name.lower()}"
        subprocess.run(["docker", "rm", "-f", name], capture_output=True)
        up = subprocess.run(["docker", "run", "-d", "--name", name, "-p", f"{host_port}:{port}", tag],
                            capture_output=True, text=True)
        res.checks.append(Check("container starts", up.returncode == 0,
                                up.stderr[-300:] or f"port {port} published on host port {host_port}"))
        if up.returncode == 0:
            ok, detail = _probe_http(f"http://127.0.0.1:{host_port}{entry.health or '/'}", timeout)
            res.checks.append(Check("app answers its health check", ok, detail))
            if ok and makes_pages(root / "03-code"):
                res.checks.append(page_check(f"http://127.0.0.1:{host_port}/"))
            res.log += subprocess.run(["docker", "logs", name], capture_output=True, text=True).stdout[-2000:]
        subprocess.run(["docker", "rm", "-f", name], capture_output=True)
    else:
        r = subprocess.run(["docker", "run", "--rm", tag, *container_command(entry), "--help"],
                           capture_output=True, text=True, timeout=timeout)
        res.checks.append(Check("CLI answers --help in the container", r.returncode == 0, f"exit code {r.returncode}"))
        res.log += (r.stdout + r.stderr)[-2000:]
    return res


def verify_deploy(project_root: Path | str, entry: Entry, mode: str = "auto", timeout: float = 30) -> SmokeResult:
    root = Path(project_root)
    problem = command_problem(entry.run)  # P4 already enforces this; never start anything else
    if problem:
        return SmokeResult(mode if mode != "auto" else "local", [Check("start command is allowed", False, problem)])
    if mode == "auto":
        mode = "docker" if docker_available() else "local"
    try:
        return _docker(root, entry, timeout) if mode == "docker" else _local(root, entry, timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        return SmokeResult(mode, [Check("deployment could be started", False, f"{type(e).__name__}: {e}")])
