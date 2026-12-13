"""Test strength (W4 #3): faults seeded into the code a requirement traces to, its own tests run against each."""

from pathlib import Path

import pytest

from env.testing.mutants import _caught, apply_fault, faults_for

CODE = '''class Booking:  # trace: CLS-001
    def allowed(self, hours: int) -> bool:  # trace: OP-001
        """Rule BR-001: at most 2 h."""
        return 0 < hours <= 2 and not self.blocked

    def label(self) -> str:  # trace: OP-002
        return "big" if self.size > 10 else "small"

    blocked = False
    size = 3
'''
STRONG = '''from app.booking import Booking

def test_tst001_two_hours_allowed():
    assert Booking().allowed(2)

def test_tst002_three_hours_rejected():
    assert not Booking().allowed(3)
'''
WEAK = '''from app.booking import Booking

def test_tst001_one_hour_allowed():
    assert Booking().allowed(1)
'''


def project(tmp_path: Path, tests: str) -> Path:
    (tmp_path / "03-code/app").mkdir(parents=True)
    (tmp_path / "03-code/app/__init__.py").write_text("")
    (tmp_path / "03-code/app/booking.py").write_text(CODE)
    (tmp_path / "04-tests").mkdir()
    (tmp_path / "04-tests/test_req_001.py").write_text(tests)
    return tmp_path


@pytest.mark.req("ENV-43", "ENV-44")
def test_faults_are_seeded_only_into_the_traced_functions(tmp_path):
    root = project(tmp_path, STRONG)
    faults = faults_for(root / "03-code", ["OP-001"], limit=10)
    assert faults and {f.op for f in faults} == {"OP-001"}, "OP-002 is not traced to the requirement"
    assert {f.kind for f in faults} >= {"compare", "boolop", "not", "constant"}
    assert faults[0].kind == "compare", "the likelier kinds first"
    assert all(f.line == 4 for f in faults), "never the def line or the docstring"
    changes = [f"{f.before} → {f.after}" for f in faults]
    assert "0 < hours <= 2 → 0 < hours < 2" in changes and "0 < hours <= 2 → 0 <= hours <= 2" in changes, \
        "each operator of a chained comparison is its own fault: the 2 h boundary must be one"
    assert len(faults_for(root / "03-code", ["OP-001"], limit=2)) == 2


@pytest.mark.req("ENV-43")
def test_faults_spread_over_the_operations(tmp_path):
    root = project(tmp_path, STRONG)
    ops = [f.op for f in faults_for(root / "03-code", ["OP-001", "OP-002"], limit=3)]
    assert ops[:2] == ["OP-001", "OP-002"], "round robin, so one big function does not take every fault"


@pytest.mark.req("ENV-43")
def test_a_fault_changes_exactly_one_place(tmp_path):
    root = project(tmp_path, STRONG)
    fault = next(f for f in faults_for(root / "03-code", ["OP-001"], 10) if f.kind == "constant" and f.before == "2")
    src = apply_fault(CODE, fault)
    assert "0 < hours <= 3" in src and "self.size > 10" in src, "only the seeded constant changed"


@pytest.mark.req("ENV-43", "ENV-44")
def test_strong_tests_catch_the_boundary_fault_weak_ones_do_not(tmp_path):
    boundary = lambda root: next(f for f in faults_for(root / "03-code", ["OP-001"], 10)  # noqa: E731
                                 if f.kind == "constant" and f.before == "2")
    strong = project(tmp_path / "strong", STRONG)
    weak = project(tmp_path / "weak", WEAK)
    assert _caught(strong, boundary(strong), "test_req_001.py", timeout=60)
    assert not _caught(weak, boundary(weak), "test_req_001.py", timeout=60), "1 h passes with 2 h or 3 h"
    assert (weak / "03-code/app/booking.py").read_text() == CODE, "faults run in a copy, never in the project"


@pytest.mark.req("ENV-43", "ENV-44")
def test_strength_keeps_fault_details(tmp_path, monkeypatch):
    """The seeded-fault loop (spec D4) needs each surviving fault itself, not only its label."""
    import env.testing.mutants as mutants
    root = project(tmp_path, WEAK)
    monkeypatch.setattr(mutants, "operations_of", lambda model, rid: ["OP-001"])
    s = mutants.check_strength(root, None, {"REQ-001": "test_req_001.py"}, per_requirement=2, timeout=60)
    first = s["REQ-001"]["faults"][0]
    assert mutants.Fault(**first["fault"]).label == first["label"]


@pytest.mark.req("ENV-43")
def test_an_operation_with_a_wrapped_signature_is_found_by_its_trace(tmp_path):
    """Tic-tac-toe live run 2026-12-11 (same cause as the wrapped attribute): a signature over several lines carries
    its `# trace:` on the closing line; reading only the `def` line skipped the operation without a word."""
    from env.testing.mutants import _functions
    src = ('class Booking:\n'
           '    def allowed(\n'
           '        self, hours: int\n'
           '    ) -> bool:  # trace: OP-001\n'
           '        return hours <= 2\n')
    assert _functions(src) == {"OP-001": (2, 5)}
