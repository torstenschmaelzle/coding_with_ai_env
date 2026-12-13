# Scenario large-departure-board — run st-gallen-departure-board-8e985d (final rerun, 2026-12-13)

One run from P1 to the last ticket on one frozen version of the environment (commit `2d25f31`, branch
`feat/final-rerun`). No change was made to the environment during the run, no project file was edited by hand, and
no ticket was run again from a saved state. The folder holds the project at `26c6717`, the commit that closed the
last ticket that closed (CR-011); the ticket after it (CR-012) stopped and is only in the run log. Ticket texts, who
opened each and how it ended are in `00-input/tickets/`; every event is in `history/run-events.jsonl`. Times are UTC.

## Developer decisions outside the driver

- P1 in the browser: the developer answered the questions and sent the requirements back once (the stand-in data
  source gives scheduled date-times, not countdowns; the clocks need dates), then approved.
- CR-004 was filed as a bug; the ChangeAnalyst objected that no requirement says how the line is written. The
  developer agreed, changed its kind to requirement and answered its clarifying question;
  REQ-018 and BR-014 were added.
- CR-006: the repair found the cause but needed a design change first and opened CR-007 itself; the developer worked
  CR-007 in the browser. Once CR-007 was deployed, CR-006 could no longer be reproduced; the developer checked the
  live board and rejected CR-006 as fixed by CR-007.
- CR-009 and CR-010 stopped at P4 on the drift of the alias module; the developer approved at P4 so that P5 ran.
- Every ticket came from probing the deployed app against the real transport.opendata.ch API; after each closed
  ticket the deployed commit was started and checked by hand.

## Tickets

| Ticket | Kind | End | What it shows |
|---|---|---|---|
| CR-004 | requirement (filed as bug) | closed | The line showed the journey id (`012033`); now category and number (`IR 13`). |
| CR-005 | design (from the repair) | rejected | Not needed once CR-004 was a requirement. |
| CR-006 | bug | rejected as fixed by CR-007 | After CR-004 the live board showed no departures at all: the real adapter only called the abstract base. **Every test passed**, because tests use stand-in sources and P6 never calls the real API. Found by hand. |
| CR-007 | design (from the repair) | closed | The adapter gets its real API call; the live board works again. |
| CR-008 | bug | closed | An unknown stop showed an empty board (the API answers `station: null`); now 404 "Unknown stop". Checked live. |
| CR-009 | design | closed | Rename `DepartureCache` → `BoardCache`; the old name stayed as an alias module for seven test modules. |
| CR-010 | code | **closed by satisfying the letter of its test** | Remove the alias. The code change did not reach the files; P5's RepairAgent then rebuilt the alias under the name `"Departure" + "Cache"` so that the request test's text search found nothing. The seven test modules still import the old name. |
| CR-011 | drift | closed | The design follows the code (1 difference). |
| CR-012 | code | **stopped at P5** | A constant and a helper landed; type hints on the existing private method `_parse_time` cannot: the merge keeps the signature of every existing method, private ones included. |

## Checked by hand at the end

Real departures for St. Gallen and St. Gallen, Marktplatz with correct lines; unknown stop 404; empty stop 400; a
cold first request that exceeds the 5 s timeout answers stale and empty, as required. Seen, not ticketed: long-distance
trains show the API's zero-padded number (`EC 000190`).

## Driver log

### 08:32 UTC — driver pass: `no-tickets.json`
LLM mode: record (a scenario never replays cached answers)
| build | P2, P3 (apply), P2, P3 (apply), P2, P3 (apply), P2, P4, P5, P6 | P7 | 1 | 441946 | P3: applied 8 refinement finding(s): F1 missing_element, F2 missing_element, F3 missing_element, F4 missing_element, F5 inconsistency, F6 uncovered_requirement, F7 inconsistency, F8 unclear_responsibility; P3: applied 3 refinement finding(s): F1 inconsistency, F2 inconsistency, F3 unclear_responsibility; P3: applied 5 refinement finding(s): F1 inconsistency, F2 unclear_responsibility, F3 inconsistency, F4 inconsistency, F5 inconsistency | — |

driver exit 0


### 09:06 UTC — driver pass: `board-bug.json`
LLM mode: record (a scenario never replays cached answers)
| build | — | P7 | 0 | 441946 | — | — |
| bug | — | stopped at P7 · CR-004 open | 0 | 20184 | — | the ChangeAnalyst thinks CR-004 is a requirement change, not bug: No existing requirement or rule states how a departure line is derived from the external API; REQ-002 only requires a line field, and AC-004 uses a fake data source that already supplies 'B 1'. The requested rule that line = category + number and that 'name' is never shown is therefore new behaviour, not a violation of an existing requirement. |

driver exit 0


### 09:23 UTC — driver pass: `no-tickets.json`
LLM mode: record (a scenario never replays cached answers)
| build | P1, P2, P3 (apply), P2, P3 (apply), P2, P3 (apply), P2, P4, P5 (repair again), P5, P6 | P7 | 2 | 990334 | P3: applied 5 refinement finding(s): F1 inconsistency, F2 inconsistency, F3 missing_element, F4 inconsistency, F5 unclear_responsibility; P3: applied 2 refinement finding(s): F1 missing_element, F2 unclear_responsibility; P3: applied 3 refinement finding(s): F1 inconsistency, F2 inconsistency, F3 unclear_responsibility | — |

driver exit 0


### 10:13 UTC — driver pass: `board-bug.json`
LLM mode: record (a scenario never replays cached answers)
| build | — | P7 | 0 | 990334 | — | — |
| bug | — | P7 · CR-007 open | 0 | 134780 | — | — |

driver exit 0


### 11:12 UTC — driver pass: `no-tickets.json`
LLM mode: record (a scenario never replays cached answers)
| build | P2, P3 (apply), P2, P4, P5, P6 | P7 | 2 | 1659890 | P3: applied 3 refinement finding(s): F1 unclear_responsibility, F2 inconsistency, F3 inconsistency | — |

driver exit 0


### 12:20 UTC — driver pass: `board-bug2.json`
LLM mode: record (a scenario never replays cached answers)
| build | — | P7 | 0 | 1659890 | — | — |
| bug | P4, P5, P6 | P7 · CR-008 closed | 0 | 51818 | — | — |

driver exit 0


### 12:55 UTC — driver pass: `board-design.json`
LLM mode: record (a scenario never replays cached answers)
| build | — | P7 | 0 | 1711708 | — | — |
| design | P2 | stopped at P4 | 0 | 210887 | — | P4 drift: DepartureCache (app/departure_cache.py:8) is in the code but not in the design |

driver exit 0


### 14:38 UTC — driver pass: `no-tickets.json`
LLM mode: record (a scenario never replays cached answers)
| build | P5, P6 | P7 | 1 | 1922595 | — | — |

driver exit 0


### 15:12 UTC — driver pass: `board-code.json`
LLM mode: record (a scenario never replays cached answers)
| build | — | P7 | 0 | 1922595 | — | — |
| code | — | stopped at P4 | 0 | 64162 | — | P4 drift: DepartureCache (app/departure_cache.py:8) is in the code but not in the design |

driver exit 0


### 15:15 UTC — driver pass: `no-tickets.json`
LLM mode: record (a scenario never replays cached answers)
| build | P5, P6 | P7 | 2 | 2049413 | — | — |

driver exit 0


### 15:25 UTC — driver pass: `drift.json`
LLM mode: record (a scenario never replays cached answers)
| build | — | P7 | 0 | 2049413 | — | — |
| drift | P2, P3 (apply), P2, P3 (apply), P2, P3 (apply), P2, P4, P5, P6 | P7 · CR-011 closed | 1 | 379067 | P3: applied 3 refinement finding(s): F1 unclear_responsibility, F2 inconsistency, F5 naming; P3: applied 3 refinement finding(s): F1 inconsistency, F2 inconsistency, F4 inconsistency; P3: applied 4 refinement finding(s): F1 inconsistency, F2 missing_element, F3 inconsistency, F5 inconsistency | — |

driver exit 0


### 16:26 UTC — driver pass: `board-code2.json`
LLM mode: record (a scenario never replays cached answers)
| build | — | P7 | 0 | 2428480 | — | — |
| code | P4, P5 (repair again) | stopped at P5 | 6 | 640232 | — | P5 failing: {'key': '04-tests/regression TST-148', 'rid': None, 'regression': True, 'tests': ['TST-148'], 'count': 1, 'failure': 'Generated tests (04-tests/regression TST-148) fail: 1 test(s)\nTST-148 — CR-012: test_refactor_stationboard_limit_and_helpers (failed):\nassert (40 == 40 and \'def _ensure_known_stop\' in \'"""OpenDataTransportDataSource: Calls transport.opendata.ch /v1/stationboard and derives the line from category and n...s known (CR-008).\\n        if "station" in payload and not payload["station"]:\\n            raise UnknownStopError()\\n\' and \'def _parse_time\' in \'"""Open |

driver exit 0
