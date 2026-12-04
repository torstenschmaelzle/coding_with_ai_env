"""Agent steps with tools (ADR 0018): the FailureAnalyst looks things up before it answers."""

import json

import pytest

from tests.tools.test_catalog import project  # noqa: F401  (module fixture: one deployed project)
@pytest.mark.req("NFR-01", "ENV-51")
def test_the_failure_analyst_looks_things_up_with_its_tools(project, tmp_path):
    from env.agents.failure import FailureAnalyst
    from env.llm.client import LLMClient
    from env.llm.config import LLMConfig
    from tests.llm.test_tool_loop import ToolTransport, tool_call
    ctx, model = project
    cid = next(c for c in model.classes if "Service" in model.classes[c].name)
    answer = json.dumps({"classification": "CODE_BUG", "explanation": "book() accepts 3 h",
                         "file": "app/booking_service.py", "fix": "check the duration"})
    t = ToolTransport([tool_call("locate_symbol", {"ref": cid}), tool_call("run_output", {"which": "p6"}, 2)], answer)
    llm = LLMClient(LLMConfig(api_key="x", mode="live", cache_path=tmp_path / "llm.sqlite"), t)
    analysis, _, r = FailureAnalyst(llm).analyse(model, ctx.project_root, "booking of 3 h accepted", "P6",
                                                  tools=ctx)
    assert analysis.file == "app/booking_service.py" and r.rounds == 2 and len(r.tool_calls) == 2  # tools, then the answer
    looked_up = [m["content"] for m in t.calls[-1]["messages"] if m["role"] == "tool"]
    assert "class BookingService" in looked_up[0] and "health" in looked_up[1]
    assert {f["function"]["name"] for f in t.calls[0]["tools"]} == {
        "locate_symbol", "read_element", "test_results", "run_output", "history", "query_trace"}

