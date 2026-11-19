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
