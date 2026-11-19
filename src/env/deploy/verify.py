"""Does the deployment actually run? (P6, "the artefacts work")

`docker` mode: build the image from `05-deploy/Dockerfile`, start it, probe it, remove it.
`local` mode (no Docker daemon or registry): start the entry point the same way without a container.
Probe: a web app must answer its health path over HTTP within the timeout; a CLI must answer `--help`
with exit code 0. Secrets are never passed to the started process.
"""

# implements: ENV-51, NFR-02

import os
import shlex
import shutil
import socket
import subprocess
import sys
import time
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


@dataclass
class SmokeResult:
    mode: str  # docker | local
    checks: list[Check] = field(default_factory=list)
    log: str = ""

    @property
    def ok(self) -> bool:
        return bool(self.checks) and all(c.ok for c in self.checks)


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


def _local(root: Path, entry: Entry, timeout: float) -> SmokeResult:
    res = SmokeResult("local")
    code = root / "03-code"
    cmd = shlex.split(entry.run)
    if cmd and cmd[0] in ("python", "python3"):
        cmd[0] = sys.executable
    elif cmd and cmd[0] == "uvicorn":
        cmd = [sys.executable, "-m", "uvicorn", *cmd[1:]]
    env = _env({"PYTHONPATH": str(code), "HOME": str(root / ".env-run" / "home")})
    Path(env["HOME"]).mkdir(parents=True, exist_ok=True)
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
        finally:
            p.terminate()
            try:
                res.log = (p.communicate(timeout=5)[0] or "")[-3000:]
            except subprocess.TimeoutExpired:
                p.kill()
    else:
        try:
            r = subprocess.run([*cmd, "--help"], cwd=code, env=env, capture_output=True, text=True, timeout=timeout)
            res.checks.append(Check("CLI answers --help", r.returncode == 0, f"exit code {r.returncode}"))
            res.log = (r.stdout + r.stderr)[-3000:]
        except subprocess.TimeoutExpired:
            res.checks.append(Check("CLI answers --help", False, f"no answer within {timeout:.0f} s"))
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
