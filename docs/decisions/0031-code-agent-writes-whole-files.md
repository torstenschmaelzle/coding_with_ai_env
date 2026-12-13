# 0031 — The CodeAgent writes whole class files; the parser holds them to the design

- **Status:** Proposed
- **Amends:** [ADR 0013](0013-agent-output-contract.md) (code as bodies inside a draft schema), implementation plan §2.1 ("skeleton-then-bodies")
- **Date:** 2026-12-05
- **Deciders:** Torsten, Valeria (to confirm)
- **Affects criteria:** C5, C7; ENV-30, ENV-31

## Context

Since W2 the CodeAgent answered with one body per method inside JSON, and code put each body into the design
skeleton. The skeleton guaranteed the structure by construction. The room booking run on 5 Dec (DeepSeek) showed
the cost: bodies came back with a flush first line and the rest indented, so methods stayed stubs; the agent saw
its class one method at a time; helpers needed a separate `signature` field. The RepairAgent (ADR 0028) already
writes whole files and is checked afterwards, and that works.

## Decision

- The CodeAgent returns the **whole class file** as ordinary Python (`{"source": …}`), starting from the skeleton.
- `merge_class_file` parses it and keeps the design's structure: class header, fields, every designed signature
  and its `# trace:` comment come from the skeleton; the file gives method bodies, private helper methods, private
  module helpers, UPPER_CASE constants and imports (same allowlist as before).
- **Only the design may be public.** A public method, field, function or class the design lacks, a changed
  designed signature, a forbidden import or (for a new file) a missing designed method is a problem. All problems
  go back to the agent once; what is still wrong after that is left out and named in the warnings.
- A change (repair, ticket) sends the current file and gets the whole file back; untouched methods keep their code.
- The older body-by-body answer is still accepted, so recorded answers and scripted tests keep working.

## Consequences

- No Python inside JSON fragments: no indentation or escaping losses; the agent writes coherent files.
- Traceability and drift detection are unchanged: they read the same skeleton structure.
- A public method a fix needs is no longer added with a design ticket; the agent is told to make it private.
- Prompt `code.class` v8: recorded P4 answers no longer replay, so the next run generates P4 live.
