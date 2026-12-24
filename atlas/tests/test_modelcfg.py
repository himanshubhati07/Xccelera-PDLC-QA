"""Model configuration: a key is tried first and kept only if the provider accepts it, never shown again, and each job goes to the provider chosen for it."""
import http.server
import json
import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import brain  # noqa: E402
import modelcfg  # noqa: E402

KEY = "sk-ant-api03-ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
OAI = "sk-proj-ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"


@pytest.fixture()
def cfg(tmp_path, monkeypatch):
    env = {}
    monkeypatch.setattr(modelcfg, "CFG", tmp_path / "model_config.json")
    monkeypatch.setattr(modelcfg, "HOME", tmp_path / "home")
    monkeypatch.setattr(modelcfg.core, "read_env_file", lambda: dict(env))
    monkeypatch.setattr(modelcfg.core, "write_env", lambda pairs: env.update(pairs))
    for p in modelcfg.PROVIDERS.values():
        monkeypatch.delenv(p["env"], raising=False)
    monkeypatch.delenv("ATLAS_MODEL", raising=False)
    return env


def test_a_key_is_tried_first_and_kept_only_if_it_works(cfg, monkeypatch):
    monkeypatch.setattr(modelcfg, "check", lambda prov, key: (False, "The key was refused. Check that it is correct and still active."))
    with pytest.raises(ValueError, match="refused. Check.*Nothing was saved"):
        modelcfg.save_key("anthropic", KEY)
    assert not cfg and not modelcfg.public()["providers"][1]["has_key"]
    monkeypatch.setattr(modelcfg, "check", lambda prov, key: (True, "Key works · has credit"))
    out = modelcfg.save_key("anthropic", KEY)
    row = next(p for p in out["providers"] if p["id"] == "anthropic")
    assert row["ok"] and row["status"] == "Key works · has credit" and cfg["ATLAS_API_KEY"] == KEY
    assert KEY not in json.dumps(out) and row["key_hint"].endswith("6789")                 # the page never gets the key


def test_a_key_that_does_not_look_like_the_provider_is_refused_without_a_call(cfg, monkeypatch):
    monkeypatch.setattr(modelcfg, "check", lambda *a: pytest.fail("no call may be made for a key of the wrong shape"))
    with pytest.raises(ValueError, match="does not look like a OpenAI key"):
        modelcfg.save_key("openai", "hello world")
    with pytest.raises(ValueError, match="does not look like a OpenRouter key"):
        modelcfg.save_key("openrouter", OAI)


def test_removing_a_key_forgets_it(cfg, monkeypatch):
    monkeypatch.setattr(modelcfg, "check", lambda *a: (True, "Key works · has credit"))
    modelcfg.save_key("openai", OAI)
    out = modelcfg.remove_key("openai")
    assert not next(p for p in out["providers"] if p["id"] == "openai")["has_key"] and cfg["ATLAS_KEY_OPENAI"] == ""


def test_automatic_takes_the_first_working_key_else_the_login_and_a_job_can_choose(cfg, monkeypatch):
    assert modelcfg.route("judge")[0] == "login"
    monkeypatch.setattr(modelcfg, "check", lambda *a: (True, "Key works · has credit"))
    modelcfg.save_key("openai", OAI)
    assert modelcfg.route("judge")[:2] == ("openai", "gpt-4o-mini")
    modelcfg.save_key("anthropic", KEY)
    assert modelcfg.route("judge")[0] == "anthropic"                                       # anthropic comes first in the order
    modelcfg.save_settings({"jobs": {"judge": {"provider": "openai", "model": "gpt-4o"}, "write": {"provider": "login", "model": ""}}})
    assert modelcfg.route("judge")[:2] == ("openai", "gpt-4o") and modelcfg.route("write")[0] == "login" and modelcfg.route("fix")[0] == "anthropic"
    modelcfg.save_settings({"jobs": {"fix": {"provider": "openrouter", "model": ""}}})
    with pytest.raises(RuntimeError, match="No key is saved for OpenRouter"):
        modelcfg.route("fix")


def test_the_limit_is_kept_and_bad_values_are_refused(cfg):
    assert modelcfg.calls_limit() == 400
    modelcfg.save_settings({"limits": {"calls": 1200}})
    assert modelcfg.calls_limit() == 1200
    with pytest.raises(ValueError, match="whole number"):
        modelcfg.save_settings({"limits": {"calls": "many"}})
    with pytest.raises(ValueError, match="character"):
        modelcfg.save_settings({"jobs": {"judge": {"provider": "openai", "model": "bad model!"}}})


def test_claude_code_for_a_key_runs_alone_in_its_own_home(cfg, monkeypatch):
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "login-token")
    assert modelcfg.cli_env("login", "") is None and modelcfg.cli_env("openai", OAI) is None
    env = modelcfg.cli_env("anthropic", KEY)
    assert env["ANTHROPIC_API_KEY"] == KEY and "CLAUDE_CODE_OAUTH_TOKEN" not in env and env["CLAUDE_CONFIG_DIR"] == str(modelcfg.HOME)
    sub = modelcfg.cli_env("claude_sub", "sk-ant-oat01-" + "x" * 30)
    assert sub["CLAUDE_CODE_OAUTH_TOKEN"].startswith("sk-ant-oat01") and "ANTHROPIC_API_KEY" not in sub


def test_the_job_is_known_from_the_function_that_asked():
    def asked_from(mod, fn):
        ns = {"__name__": mod}
        exec(f"import brain\ndef {fn}(): return brain._job()", ns)
        return ns[fn]()
    assert asked_from("aieval", "ai_judge") == "judge" and asked_from("aieval", "golden_generate") == "golden"
    assert asked_from("driver", "step") == "navigate" and asked_from("studio", "bug_draft") == "report" and asked_from("studio", "build_suite") == "write"
    assert asked_from("studio", "_diagnose") == "fix" and asked_from("studio", "_route") == "chat"


def test_an_openai_style_call_works_and_a_refused_key_is_explained(cfg, monkeypatch):
    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n))
            if self.headers.get("Authorization") != "Bearer " + OAI:
                self.send_response(401)
                self.end_headers()
                self.wfile.write(json.dumps({"error": {"message": "Incorrect API key provided"}}).encode())
                return
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps({"model": body["model"], "choices": [{"message": {"content": "OK"}}], "usage": {"prompt_tokens": 7, "completion_tokens": 2}}).encode())
    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setitem(modelcfg.PROVIDERS["openai"], "url", f"http://127.0.0.1:{srv.server_port}/v1/chat/completions")
    text, usage, cost, model = modelcfg.http_chat("openai", OAI, "gpt-4o", "sys", "hi")
    assert (text, usage, model) == ("OK", {"in": 7, "out": 2}, "gpt-4o")
    ok, label = modelcfg.check("openai", OAI)
    assert ok and label == "Key works · has credit"
    ok, label = modelcfg.check("openai", "sk-proj-wrongwrongwrongwrongwrong")
    srv.shutdown()
    assert not ok and "refused" in label


def test_brain_sends_each_job_to_its_provider_and_records_which(cfg, monkeypatch):
    monkeypatch.setattr(modelcfg, "check", lambda *a: (True, "Key works · has credit"))
    modelcfg.save_key("openai", OAI)
    modelcfg.save_settings({"jobs": {"write": {"provider": "openai", "model": "gpt-4o"}}})
    seen, recorded = {}, []
    monkeypatch.setattr(modelcfg, "http_chat", lambda prov, key, model, system, prompt, timeout=300, max_tokens=None: seen.update(prov=prov, key=key, model=model) or ("fine", {"in": 10, "out": 4}, None, model))
    monkeypatch.setattr(brain, "IMPL", None)
    monkeypatch.setattr(brain, "RECORD", lambda cid, u: recorded.append(u))
    monkeypatch.setattr(brain, "LIMIT_CHECK", None)
    with brain.project("p1"):
        assert brain.ask("hello") == "fine"
    assert seen == {"prov": "openai", "key": OAI, "model": "gpt-4o"}
    assert recorded[0]["provider"] == "openai" and recorded[0]["job"] == "write" and recorded[0]["tokens_in"] == 10
