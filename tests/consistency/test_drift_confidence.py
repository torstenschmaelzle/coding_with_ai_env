"""ENV-65: drift is deterministic for a language with an adapter, LLM-read and marked lower confidence otherwise.
ENV-32: the drift check works through the adapter interface, whatever reads the code."""
import pytest

from env.adapters.base import LanguageAdapter
from env.adapters.llm_structure import LLMStructureReader
from env.adapters.python import PythonAdapter
from env.artefacts.model import ProjectModel
from env.consistency.drift import check_code
from tests.fakes import scripted_llm

MODEL = ProjectModel.model_validate({"meta": {"name": "x"}, "classes": {"CLS-001": {
    "id": "CLS-001", "name": "Booking", "stereotype": "entity", "operations": [
        {"id": "OP-001", "name": "cancel", "params": []}, {"id": "OP-002", "name": "extend", "params": []}]}}})

TS = "export class Booking { // trace: CLS-001\n  cancel(): void {} // trace: OP-001\n}\n"


@pytest.mark.req("ENV-65", "ENV-32")
def test_a_language_without_an_adapter_is_read_by_an_llm_and_its_drift_is_lower_confidence(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "booking.ts").write_text(TS)
    llm, t = scripted_llm(tmp_path, {"drift.structure": [{"symbols": [
        {"qualname": "Booking", "kind": "class", "file": "src/booking.ts", "line": 1, "trace_id": "CLS-001"},
        {"qualname": "Booking.cancel", "kind": "method", "file": "src/booking.ts", "line": 2, "trace_id": "OP-001"},
        {"qualname": "Ghost", "kind": "class", "file": "src/ghost.ts", "line": 1}]}]})
    findings = check_code(MODEL, LLMStructureReader(llm), tmp_path)
    assert "booking.ts" in t.calls[0]["messages"][1]["content"], "the LLM is shown the source"
    assert [f.message.split(" (")[0] for f in findings] == ["Booking.extend"], "a file it was not shown is ignored"
    assert findings[0].kind == "missing_in_code"
    assert findings[0].confidence == "llm" and findings[0].severity == "warning"


@pytest.mark.req("ENV-65", "ENV-32")
def test_python_drift_is_parsed_deterministically_through_the_adapter_interface(tmp_path):
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "booking.py").write_text(
        "class Booking:  # trace: CLS-001\n    def cancel(self):  # trace: OP-001\n        pass\n")
    adapter: LanguageAdapter = PythonAdapter()  # any adapter that satisfies the interface plugs in
    findings = check_code(MODEL, adapter, tmp_path)
    assert [(f.kind, f.design_id) for f in findings] == [("missing_in_code", "OP-002")]
    assert findings[0].confidence == "deterministic" and findings[0].severity == "error"
