# Lessons

## A step that changes generated code never drops anything silently (2026-12-06)

**Pattern:** the design merge rebuilt each agent file inside the design skeleton, branch by branch. Anything no
branch handled (a class constant, a `try:` import block, a nested class, a field default) vanished without a word.
Room booking film: `PageRenderer.TIME_SLOTS` was dropped, the app did not import, and every fix call failed the same
way because the agents never learned what happened.

**Rule:** deterministic code may refuse what an agent wrote, but only with a stated reason the agent sees. Every
merge ends with a safety net: each name the agent's file defines is in the result or named in a refusal; otherwise
it is reported as a merge bug. Tests for such a step use what a real model writes, not only tidy fixtures.
