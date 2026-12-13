"""Shared PlantUML helpers.

Every element links to its ID with PlantUML's labelled-link form `[[#ID label]]` so the *label itself*
becomes the clickable <a href="#ID"> in the SVG. A trailing `[[#ID]]` would instead print a stray
"#ID" text next to members, messages and association labels (Spike C, 2026-11-12).

Links are underlined via `text-decoration` on the SVG text; the UI hides that with CSS
(`svg a text { text-decoration: none }`). `skinparam hyperlinkUnderline false` is NOT used: PlantUML
1.2026.9 crashes with a NullPointerException on class diagrams when it is set.
"""

HIGHLIGHT = "#FFF3B0"

HEADER = """@startuml
!pragma layout smetana
skinparam shadowing false
skinparam hyperlinkColor #1d1d1b
skinparam defaultFontName Helvetica
skinparam defaultFontSize 14
skinparam roundCorner 6
skinparam ArrowColor #555555
skinparam BackgroundColor #FFFFFF"""


def alias(element_id: str) -> str:
    return element_id.replace("-", "_")


def text(value: str) -> str:
    """Make free text safe inside quotes and link labels: no quote, link or newline can break out."""
    return (value.replace('"', "'").replace("[[", "(").replace("]]", ")")
            .replace("\r", " ").replace("\n", " ").strip())


# Inside a link label `]` ends the link early ("list[Room]") and `{...}` is parsed as a tooltip and
# silently dropped ("{static}"). Numeric HTML entities display correctly; `~` escapes do not work for braces.
_LABEL_ESCAPES = str.maketrans({"&": "&#38;", "[": "&#91;", "]": "&#93;", "{": "&#123;", "}": "&#125;"})


_COMPARE = (("<=", "≤"), (">=", "≥"), ("!=", "≠"))


def guard(value: str) -> str:
    """A guard such as "[<= 2 h]" for `alt`/`else` lines. PlantUML wraps the label in brackets itself and
    reads our own `[…]` as a link (the label vanishes) — so brackets are stripped, and the
    comparisons <= >= != become ≤ ≥ ≠ (checked against PlantUML's SVG output)."""
    v = text(value).strip().removeprefix("[").removesuffix("]").strip()
    for a, b in _COMPARE:
        v = v.replace(a, b)
    return v


def link(element_id: str, label: str) -> str:
    return f"[[#{element_id} {text(label).translate(_LABEL_ESCAPES)}]]"


def color(element_id: str, highlight_ids) -> str:
    return f" {HIGHLIGHT}" if element_id in highlight_ids else ""


def wrap(title: str, body: list[str]) -> str:
    return "\n".join([HEADER, f"title {text(title)}", *body, "@enduml"]) + "\n"
