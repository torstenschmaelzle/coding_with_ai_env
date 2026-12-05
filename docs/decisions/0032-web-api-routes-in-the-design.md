# 0032 — The web API is designed: every controller operation carries its route

- **Status:** Proposed
- **Date:** 2026-12-05
- **Deciders:** Torsten, Valeria (to confirm)
- **Affects criteria:** C1, C2, C5, C7; ENV-24, ENV-30, ENV-31

## Context

The class diagram had controllers (`RoomController.get_rooms()`), but no URLs. The entry point invented them in P4
and nobody reviewed them. In the room booking run on 5 Dec one staff-only `GET /api/rooms` served two needs (staff
manage rooms, students pick one to book); the tests written from the requirements needed both, and 26 tests could
not pass whatever the code did. The gap was in the design, but it only showed as red tests in P5.

## Decision

- `Operation.route` ("GET /api/rooms"). The DesignAgent gives every public operation of a «controller» in a web
  app its route; two kinds of user who need different data get two operations and two routes.
- The class diagram shows the route next to the operation, so it is reviewed in P2.
- Consistency rule **API** (blocks P2 like the others): in a design with routes, a public controller operation
  without one, a malformed route, the same route twice, or a `{parameter}` that the operation lacks is a finding.
  A design without any route (a CLI app) has no API findings.
- The skeleton's docstring and the interfaces name the route, so the CodeAgent and the TestAgent build from it.
- After P4 the parser checks the entry point: a designed route it does not serve goes back once, then is a warning.

## Consequences

- The API is decided once, in the design, instead of being read back from generated code.
- Prompts `design.classes` v3 and `code.entrypoint` v7: recorded answers no longer replay.
- Response shapes still follow the operation's return type; the route does not describe them further.
