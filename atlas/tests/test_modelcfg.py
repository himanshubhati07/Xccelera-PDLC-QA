"""Model configuration: a saved API key is used alone, never shown, and a wrong key gives a clear message instead of using the Claude login."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import brain  # noqa: E402
import modelcfg  # noqa: E402


@pytest.fixture()
def cfg(tmp_path, monkeypatch):
    env = {}
    monkeypatch.setattr(modelcfg, "CFG", tmp_path / "model_config.json")
    monkeypatch.setattr(modelcfg, "HOME", tmp_path / "home")
    monkeypatch.setattr(modelcfg.core, "read_env_file", lambda: dict(env))
    monkeypatch.setattr(modelcfg.core, "write_env", lambda pairs: env.update(pairs))
    monkeypatch.delenv("ATLAS_API_KEY", raising=False)
    monkeypatch.delenv("ATLAS_MODEL", raising=False)
    return env


KEY = "sk-ant-api03-ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"


def test_the_page_never_sees_the_key_only_its_last_four_characters(cfg):
    out = modelcfg.save({"mode": "key", "key": KEY, "model": "claude-sonnet-5-5"})
    assert out["mode"] == "key" and out["has_key"] and out["key_hint"] == "…6789" and KEY not in json.dumps(out)
    assert cfg["ATLAS_API_KEY"] == KEY and KEY not in modelcfg.CFG.read_text(encoding="utf-8")


def test_bad_input_is_refused_in_plain_words(cfg):
    with pytest.raises(ValueError, match="does not look like an API key"):
        modelcfg.save({"mode": "key", "key": "hello world"})
    with pytest.raises(ValueError, match="Paste your API key"):
        modelcfg.save({"mode": "key"})
    with pytest.raises(ValueError, match="http"):
        modelcfg.save({"mode": "subscription", "base_url": "ftp://x"})


def test_in_key_mode_the_call_uses_only_the_key_and_its_own_empty_home(cfg, monkeypatch):
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "login-token")
    assert modelcfg.call_env() is None                                  # subscription mode: leave everything as it is
    modelcfg.save({"mode": "key", "key": KEY, "base_url": "https://gateway.example.com"})
    env = modelcfg.call_env()
    assert env["ANTHROPIC_API_KEY"] == KEY and env["ANTHROPIC_BASE_URL"] == "https://gateway.example.com"
    assert "CLAUDE_CODE_OAUTH_TOKEN" not in env and env["CLAUDE_CONFIG_DIR"] == str(modelcfg.HOME)
    assert KEY[-20:] in (modelcfg.HOME / ".claude.json").read_text(encoding="utf-8")


def test_removing_the_key_goes_back_to_the_login(cfg):
    modelcfg.save({"mode": "key", "key": KEY})
    out = modelcfg.remove_key()
    assert out["mode"] == "subscription" and not out["has_key"] and modelcfg.call_env() is None


def test_brain_passes_the_key_environment_and_model_and_explains_a_refused_key(cfg, monkeypatch):
    modelcfg.save({"mode": "key", "key": KEY, "model": "claude-haiku-5-5"})
    seen = {}

    class P:
        stdout = json.dumps({"is_error": True, "result": "Invalid API key · Fix external API key"})
        stderr = ""

    def fake_run(cmd, **kw):
        seen["cmd"], seen["env"] = cmd, kw.get("env")
        return P()
    monkeypatch.setattr(brain.subprocess, "run", fake_run)
    monkeypatch.setattr(brain, "IMPL", None)
    with pytest.raises(brain.BrainError, match="API key was refused"):
        brain.ask("hi")
    assert "--model" in seen["cmd"] and "claude-haiku-5-5" in seen["cmd"] and seen["env"]["ANTHROPIC_API_KEY"] == KEY
