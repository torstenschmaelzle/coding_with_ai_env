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
import inspect
def page(r):
    rc = getattr(r, "response_class", None)
    rc = getattr(rc, "value", rc)
    if getattr(rc, "media_type", "") == "text/html":
        return True
    try:
        src = inspect.getsource(r.endpoint)
    except (OSError, TypeError):
        return True
    return any(k in src for k in ("HTMLResponse", "RedirectResponse", "TemplateResponse"))
out = []
for r in getattr(app, "routes", []):
    dep = getattr(r, "dependant", None)
    if getattr(r, "methods", None) and r.path not in ("/docs", "/redoc", "/openapi.json", "/docs/oauth2-redirect"):
        out.append({"methods": sorted(r.methods - {"HEAD", "OPTIONS"}), "path": r.path,
                    "query": [q.name for q in getattr(dep, "query_params", [])], "page": page(r)})
print(json.dumps(out))
"""


def _route_info(root: Path, entry: Entry) -> list[dict]:
    """Every route of a web app: {"methods", "path", "query" (names of its query parameters)}."""
    target = next((a for a in shlex.split(entry.run) if re.match(r"^app(\.\w+)*:\w+$", a)), "app.main:app")
    try:
        r = subprocess.run([sys.executable, "-c", ROUTES, target], cwd=root / "03-code", env=_app_env(root),
                           capture_output=True, text=True, timeout=30)
        return json.loads(r.stdout.strip().splitlines()[-1]) if r.returncode == 0 and r.stdout.strip() else []
    except (subprocess.TimeoutExpired, ValueError, IndexError):
        return []


def _routes(root: Path, entry: Entry, info: list[dict] | None = None) -> list[str]:
    """The GET pages of a web app that need no parameters — every one of them must load (ADR 0015)."""
    info = _route_info(root, entry) if info is None else info
    return sorted({r["path"] for r in info if "GET" in r["methods"] and "{" not in r["path"]})


# where a page sends a user: a form's action or an htmx attribute (f-string / Jinja placeholders allowed)
_TARGET = re.compile(r"""\b(action|href|hx-get|hx-post|hx-put|hx-patch|hx-delete)\s*=\s*\\?["']([^"'?#\s]*)""", re.I)
_SLOT = re.compile(r"\{\{?[^{}]*\}?\}")


def form_check(code: Path, routes: list[dict]) -> Check:
    """Can a user reach every action from a page? Each POST/PUT/PATCH/DELETE route, and each GET page that takes
    query parameters, needs a form or htmx attribute on some page aimed at it. A plain form sends only GET and POST,
    so a PUT/DELETE route needs htmx (room booking 2026-12-05: 137 green tests, pages that loaded, and no form to
    pick a time or book a room — a user could not book anything). Only page routes count (`"page": False` marks a
    JSON API route: room booking 2026-12-06 had the API AND page routes with forms, and the check asked for both)."""
    seen: set[tuple[str, str]] = set()  # (attribute, target with every placeholder as "X")
    for f in Path(code).rglob("*"):
        if f.is_file() and "__pycache__" not in f.parts and f.suffix in (".py", ".html", ".htm", ".jinja", ".j2"):
            text = _SLOT.sub("X", f.read_text(encoding="utf-8", errors="replace"))  # "{{ b.id }}" has spaces
            seen |= {(attr.lower(), target.rstrip("/") or "/") for attr, target in _TARGET.findall(text)}
    missing = []
    # a JSON API route is for programs (the design's API, which the tests use); people use the page routes
    for r in [r for r in routes if r.get("page", True)]:
        path = re.compile("^" + re.sub(r"\\\{[^}]*\\\}", "[^/]+", re.escape(r["path"].rstrip("/") or "/")) + "$")
        for m in r["methods"]:
            if m == "GET" and not r.get("query"):
                continue  # a page: a link reaches it
            # a GET page is reached by a form or a link (room booking 2026-12-06: <a href="/book?room_id=…">Book</a>)
            attrs = {"GET": ("action", "hx-get", "href"), "POST": ("action", "hx-post")}.get(m, (f"hx-{m.lower()}",))
            if not any(a in attrs and path.match(t) for a, t in seen):
                missing.append(f"{m} {r['path']}")
    if not missing:
        return Check("every action has a form on a page", True, f"{len(routes)} route(s)")
    put = [x for x in missing if x.split()[0] in ("PUT", "PATCH", "DELETE")]
    return Check("every action has a form on a page", False,
                 "no page has a form for: " + ", ".join(missing) + " — a user cannot do these in the browser"
                 + (" (a plain HTML form sends only GET and POST: use a POST route such as …/delete, or htmx)"
                    if put else ""))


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


def _fill(field: dict) -> str:
    """What a person would type into an empty field (spec D7); a preset value is kept."""
    import datetime as _dt
    if field["value"]:
        return field["value"]
    tomorrow = (_dt.date.today() + _dt.timedelta(days=1)).isoformat()
    kind = field["type"]
    if kind == "select":
        return field["options"][0] if field["options"] else ""
    return {"checkbox": "on", "date": tomorrow, "time": "10:00", "datetime-local": f"{tomorrow}T10:00",
            "number": "1", "email": "test@example.com", "password": "secret123"}.get(kind, "test")


def form_submit_check(base: str, pages: list[str], timeout: float = 5, accounts: list[dict] = ()) -> Check:
    """Submit every form on `pages` like a browser, with one cookie jar (spec D7). A login form gets the first
    seeded account, and the pages are walked again logged in. Fails on a 5xx or a traceback in the answer, and on
    405/422 (the form and its route disagree); a 404 after an earlier delete form is an answer, not a crash."""
    import httpx
    from env.testing.pagemap import parse_page
    name, sent, bad = "every form submits without a server error", [], []
    acc = accounts[0] if accounts else None
    with httpx.Client(base_url=base, follow_redirects=True, timeout=timeout) as c:
        for logged_in in (False, True):
            for path in pages:
                try:
                    forms = parse_page(c.get(path).text)["forms"]
                except httpx.HTTPError as e:
                    bad.append(f"GET {path} → {type(e).__name__}")
                    continue
                for f in forms:
                    is_login = any(x["type"] == "password" for x in f["fields"])
                    if is_login and logged_in:
                        continue
                    data = {x["name"]: _fill(x) for x in f["fields"]}
                    if is_login and acc:
                        for x in f["fields"]:
                            if x["type"] == "password":
                                data[x["name"]] = acc["password"]
                            elif any(k in x["name"].lower() for k in ("username", "user", "name", "login", "email")):
                                data[x["name"]] = acc["username"]
                    method, action = f["method"].upper(), f["action"] or path
                    try:
                        r = c.request(method, action, **({"params": data} if method == "GET" else {"data": data}))
                    except httpx.HTTPError as e:
                        bad.append(f"{method} {action} → {type(e).__name__}")
                        continue
                    sent.append(f"{method} {action} → {r.status_code}")
                    if r.status_code >= 500 or "Traceback (most recent call last)" in r.text:
                        bad.append(f"{method} {action} → {r.status_code}")
                    elif r.status_code in (405, 422):  # the form does not send what its route takes: broken in
                        bad.append(f"{method} {action} → {r.status_code} (the form does not send what the route "
                                   "expects)")  # any browser (tic-tac-toe 2026-12-11: 422 passed as "no crash")
            if not acc:
                break
    if bad:
        return Check(name, False, "; ".join(bad)[:500])
    return Check(name, True, "; ".join(sent)[:500] or "no forms")


_SCRIPT = re.compile(r"<script(?![^>]*\bsrc=)([^>]*)>(.*?)</script>", re.S | re.I)
_JS_TYPE = re.compile(r"""\btype\s*=\s*["']?([^"'\s>]+)""", re.I)
_JINJA_BLOCK = re.compile(r"\{%.*?%\}|\{#.*?#\}", re.S)  # tags and comments render to nothing here
_JINJA_VALUE = re.compile(r"\{\{.*?\}\}", re.S)


def js_syntax_check(code: Path) -> Check:
    """Every inline page script parses (`node --check`). Jinja placeholders become `0` first."""
    import shutil as _sh
    import tempfile
    name = "page scripts parse"
    node = _sh.which("node")
    if not node:
        return Check(name, True, "skipped: Node.js is not installed")
    bad, n = [], 0
    with tempfile.TemporaryDirectory(prefix="env-js-") as tmp:
        for f in sorted(Path(code).rglob("*.html")):
            for i, (attrs, script) in enumerate(_SCRIPT.findall(f.read_text(encoding="utf-8", errors="replace"))):
                kind = (_JS_TYPE.search(attrs).group(1).lower() if _JS_TYPE.search(attrs) else "text/javascript")
                if not script.strip() or kind not in ("text/javascript", "application/javascript", "module"):
                    continue
                n += 1
                js = Path(tmp) / f"s{n}.js"
                js.write_text(_JINJA_VALUE.sub("0", _JINJA_BLOCK.sub("", script)), encoding="utf-8")
                r = subprocess.run([node, "--check", str(js)], capture_output=True, text=True, timeout=30, env=_env())
                if r.returncode:
                    err = next((x for x in r.stderr.splitlines() if "Error" in x), r.stderr.strip()[:200])
                    bad.append(f"{f.relative_to(code)} script {i + 1}: {err}")
    return Check(name, not bad, "; ".join(bad)[:500] if bad else f"{n} script(s) parse")


def _data_files(code: Path) -> dict[Path, bytes]:
    """Every file of the app that is not Python source: its data (JSON, SQLite, uploads), as it was."""
    return {f: f.read_bytes() for f in Path(code).rglob("*")
            if f.is_file() and f.suffix not in (".py", ".pyc") and "__pycache__" not in f.parts}


def _restore_data(code: Path, before: dict[Path, bytes]) -> None:
    """Put the app's data back as it was before the smoke check: what the check created goes, what it changed or
    deleted comes back. P6 commits and ships 03-code, so a check must leave no rows behind."""
    for f in _data_files(code):
        if f not in before:
            f.unlink()
    for f, content in before.items():
        if not f.is_file() or f.read_bytes() != content:
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(content)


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
        data = _data_files(code)  # the checks submit forms: the app's data is put back afterwards (review 2026-12-11)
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
                info = _route_info(root, entry)
                if makes_pages(code):
                    res.checks.append(form_check(code, [r for r in info if r["path"] != entry.health]))
                    from env.testing.pagemap import login_candidates
                    res.checks.append(form_submit_check(f"http://127.0.0.1:{port}",
                                                        _routes(root, entry, info)[:20] or ["/"],
                                                        accounts=login_candidates(code)))
                    res.checks.append(js_syntax_check(code))
                for path in [r for r in _routes(root, entry, info) if r not in ("/", entry.health)][:20]:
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
            _restore_data(code, data)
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
