from changelog import parse_log, render

SEP, END = "\x1f", "\x1e"


def raw(*commits):
    return "".join(SEP.join(c) + END for c in commits)


C1 = ("aaaaaaa1111", "Torsten Schmälzle", "2026-11-12", "docs(process): add contributing guide",
      "Graders need who/what/why.\n\nRefs: ADR-0012, C4\nAI-Tool: Claude Code (agentic)\n")
C2 = ("bbbbbbb2222", "Valeria", "2026-11-17", "feat(artefacts): schema v0",
      "Plan W1.\n\nRefs: ENV-06\nAI-Tool: none\n")
LEGACY = ("ccccccc3333", "Torsten Schmälzle", "2026-11-09", "Kick-off: repo skeleton", "")


def test_parse_conventional_commit():
    [c] = parse_log(raw(C1))
    assert c.sha == "aaaaaaa1111"
    assert c.author == "Torsten Schmälzle"
    assert (c.type, c.scope, c.summary) == ("docs", "process", "add contributing guide")
    assert c.refs == ["ADR-0012", "C4"]
    assert c.ai_tools == ["Claude Code (agentic)"]
    assert c.why == "Graders need who/what/why."


def test_parse_legacy_commit():
    [c] = parse_log(raw(LEGACY))
    assert c.type == "legacy"
    assert c.summary == "Kick-off: repo skeleton"
    assert c.refs == [] and c.ai_tools == []


def test_ai_tool_none_means_no_tool():
    [c] = parse_log(raw(C2))
    assert c.ai_tools == []


def test_render_groups_by_week_newest_first():
    out = render(parse_log(raw(C2, C1, LEGACY)), "https://github.com/o/r")
    assert out.index("2026-W47") < out.index("2026-W46")
    assert "[`aaaaaaa`](https://github.com/o/r/commit/aaaaaaa1111)" in out
    assert "Graders need who/what/why." in out


def test_render_statistics():
    out = render(parse_log(raw(C2, C1, LEGACY)), "https://github.com/o/r")
    assert "| Torsten Schmälzle | 2 |" in out
    assert "| Valeria | 1 |" in out
    assert "| Claude Code (agentic) | 1 |" in out
    assert "| no AI tool declared | 2 |" in out


def test_changelog_bookkeeping_commits_excluded():
    bookkeeping = ("ddddddd4444", "Valeria", "2026-11-22", "docs(changelog): regenerate for W47",
                   "Weekly.\n\nRefs: ADR-0012\nAI-Tool: none\n")
    assert [c.sha for c in parse_log(raw(bookkeeping, C1))] == ["aaaaaaa1111"]


def test_colon_lines_in_body_are_not_trailers():
    body = ("Records what and which AI\ntool: branch + PR per topic.\n\n"
            "Refs: ADR-0012\nAI-Tool: none\n")
    [c] = parse_log(raw(("eeeeeee5555", "T", "2026-11-12", "docs(process): x", body)))
    assert c.why == "Records what and which AI tool: branch + PR per topic."
    assert c.refs == ["ADR-0012"]
