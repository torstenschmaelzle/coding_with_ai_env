"""Scripted CodeAgent answers for the room-booking fixture design (tests.fakes_design)."""

BOOKING = {"imports": ["from datetime import timedelta", "import requests"], "methods": [
    {"name": "cancel", "body": "if self.start - now < timedelta(hours=24):\n    return False\nfrom app.booking_status import BookingStatus\nself.status = BookingStatus.CANCELLED\nreturn True"},
    {"name": "fly_to_moon", "body": "return 1"}]}

SERVICE = {"imports": ["from app.booking import Booking", "from app.booking_status import BookingStatus",
                       "from datetime import timedelta"], "methods": [
    {"name": "book", "body": "if end - start > timedelta(hours=2):\n    raise ValueError('a booking lasts at most 2 h')\nb = Booking(start=start, end=end, status=BookingStatus.ACTIVE, room=room)\nself._bookings = getattr(self, '_bookings', []) + [b]\nreturn b"},
    {"name": "list_bookings", "body": "return list(getattr(self, '_bookings', [])"}]}

ENTRY = {"kind": "cli", "files": [
    {"path": "app/main.py", "content": "# trace: CMP-001\nimport argparse\n\n\ndef main():\n    ap = argparse.ArgumentParser(prog='rooms')\n    ap.parse_args()\n\n\nif __name__ == '__main__':\n    main()\n"},
    {"path": "app/booking.py", "content": "evil = 1\n"},
    {"path": "../../etc/passwd", "content": "x"}],
    "dependencies": ["left-pad"], "run": "python -m app.main", "port": None, "health": None}


def script():
    """Responses by prompt; the class prompt is answered per call in pool order, so route by content."""
    return {"code.class": [BOOKING, SERVICE], "code.entrypoint": [ENTRY]}


class CodeAwareTransport:
    """Scripted answers by prompt marker, but class-code answers by class name (they run in parallel)."""

    def __init__(self, script: dict):
        from tests.fakes import ScriptedTransport
        self.scripted = ScriptedTransport(script)
        self.calls = self.scripted.calls

    def complete(self, model, messages, temperature, json_mode, reasoning=None):
        import json
        from env.llm.transport import Completion
        system, user = messages[0]["content"], messages[1]["content"]
        if "[prompt:code.class]" in system:
            self.calls.append({"prompt": "code.class", "messages": messages})
            return Completion(json.dumps(SERVICE if "class BookingService" in user else BOOKING), 50, 10)
        if "[prompt:test.cases]" in system:
            from tests.fakes_tests import answer
            self.calls.append({"prompt": "test.cases", "messages": messages})
            return Completion(json.dumps(answer(user)), 50, 10)
        if "[prompt:code.entrypoint]" in system:
            self.calls.append({"prompt": "code.entrypoint", "messages": messages})
            return Completion(json.dumps(ENTRY), 50, 10)
        return self.scripted.complete(model, messages, temperature, json_mode)
