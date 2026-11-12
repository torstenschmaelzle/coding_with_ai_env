from check_docs import check_discussion_index, check_ids_defined, check_code_structure


def write(p, text):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)


def test_discussion_missing_from_index(tmp_path):
    write(tmp_path / "docs/discussions/README.md", "| [x](2026-11-09-kickoff.md) |")
    write(tmp_path / "docs/discussions/2026-11-09-kickoff.md", "")
    write(tmp_path / "docs/discussions/2026-11-12-docs.md", "")
    assert check_discussion_index(tmp_path) == [
        "discussion not listed in docs/discussions/README.md: 2026-11-12-docs.md"]


def test_undefined_requirement_id(tmp_path):
    write(tmp_path / "docs/requirements/environment-requirements.md", "| ENV-10 | x |\n| NFR-01 | y |")
    write(tmp_path / "docs/plan.md", "covers ENV-10 and NFR-01 and ENV-77")
    assert check_ids_defined(tmp_path) == ["docs/plan.md: ENV-77 is not defined in environment-requirements.md"]


def test_code_structure_lists_every_package(tmp_path):
    write(tmp_path / "docs/code-structure.md", "### `src/env/agents`\n")
    write(tmp_path / "src/env/agents/__init__.py", "")
    write(tmp_path / "src/env/llm/__init__.py", "")
    assert check_code_structure(tmp_path) == [
        "docs/code-structure.md has no section for src/env/llm"]


def test_code_structure_ok_without_src(tmp_path):
    write(tmp_path / "docs/code-structure.md", "")
    assert check_code_structure(tmp_path) == []
