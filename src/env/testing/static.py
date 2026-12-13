"""Static checks of the generated app's code, run by the environment after every code write (ADR 0035).

The agents do not run them as tools: a check the system always runs is a guarantee, and its findings go back to the
agent in its next call. Two kinds, both cheap and deterministic:
- undefined names (pyflakes): a NameError the tests would only find at run time, or not at all;
- unsafe code (NFR-02): eval/exec, shell commands, a secret written into the source.
"""

# implements: NFR-02, ENV-31

import ast
import re

SECRET = re.compile(r"""(?i)\b(api[_-]?key|secret|password|token)\b\s*=\s*["'][A-Za-z0-9_\-]{16,}["']""")


def undefined_names(rel: str, source: str) -> list[str]:
    try:
        from pyflakes.api import check
        from pyflakes.reporter import Reporter
    except ImportError:  # the check is an addition: without pyflakes the other checks still run
        return []
    import io
    out, err = io.StringIO(), io.StringIO()
    check(source, rel, Reporter(out, err))
    return [f"{rel}: {line.split(':', 3)[-1].strip()}" for line in out.getvalue().splitlines()
            if "undefined name" in line]


def unsafe(rel: str, source: str) -> list[str]:
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []
    found = []
    for n in ast.walk(tree):
        if isinstance(n, ast.Call):
            f = n.func
            name = f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else ""
            mod = f.value.id if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) else ""
            if name in ("eval", "exec") and not mod:
                found.append(f"{rel}:{n.lineno}: {name}() runs arbitrary code — not allowed in the app")
            elif mod == "os" and name in ("system", "popen"):
                found.append(f"{rel}:{n.lineno}: os.{name}() runs a shell command — not allowed in the app")
            elif mod == "subprocess" or any(k.arg == "shell" for k in n.keywords):
                found.append(f"{rel}:{n.lineno}: the app may not start other programs (subprocess / shell=True)")
    for i, line in enumerate(source.splitlines(), 1):
        if SECRET.search(line):
            found.append(f"{rel}:{i}: a secret written into the source — read it from the environment instead")
    return found


def code_problems(files: dict[str, str]) -> list[str]:
    """Undefined names and unsafe code in the app's Python files (paths relative to 03-code)."""
    out: list[str] = []
    for rel, text in sorted(files.items()):
        if rel.endswith(".py"):
            out += undefined_names(rel, text) + unsafe(rel, text)
    return out
