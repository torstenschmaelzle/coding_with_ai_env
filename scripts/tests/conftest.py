import os
import sys
from pathlib import Path

# The ticket-path tests create throw-away git repos; give them a fixed identity so they never depend on the
# machine (a CI runner has none), as tests/conftest.py does for the environment's tests.
os.environ.setdefault("GIT_AUTHOR_NAME", "env-tests")
os.environ.setdefault("GIT_AUTHOR_EMAIL", "env-tests@example.invalid")
os.environ.setdefault("GIT_COMMITTER_NAME", "env-tests")
os.environ.setdefault("GIT_COMMITTER_EMAIL", "env-tests@example.invalid")

# The scripts are plain files, not a package: make them importable for the tests.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
