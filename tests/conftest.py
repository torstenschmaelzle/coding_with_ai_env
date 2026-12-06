import os

import pytest

# Tests create throw-away git repos; give them a fixed identity so they never depend on the dev machine.
os.environ.setdefault("GIT_AUTHOR_NAME", "env-tests")
os.environ.setdefault("GIT_AUTHOR_EMAIL", "env-tests@example.invalid")
os.environ.setdefault("GIT_COMMITTER_NAME", "env-tests")
os.environ.setdefault("GIT_COMMITTER_EMAIL", "env-tests@example.invalid")
# The per-view design flow is what most tests script; lean mode (one call) has its own tests that switch it on.
os.environ.setdefault("ENV_LEAN", "0")


@pytest.fixture(autouse=True)
def _isolate_git_config(monkeypatch, tmp_path_factory):
    # Ignore the developer's global git config (hooks, templates, signing) inside test repos.
    home = tmp_path_factory.mktemp("home")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
