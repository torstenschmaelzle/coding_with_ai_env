# Final fix round (branch feat/final-fixes, 2026-12-12)

Causes from the final run (docs/report-notes/showcase-findings-2026-12-12.md, F1–F8). Each fix gets a
regression test; full suite green before the rerun.

- [ ] F1 test imports: allow a local stand-in server (http.server); report dropped imports to the next attempt
- [ ] F3 change sets can modify, add and remove business rules
- [ ] F4 ChangeAnalyst sees approved clarifications; a crash/500 is always a defect
- [ ] F2 refinement in a ticket cannot remove or rename elements outside the ticket; code update rewrites files that import removed modules
- [ ] F5 repair merge discards only the file with a design gap, keeps the other fixes
- [ ] F7 drift ticket scope limited to what drifted
- [ ] F8 L6 class ID vs name; [*] start state; python-multipart allowed
- [ ] F6 diagnose "repair reported but not applied"
- [ ] full suite, commit, rerun three scenarios (developer decisions by Claude, tickets chosen after P7)
