"""PlantUML → SVG with the local jar (no server, no Graphviz: smetana layout) and a content-hash cache.

Rendering costs ~1 s of JVM start-up per diagram, so unchanged diagrams are never rendered twice:
the cache key is sha256(jar version + PlantUML text).
"""

# implements: ENV-21

import hashlib
import os
import re
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]


class RenderError(RuntimeError):
    """PlantUML rejected the diagram; the message names the line (shown to the developer, ENV-05)."""


def find_jar() -> Path | None:
    env = os.environ.get("PLANTUML_JAR")
    if env and Path(env).is_file():
        return Path(env)
    jars = sorted((REPO / ".tools").glob("plantuml-*.jar"))
    return jars[-1] if jars else None


def to_svg(puml: str, cache_dir: Path | str = REPO / ".env-cache" / "svg", jar: Path | None = None) -> str:
    jar = jar or find_jar()
    if jar is None:
        raise RenderError("PlantUML jar not found — run: python scripts/fetch_plantuml.py (or set PLANTUML_JAR)")
    cache_dir = Path(cache_dir)
    key = hashlib.sha256(f"{jar.name}\n{puml}".encode()).hexdigest()
    cached = cache_dir / f"{key}.svg"
    if cached.exists():
        return scalable(cached.read_text(encoding="utf-8"))
    proc = subprocess.run(
        ["java", "-Djava.awt.headless=true", "-jar", str(jar), "-tsvg", "-pipe", "-nometadata", "-charset", "UTF-8"],
        input=puml.encode(), capture_output=True, timeout=60)
    svg = proc.stdout.decode("utf-8", errors="replace")
    if proc.returncode != 0:
        detail = proc.stderr.decode(errors="replace").strip()
        m = re.search(r"Error line (\d+)", detail) or re.search(r"line (\d+)", svg)
        where = f"line {m.group(1)}" if m else "unknown line"
        raise RenderError(f"PlantUML syntax error at {where}: {detail[:200] or 'see diagram source'}")
    cache_dir.mkdir(parents=True, exist_ok=True)
    cached.write_text(svg, encoding="utf-8")
    return scalable(svg)


def scalable(svg: str) -> str:
    """PlantUML fixes the size in an inline style and sets preserveAspectRatio="none": scaled to the page width,
    the height stayed and every letter was stretched (room booking run 13). The width/height attributes keep the
    natural size; the style no longer pins it and the aspect ratio is kept."""
    head_end = svg.find(">", svg.find("<svg"))
    if head_end < 0:
        return svg
    head = svg[:head_end]
    head = re.sub(r"(style=\"[^\"]*?)width:[^;\"]*;?", r"\1", head, count=1)
    head = re.sub(r"(style=\"[^\"]*?)height:[^;\"]*;?", r"\1", head, count=1)
    head = head.replace('preserveAspectRatio="none"', 'preserveAspectRatio="xMidYMin meet"')
    return head + svg[head_end:]
