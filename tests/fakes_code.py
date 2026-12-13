"""Scripted CodeAgent answers for the room-booking fixture design (tests.fakes_design)."""

BOOKING = {"imports": ["from datetime import timedelta", "import requests"], "methods": [
    {"name": "cancel", "body": "if self.start - now < timedelta(hours=24):\n    return False\nfrom app.booking_status import BookingStatus\nself.status = BookingStatus.CANCELLED\nreturn True"},
    {"name": "fly_to_moon", "body": "return 1"}]}

SERVICE = {"imports": ["from app.booking import Booking", "from app.booking_status import BookingStatus",
                       "from datetime import timedelta"], "methods": [
    {"name": "book", "body": "if end - start > timedelta(hours=2):\n    raise ValueError('a booking lasts at most 2 h')\nb = Booking(start=start, end=end, status=BookingStatus.ACTIVE, room=room)\nself._bookings = getattr(self, '_bookings', []) + [b]\nreturn b"},
    {"name": "list_bookings", "body": "raise NotImplementedError"}]}  # left a stub: P4 shows it, P5 catches it

# The same service with a working list_bookings: an app whose generated tests all pass, for the flows that must
# reach a deployment (P6 blocks on a failing generated test, ADR 0015). The default above keeps the broken
# method on purpose: P4 shows it as a stub and P5's test catches it.
WORKING_SERVICE = {**SERVICE, "methods": [SERVICE["methods"][0],
                                          {"name": "list_bookings", "body": "return list(getattr(self, '_bookings', []))"}]}


class using:
    """`with using(service):` — the CodeAgent writes `service` for BookingService while the block runs."""

    def __init__(self, service):
        self.service = service

    def __enter__(self):
        global SERVICE
        self.saved, SERVICE = SERVICE, self.service

    def __exit__(self, *exc):
        global SERVICE
        SERVICE = self.saved

ENTRY = {"kind": "cli", "files": [
    {"path": "app/main.py", "content": "# trace: CMP-001\nimport argparse\n\n\ndef main():\n    ap = argparse.ArgumentParser(prog='rooms')\n    ap.parse_args()\n\n\nif __name__ == '__main__':\n    main()\n"},
    {"path": "app/booking.py", "content": "evil = 1\n"},
    {"path": "../../etc/passwd", "content": "x"}],
    "dependencies": ["left-pad"], "run": "python -m app.main", "port": None, "health": None}


def _fill(skeleton: str, answer: dict) -> str:
    """A designed module, whole: the skeleton with the scripted method bodies (methods the design lacks appended)."""
    import ast
    lines = skeleton.splitlines()
    tree = ast.parse(skeleton)
    bodies = {m["name"]: m["body"] for m in answer["methods"]}
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef))
    funcs = {n.name for n in cls.body if isinstance(n, ast.FunctionDef)}
    pad = " " * (cls.col_offset + 4)
    extra = [x for name, body in bodies.items() if name not in funcs for x in ["", f"{pad}def {name}(self):"]
             + [pad + "    " + b for b in body.splitlines()]]
    lines[cls.end_lineno:cls.end_lineno] = extra  # below everything else: no line number above it moves
    for fn in sorted((n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name in bodies),
                     key=lambda n: -n.lineno):
        pad = " " * (fn.col_offset + 4)
        first = fn.body[0].lineno - 1
        if isinstance(fn.body[0], ast.Expr) and isinstance(getattr(fn.body[0], "value", None), ast.Constant):
            first = fn.body[0].end_lineno  # keep the docstring
        lines[first:fn.end_lineno] = [pad + x for x in bodies[fn.name].splitlines()]
    at = next((n.lineno - 1 for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom))
               and n.module != "__future__"), cls.lineno - 1)
    lines[at:at] = answer["imports"]
    return "\n".join(lines) + "\n"


def skeletons_of(user: str) -> dict[str, str]:
    """The designed files the whole-app prompt shows, by path."""
    import re
    part = user.split("Skeletons of the designed files", 1)[-1].split("\nDeveloper feedback", 1)[0]
    found = re.split(r"^--- (\S+) ---$", part, flags=re.M)
    return {found[i]: found[i + 1].strip("\n") + "\n" for i in range(1, len(found) - 1, 2)}


def whole_app(user: str, booking=None, service=None, entry=None) -> dict:
    """The one-call answer (ADR 0035) built from the per-class scripts: Booking and BookingService filled in, the
    entry point and its stray files as ENTRY has them."""
    sk = skeletons_of(user)
    entry = entry or ENTRY
    if "not in the class diagram" in user:  # the problems came back once: an obedient fix leaves the strays out
        def obey(a):
            return {"imports": [i for i in a["imports"] if "requests" not in i],
                    "methods": [x for x in a["methods"] if x["name"] != "fly_to_moon"]}
        booking, service = obey(booking or BOOKING), obey(service or SERVICE)
    files = [{"path": rel, "content": _fill(text, booking or BOOKING if rel == "app/booking.py" else service or SERVICE)}
             for rel, text in sk.items() if rel in ("app/booking.py", "app/booking_service.py")]
    files += [f for f in entry["files"] if f["path"] != "app/booking.py"]
    if "This is a CHANGE of the existing app" in user:  # a change returns only the files its request is about
        request = user.split("--- the request ---", 1)[1] if "--- the request ---" in user else \
            user.split("The app has these problems; fix them:", 1)[-1].split("\n\n--- ", 1)[0]
        named = [f for f in files if f["path"] in request or f["path"].rsplit("/", 1)[-1] in request]
        files = named or files
    return {**{k: v for k, v in entry.items() if k != "files"}, "files": files}


def whole_tests(user: str, answer) -> dict:
    """The one-call test answer: the per-requirement scripts, each test tagged with its requirement."""
    import re
    imports, tests = [], []
    for rid in dict.fromkeys(re.findall(r"^(REQ-\d+) ", user, flags=re.M)):
        a = answer("x\n" + rid + "\n")
        imports += a["imports"]
        tests += [{**t, "requirement": rid} for t in a["tests"]]
    return {"imports": list(dict.fromkeys(imports)), "tests": tests}


def script():
    """Responses by prompt: the whole app and every test in one call each."""
    from tests.fakes_tests import answer
    return {"code.all": [lambda m: whole_app(m[1]["content"])],
            "test.all": [lambda m: whole_tests(m[1]["content"], answer)]}


class CodeAwareTransport:
    """Scripted answers by prompt marker; the whole-app and whole-test prompts answered from the per-class and
    per-requirement scripts (read at call time, so `using(service)` still swaps the service)."""

    def __init__(self, script: dict):
        from tests.fakes import ScriptedTransport
        self.scripted = ScriptedTransport(script)
        self.calls = self.scripted.calls

    def complete(self, model, messages, temperature, json_mode, reasoning=None):
        import json
        from env.llm.transport import Completion
        system, user = messages[0]["content"], messages[1]["content"]
        for marker in ("code.all", "test.all"):
            if f"[prompt:{marker}]" in system and marker not in self.scripted.script:
                from tests.fakes_tests import answer
                self.calls.append({"prompt": marker, "messages": messages})
                out = whole_app(user) if marker == "code.all" else whole_tests(user, answer)
                return Completion(json.dumps(out), 50, 10)
        return self.scripted.complete(model, messages, temperature, json_mode)
