import pytest

from env.llm.config import LLMConfig, MissingApiKey


def test_reads_env_file_without_overriding_real_environment(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text("# comment\nOPENROUTER_API_KEY=sk-from-file\nLLM_MODEL='deepseek/x'\nLLM_MODE=replay-strict\n")
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.setenv("LLM_MODEL", "from-env")
    cfg = LLMConfig.from_env(env)
    assert (cfg.api_key, cfg.model, cfg.mode) == ("sk-from-file", "from-env", "replay-strict")


def test_defaults_match_lab_setup(tmp_path, monkeypatch):
    for k in ("OPENROUTER_API_KEY", "LLM_MODEL", "OPENROUTER_BASE_URL", "LLM_MODE"):
        monkeypatch.delenv(k, raising=False)
    cfg = LLMConfig.from_env(tmp_path / "missing.env")
    assert cfg.model == "openrouter:tiered", "the lab key, effort per step (ADR 0004, 0029)"
    assert cfg.base_url == "https://openrouter.ai/api/v1"
    assert cfg.mode == "replay"
    with pytest.raises(MissingApiKey, match="OPENROUTER_API_KEY"):
        cfg.require_key()


def test_invalid_mode_rejected():
    with pytest.raises(ValueError):
        LLMConfig(mode="yolo")
