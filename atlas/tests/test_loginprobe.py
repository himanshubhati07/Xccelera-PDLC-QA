"""Atlas finds out by itself whether a site has a login, so a tester of an open site is never asked for one."""
import sys
import types
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import loginprobe   # noqa: E402
import studio   # noqa: E402


def facts(**k):
    return {"status": 200, "start_url": "https://x.test", "final_url": "https://x.test/", "passwords": 0, "labels": [], "text_len": 3000, **k}


def test_every_kind_of_front_door_is_told_apart():
    assert loginprobe.classify(facts())["verdict"] == "none"
    assert loginprobe.classify(facts(labels=["Home", "About us", "Contact"]))["verdict"] == "none"
    assert loginprobe.classify(facts(labels=["Home", "Sign in"]))["verdict"] == "optional"
    assert loginprobe.classify(facts(labels=["Pricing", "Create an account"]))["verdict"] == "optional"
    assert loginprobe.classify(facts(passwords=1))["verdict"] == "optional"              # a password box on a rich page is only a side widget
    assert loginprobe.classify(facts(passwords=1, text_len=120))["verdict"] == "required"
    assert loginprobe.classify(facts(final_url="https://x.test/login?next=/"))["verdict"] == "required"
    assert loginprobe.classify(facts(final_url="https://x.test/authors"))["verdict"] == "none"       # /authors is not a login page
    assert loginprobe.classify(facts(status=401))["verdict"] == "required"
    assert loginprobe.classify(facts(status=403))["verdict"] == "required"
    assert loginprobe.classify(facts(status=404))["verdict"] == "unreachable"
    assert loginprobe.classify(facts(status=0, error="I could not open it: dns"))["verdict"] == "unreachable"


def _project(tmp_path, monkeypatch, verdict, url=""):
    cid = tmp_path.name
    saved = {"id": cid, "name": "Shop", "url": url, "email": "", "cred_prefix": ""}
    studio.API = types.SimpleNamespace(cdir=lambda c: tmp_path, conn=lambda c: dict(saved), save_conn=lambda c, pw="": saved.update(c), creds=lambda c: (c.get("email", ""), ""))
    monkeypatch.setattr(loginprobe, "probe", lambda u, timeout=20: {"verdict": verdict, "reason": "because", "final_url": u})
    studio.ST.pop(cid, None)
    return cid, saved


def test_a_new_project_first_asks_only_for_the_address(tmp_path, monkeypatch):
    cid, _ = _project(tmp_path, monkeypatch, "none")
    studio.ask_access(cid)
    form = [m for m in studio.state(cid)["msgs"] if m["kind"] == "form"][-1]
    assert [f["name"] for f in form["fields"]] == ["url"]


def test_an_open_site_is_never_asked_for_a_login(tmp_path, monkeypatch):
    cid, saved = _project(tmp_path, monkeypatch, "none")
    studio.submit_access(cid, {"url": "shop.example.com"})
    last = studio.state(cid)["msgs"][-1]
    assert saved["url"] == "https://shop.example.com" and last["kind"] == "text" and not any(m["kind"] == "form" and m["fields"] for m in studio.state(cid)["msgs"][-1:])
    assert [b["action"] for b in last["buttons"]] == ["access_public", "access_login"]
    studio.access_public(cid)
    assert saved["auth"] == "none" and saved["email"] == ""


def test_a_site_with_an_optional_login_offers_both_ways(tmp_path, monkeypatch):
    cid, _ = _project(tmp_path, monkeypatch, "optional")
    studio.submit_access(cid, {"url": "https://shop.example.com"})
    assert [b["action"] for b in studio.state(cid)["msgs"][-1]["buttons"]] == ["access_public", "access_login"]
    studio.ask_access(cid, login_only=True)
    form = [m for m in studio.state(cid)["msgs"] if m["kind"] == "form"][-1]
    assert "email" in [f["name"] for f in form["fields"]] and "public" not in [f["name"] for f in form["fields"]]


def test_a_login_wall_asks_for_the_login_at_once(tmp_path, monkeypatch):
    cid, _ = _project(tmp_path, monkeypatch, "required")
    studio.submit_access(cid, {"url": "https://app.example.com"})
    form = [m for m in studio.state(cid)["msgs"] if m["kind"] == "form"][-1]
    assert {"email", "password"} <= {f["name"] for f in form["fields"]} and "public" not in {f["name"] for f in form["fields"]}


def test_an_unreachable_address_is_asked_again(tmp_path, monkeypatch):
    cid, saved = _project(tmp_path, monkeypatch, "unreachable")
    studio.submit_access(cid, {"url": "https://nothing.example.com"})
    assert saved["url"] == "" and [m for m in studio.state(cid)["msgs"] if m["kind"] == "form"][-1]["fields"][0]["name"] == "url"


def test_an_address_without_a_login_decision_is_looked_at_before_a_password_is_demanded(tmp_path, monkeypatch):
    cid, saved = _project(tmp_path, monkeypatch, "none", url="https://shop.example.com")
    studio.need_access(cid, password_only=True)
    assert studio.state(cid)["msgs"][-1]["buttons"][0]["action"] == "access_public"


def test_zero_api_groups_is_explained_by_what_exploring_saw(tmp_path, monkeypatch):
    import json
    cid, _ = _project(tmp_path, monkeypatch, "none")
    (tmp_path / "discovery.json").write_text(json.dumps({"screens": [{"path": "/"}], "endpoints": [{"method": "POST", "path": "https://api.x.test/api/consent"}, {"method": "POST", "path": "/api/events"}]}), encoding="utf-8")
    note = " ".join(studio._api_note(cid, 0))
    assert "saw 2 calls (consent, events)" in note and "POST" in note and "no API check" in note
    assert studio._api_note(cid, 3) == []
    assert "2 API calls" in studio._chat_context(cid) and "POST https://api.x.test/api/consent" in studio._chat_context(cid)


def test_test_data_can_be_set_in_settings_as_well_as_asked_in_the_chat(tmp_path, monkeypatch):
    import pytest
    cid, saved = _project(tmp_path, monkeypatch, "none", url="https://shop.example.com")
    assert studio.write_setting(cid) == {"mode": "ask", "live": True, "host": "shop.example.com"}
    with pytest.raises(ValueError, match="does not look like a test"):
        studio.set_write_setting(cid, "allow")                                 # a live-looking site needs the tick
    assert studio.write_setting(cid)["mode"] == "ask"
    assert studio.set_write_setting(cid, "allow", confirm=True)["mode"] == "allow" and studio._ok_write(cid) is True
    assert studio.set_write_setting(cid, "readonly")["mode"] == "readonly" and studio._ok_write(cid) is False
    assert studio.set_write_setting(cid, "ask")["mode"] == "ask" and studio.state(cid)["allow_write"] is None      # the chat asks again
    assert studio.set_write_setting(cid, "allow", test_site=True)["live"] is False and "shop.example.com" in saved["safe_hosts"]
    with pytest.raises(ValueError):
        studio.set_write_setting(cid, "maybe")
    assert any("live_write_override" in l or "site_marked_as_test_site" in l for l in (tmp_path / "audit.jsonl").read_text(encoding="utf-8").splitlines())
