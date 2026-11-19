import pytest

from env.llm.__main__ import main
from env.llm.config import LLMConfig
from env.llm.transport import Completion


class Fake:
    def complete(self, model, messages, temperature, json_mode, reasoning=None):
        return Completion('{"ok": true}', 5, 3)


@pytest.mark.req("ENV-05")
def test_ping_reports_success(tmp_path, capsys):
    assert main(LLMConfig(api_key="k", cache_path=tmp_path / "c.sqlite"), Fake()) == 0
    assert "ok=True" in capsys.readouterr().out


@pytest.mark.req("ENV-05")
def test_ping_without_key_explains_what_to_do(tmp_path, capsys):
    assert main(LLMConfig(api_key="", cache_path=tmp_path / "c.sqlite")) == 1
    assert "OPENROUTER_API_KEY" in capsys.readouterr().out
