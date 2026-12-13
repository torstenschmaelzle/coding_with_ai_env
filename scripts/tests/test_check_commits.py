from check_commits import check_message, validate_message

GOOD = """feat(llm): add replay cache to LLMClient

Demo must not depend on live calls; replay-strict makes cache misses visible.

Refs: ENV-05, NFR-04, ADR-0009
AI-Tool: Claude Code (agentic)
Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
"""


def test_valid_message_passes():
    assert validate_message(GOOD) == []


def test_refs_none_and_ai_tool_none_are_allowed():
    msg = "docs(readme): fix typo\n\nTypo in team section.\n\nRefs: none\nAI-Tool: none\n"
    assert validate_message(msg) == []


def test_header_must_be_conventional():
    msg = GOOD.replace("feat(llm): add", "Added")
    assert any("header" in p for p in validate_message(msg))


def test_unknown_type_rejected():
    msg = GOOD.replace("feat(llm)", "stuff(llm)")
    assert any("type" in p for p in validate_message(msg))


def test_scope_is_required():
    msg = GOOD.replace("feat(llm):", "feat:")
    assert any("scope" in p for p in validate_message(msg))


def test_several_scopes_are_allowed():
    assert validate_message(GOOD.replace("feat(llm):", "fix(p5,p7):")) == []
    assert validate_message(GOOD.replace("feat(llm):", "fix(p5, p7):")) == []


# relaxed on 2026-12-13 (ADR 0038): these are warnings, shown but not failing
def test_header_too_long_is_a_warning():
    msg = GOOD.replace("add replay cache to LLMClient", "x" * 80)
    errors, warnings = check_message(msg)
    assert errors == [] and any("72" in w for w in warnings)


def test_missing_why_body_is_a_warning():
    msg = "feat(llm): add cache\n\nRefs: ENV-05\nAI-Tool: none\n"
    errors, warnings = check_message(msg)
    assert errors == [] and any("why" in w.lower() for w in warnings)


def test_missing_refs_trailer_is_a_warning():
    msg = GOOD.replace("Refs: ENV-05, NFR-04, ADR-0009\n", "")
    errors, warnings = check_message(msg)
    assert errors == [] and any("Refs" in w for w in warnings)


def test_bad_ref_token():
    msg = GOOD.replace("ADR-0009", "ADR9")
    assert any("ADR9" in p for p in validate_message(msg))


def test_issue_and_question_refs_ok():
    msg = GOOD.replace("Refs: ENV-05, NFR-04, ADR-0009", "Refs: #12, Q13, C2, P7")
    assert validate_message(msg) == []


def test_missing_ai_tool_trailer():
    msg = GOOD.replace("AI-Tool: Claude Code (agentic)\n", "").replace(
        "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\n", "")
    assert any("AI-Tool" in p for p in validate_message(msg))


def test_an_ai_co_author_records_the_ai_tool():
    msg = GOOD.replace("AI-Tool: Claude Code (agentic)\n", "")
    assert validate_message(msg) == []


def test_a_human_co_author_does_not_record_an_ai_tool():
    msg = GOOD.replace("AI-Tool: Claude Code (agentic)\n", "").replace(
        "Claude Opus 5.5 <noreply@anthropic.com>", "Torsten <t@example.invalid>")
    assert any("AI-Tool" in p for p in validate_message(msg))


def test_a_good_message_has_no_warnings():
    assert check_message(GOOD) == ([], [])


def test_ai_tool_needs_known_mode():
    msg = GOOD.replace("(agentic)", "(magic)")
    assert any("mode" in p for p in validate_message(msg))


def test_multiple_ai_tools_allowed():
    msg = GOOD.replace("AI-Tool: Claude Code (agentic)", "AI-Tool: Codex (agentic), Copilot (completion)")
    assert validate_message(msg) == []


def test_merge_and_revert_commits_skipped():
    assert validate_message("Merge pull request #3 from x/y\n") == []
    assert validate_message('Revert "feat(llm): add cache"\n\nThis reverts commit abc.\n') == []


def test_git_comment_lines_ignored():
    assert validate_message(GOOD + "# Please enter the commit message\n# lines starting with #\n") == []
