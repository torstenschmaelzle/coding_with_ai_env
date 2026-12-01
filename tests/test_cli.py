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


@pytest.mark.req("NFR-01")
def test_env_mcp_refuses_a_folder_that_is_not_a_project(tmp_path):
    with pytest.raises(SystemExit, match="not a project folder"):
        main(["mcp", "--project", str(tmp_path)])
