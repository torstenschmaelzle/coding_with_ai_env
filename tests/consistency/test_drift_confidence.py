"""ENV-65: drift is deterministic for a language with an adapter, LLM-read and marked lower confidence otherwise.
ENV-32: the drift check works through the adapter interface, whatever reads the code."""
import pytest

from env.adapters.base import LanguageAdapter
from env.adapters.python import PythonAdapter
from env.artefacts.model import ProjectModel
from env.consistency.drift import check_code
from tests.fakes import scripted_llm

MODEL = ProjectModel.model_validate({"meta": {"name": "x"}, "classes": {"CLS-001": {
    "id": "CLS-001", "name": "Booking", "stereotype": "entity", "operations": [
        {"id": "OP-001", "name": "cancel", "params": []}, {"id": "OP-002", "name": "extend", "params": []}]}}})

TS = "export class Booking { // trace: CLS-001\n  cancel(): void {} // trace: OP-001\n}\n"




@pytest.mark.req("ENV-65", "ENV-32")
def test_python_drift_is_parsed_deterministically_through_the_adapter_interface(tmp_path):
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "booking.py").write_text(
        "class Booking:  # trace: CLS-001\n    def cancel(self):  # trace: OP-001\n        pass\n")
    adapter: LanguageAdapter = PythonAdapter()  # any adapter that satisfies the interface plugs in
    findings = check_code(MODEL, adapter, tmp_path)
    assert [(f.kind, f.design_id) for f in findings] == [("missing_in_code", "OP-002")]
    assert findings[0].confidence == "deterministic" and findings[0].severity == "error"
