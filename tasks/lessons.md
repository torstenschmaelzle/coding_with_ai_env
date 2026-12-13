# Lessons

## Test the seams, and a new guard is tested against every scenario (2026-12-12, final run)

**Pattern:** the final run's stops all sat where two parts meet: refinement inside a ticket followed by a code update,
a repair merge followed by a design-gap undo, a drift ticket followed by the normal change propagation, a merge rule
for a bare field line meeting a line that already had a default. And one stop came from a guard added the same
morning (no network modules in tests) that blocked what a requirement explicitly asked for (a local stand-in).

**Rule:** when a step runs inside another (a ticket, a repair, a drift), ask what it may change there and limit it to
that. A new guard or allow-list is checked against what each scenario's requirements ask for before a live run, and
whatever a guard drops is told to the agent, never only logged.

## One rule for every loop, and no "locked" without a way out (2026-12-12)

**Pattern:** in the showcase runs the loops had 1, 2, 3 or 4 rounds and several ended on "no progress" or "made it
worse", so the agent that could fix a problem never got its next try. Locked artefacts (a code ticket's request
test) had no way to be corrected even when they were wrong, and a summary carried from the build skipped a loop in
every ticket.

**Rule:** every loop runs the same number of rounds, sees its earlier tries, and ends early only on success. Anything
the system locks needs a path for "this locked thing is wrong" that goes back to the agent that made it. When state
is carried from one pass to the next, check which "already done" flags it carries along.

## When an agent fails, ask why it could not succeed (2026-12-11)

**Pattern:** in the tic-tac-toe run every stop looked like a new bug, and fixing each one alone only moved the
failure to the next run. Seen from the agent, they were four causes: a limit that cut off a healthy answer (180 s
deadline); an answer format that could not express what we asked for (reconcile could rewrite, not remove, so it
left an empty REQ-014); missing information (a re-check told the DesignAgent THAT REQ-014 changed, not what); and a
problem caught later than where it was made (an empty requirement found at P6, where no agent can fix it).

**Rule:** for every stop ask: did the agent lack information, did our own system block it, did a needless limit cut it
off, or was the problem caught at a phase that cannot fix it? Fix that cause, and look for the same cause elsewhere.
Let a live run finish without mid-run fixes; classify afterwards.

**Two more (2026-12-11, attempt 3):** a check that parses what an agent writes accepts every valid layout of it
(a `# trace:` on the closing line of a wrapped statement is still the trace) — otherwise correct code is "missing"
and no repair can help. And a rule that lives only in a log is not a rule: if a run must never replay the cache, the
driver enforces it.

**And (2026-12-11, showcase run):** every loop needs a stop condition the agent can state, not only a cap — the
critic could not say "this does not matter", so refinement always ran to its cap. And every check must be at least
as strict as the user: a form check that does not click like a browser passes broken forms.

## A step that changes generated code never drops anything silently (2026-12-06)

**Pattern:** the design merge rebuilt each agent file inside the design skeleton, branch by branch. Anything no
branch handled (a class constant, a `try:` import block, a nested class, a field default) vanished without a word.
Room booking film: `PageRenderer.TIME_SLOTS` was dropped, the app did not import, and every fix call failed the same
way because the agents never learned what happened.

**Rule:** deterministic code may refuse what an agent wrote, but only with a stated reason the agent sees. Every
merge ends with a safety net: each name the agent's file defines is in the result or named in a refusal; otherwise
it is reported as a merge bug. Tests for such a step use what a real model writes, not only tidy fixtures.

## A new check runs against our own known-good code first (2026-12-11)

**Pattern:** the new P6 check that submits every form found a 500 in our *reference* app on its first run: after
the delete forms removed every item, adding one called `max()` on nothing. Six reference tests had passed, because
none of them deleted everything before adding. The "known-good" app was only known-good for the paths we tested.

**Rule:** a new environment check is run on the reference app and the fixtures before it judges generated apps. A
failure there is a real bug until proven otherwise: fix it with a regression test, never loosen the check.

## A fix is proven on the path that failed, not only by its own test (2026-12-12)

**Pattern:** the constructor fix had a passing regression test, and the next live pass stopped at P4 because of
it: the test covered a constructor with design classes only, the app had one with plain values (`base_url`). The
second version still missed a constructor without parameters. Three passes for one seam.

**Rule:** before a fix goes to a run, list the shapes the failing input can take (here: parts, plain values, no
parameters) and test each. Run a ticket again only from the saved state before it, on a worktree nothing else runs
from.

## Repair rounds that "change nothing" point at our merge, not at the agent (2026-12-13)

**Pattern:** six repair rounds rewrote three modules clean and the code stayed dirty; each round was reported as
"changed nothing". The agent was right every time; the merge kept the old import block.

**Rule:** when a repair names the right cause and the next run shows the same failure, compare the agent's answer
with the file on disk before blaming the agent. A deterministic step between them is the first suspect.
