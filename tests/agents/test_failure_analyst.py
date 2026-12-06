"""ENV-41: the FailureAnalyst's answer must be an analysis."""
import pytest


@pytest.mark.req("ENV-41")
def test_a_placeholder_analysis_is_not_an_answer():
    """Room booking 2026-12-06: after the tool rounds ran out the analyst answered "CODE_BUG: placeholder"."""
    from pydantic import ValidationError
    from env.agents.failure import FailureAnalysis
    with pytest.raises(ValidationError):
        FailureAnalysis(classification="CODE_BUG", explanation="placeholder", file="app/x.py", fix="placeholder")
    assert FailureAnalysis(classification="TEST_BUG", explanation="e").explanation == "e"
