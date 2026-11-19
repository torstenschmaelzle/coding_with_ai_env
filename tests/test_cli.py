import pytest

from env.cli import main


def test_cli_requires_a_command(capsys):
    with pytest.raises(SystemExit):
        main([])


@pytest.mark.req("ENV-05")
def test_ping_without_key_fails_cleanly(monkeypatch, tmp_path, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    assert main(["ping"]) == 1
    assert "OPENROUTER_API_KEY" in capsys.readouterr().out
