"""One playbook of framework rules learned in live runs, plus a reference app whose tests are proven to pass with
the generated conftest (spec D5). The code, test and repair calls all get the same text, so a rule lives once."""

import shutil
from importlib.resources import files
from pathlib import Path

import pytest

from env.agents.prompts import load_prompt, playbook
from env.agents.test import CONFTEST
from env.testing.runner import run_tests

PROMPTS = ["code.all", "test.all", "test.regression", "repair.oneshot"]


@pytest.mark.req("ENV-40")
@pytest.mark.parametrize("name", PROMPTS)
def test_prompt_has_playbook_slot(name):
    p = load_prompt(name)
    assert "{playbook}" in p.system + p.user


@pytest.mark.req("ENV-40")
def test_playbook_text_holds_rules_and_reference():
    text = playbook()
    assert "TemplateResponse(request" in text and "--- reference/app/main.py ---" in text
    assert "--- reference/tests/test_reference.py ---" in text
    assert len(text) <= 9000


@pytest.mark.req("ENV-40")
def test_reference_app_tests_pass_with_generated_conftest(tmp_path):
    ref = Path(str(files("env.agents").joinpath("prompts", "reference")))
    shutil.copytree(ref / "app", tmp_path / "03-code" / "app", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(ref / "tests", tmp_path / "04-tests", ignore=shutil.ignore_patterns("__pycache__"))
    (tmp_path / "04-tests" / "conftest.py").write_text(CONFTEST, encoding="utf-8")
    run = run_tests(tmp_path)
    assert run.returncode == 0, run.output[-3000:]
    assert run.counts.get("passed", 0) >= 5


@pytest.mark.req("ENV-40")
def test_absence_is_checked_on_the_exact_message_in_the_playbook_and_its_reference():
    """Tic-tac-toe run 2026-12-11: tests asserted `'wins' not in page`; the score line of another requirement
    ("X wins: 0, …") put the word there, and two correct tests had to be dropped. The reference test did the same."""
    import re
    assert "NOT shown" in playbook() and "exact message" in playbook()
    ref = Path(str(files("env.agents").joinpath("prompts", "reference", "tests", "test_reference.py"))).read_text()
    for absent in re.findall(r'assert "([^"]+)" not in', ref):
        assert len(absent.split()) >= 3, f"{absent!r}: a fragment, not the exact message"
