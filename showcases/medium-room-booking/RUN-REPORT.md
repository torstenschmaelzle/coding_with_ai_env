# Scenario medium-room-booking — run hsg-room-booking-bcafdf

Every driver pass of the run, in order. Before each ticket the project was saved; a ticket that stopped was
fixed in the environment (never in the project) and run again from that saved state, so the project holds only
the pass that closed. Ticket files are in `00-input/tickets/`.

Developer decisions outside the driver:

- P1 ran in the browser: three rounds of questions answered, then the draft was sent back once (most criteria named no current time, four named different ones) and approved with one fixed time and an injectable clock; the driver took over at P2.
- Code ticket: the ChangeAnalyst objected that the first version (CR-007) also changed a call between designed operations, i.e. the design; the developer agreed, rejected it in the browser and opened the narrower CR-008.


### 22:56 UTC — driver pass: `no-tickets.json`
LLM mode: record (a scenario never replays cached answers)

| step | gates passed | end state | rounds | tokens | developer decisions | problems |
|---|---|---|---|---|---|---|
| build | P2, P3 (apply), P2, P3 (apply), P2, P3 (apply), P2, P4, P5, P6 | P7 | 1 | 607986 | P2: approve sent 8 consistency finding(s) to the DesignAgent (Book a room: Repository.list_bookings_for_room_on answers its caller with Booking (message MSG-010), but the class diagram declares list_bookings_for_room_on(…) -> list[C2]. Code and tests are built from both views, so they cannot agree: the sequence must return what the operation declares (or the operation must change); Book a room: Repository.list_bookings_for_user answers its caller with Booking (message MSG-012), but the class diagram declares list_bookings_for_user(…) -> list[C2]. Code and tests are built from both views, so they cannot agree: the sequence must return what the operation declares (or the operation must change); Book a room: Repository.save_booking answers its caller with Booking (message MSG-016), but the class diagram declares save_booking(…) -> C2. Code and tests are built from both views, so they cannot agree: the sequence must return what the operation declares (or the operation must change); Book a room: BookingService.book_room answers its caller with Booking (message MSG-017), but the class diagram declares book_room(…) -> C2. Code and tests are built from both views, so they cannot agree: the sequence must return what the operation declares (or the operation must change); Book a room: Repository.list_bookings_for_room_on answers its caller with Booking (message MSG-010), but the class diagram declares list_bookings_for_room_on(…) -> list[C2]. Code and tests are built from both views, so they cannot agree: the sequence must return what the operation declares (or the operation must change); Book a room: Repository.list_bookings_for_user answers its caller with Booking (message MSG-012), but the class diagram declares list_bookings_for_user(…) -> list[C2]. Code and tests are built from both views, so they cannot agree: the sequence must return what the operation declares (or the operation must change); Book a room: Repository.save_booking answers its caller with Booking (message MSG-016), but the class diagram declares save_booking(…) -> C2. Code and tests are built from both views, so they cannot agree: the sequence must return what the operation declares (or the operation must change); Book a room: BookingService.book_room answers its caller with Booking (message MSG-017), but the class diagram declares book_room(…) -> C2. Code and tests are built from both views, so they cannot agree: the sequence must return what the operation declares (or the operation must change)); P3: applied 7 refinement finding(s): F1 missing_element, F2 inconsistency, F3 missing_element, F4 inconsistency, F5 missing_element, F6 missing_element, F7 naming; P2: approve sent 26 consistency finding(s) to the DesignAgent (REQ-009 Reject booking longer than 2 hours is realised by no design element; REQ-010 Reject booking outside opening hours or slot grid is realised by no design element; REQ-011 Reject booking in the past or too far ahead is realised by no design element; REQ-012 Reject overlapping booking for the same room is realised by no design element; REQ-013 Reject overlapping student booking and daily limit is realised by no design element; REQ-014 Show my bookings is realised by no design element; REQ-015 Cancel a booking as a student is realised by no design element; REQ-016 Reject late cancellation by a student is realised by no design element; REQ-017 Show staff rooms page is realised by no design element; REQ-018 Add a room is realised by no design element; REQ-019 Edit a room is realised by no design element; REQ-020 Deactivate and reactivate a room is realised by no design element; REQ-021 Show staff bookings page is realised by no design element; REQ-022 Cancel a booking as staff is realised by no design element; REQ-024 Read the current time from an injectable clock is realised by no design element; LoginController.getLogin: route '/login' is not "METHOD /path" (GET, POST, PUT, PATCH or DELETE); LoginController.postLogin: route '/login' is not "METHOD /path" (GET, POST, PUT, PATCH or DELETE); LoginController.postLogout: route '/logout' is not "METHOD /path" (GET, POST, PUT, PATCH or DELETE); SearchController.getSearch: route '/search' is not "METHOD /path" (GET, POST, PUT, PATCH or DELETE); SearchController.postSearch: route '/search' is not "METHOD /path" (GET, POST, PUT, PATCH or DELETE); Room is in no component; Booking is in no component; User is in no component; LoginController is in no component; SearchController is in no component; RoomDTO is in no component); P3: applied 5 refinement finding(s): F1 missing_element, F2 inconsistency, F3 uncovered_requirement, F4 missing_element, F5 missing_element; P3: applied 5 refinement finding(s): F1 missing_element, F2 missing_element, F3 inconsistency, F4 missing_element, F5 missing_element | — |

driver exit 0


### 23:21 UTC — driver pass: `r3-room-bug.json`
LLM mode: record (a scenario never replays cached answers)

| step | gates passed | end state | rounds | tokens | developer decisions | problems |
|---|---|---|---|---|---|---|
| build | — | P7 | 0 | 607986 | — | — |
| bug | P4, P5, P6 | P7 · CR-004 closed | 0 | 123059 | — | — |

driver exit 0


### 23:24 UTC — driver pass: `r2-room-req.json`
LLM mode: record (a scenario never replays cached answers)

| step | gates passed | end state | rounds | tokens | developer decisions | problems |
|---|---|---|---|---|---|---|
| build | — | P7 | 0 | 731045 | — | — |
| requirement | P1, P2, P3 (apply), P2, P3 (apply), P2, P3 (apply), P2, P4, P5, P6 | P7 · CR-005 closed | 0 | 402773 | P3: applied 5 refinement finding(s): F1 inconsistency, F2 inconsistency, F3 missing_element, F4 naming, F5 unclear_responsibility; P3: applied 3 refinement finding(s): F1 missing_element, F2 missing_element, F3 uncovered_requirement; P3: applied 5 refinement finding(s): F1 inconsistency, F2 missing_element, F3 missing_element, F4 inconsistency, F7 unclear_responsibility | — |

driver exit 0


### 23:51 UTC — driver pass: `r3-room-design.json`
LLM mode: record (a scenario never replays cached answers)

| step | gates passed | end state | rounds | tokens | developer decisions | problems |
|---|---|---|---|---|---|---|
| build | — | P7 | 0 | 1133818 | — | — |
| design | P2, P3 (apply), P2, P3 (apply), P2, P3 (apply), P2, P4, P5, P6 | P7 · CR-006 closed | 0 | 425852 | P3: applied 2 refinement finding(s): F1 inconsistency, F5 naming; P3: applied 2 refinement finding(s): F1 missing_element, F2 inconsistency; P3: applied 3 refinement finding(s): F1 missing_element, F2 inconsistency, F3 missing_element | — |

driver exit 0


### 00:18 UTC — driver pass: `r3-room-code.json`
LLM mode: record (a scenario never replays cached answers)

| step | gates passed | end state | rounds | tokens | developer decisions | problems |
|---|---|---|---|---|---|---|
| build | — | P7 | 0 | 1559670 | — | — |
| code | — | stopped at P7 · CR-007 open | 0 | 36606 | — | the ChangeAnalyst thinks CR-007 is a design change, not code: The behaviour and messages stay the same, but the refactor adds a private helper operation to BookingService and changes validate_slot to delegate to is_within_opening_hours. That is a structural change to the design class view, so it starts earlier than code. |

driver exit 0


### 00:19 UTC — driver pass: `r3-room-code2.json`
LLM mode: record (a scenario never replays cached answers)

| step | gates passed | end state | rounds | tokens | developer decisions | problems |
|---|---|---|---|---|---|---|
| build | — | P7 | 0 | 1596276 | — | — |
| code | P4, P5, P6 | P7 · CR-008 closed | 0 | 92185 | — | — |

driver exit 0


### 00:21 UTC — driver pass: `drift.json`
LLM mode: record (a scenario never replays cached answers)

| step | gates passed | end state | rounds | tokens | developer decisions | problems |
|---|---|---|---|---|---|---|
| build | — | P7 | 0 | 1688461 | — | — |
| drift | P2, P3 (apply), P2, P3 (apply), P2, P3 (apply), P2, P4, P5, P6 | P7 · CR-009 closed | 0 | 445093 | P3: applied 3 refinement finding(s): F1 unclear_responsibility, F2 inconsistency, F3 unclear_responsibility; P3: applied 3 refinement finding(s): F1 missing_element, F2 missing_element, F3 missing_element; P3: applied 3 refinement finding(s): F1 uncovered_requirement, F2 inconsistency, F3 missing_element | — |

driver exit 0

