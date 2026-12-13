"""The running app as a user sees it (spec D6), for the TestAgent: every page's visible text, its forms (fields,
preset values, select options) and its links — anonymously, and once per seeded user through the app's own login
form.

The TestAgent never saw a page. Its system and regression tests guessed routes (`/tick`), value formats ("08:00"
where the form held "2026-12-08T08:00") and the login flow, and 9 of 14 regression tests reproduced nothing.
"""

# implements: ENV-40

import ast
import html
import re
import time
from html.parser import HTMLParser
from pathlib import Path

import httpx

from env.deploy.verify import _probe_http, _route_info, start_app

USER_KEYS = ("username", "user", "name", "login", "email")


class _Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.forms, self.links, self.text, self._skip, self._select = [], [], [], 0, None

    def handle_starttag(self, tag, attrs):
        a = {k: v or "" for k, v in attrs}
        if tag in ("script", "style"):
            self._skip += 1
        elif tag == "form":
            self.forms.append({"action": a.get("action", ""), "method": (a.get("method") or "get").lower(),
                               "fields": []})
        elif tag == "a" and a.get("href"):
            self.links.append(a["href"])
        elif tag in ("button", "input") and self.forms and a.get("name") and (
                (a.get("type") or "submit").lower() if tag == "button" else a.get("type", "").lower()) == "submit":
            # a click sends the clicked button's name and value, as a browser does; the first named one stands for
            # the click (tic-tac-toe 2026-12-11: `<button name="cell" value="4">` was left out, every move got 422)
            if not any(x["type"] == "submit" for x in self.forms[-1]["fields"]):
                self.forms[-1]["fields"].append({"name": a["name"], "type": "submit", "value": a.get("value", ""),
                                                 "options": []})
        elif tag in ("input", "textarea", "select") and self.forms and a.get("name"):
            if a.get("type", "").lower() in ("submit", "button", "reset", "image"):
                return
            field = {"name": a["name"], "type": (a.get("type") or tag).lower() if tag == "input" else tag,
                     "value": a.get("value", ""), "options": []}
            self.forms[-1]["fields"].append(field)
            if tag == "select":
                self._select = field
        elif tag == "option" and self._select is not None:
            self._select["options"].append(a.get("value", ""))
            if "selected" in a and not self._select["value"]:
                self._select["value"] = a.get("value", "")

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self._skip:
            self._skip -= 1
        elif tag == "select":
            self._select = None

    def handle_data(self, data):
        if not self._skip and data.strip():
            self.text.append(data.strip())


def parse_page(page: str) -> dict:
    """`{"text", "forms": [{"action", "method", "fields": [{"name", "type", "value", "options"}]}], "links"}`."""
    p = _Page()
    p.feed(page)
    return {"text": html.unescape(" ".join(p.text)), "forms": p.forms, "links": p.links}


def login_candidates(code_dir: Path | str) -> list[dict]:
    """Seeded accounts written in the app's code as dict literals with a user key and a password, both strings."""
    out = []
    for f in sorted(Path(code_dir).rglob("*.py")):
        try:
            tree = ast.parse(f.read_text(encoding="utf-8", errors="replace"))
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.Dict):
                continue
            pairs = {k.value: v.value for k, v in zip(node.keys, node.values)
                     if isinstance(k, ast.Constant) and isinstance(v, ast.Constant)
                     and isinstance(k.value, str) and isinstance(v.value, str)}
            user = next((pairs[k] for k in USER_KEYS if k in pairs), None)
            if user and "password" in pairs:
                out.append({"username": user, "password": pairs["password"], "role": pairs.get("role", "")})
    return out


def _render(path: str, who: str, page: dict) -> str:
    rows = [f"== GET {path} (as {who}) ==", page["text"][:400]]
    for f in page["forms"]:
        fields = ", ".join(f"{x['name']}({x['type']}" + (f"={x['value']!r}" if x["value"] else "")
                           + (f", options {x['options'][:6]}" if x["options"] else "") + ")" for x in f["fields"])
        rows.append(f"form {f['method'].upper()} {f['action'] or path}: {fields or '(no fields)'}")
    if page["links"]:
        rows.append("links: " + ", ".join(dict.fromkeys(page["links"]))[:300])
    return "\n".join(rows)


def _login(client: httpx.Client, pages: dict[str, dict], account: dict) -> bool:
    for path, page in pages.items():
        for f in page["forms"]:
            if not any(x["type"] == "password" for x in f["fields"]) or f["method"] != "post":
                continue
            data = {x["name"]: x["value"] for x in f["fields"]}
            for x in f["fields"]:
                if x["type"] == "password":
                    data[x["name"]] = account["password"]
                elif any(k in x["name"].lower() for k in USER_KEYS):
                    data[x["name"]] = account["username"]
            r = client.post(f["action"] or path, data=data)
            return r.status_code < 400
    return False


def page_map(project_root: Path | str, entry, first: list[str] | None = None, budget: int = 6000) -> str:
    """The app's pages as text, routes in `first` first, at most `budget` characters. "" for a command-line app;
    "(the app did not start: …)" when it does not answer — that is evidence too."""
    if getattr(entry, "kind", "cli") != "web":
        return ""
    root = Path(project_root)
    routes = sorted({r["path"] for r in _route_info(root, entry)
                     if "GET" in r["methods"] and "{" not in r["path"] and r.get("page", True)
                     and r["path"] != entry.health}) or ["/"]
    routes = [r for r in (first or []) if r in routes] + [r for r in routes if r not in (first or [])]
    try:
        app = start_app(root, entry)
    except (ValueError, RuntimeError) as e:
        return f"(the app did not start: {e})"
    try:
        ok, detail = False, "no answer within 20 s"
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline and app.alive() and not ok:  # an app that exits is not waited for
            ok, detail = _probe_http(f"{app.url.rstrip('/')}{entry.health or '/'}", 1)
        if not ok or not app.alive():
            lines = [x for x in app.log.read_text(encoding="utf-8", errors="replace").splitlines() if x.strip()]
            return f"(the app did not start: {lines[-1] if lines else detail})"
        out = []
        with httpx.Client(base_url=app.url.rstrip("/"), follow_redirects=True, timeout=5) as anon:
            pages = {p: parse_page(anon.get(p).text) for p in routes}
        out += [_render(p, "anonymous", pages[p]) for p in routes]
        roles = {}
        for acc in login_candidates(root / "03-code"):
            roles.setdefault(acc["role"], acc)
        for acc in roles.values():
            with httpx.Client(base_url=app.url.rstrip("/"), follow_redirects=True, timeout=5) as c:
                if _login(c, pages, acc):
                    out += [_render(p, acc["username"], parse_page(c.get(p).text)) for p in routes]
        return re.sub(r"\n{3,}", "\n\n", "\n\n".join(out))[:budget]
    finally:
        app.process.terminate()
        try:
            app.process.wait(timeout=5)
        except Exception:  # noqa: BLE001
            app.process.kill()
