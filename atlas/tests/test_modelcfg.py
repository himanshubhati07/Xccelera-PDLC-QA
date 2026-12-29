"""Model configuration: a key is tried first and kept only if the provider accepts it, never shown again, and each job goes to the provider chosen for it."""
import http.server
import json
import sys
import threading
import types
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
    monkeypatch.setattr(modelcfg, "verify", lambda prov, key: {"ok": False, "label": "The key was refused. Check that it is correct and still active.", "kind": "auth", "models": []})
    with pytest.raises(ValueError, match="refused. Check.*Nothing was saved"):
        modelcfg.save_key("anthropic", KEY)
    assert not cfg and not modelcfg.public()["providers"][1]["has_key"]
    monkeypatch.setattr(modelcfg, "verify", lambda prov, key: {"ok": True, "label": "Key works · has credit", "kind": "", "models": ["m-1", "m-2"]})
    out = modelcfg.save_key("anthropic", KEY)
    row = next(p for p in out["providers"] if p["id"] == "anthropic")
    assert row["ok"] and row["status"] == "Key works · has credit" and cfg["ATLAS_API_KEY"] == KEY
    assert KEY not in json.dumps(out) and row["key_hint"].endswith("6789")                 # the page never gets the key


def test_a_key_that_does_not_look_like_the_provider_is_refused_without_a_call(cfg, monkeypatch):
    monkeypatch.setattr(modelcfg, "verify", lambda *a: pytest.fail("no call may be made for a key of the wrong shape"))
    with pytest.raises(ValueError, match="does not look like a OpenAI key"):
        modelcfg.save_key("openai", "hello world")
    with pytest.raises(ValueError, match="does not look like a OpenRouter key"):
        modelcfg.save_key("openrouter", OAI)


def test_removing_a_key_forgets_it(cfg, monkeypatch):
    monkeypatch.setattr(modelcfg, "verify", lambda *a: {"ok": True, "label": "Key works · has credit", "kind": "", "models": ["gpt-4o-mini", "gpt-4o"]})
    modelcfg.save_key("openai", OAI)
    out = modelcfg.remove_key("openai")
    assert not next(p for p in out["providers"] if p["id"] == "openai")["has_key"] and cfg["ATLAS_KEY_OPENAI"] == ""


def test_automatic_takes_the_first_working_key_else_the_login_and_a_job_can_choose(cfg, monkeypatch):
    assert modelcfg.route("judge")[0] == "login"
    monkeypatch.setattr(modelcfg, "verify", lambda *a: {"ok": True, "label": "Key works · has credit", "kind": "", "models": ["gpt-4o-mini", "gpt-4o"]})
    modelcfg.save_key("openai", OAI)
    assert modelcfg.route("judge")[:2] == ("openai", "gpt-4o-mini")
    modelcfg.save_key("anthropic", KEY)
    assert modelcfg.route("judge")[0] == "anthropic"                                       # anthropic comes first in the order
    modelcfg.save_settings({"jobs": {"judge": {"provider": "openai", "model": "gpt-4o"}, "write": {"provider": "login", "model": ""}}})
    assert modelcfg.route("judge")[:2] == ("openai", "gpt-4o") and modelcfg.route("write")[0] == "login" and modelcfg.route("pages")[0] == "anthropic"
    modelcfg.save_settings({"jobs": {"pages": {"provider": "openrouter", "model": ""}}})
    with pytest.raises(RuntimeError, match="No key is saved for OpenRouter"):
        modelcfg.route("pages")


def test_the_limit_is_kept_and_bad_values_are_refused(cfg):
    assert modelcfg.calls_limit() == 400
    modelcfg.save_settings({"limits": {"calls": 1200}})
    assert modelcfg.calls_limit() == 1200
    with pytest.raises(ValueError, match="whole number"):
        modelcfg.save_settings({"limits": {"calls": "many"}})
    for bad in (-200, 0, 9, 100001):
        with pytest.raises(ValueError, match="between 10 and 100000"):
            modelcfg.save_settings({"limits": {"calls": bad}})
    assert modelcfg.calls_limit() == 1200  # a refused value changes nothing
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
    assert asked_from("aieval", "ai_judge") == "judge" and asked_from("aieval", "golden_generate") == "write"
    assert asked_from("driver", "step") == "pages" and asked_from("studio", "build_suite") == "write" and asked_from("studio", "bug_draft") == "write"
    assert asked_from("studio", "_diagnose") == "pages" and asked_from("studio", "repair_item") == "pages"


def test_an_openai_style_call_works_and_a_refused_key_is_explained(cfg, monkeypatch):
    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            if self.headers.get("Authorization") != "Bearer " + OAI:
                self.send_response(401)
                self.end_headers()
                self.wfile.write(json.dumps({"error": {"message": "Incorrect API key provided"}}).encode())
                return
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps({"data": [{"id": i} for i in ("gpt-4o", "gpt-4o-mini", "text-embedding-3-small", "whisper-1", "gpt-4o-audio-preview", "dall-e-3")]}).encode())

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
    monkeypatch.setitem(modelcfg.PROVIDERS["openai"], "list", f"http://127.0.0.1:{srv.server_port}/v1/models")
    text, usage, cost, model = modelcfg.http_chat("openai", OAI, "gpt-4o", "sys", "hi")
    assert (text, usage, model) == ("OK", {"in": 7, "out": 2}, "gpt-4o")
    v = modelcfg.verify("openai", OAI)
    assert v["ok"] and v["label"] == "Key works · has credit" and v["models"] == ["gpt-4o", "gpt-4o-mini"]       # embeddings and audio models are not offered
    v = modelcfg.verify("openai", "sk-proj-wrongwrongwrongwrongwrong")
    srv.shutdown()
    assert not v["ok"] and v["kind"] == "auth" and "refused" in v["label"] and not v["models"]


def test_brain_sends_each_job_to_its_provider_and_records_which(cfg, monkeypatch):
    monkeypatch.setattr(modelcfg, "verify", lambda *a: {"ok": True, "label": "Key works · has credit", "kind": "", "models": ["gpt-4o-mini", "gpt-4o"]})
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


def test_no_credit_pauses_the_job_and_the_same_call_is_tried_again_after_the_tester_acts(cfg, monkeypatch):
    monkeypatch.setattr(modelcfg, "verify", lambda *a: {"ok": True, "label": "Key works · has credit", "kind": "", "models": ["gpt-4o-mini"]})
    modelcfg.save_key("openai", OAI)
    calls, asked = [], []

    def flaky(prov, key, model, system, prompt, timeout=300, max_tokens=None):
        calls.append(prompt)
        if len(calls) == 1:
            raise RuntimeError("HTTP 429 You exceeded your current quota, please check your plan and billing details")
        return "done after credit", {"in": 3, "out": 1}, None, model
    monkeypatch.setattr(modelcfg, "http_chat", flaky)
    monkeypatch.setattr(brain, "IMPL", None)
    monkeypatch.setattr(brain, "RECORD", None)
    monkeypatch.setattr(brain, "LIMIT_CHECK", None)
    monkeypatch.setattr(brain, "BLOCK_HOOK", lambda cid, prov, job, kind, msg: asked.append((prov, kind)) or "retry")
    with brain.project("p1"):
        assert brain.ask("the long job") == "done after credit"
    assert asked == [("openai", "credit")] and calls == ["the long job", "the long job"]                  # the same call, not a restart
    assert modelcfg.public()["providers"][0]["ok"]                                                         # the label is good again once it worked
    monkeypatch.setattr(brain, "BLOCK_HOOK", lambda *a: "stop")
    calls.clear()
    monkeypatch.setattr(modelcfg, "http_chat", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("HTTP 402 insufficient credit")))
    with brain.project("p1"), pytest.raises(brain.BrainBlocked, match="no credit"):
        brain.ask("again")


def test_the_chat_asks_and_waits_then_switches_provider_when_a_job_was_pinned(cfg, monkeypatch):
    import studio
    monkeypatch.setattr(modelcfg, "verify", lambda *a: {"ok": True, "label": "Key works · has credit", "kind": "", "models": ["m"]})
    modelcfg.save_key("openai", OAI)
    modelcfg.save_key("anthropic", KEY)
    modelcfg.save_settings({"jobs": {"write": {"provider": "anthropic", "model": ""}}})
    modelcfg.mark_bad("anthropic", "credit", "The account behind this key has no credit left.")
    said = []
    monkeypatch.setattr(studio, "say", lambda cid, text, kind="text", **kw: said.append((kind, text, kw)))
    monkeypatch.setattr(studio, "audit", lambda *a, **k: None)
    monkeypatch.setattr(studio, "unattended", lambda cid: False)
    monkeypatch.setattr(studio, "_wait", lambda cid, hours=6: {"cmd": "opt_1"})                          # option 1 = continue with OpenAI
    assert studio._ai_blocked("p1", "anthropic", "write", "credit", "The account behind this key has no credit left.") == "retry"
    card = next(x for x in said if x[0] == "card")
    assert "nothing has to start from the beginning" in card[1] and [b["label"] for b in card[2]["buttons"]] == ["I fixed it, try again", "Continue with OpenAI", "Stop here"]
    assert modelcfg.route("write")[0] == "openai"


def test_an_unpinned_job_moves_to_the_next_provider_without_asking(cfg, monkeypatch):
    import studio
    monkeypatch.setattr(modelcfg, "verify", lambda *a: {"ok": True, "label": "Key works · has credit", "kind": "", "models": ["m"]})
    modelcfg.save_key("openai", OAI)
    modelcfg.save_key("anthropic", KEY)
    modelcfg.mark_bad("anthropic", "credit", "no credit")
    said = []
    monkeypatch.setattr(studio, "say", lambda cid, text, kind="text", **kw: said.append(kind))
    monkeypatch.setattr(studio, "audit", lambda *a, **k: None)
    monkeypatch.setattr(studio, "_wait", lambda *a, **k: pytest.fail("nothing should be asked: another provider works"))
    assert studio._ai_blocked("p1", "anthropic", "judge", "credit", "no credit") == "retry" and said == ["text"] and modelcfg.route("judge")[0] == "openai"


def test_claude_code_runs_with_a_console_of_its_own(monkeypatch):
    """The server runs without a console on Windows; Claude Code started from it used to be closed after a few seconds, so every longer AI answer came back empty."""
    import subprocess
    import sys as _sys
    import brain
    seen = {}

    def fake_run(cmd, **kw):
        seen.update(kw)
        return types.SimpleNamespace(stdout='{"result": "ok", "usage": {}}', stderr="", returncode=0)
    monkeypatch.setattr(brain.subprocess, "run", fake_run)
    try:
        brain._cli("login", "", "", "hi", "system", 30)
    except Exception:                                                     # noqa: BLE001  (only the way it is started matters here)
        pass
    if _sys.platform == "win32":
        assert seen.get("creationflags") == subprocess.CREATE_NO_WINDOW
    else:
        assert "creationflags" not in seen
