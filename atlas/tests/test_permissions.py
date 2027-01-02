"""Checks that touch the real site ask first (in the chat, once, remembered; Settings can change it),
and the role comparison asks for a login per role or makes an account itself through the sign-up."""
import sys
import types
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import studio as S    # noqa: E402
import signupcheck    # noqa: E402


def setup(monkeypatch, tmp_path, answers):
    monkeypatch.setattr(S, "API", types.SimpleNamespace(cdir=lambda c: tmp_path, conn=lambda c: {"id": c, "url": "https://x.test"}))
    asked = []

    def choose(cid, question, options, lines=None, title="", wait_text=""):
        asked.append((title, options))
        return answers.pop(0) if answers else None
    monkeypatch.setattr(S, "choose", choose)
    monkeypatch.setattr(S, "say", lambda *a, **k: None)
    monkeypatch.setattr(S, "audit", lambda *a, **k: None)
    monkeypatch.setattr(S, "save", lambda cid: None)
    monkeypatch.setattr(S, "unattended", lambda cid: False)
    return asked


def test_a_permission_is_asked_once_and_remembered(monkeypatch, tmp_path):
    cid = tmp_path.name
    asked = setup(monkeypatch, tmp_path, [0])
    S.ST[cid] = {"suite": [], "msgs": []}
    assert S.ask_permission(cid, "allow_auth") is True and S.ask_permission(cid, "allow_auth") is True
    assert len(asked) == 1 and asked[0][1][0] == "Yes, allow them"
    asked.clear()
    assert S.ask_permission(cid, "allow_load") is False and S.ST[cid].get("allow_load") is None      # stopped while waiting: nothing decided
    monkeypatch.setattr(S, "unattended", lambda c: True)
    assert S.ask_permission(cid, "allow_signup") is False and len(asked) == 1, "a run by itself never asks"


def test_a_run_asks_every_needed_permission_up_front_and_a_no_is_explained(monkeypatch, tmp_path):
    cid = tmp_path.name
    asked = setup(monkeypatch, tmp_path, [1, 0, 1])
    S.ST[cid] = {"suite": [], "msgs": []}
    S.ask_permissions(cid, [{"type": "authcheck"}, {"type": "loadcheck"}, {"type": "seccheck"}, {"type": "flow"}])
    assert [t for t, _ in asked] == ["Allow login-security checks?", "Allow the load check?", "Allow the sign-out check?"], "the load question is asked once for two checks"
    res = S._exec_authcheck(cid, {"id": "AUTH-security"}, {}, lambda m: None)
    assert res["status"] == "skipped" and "Settings > Permissions" in res["summary"] and "chose not to allow" in res["summary"]
    assert S.permission_settings(cid) == {"allow_auth": "no", "allow_signup": "ask", "allow_load": "allow", "allow_signout": "no", "roles_done": False}
    S.set_permission_settings(cid, {"allow_auth": "allow", "allow_load": "ask"})
    assert S.ST[cid]["allow_auth"] is True and S.ST[cid]["allow_load"] is None


def test_the_role_comparison_asks_for_a_login_per_role_and_can_make_one(monkeypatch, tmp_path):
    cid = tmp_path.name
    S.ST[cid] = {"suite": [], "msgs": [], "allow_signup": True}
    saved = []
    asked = setup(monkeypatch, tmp_path, [0, 1, 2])           # type a login for Engineer; then make an account; then Done (the 3rd option once making is gone)
    monkeypatch.setattr(S, "wanted_roles", lambda c: ["Engineer", "Administrator"])
    monkeypatch.setattr(S, "role_logins", lambda c, e: [(x["label"], x["username"], "pw") for x in saved])
    monkeypatch.setattr(S, "vault_save", lambda c, e: saved.append(e))
    monkeypatch.setattr(S, "ask_login", lambda c, role: saved.append({"label": role, "username": "eng@x.test"}) or True)
    monkeypatch.setattr(S, "test_inbox", lambda c: None)
    monkeypatch.setattr(signupcheck, "create_account", lambda br, base, box, progress, reader: ("new@example.com", "Pw-1", "the account new@example.com was made through the sign-up"))
    got = S.gather_role_logins(cid, {"email": "main@x.test", "br": None, "c": {"url": "https://x.test"}}, lambda m: None)
    assert [g[0] for g in got] == ["Engineer", "New user (made by sign-up)"]
    assert asked[0][1][0] == "I will type a login for “Engineer”"
    assert "Make a new ordinary account yourself (sign-up)" not in asked[2][1], "an account is made at most once per run"


def test_saying_done_with_no_login_stops_the_question_until_settings_resets_it(monkeypatch, tmp_path):
    cid = tmp_path.name
    S.ST[cid] = {"suite": [], "msgs": []}
    asked = setup(monkeypatch, tmp_path, [3])
    monkeypatch.setattr(S, "wanted_roles", lambda c: ["Viewer"])
    monkeypatch.setattr(S, "role_logins", lambda c, e: [])
    assert S.gather_role_logins(cid, {"email": "m"}, lambda m: None) == [] and S.ST[cid]["roles_done"] is True
    assert S.gather_role_logins(cid, {"email": "m"}, lambda m: None) == [] and len(asked) == 1
    S.set_permission_settings(cid, {"ask_roles": True})
    assert "roles_done" not in S.ST[cid]


class _Page:
    def __init__(self):
        self.context = types.SimpleNamespace(close=lambda: None)


class _Browser:
    def new_context(self, **k):
        return types.SimpleNamespace(new_page=lambda: _Page())


def test_an_account_made_by_sign_up_must_be_able_to_sign_in(monkeypatch):
    monkeypatch.setattr(signupcheck, "open_signup", lambda pg, base: "/register")
    monkeypatch.setattr(signupcheck, "_submit_and_read", lambda pg, email, pw: ("accepted", "welcome"))
    monkeypatch.setattr(signupcheck.discover, "ui_login", lambda pg, base, email, pw: True)
    email, pw, note = signupcheck.create_account(_Browser(), "https://x.test")
    assert email.endswith("@example.com") and len(pw) > 12 and "made through the sign-up" in note
    monkeypatch.setattr(signupcheck.discover, "ui_login", lambda pg, base, email, pw: False)
    email, pw, note = signupcheck.create_account(_Browser(), "https://x.test")
    assert email is None and "test inbox" in note
    monkeypatch.setattr(signupcheck, "open_signup", lambda pg, base: None)
    assert signupcheck.create_account(_Browser(), "https://x.test")[0] is None
