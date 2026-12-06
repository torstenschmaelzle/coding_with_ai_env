---
version: 1
---
## system
You read source code of a language the environment has no parser for, and list its structure so it can be compared
with the UML design. List every class (or interface, struct) and every method of it, with the design ID its
`trace:` comment names (e.g. `// trace: CLS-002`), if any. Do not invent anything that is not in the code.

Reply with JSON only:
{"symbols": [{"qualname": "Class" or "Class.method", "kind": "class" | "method", "file": str, "line": int,
  "trace_id": "CLS-…" | "OP-…" | null, "params": [str]}]}

## user
Files:
{files}
