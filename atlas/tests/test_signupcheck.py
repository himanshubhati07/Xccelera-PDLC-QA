"""Sign-up checks, run for real against a small site whose sign-up we can make strict or careless; the test inbox is faked."""
import sys
import threading
import time
import urllib.parse
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import inbox  # noqa: E402
import signupcheck  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

SIGNUP = """<h1>Create your account</h1><form method=post action=/signup>{err}<label>E-mail <input type=email name=email required></label>
<label>Password <input type=password name=pw></label><label>Confirm password <input type=password name=pw2></label>
<label><input type=checkbox name=terms> I accept the terms</label><button>Create account</button></form>"""
LOGIN = "<h1>Sign in</h1><a href=/signup>Sign up</a><form method=post action=/login><input type=email name=email><input type=password name=pw><button>Sign in</button></form>"


def _site(strict=True):
    accounts, mails = {}, []

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def out(self, code, body, **h):
            b = body.encode()
            self.send_response(code)
            self.send_header("Content-Type", "text/html")
            for k, v in h.items():
                self.send_header(k.replace("_", "-"), v)
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

        def do_GET(self):
            u = urllib.parse.urlparse(self.path)
            if u.path == "/signup":
                return self.out(200, SIGNUP.format(err=""))
            if u.path == "/verify":
                t = urllib.parse.parse_qs(u.query).get("t", [""])[0]
                for a in accounts.values():
                    if a["token"] == t:
                        a["ok"] = True
                return self.out(200, "<h1>Your e-mail is confirmed</h1>")
            if u.path == "/home":
                return self.out(200, "<h1>Home</h1><a href=/logout>Log out</a>")
            return self.out(200, LOGIN)

        def do_POST(self):
            f = {k: v[0] for k, v in urllib.parse.parse_qs(self.rfile.read(int(self.headers["Content-Length"] or 0)).decode()).items()}
            if self.path == "/login":
                a = accounts.get(f.get("email", ""))
                if a and a["pw"] == f.get("pw") and a["ok"]:
                    return self.out(302, "", Location="/home", Set_Cookie="s=1; Path=/")
                return self.out(401, LOGIN.replace("<form", "<p role=alert>Wrong e-mail or password</p><form"))
            if strict:
                why = ("Password must be at least 8 characters" if len(f.get("pw", "")) < 8 else "Passwords do not match" if f.get("pw") != f.get("pw2")
                       else "Enter a valid e-mail address" if "@" not in f.get("email", "") else "")
                if why:
                    return self.out(400, SIGNUP.format(err=f"<p role=alert>{why}</p>"))
            t = uuid.uuid4().hex
            accounts[f.get("email", "")] = {"pw": f.get("pw"), "ok": False, "token": t}
            mails.append({"subject": "Confirm your e-mail", "to": f.get("email", ""), "at": time.time(), "text": "", "code": "", "link": f"http://{self.headers['Host']}/verify?t={t}"})
            return self.out(200, "<h1>Check your e-mail</h1><p>We sent a confirmation link.</p>")
    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    reader = lambda since, to: [m for m in mails if not to or m["to"].lower() == to.lower()]          # noqa: E731
    return srv, f"http://127.0.0.1:{srv.server_port}", accounts, reader


def test_a_strict_sign_up_refuses_bad_input_and_a_real_account_gets_its_mail_and_signs_in():
    srv, base, accounts, reader = _site(strict=True)
    try:
        with sync_playwright() as pw:
            br = pw.chromium.launch()
            cards, proof, notes = signupcheck.run(br, base, ("qa.atlas@example.org", "app-pw", "imap.example.org"), reader=reader)
            br.close()
    finally:
        srv.shutdown()
    assert not cards, cards
    text = " ".join(proof)
    assert "weak password" in text and "not an e-mail" in text and "two different passwords" in text
    assert "confirmation link was opened" in text and "the new account signs in" in text
    made = [e for e in accounts if e.startswith("qa.atlas+atlas")]
    assert len(made) == 1 and accounts[made[0]]["ok"], "one real test account on the inbox, confirmed"


def test_a_careless_sign_up_is_reported():
    srv, base, accounts, reader = _site(strict=False)
    try:
        with sync_playwright() as pw:
            br = pw.chromium.launch()
            cards, proof, notes = signupcheck.run(br, base, None, reader=reader)
            br.close()
    finally:
        srv.shutdown()
    assert {c["key"] for c in cards} == {"u_weak", "u_mismatch"}, [c["key"] for c in cards]     # "not-an-email" is stopped by the browser (type=email) even here
    assert any("needs a test inbox" in n for n in notes)


def test_inbox_reads_codes_and_links():
    raw = (b"From: a@b.c\r\nTo: qa+x@corp.com\r\nSubject: Your code\r\nDate: Mon, 28 Dec 2026 10:00:00 +0000\r\nContent-Type: text/html\r\n\r\n"
           b"<p>Your verification code is <b>482913</b>.</p><a href='https://site.test/verify?token=abc'>Verify</a> <a href='https://site.test/unsubscribe'>x</a>")
    m = inbox.read_message(raw)
    assert m["code"] == "482913" and m["link"] == "https://site.test/verify?token=abc" and "qa+x@corp.com" in m["to"]
    assert inbox.plus("qa@corp.com", "atlas 12") == "qa+atlas12@corp.com" and inbox.plus("qa+old@corp.com", "n") == "qa+n@corp.com"
    assert inbox.split_address("me@gmail.com") == ("me@gmail.com", "imap.gmail.com") and inbox.split_address("qa@corp.com via mail.corp.com:993") == ("qa@corp.com", "mail.corp.com:993")
