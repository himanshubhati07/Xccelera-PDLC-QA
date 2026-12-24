import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import core  # noqa: E402
import flowrun  # noqa: E402
import vault  # noqa: E402


def _env(monkeypatch):
    saved = {}
    monkeypatch.setattr(core, "write_env", lambda pairs: saved.update(pairs))
    monkeypatch.setattr(core, "read_env_file", lambda: dict(saved))
    return saved


def test_secret_goes_to_env_and_never_to_the_project_file(tmp_path, monkeypatch):
    saved = _env(monkeypatch)
    out = vault.save("demo", tmp_path, {"label": "Admin login", "kind": "login", "username": "a@b.co", "secret": "S3cret!x"})
    assert out["has_secret"] and "secret" not in out
    assert "S3cret!x" in saved.values()
    assert "S3cret!x" not in (tmp_path / "vault.json").read_text(encoding="utf-8")
    assert vault.listing("demo", tmp_path)[0]["username"] == "a@b.co"
    assert vault.secret_of("demo", tmp_path, out["id"]) == "S3cret!x"


def test_editing_without_a_secret_keeps_the_old_one(tmp_path, monkeypatch):
    _env(monkeypatch)
    a = vault.save("demo", tmp_path, {"label": "Payment API key", "kind": "api key", "secret": "k-1"})
    vault.save("demo", tmp_path, {"id": a["id"], "label": "Payment key", "kind": "api key", "secret": ""})
    assert vault.secret_of("demo", tmp_path, a["id"]) == "k-1"
    assert vault.listing("demo", tmp_path)[0]["label"] == "Payment key"
    vault.remove("demo", tmp_path, a["id"])
    assert vault.listing("demo", tmp_path) == []


def test_match_finds_the_credential_that_looks_like_the_need(tmp_path, monkeypatch):
    _env(monkeypatch)
    vault.save("demo", tmp_path, {"label": "Admin login", "kind": "login", "username": "a@b.co", "secret": "pw1"})
    vault.save("demo", tmp_path, {"label": "Stripe API key", "kind": "api key", "secret": "k-2"})
    assert vault.match("demo", tmp_path, "Admin password")["label"] == "Admin login"
    assert vault.match("demo", tmp_path, "API key")["label"] == "Stripe API key"
    assert vault.match("demo", tmp_path, "Favourite colour") is None


def test_a_fill_step_with_a_secret_placeholder_asks_the_hook(monkeypatch):
    asked, typed = [], []

    class Loc:
        pass

    monkeypatch.setattr(flowrun, "_find", lambda page, tgt, hooks, field=False: (Loc(), "field"))
    monkeypatch.setattr(flowrun, "fill_smart", lambda page, loc, val, how="": typed.append(val) or "typed into field")
    hooks = {"allow_write": True, "need_value": lambda label: asked.append(label) or "typed-secret"}
    st, detail = flowrun.do_step(None, "http://x", {"do": "fill", "target": "Password", "value": "{{secret:Admin password}}"}, hooks=hooks)
    assert st == "passed" and asked == ["Admin password"] and typed == ["typed-secret"] and "typed-secret" not in detail
    hooks["need_value"] = lambda label: None
    st, detail = flowrun.do_step(None, "http://x", {"do": "fill", "target": "Password", "value": ""}, hooks=hooks)
    assert st == "skipped"


def test_unknown_button_is_asked_then_remembered(monkeypatch):
    class Loc:
        pass
    seen = {}

    def fake_locate(page, label):
        return (Loc(), f"button {label}") if label == "Start review" else (None, f"“{label}” not found")

    monkeypatch.setattr(flowrun, "locate", fake_locate)
    monkeypatch.setattr(flowrun, "find_field", lambda page, label: (None, "none"))
    monkeypatch.setattr(flowrun, "heal", lambda page, tgt, field: None)
    asked = []
    hooks = {"ask_target": lambda label, field: asked.append(label) or "Start review"}
    class Page:                                                     # _find looks again for a few seconds, so it needs a page that can wait
        def wait_for_timeout(self, ms):
            import time
            time.sleep(ms / 1000)
    loc, how = flowrun._find(Page(), "Begin", hooks)
    assert loc and asked == ["Begin"] and hooks["learned_now"] == {"was": "Begin", "now": "Start review"}
    loc, _ = flowrun._find(Page(), "Begin", {"learned": {"Begin": "Start review"}})       # next run: no question
    assert loc
    hooks2 = {"ask_target": lambda label, field: None}
    loc, _ = flowrun._find(Page(), "Nothing", hooks2)
    assert loc is None and flowrun._find(Page(), "Nothing", hooks2)[0] is None                       # asked once per run, then it just fails


def test_stop_skips_the_remaining_steps_instead_of_failing_or_passing(monkeypatch):
    class P:
        url = "http://x"
        def on(self, *a): pass
        def remove_listener(self, *a): pass
        def screenshot(self, **k): return b""
    ran = []
    monkeypatch.setattr(flowrun, "do_step", lambda page, base, st, hooks=None: ran.append(st["do"]) or ("passed", "ok"))
    stop = {"now": False}
    hooks = {"should_stop": lambda: stop["now"]}
    steps = [{"do": "goto", "value": "/"}, {"do": "click", "target": "A"}, {"do": "click", "target": "B"}]
    monkeypatch.setattr(flowrun, "run_flow", flowrun.run_flow)
    orig = flowrun.do_step
    def step(page, base, st, hooks=None):
        r = orig(page, base, st, hooks)
        stop["now"] = True
        return r
    monkeypatch.setattr(flowrun, "do_step", step)
    r = flowrun.run_flow(P(), "http://x", steps, None, None, hooks)
    assert r["stopped"] and not r["ok"] and ran == ["goto"] and r["steps"][-1]["status"] == "skipped"


def test_job_events_keep_a_running_number_even_when_the_event_has_its_own_n():
    p = core.Progress.__new__(core.Progress)
    p.job = {}
    p.emit({"kind": "step", "n": 3, "of": 5})
    p.emit({"kind": "item", "n": 1, "of": 29})
    p.emit({"kind": "step", "n": 1, "of": 5})
    ev = p.job["events"]
    assert [e["seq"] for e in ev] == [0, 1, 2] and ev[0]["n"] == 3 and ev[2]["n"] == 1
