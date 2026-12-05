from trace_report import collect, criteria, read_results, render_evidence, render_table, splice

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


MAP = """| Criterion | Covered by | Evidence in demo | Evidence in repo / report |
|---|---|---|---|
| **C1** Phases connected | ENV-10–11, NFR-04 | walk one showcase | run logs |
| **C2** Change | ENV-11, ENV-77 | one change | report |
"""


def with_map(tmp_path):
    root = make_repo(tmp_path)
    (root / "docs/requirements/traceability.md").write_text(MAP)
    return root


def test_criteria_expand_ranges_and_report_unknown_ids(tmp_path):
    root = with_map(tmp_path)
    c1, c2 = criteria(root, collect(root))
    assert (c1["id"], c1["name"], c1["reqs"], c1["demo"]) == ("C1", "Phases connected", ["ENV-10", "ENV-11", "NFR-04"],
                                                              "walk one showcase")
    assert c2["reqs"] == ["ENV-11"] and c2["unknown"] == ["ENV-77"]


def test_evidence_shows_counts_status_and_named_gaps(tmp_path):
    root = with_map(tmp_path)
    table = collect(root)
    doc = render_evidence(criteria(root, table), table)
    assert "| [C1](#c1) Phases connected | 3 | 2 | 1 | 1 | 🟨 |" in doc
    assert "| [C2](#c2) Change | 1 | 1 | 1 | 1 | ✅ |" in doc
    assert "Gaps: ENV-10 (untested), NFR-04 (neither implemented nor tested)" in doc
    assert "| ENV-11 | `agents/requirements.py` | 1 | ✅ |" in doc
    assert "Last run" not in doc, "results never go into the committed file"


def test_results_of_a_run_are_shown_per_criterion_and_parametrised_cases_fold(tmp_path):
    root = with_map(tmp_path)
    (root / "tests/test_req.py").write_text('import pytest\n\n@pytest.mark.req("ENV-11")\ndef test_asks(): ...\n\n'
                                           '@pytest.mark.req("ENV-10")\ndef test_drafts(): ...\n')
    xml = tmp_path / "pytest.xml"
    xml.write_text('<testsuites><testsuite>'
                   '<testcase classname="tests.test_req" name="test_asks[a]"/>'
                   '<testcase classname="tests.test_req" name="test_asks[b]"><failure message="x"/></testcase>'
                   '<testcase classname="tests.test_req" name="test_drafts"><skipped/></testcase>'
                   '</testsuite></testsuites>')
    results = read_results(xml)
    assert results == {"tests/test_req.py::test_asks": "failed", "tests/test_req.py::test_drafts": "skipped"}
    table = collect(root)
    doc = render_evidence(criteria(root, table), table, results)
    assert "| 0/2 passed, **1 failed** |" in doc



def test_relative_links_still_work_from_the_evidence_file(tmp_path):
    root = make_repo(tmp_path)
    (root / "docs/requirements/traceability.md").write_text(
        "| **C4** Docs | ENV-11 | slide | [`overview`](../architecture/overview.md), [web](https://x.org/a) |\n")
    (c4,) = criteria(root, collect(root))
    assert c4["repo"] == "[`overview`](architecture/overview.md), [web](https://x.org/a)"
