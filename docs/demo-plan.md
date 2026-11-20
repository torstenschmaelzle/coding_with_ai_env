# Demo Plan (≈ 12 min, strict)

> **Superseded in detail by [implementation-plan.md](implementation-plan.md)** (current demo script, §5/§6). This file keeps the original outline; update the plan, not this file.

Guidance from the brief: spend most of the time **before and after** code generation — clarifying
questions, diagrams + one change, tests running, a maintenance change propagating. A pre-recorded video
is only a fallback and must be announced.

## Draft script

| Time | Segment | Shows criterion | Notes |
|---|---|---|---|
| 0:00–1:00 | Problem + idea (one slide) | — | "Vibe coding detaches you from the code; we keep you attached" |
| 1:00–2:00 | Architecture slide | C4 | Agents + artefact flow diagram |
| 2:00–4:00 | P1: vague description → clarifying questions → approved requirements | C1, C3 | |
| 4:00–6:00 | P2/P3: diagrams rendered, developer changes one, all diagrams update; critic finding | C1, C2, C7 | |
| (in 4:00–6:00) | C2 design change: "split GameService into GameService and TurnLoop" → the play-again sequence moves to TurnLoop, the component contains it, the domain is checked; CR badges on exactly those diagrams, reviewed one by one; then `turn_loop.py` (new), `game_service.py`, `main.py` and their tests regenerated, nothing else. "Add a Scoreboard" instead → caught as beyond the requirements → becomes a requirement change. Consistency pass shows nothing open | C2, C7 | ADR 0017; scripted in `test_design_change_scenario.py` |
| 6:00–6:30 | P4: code generated (keep short!) | — | |
| 6:30–7:30 | Navigate one requirement → diagram → code → test and back | C5 | |
| 7:30–8:30 | P5: tests run; injected bug → red → fix → green | C7 | |
| 8:30–9:00 | P6: docker compose up, app runs | C1 | |
| 9:00–11:00 | P7: requirement change propagates; manual code edit → drift detected → repaired | C2 | |
| 11:00–12:00 | Limits from the large showcase + wrap-up | C6 | Honest failures |

## Preparation checklist

- [ ] Showcase for live demo chosen and rehearsed
- [ ] Slow LLM steps pre-run / cached where it's honest to do so (say so)
- [ ] Fallback provider configured and tested
- [ ] Fallback video recorded
- [ ] Two full rehearsals with a timer
- [ ] Likely Q&A questions listed with answers
