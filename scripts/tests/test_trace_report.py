from trace_report import collect, render_table, splice

REQS = """| ENV-10 | Structured requirements | M | P1 |
| ENV-11 | Clarifying questions | M | P1 |
| NFR-04 | Cost logged | S | §6 |
"""


def make_repo(tmp_path):
    (tmp_path / "docs/requirements").mkdir(parents=True)
    (tmp_path / "docs/requirements/environment-requirements.md").write_text(REQS)
    (tmp_path / "src/env/agents").mkdir(parents=True)
    (tmp_path / "src/env/agents/requirements.py").write_text(
        "# implements: ENV-10, ENV-11\nclass RequirementsAgent: ...\n")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests/test_req.py").write_text(
        'import pytest\n\n@pytest.mark.req("ENV-11")\ndef test_asks():\n    ...\n')
    return tmp_path


def test_collect_finds_implementations_and_tests(tmp_path):
    t = collect(make_repo(tmp_path))
    assert list(t) == ["ENV-10", "ENV-11", "NFR-04"]
    assert t["ENV-10"]["impl"] == ["src/env/agents/requirements.py"]
    assert t["ENV-11"]["tests"] == ["tests/test_req.py::test_asks"]
    assert t["NFR-04"] == {"impl": [], "tests": []}


def test_unknown_ids_reported(tmp_path):
    root = make_repo(tmp_path)
    (root / "tests/test_x.py").write_text('@pytest.mark.req("ENV-99")\ndef test_x(): ...\n')
    t = collect(root)
    assert "ENV-99" in t["_unknown"]


def test_render_table_status(tmp_path):
    table = render_table(collect(make_repo(tmp_path)))
    assert "| ENV-11 | `src/env/agents/requirements.py` | `tests/test_req.py::test_asks` | ✅ |" in table
    assert "| ENV-10 | `src/env/agents/requirements.py` | — | 🟨 untested |" in table
    assert "| NFR-04 | — | — | ⬜ |" in table


def test_splice_replaces_only_marked_block():
    doc = "head\n<!-- trace:begin -->\nold\n<!-- trace:end -->\ntail\n"
    out = splice(doc, "new")
    assert out == "head\n<!-- trace:begin -->\nnew\n<!-- trace:end -->\ntail\n"
