"""Prompt files: `prompts/<name>.md` with a version header, a `## system` and a `## user` section.

The version is part of the LLM cache key, so editing a prompt without bumping the version would replay
stale answers — bump it on every change. The `[prompt:<name>]` marker in the system text names the
prompt in logs (and lets tests script responses).
"""

import re
from functools import cache
from importlib.resources import files

from env.llm.client import Prompt

HEADER = re.compile(r"^---\s*\nversion:\s*(\d+)\s*\n---\s*\n", re.S)


@cache
def load_prompt(name: str) -> Prompt:
    text = files("env.agents").joinpath("prompts", f"{name}.md").read_text(encoding="utf-8")
    m = HEADER.match(text)
    if not m:
        raise ValueError(f"prompt {name}: missing '---\\nversion: N\\n---' header")
    body = text[m.end():]
    system, user = body.split("## user", 1)
    system = system.replace("## system", "", 1).strip()
    return Prompt(name=name, version=int(m.group(1)), system=f"[prompt:{name}]\n{system}", user=user.strip())
