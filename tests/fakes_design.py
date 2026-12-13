"""Scripted DesignAgent answers for the room-booking showcase (after tests.fakes.DRAFT was approved:
REQ-001 Book a room, REQ-002 Booking lasts at most 2 h, REQ-003 Fast, BR-001 Cancel 24 h before)."""

USE_CASES = {
    "actors": [{"key": "A1", "name": "Student", "kind": "human"}, {"key": "A2", "name": "Staff", "kind": "human"}],
    "use_cases": [
        {"key": "U1", "name": "Book room", "description": "A student books a free room.", "primary_actor": "A1",
         "main_flow": ["Student picks a room and slot", "System checks availability and duration", "System confirms"],
         "alt_flows": {"too long": ["System rejects bookings over 2 h"]},
         "requirement_ids": ["REQ-001", "REQ-002"]},
        {"key": "U2", "name": "Cancel booking", "primary_actor": "A1", "main_flow": ["Student cancels"],
         "alt_flows": {"too late": ["System rejects cancellations less than 24 h before"]},
         "requirement_ids": ["REQ-777"]},
        {"key": "U1", "name": "duplicate", "primary_actor": "A1"},
    ],
}

DOMAIN = {
    "concepts": [
        {"key": "D1", "name": "Room", "attributes": ["name", "capacity"], "requirement_ids": ["REQ-001"]},
        {"key": "D2", "name": "Booking", "attributes": ["start", "end", "status"], "requirement_ids": ["REQ-001", "REQ-002"]},
    ],
    "associations": [{"source": "D1", "target": "D2", "label": "is booked in", "mult_source": "1", "mult_target": "*"},
                     {"source": "D1", "target": "D9", "label": "ghost"}],
}

CLASSES = {
    "enums": [{"key": "E1", "name": "BookingStatus", "literals": ["ACTIVE", "CANCELLED"]}],
    "classes": [
        {"key": "C1", "name": "Room", "stereotype": "entity", "concept_id": "DOM-001",
         "attributes": [{"name": "name", "type": "str"}, {"name": "capacity", "type": "int"}]},
        {"key": "C2", "name": "Booking", "stereotype": "entity", "concept_id": "DOM-002",
         "attributes": [{"name": "start", "type": "datetime"}, {"name": "end", "type": "datetime"},
                        {"name": "status", "type": "E1"}, {"name": "room", "type": "Room"}],
         "operations": [{"name": "cancel", "params": [{"name": "now", "type": "datetime"}],
                         "returns": {"type": "bool"}, "rule_ids": ["BR-001"]}]},
        {"key": "C3", "name": "BookingService", "stereotype": "service", "requirement_ids": ["REQ-001"],
         "operations": [{"name": "book", "params": [{"name": "room", "type": "Room"},
                                                    {"name": "start", "type": "datetime"},
                                                    {"name": "end", "type": "datetime"}],
                         "returns": {"type": "Booking"}, "requirement_ids": ["REQ-001", "REQ-002"]},
                        {"name": "list_bookings", "returns": {"type": "Booking", "collection": "list"}}]},
    ],
    "associations": [{"source": "C1", "target": "C2", "label": "has", "mult_source": "1", "mult_target": "*"},
                     {"source": "C3", "target": "C2", "kind": "dependency", "label": "creates"}],
}

SEQUENCES = {
    "sequences": [{
        "use_case_id": "UC-001", "name": "Book room", "participants": [
            {"key": "s", "ref": "ACT-001"}, {"key": "svc", "ref": "CLS-003"}, {"key": "b", "ref": "CLS-002"}],
        "messages": [
            {"source": "s", "target": "svc", "operation": "book", "args": "room, start, end"},
            {"source": "svc", "target": "svc", "operation": "check duration", "kind": "self", "rule_id": "BR-001",
             "alt_group": "g1", "alt_guard": "[<= 2 h]"},
            {"source": "svc", "target": "b", "kind": "create", "operation": "Booking", "alt_group": "g1",
             "alt_guard": "[<= 2 h]"},
            {"source": "svc", "target": "s", "kind": "return", "args": "rejected", "alt_group": "g1",
             "alt_guard": "[> 2 h]"},
            {"source": "s", "target": "ghost", "operation": "x"},
        ]}]}

STATES = {"machines": [{"name": "Booking lifecycle", "class_id": "CLS-002", "status_enum_id": "ENM-001",
                        "states": ["ACTIVE", "CANCELLED"], "initial": "ACTIVE", "finals": ["CANCELLED"],
                        "transitions": [{"source": "ACTIVE", "target": "CANCELLED", "trigger": "cancel",
                                         "guard_rule_id": "BR-001", "effect_operation": "cancel"}]}]}

DEPLOYMENT = {
    "components": [{"key": "K1", "name": "Booking core", "class_ids": ["CLS-001", "CLS-002", "CLS-003"],
                    "provides": ["BookingAPI"]}],
    "nodes": [{"key": "N1", "name": "Laptop", "kind": "device"},
              {"key": "N2", "name": "app container", "kind": "container", "image": "python:3.12-slim",
               "ports": ["8000:8000"], "healthcheck": "/health"}],
    "artifacts": [{"key": "F1", "name": "booking-app", "node": "N2", "components": ["K1"]}],
    "comm_paths": [{"a": "N1", "b": "N2", "protocol": "HTTP", "port": 8000}],
}

CANCEL = {"sequences": [{
    "use_case_id": "UC-002", "name": "Cancel booking", "participants": [{"key": "s", "ref": "ACT-001"},
                                                                         {"key": "b", "ref": "CLS-002"}],
    "messages": [{"source": "s", "target": "b", "operation": "cancel", "args": "now", "rule_id": "BR-001"}]}]}


def sequences_by_use_case(messages):
    """Sequences are generated per use case in parallel: one scripted scenario per use case, so the consistency
    pass (ADR 0017: every use case has a sequence) has nothing to report on the fixture."""
    focus = messages[1]["content"].split("\n", 1)[0]
    return SEQUENCES if "UC-001" in focus else CANCEL if "UC-002" in focus else {"sequences": []}


NO_FINDINGS = {"findings": []}  # the P3 design critique (ADR 0020)


def _full() -> dict:
    """The same design as ONE answer (lean mode): every cross-view reference is a key of the answer itself."""
    import copy
    uc, dom, cls, seq, st, dep = (copy.deepcopy(x) for x in (USE_CASES, DOMAIN, CLASSES, SEQUENCES, STATES, DEPLOYMENT))
    for c in cls["classes"]:
        c["concept_id"] = {"DOM-001": "D1", "DOM-002": "D2"}.get(c.get("concept_id"), c.get("concept_id"))
    seq["sequences"] += copy.deepcopy(CANCEL["sequences"])
    for s, key in zip(seq["sequences"], ("U1", "U2")):
        s["use_case_id"] = key
        for p in s["participants"]:
            p["ref"] = {"ACT-001": "A1", "CLS-003": "C3", "CLS-002": "C2"}[p["ref"]]
    st["machines"][0].update(class_id="C2", status_enum_id="E1")
    dep["components"][0]["class_ids"] = ["C1", "C2", "C3"]
    return {"use_cases": uc, "domain": dom, "classes": cls, "sequences": seq, "states": st, "deployment": dep,
            "verdicts": []}


FULL = _full()

# The whole design in one answer (ADR 0035), and a critique that finds nothing: what every flow scripts for P2/P3.
ALL = {"design.all": [FULL], "design.critique": [NO_FINDINGS]}


def build_design(store, llm, description="Students book rooms."):
    """Apply the one-call design (FULL unless the llm is scripted otherwise) view by view, as P2 does."""
    from env.agents.design import VIEWS, DesignAgent
    agent = DesignAgent(llm)
    r = agent.design_all(store.load(), description)
    results = {}
    for view in VIEWS:
        vr = agent.build_view(view, r.value, store.load(), r, False)
        store.apply(vr.patch)
        results[view] = vr
    return results
