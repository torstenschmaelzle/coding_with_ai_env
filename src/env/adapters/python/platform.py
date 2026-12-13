"""What the Python adapter can build — the single source of truth for P1 (requirements) and P4 (code).

The CodeAgent enforces `ALLOWED_THIRD_PARTY` and `GLUE_PATHS`; `PLATFORM` says the same in words for the
RequirementsAgent, so requirements are only written for apps this environment can build and pytest can test.
`platform_conflicts` is the deterministic backstop: it finds what a description asks for outside the platform,
so P1 asks about it even when the LLM did not (live run 2026-12-01: a localStorage to-do app whose tests
could never pass).
"""

# implements: ENV-11, ENV-13

import re

from env.adapters.base import PlatformConflict

# python-multipart: FastAPI needs it for form posts, so every form app asked for it (2026-12-12: dropped each time)
ALLOWED_THIRD_PARTY = {"fastapi", "uvicorn", "pydantic", "jinja2", "httpx", "starlette", "python-multipart"}
GLUE_PATHS = re.compile(r"^app/(main\.py|web/[a-z0-9_]+\.py|templates/[a-z0-9_-]+\.html|static/[a-z0-9_.-]+)$")

PLATFORM = f"""\
Python 3 only. The environment builds exactly one of:
- a web app: a FastAPI server (app/main.py, app/web/*.py) that renders Jinja2 templates (app/templates/*.html)
  and serves static files (app/static/*: HTML, CSS, small JavaScript for presentation only). All behaviour
  that must be tested runs in Python on the server, behind HTTP endpoints.
- a command-line program (python -m app ...) that reads input and prints output.
Data that must be kept is stored on the server in a JSON file or SQLite (sqlite3), both from the Python
standard library. Browser-only state is not possible: no localStorage, sessionStorage, IndexedDB or cookies as
the only store.
Libraries: the Python standard library plus {", ".join(sorted(ALLOWED_THIRD_PARTY))}. Nothing else is installed.
Tests are pytest tests against the Python code (classes, functions, HTTP endpoints through FastAPI's
TestClient); behaviour that only exists in the browser (JavaScript, clicks, rendering) cannot be tested.
Not possible: other languages (JavaScript or TypeScript app logic, Java, Kotlin, Swift, C#, Go, ...),
JavaScript frameworks (React, Vue, Angular, Svelte, ...), Node.js, mobile or native apps, desktop GUIs,
browser extensions, and any build step (npm, webpack, ...)."""

_STORE = "data stored on the server in a JSON file or SQLite (Python standard library)"
_WEB = "a FastAPI web app whose pages are server-rendered HTML/CSS and whose behaviour is Python"
_I = re.I
# (pattern, flags, what it is, what is built instead). Names that are also English words (React, Swift, Go)
# match case-sensitively only.
_RULES: list[tuple[str, int, str, str]] = [
    (r"\blocal\s*storage\b", _I, "browser localStorage", _STORE),
    (r"\bsession\s*storage\b", _I, "browser sessionStorage", _STORE),
    (r"\bindexed\s*db\b", _I, "IndexedDB", _STORE),
    (r"\b(?:persist\w*|stor(?:e|ed|es|ing)|sav(?:e|ed|es|ing)|kept|keep|live|lives)\s+(?:only\s+)?"
     r"(?:locally\s+)?in\s+(?:the\s+)?(?:user'?s?\s+)?browser\b", _I, "data kept in the browser", _STORE),
    (r"\b(?:stor\w*|sav\w*|kept|keep\w*|persist\w*|state)\s+(?:only\s+)?(?:in|as|with)\s+(?:a\s+|the\s+)?cookies?\b"
     r"|\bcookies?[- ]only\b", _I, "state kept only in cookies", _STORE),
    (r"\b(?:React(?:JS)?|react\.js|Vue(?:\.js)?|vue\.js|Angular(?:JS)?|Svelte(?:Kit)?|Next\.js|Nuxt|Ember\.js|jQuery)\b",
     0, "a JavaScript framework (React, Vue, Angular, Svelte, …)",
     "server-rendered HTML pages (FastAPI + Jinja2), no JavaScript framework"),
    (r"\bnode\.?js\b|\bexpress(?:\.js)?\s+(?:server|backend|app|api)\b|\bnpm\b|\bdeno\b", _I, "Node.js / npm",
     "a Python FastAPI server"),
    (r"\btype\s*script\b", _I, "TypeScript", "Python"),
    (r"\b(?:plain|vanilla|pure)\s+(?:html\s*,?\s*)?(?:css\s*,?\s*)?(?:and\s+)?(?:javascript|js)\b"
     r"|\b(?:in|with|using)\s+(?:plain\s+)?(?:javascript|js)\b|\bjavascript\s+(?:app|application|logic|code)\b",
     _I, "app logic in JavaScript", "app logic in Python on the server; HTML/CSS only for presentation"),
    (r"\b(?:java|kotlin|golang|php|scala)\b|\bc\+\+|\bC#"
     r"|(?-i:\.NET\b|\bSwift(?:UI)?\b|\b(?:in|using)\s+(?:Go|Rust|Ruby)\b)",
     _I, "another programming language", "Python"),
    (r"\b(?:ios|android|flutter|react\s+native)\b|\b(?:mobile|smartphone|phone|native)\s+app\b"
     r"|\b(?:app|play)\s+store\b", _I, "a mobile app", "a web app (FastAPI) that also works in a phone's browser"),
    (r"\belectron\b|\bdesktop\s+(?:app|application|gui|program|client)\b|\b(?:tkinter|pyqt|pyside|wxpython)\b",
     _I, "a desktop application", "a web app (FastAPI) or a command-line program"),
    (r"\b(?:browser|chrome|firefox|edge)\s+(?:extension|add-?on|plugin)\b", _I, "a browser extension", _WEB),
    (r"\bprogressive\s+web\s+app\b|\bPWA\b|\bservice\s+worker\b|\boffline[- ]first\b", _I,
     "an offline browser app (PWA / service worker)", _WEB),
    (r"\b(?:webpack|vite|babel|parcel|yarn)\b", _I, "a build step", "static files served as they are, no build step"),
]
_COMPILED = [(re.compile(p, f), asked, instead) for p, f, asked, instead in _RULES]
_NEGATION = re.compile(r"\b(?:no|not|without|never|avoid|instead\s+of)\b", re.I)
_CLAUSE_END = re.compile(r"[.,;:!?()\n]")


def _negated(text: str, start: int) -> bool:
    """`Use Python, not Java` / `without React` — a term negated in its own clause is not asked for."""
    clause = _CLAUSE_END.split(text[:start])[-1]
    return bool(_NEGATION.search(clause))


def platform_conflicts(text: str) -> list[PlatformConflict]:
    """Every kind of thing `text` asks for that the Python platform cannot build, first occurrence each."""
    out: dict[str, PlatformConflict] = {}
    for rx, asked, instead in _COMPILED:
        for m in rx.finditer(text):
            if asked not in out and not _negated(text, m.start()):
                out[asked] = PlatformConflict(found=m.group(0).strip(), asked=asked, instead=instead)
    return sorted(out.values(), key=lambda c: text.find(c.found))
