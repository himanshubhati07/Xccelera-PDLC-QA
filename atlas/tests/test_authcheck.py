"""Login security checks, run for real against a small site whose sign-in we can make strong or careless."""
import sys
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import authcheck  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

REAL, GOOD, CODE = "real@x.test", "goodpw", "424242"


def _site(limit=True, leak=False, accept_any_code=False, no_otp=False, reset_leak=False):
    st = {"wrong": 0, "codes": 0, "log": []}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _page(self, html, code=200):
            self.send_response(code)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(f"<html><body>{html}</body></html>".encode())

        def _form(self, msg=""):
            self._page(f'<h1>Sign in</h1><div role="alert">{msg}</div><form method=post action=/login><label>Email <input name=email type=email></label>'
                       '<label>Password <input name=password type=password></label><button>Sign in</button></form><a href="/forgot">Forgot password?</a>')

        def do_GET(self):
            if self.path.startswith("/login"):
                return self._form()
            if self.path.startswith("/forgot"):
                return self._page('<h1>Reset your password</h1><div role="alert"></div><form method=post action=/forgot><label>Email <input name=email type=email></label><button>Send link</button></form>')
            if self.path.startswith("/otp"):
                return self._page('<h1>Verification code</h1><div role="alert"></div><form method=post action=/otp><label>Verification code <input name=code autocomplete=one-time-code maxlength=6></label><button>Verify</button></form>')
            self._page("<h1>Welcome home</h1>")

        def do_POST(self):
            body = urllib.parse.parse_qs(self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode())
            if self.path.startswith("/forgot"):
                st["log"].append(("forgot", (body.get("email") or [""])[0]))
                msg = "No account exists with this email" if reset_leak and (body.get("email") or [""])[0] != REAL else "If this address has an account, we sent a reset link."
                return self._page(f'<h1>Reset your password</h1><div role="alert">{msg}</div>')
            if self.path.startswith("/otp"):
                st["codes"] += 1
                code = (body.get("code") or [""])[0]
                if accept_any_code or code == CODE:
                    return self._page("<h1>Welcome home</h1>")
                if limit and st["codes"] >= 3:
                    return self._page('<h1>Verification code</h1><div role="alert">Too many attempts. Sign in again later.</div><form method=post><label>Verification code <input name=code autocomplete=one-time-code></label></form>')
                return self._page('<h1>Verification code</h1><div role="alert">That code is wrong</div><form method=post action=/otp><label>Verification code <input name=code autocomplete=one-time-code maxlength=6></label><button>Verify</button></form>')
            email, pw = (body.get("email") or [""])[0], (body.get("password") or [""])[0]
            if email == REAL and pw == GOOD:
                return self._page("<h1>Welcome home</h1>") if no_otp else self._page(
                    '<h1>Verification code</h1><div role="alert"></div><form method=post action=/otp><label>Verification code <input name=code autocomplete=one-time-code maxlength=6></label><button>Verify</button></form>')
            st["wrong"] += 1
            if limit and st["wrong"] >= 3:
                return self._form("Too many attempts, try again later")
            self._form("No account exists for this email" if leak and email != REAL else "Wrong email or password")
    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, st


def _run(**kw):
    srv, st = _site(**kw)
    try:
        with sync_playwright() as pw:
            b = pw.chromium.launch()
            cards, proof, notes = authcheck.run(b, f"http://127.0.0.1:{srv.server_port}", REAL, GOOD)
            b.close()
    finally:
        srv.shutdown()
    return {c["key"] for c in cards}, proof, notes, st


def test_a_strong_sign_in_passes_and_the_real_account_is_barely_touched():
    keys, proof, notes, st = _run(limit=True)
    assert keys == set(), (keys, proof, notes)
    assert proof and any("slowed down or blocked" in p for p in proof)
    assert st["wrong"] <= authcheck.MAX_WRONG + 1 and st["codes"] <= 3 + 3          # never more tries than the limits say (the real account: 1 wrong password, at most 3 wrong codes)


def test_no_limit_a_different_message_for_unknown_addresses_and_a_code_that_is_never_slowed_are_reported():
    keys, proof, notes, st = _run(limit=False, leak=True)
    assert {"a_nolimit", "a_enum", "o_nolimit"} <= keys, keys


def test_a_wrong_code_that_signs_in_is_critical():
    keys, proof, notes, st = _run(limit=True, accept_any_code=True)
    assert "o_open" in keys, keys


def test_a_site_without_a_second_step_says_so_instead_of_failing():
    keys, proof, notes, st = _run(limit=True, no_otp=True)
    assert "o_open" not in keys and any("no second step" in n for n in notes), (keys, notes)


def test_without_the_testers_permission_nothing_is_tried_and_the_card_asks(tmp_path, monkeypatch):
    import types
    import studio
    cid = tmp_path.name
    studio.API = types.SimpleNamespace(cdir=lambda c: tmp_path, conn=lambda c: {"id": cid, "name": "Shop", "url": "https://shop.example.com"}, creds=lambda c: ("a@b.c", "pw"))
    studio.ST.pop(cid, None)
    import queue
    studio.CMDS[cid] = queue.Queue()
    studio.CMDS[cid].put({"cmd": "opt_1"})                                        # the tester answers "Not now"
    calls = []
    monkeypatch.setattr(studio.authcheck, "run", lambda *a, **k: calls.append(a) or ([], [], []))
    out = studio._exec_authcheck(cid, {"id": "AUTH-security"}, {"br": None, "c": {"url": "http://x"}, "email": "a@b.c", "pw": "p"}, lambda m: None)
    assert out["status"] == "skipped" and not calls and "allow" in out["summary"].lower()
    assert any(m.get("title") == "Allow login-security checks?" for m in studio.state(cid)["msgs"])
    assert studio.state(cid).get("allow_auth") is False and "Settings > Permissions" in out["summary"]   # remembered, and says where to change it


def test_forgot_password_uses_only_a_made_up_address_and_catches_a_message_that_reveals_users():
    keys, proof, notes, st = _run(limit=True, reset_leak=True)
    assert "r_enum" in keys, (keys, notes)
    assert all(e != REAL for kind, e in st["log"] if kind == "forgot")            # the real address never gets a reset e-mail
    keys2, proof2, notes2, st2 = _run(limit=True)
    assert "r_enum" not in keys2 and any("general message" in p for p in proof2)
