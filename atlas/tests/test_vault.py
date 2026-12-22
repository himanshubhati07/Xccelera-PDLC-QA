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
