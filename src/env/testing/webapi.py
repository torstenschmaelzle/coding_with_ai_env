"""The HTTP interface of a generated web app, read from its FastAPI route decorators — never its bodies.

System test cases (ADR 0025) need to know which requests exist. The design does not model the routes (the entry
point is glue, `code.entrypoint`), so they are read from `03-code/app/main.py` and `app/web/*.py` with `ast`:
method, path, handler parameters and the fields of the request models. That is the interface of the web layer;
the handler bodies stay hidden (oracle firewall, ADR 0008). No routes → not a web app → no system cases.
"""

# implements: ENV-40

import ast
from pathlib import Path

METHODS = ("get", "post", "put", "patch", "delete")


def _str(node: ast.AST | None) -> str | None:
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def _kw(call: ast.Call, name: str) -> str | None:
    return next((_str(k.value) for k in call.keywords if k.arg == name), None)


def _routes(tree: ast.Module) -> tuple[list[str], list[str]]:
    """(route lines, request model lines) of one module."""
    prefixes: dict[str, str] = {}  # variable bound to FastAPI()/APIRouter(prefix=…) -> path prefix
    models, routes = [], []
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
            fn = node.value.func
            name = fn.id if isinstance(fn, ast.Name) else fn.attr if isinstance(fn, ast.Attribute) else ""
            if name in ("FastAPI", "APIRouter"):
                for t in node.targets:
                    if isinstance(t, ast.Name):
                        prefixes[t.id] = _kw(node.value, "prefix") or ""
        if isinstance(node, ast.ClassDef) and any(isinstance(b, ast.Name) and b.id == "BaseModel" for b in node.bases):
            fields = [f"{s.target.id}: {ast.unparse(s.annotation)}" for s in node.body
                      if isinstance(s, ast.AnnAssign) and isinstance(s.target, ast.Name)]
            models.append(f"{node.name}({', '.join(fields)})")
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for d in node.decorator_list:
            if not (isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute) and d.func.attr in METHODS
                    and isinstance(d.func.value, ast.Name) and d.func.value.id in prefixes):
                continue
            path = _str(d.args[0]) if d.args else _kw(d, "path")
            if path is None:
                continue
            args = [a for a in node.args.args if a.arg not in ("self", "request")]
            params = ", ".join(f"{a.arg}: {ast.unparse(a.annotation)}" if a.annotation else a.arg for a in args)
            status = next((ast.unparse(k.value) for k in d.keywords if k.arg == "status_code"), None)
            routes.append(f"{d.func.attr.upper()} {prefixes[d.func.value.id]}{path}  ({params})"
                          + (f"  status_code={status}" if status else ""))
    return routes, models


def web_api(code_root: Path | str) -> str:
    """The routes and request models of the web app under `code_root` (`03-code`), or "" if it is not one."""
    root = Path(code_root) / "app"
    files = [root / "main.py", *sorted((root / "web").glob("*.py"))] if root.exists() else []
    routes, models = [], []
    for f in files:
        if not f.is_file():
            continue
        try:
            r, m = _routes(ast.parse(f.read_text(encoding="utf-8")))
        except (SyntaxError, UnicodeDecodeError):
            continue
        routes += r
        models += m
    if not routes:
        return ""
    return "\n".join(["Routes (method path (handler parameters)):", *routes,
                      *(["Request models (JSON bodies):", *models] if models else [])])
