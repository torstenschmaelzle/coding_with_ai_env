"""Scripted TestAgent answers for tests.fakes.DRAFT (REQ-001 book a room, REQ-002 max 2 h) against the
fake code of tests.fakes_code. Routed by requirement because the TestAgent calls run in parallel."""

REQ1 = {"imports": ["from datetime import datetime", "from app.booking_service import BookingService",
                    "from app.room import Room", "import requests"],
        "tests": [{"case": 0, "name": "books a free room", "body":
                   "svc = BookingService()\nroom = Room(name='A 09-110', capacity=4)\n"
                   "b = svc.book(room, datetime(2026, 12, 1, 10), datetime(2026, 12, 1, 11))\n"
                   "assert b.room is room\nassert b in svc.list_bookings()"},
                  {"case": 0, "name": "duplicate of case 0", "body": "assert True"}]}

REQ2 = {"imports": ["from datetime import datetime", "from app.booking_service import BookingService",
                    "from app.room import Room"],
        "tests": [{"case": 0, "name": "broken", "body": "assert (("},
                  {"case": 0, "name": "rejects a 3 h booking", "body":
                   "svc = BookingService()\nwith pytest.raises(Exception):\n"
                   "    svc.book(Room(name='A', capacity=2), datetime(2026, 12, 1, 10), datetime(2026, 12, 1, 13))"},
                  {"case": 7, "name": "not planned", "body": "assert True"}]}


def answer(user: str) -> dict:
    return REQ2 if "REQ-002" in user.split("\n", 2)[1] else REQ1


# ---------------------------------------------------------------- design-derived cases (ADR 0025)
# REQ-001's unit cases in plan order: 0 Booking.cancel happy path, 1 BR-001 violated, 2 BookingService.book,
# 3 BookingService.list_bookings (still a stub in tests.fakes_code: that test fails).
_BOOKING = ("room = Room(name='A', capacity=2)\n"
            "b = Booking(start=datetime(2026, 12, 10, 10), end=datetime(2026, 12, 10, 11), "
            "status=BookingStatus.ACTIVE, room=room)\n")
UNIT = {"imports": ["from datetime import datetime", "from app.booking import Booking", "from app.room import Room",
                    "from app.booking_status import BookingStatus", "from app.booking_service import BookingService"],
        "tests": [{"case": 0, "name": "cancel two days ahead", "body": _BOOKING +
                   "assert b.cancel(datetime(2026, 12, 8, 10)) is True\nassert b.status == BookingStatus.CANCELLED"},
                  {"case": 1, "name": "cancel one hour ahead is refused", "body": _BOOKING +
                   "assert not b.cancel(datetime(2026, 12, 10, 9))\nassert b.status == BookingStatus.ACTIVE"},
                  {"case": 2, "name": "book returns an active booking", "body":
                   "b = BookingService().book(Room(name='A', capacity=2), datetime(2026, 12, 1, 10), "
                   "datetime(2026, 12, 1, 12))\nassert b.status == BookingStatus.ACTIVE"},
                  {"case": 3, "name": "list is empty at first", "body": "assert BookingService().list_bookings() == []"}]}
# REQ-001's scenario cases: 0 SEQ-001 [<= 2 h], 1 SEQ-001 [> 2 h], 2 SEQ-002 (left without a test)
SCENARIO = {"imports": ["from datetime import datetime", "from app.booking_service import BookingService",
                        "from app.room import Room"],
            "tests": [{"case": 0, "name": "two hours are booked", "body":
                       "b = BookingService().book(Room(name='A', capacity=2), datetime(2026, 12, 1, 10), "
                       "datetime(2026, 12, 1, 12))\nassert b.end == datetime(2026, 12, 1, 12)"},
                      {"case": 1, "name": "three hours are rejected", "body":
                       "with pytest.raises(Exception):\n    BookingService().book(Room(name='A', capacity=2), "
                       "datetime(2026, 12, 1, 10), datetime(2026, 12, 1, 13))"}]}


def design_answer(prompt: str, user: str) -> dict:
    """Answers for test.unit / test.scenario of REQ-001; anything else gets no test."""
    if "REQ-001" not in user.split("\n", 2)[1]:
        return {"imports": [], "tests": []}
    return UNIT if prompt == "test.unit" else SCENARIO
