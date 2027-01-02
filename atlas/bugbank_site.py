"""The bug bank: a small fake product with known, planted bugs, used to measure how good Atlas really is.

Every planted bug is listed in PLANTED with the check that must find it. Everything else on the site is made correctly on
purpose (real headings, descriptions, labels, pictures with a text, clean errors, a public health call, a clean "not found"),
so any other finding Atlas reports here is a false alarm. bugbank.py runs the checks and keeps the score.

Some parts are right but unusual, to catch a check that guesses: signing out asks "are you sure" first, translated labels are
named "password" and "client_secret", a script only names a key or looks for one, an update answers with nothing (204), a
folder of the site is called /home/, a field takes an email or a user name, a link is named by its icon, a drawer waits off
the screen, and one page is for administrators only.

The site never touches anything real: it listens on 127.0.0.1 only and keeps everything in memory.
"""
import json
import re
import secrets
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

USER, PASSWORD = "owner@bank.test", "bank-test-only-1"
TESTER, TESTER_PW = "tester@bank.test", "bank-test-only-2"            # the user whose access is taken away in the revocation check
ACCOUNTS = {USER: PASSWORD, TESTER: TESTER_PW}
SLOW_S = 3.4

# (id, check, symptom code, where (part of the address or None), what is wrong, other codes that may honestly report the same defect)
PLANTED = [
    ("B01", "api", "AUTH", "/api/invoices", "the invoices answer a visitor who is not signed in", ()),
    ("B02", "api", "BAD", "/api/orders", "limit=-1 on the orders crashes the server", ()),
    ("B03", "api", "PAGE", "/api/products", "a huge limit on the products crashes the server", ()),
    ("B04", "api", "LEAK", "/api/settings", "the settings answer shows a stack trace", ()),
    ("B05", "api", "NOTFOUND", "/api/orders/", "an order that does not exist answers with data", ()),
    ("B06", "api", "FAST", "/api/reports", "the reports call takes more than 3 seconds", ()),
    ("B07", "api", "JSON", "/api/stats", "after an update the numbers call no longer answers JSON", ()),
    ("B08", "api", "SHAPE", "/api/team", "after an update the team call lost the field email", ()),
    ("B09", "api", "BADQ", "/api/preview", "the preview repeats a script tag from the address back", ()),
    ("B10", "site", "s_link", "/dashboard", "a link on the dashboard leads to a page that does not exist", ("k_wrongpage",)),
    ("B11", "site", "s_img", "/team", "a picture on the team page does not load", ("p_console",)),
    ("B12", "site", "s_h1", "/reports", "the reports page has no main heading", ()),
    ("B13", "site", "s_meta", "/orders", "the orders page has no description for search results", ()),
    ("B14", "site", "s_mail", "/profile", "the email field on the profile is a plain text field", ()),
    ("B15", "site", "s_csp", None, "the site sends no Content-Security-Policy", ()),
    ("B16", "site", "s_cookie", None, "the login cookie can be read by scripts (no HttpOnly)", ()),
    ("B17", "page", "p_alt", "/team", "a picture on the team page has no text for screen readers", ()),
    ("B18", "page", "p_label", "/profile", "a field on the profile has no label", ()),
    ("B19", "security", "x_secret", "/static/app.js", "a script of the site holds a cloud access key", ()),
    ("B20", "security", "x_trace", "atlas-check", "a page that does not exist shows a stack trace", ()),
    ("B21", "security", "x_cors", None, "another website may read the data calls with the login", ()),
    ("B22", "security", "x_session", None, "signing out does not end the login on the server", ()),
    ("B23", "login", "a_enum", None, "the sign-in tells a real address from an unknown one", ()),
    ("B24", "login", "a_nolimit", None, "wrong passwords are never slowed down", ()),
    ("B25", "revoke", "v_session", None, "a user who was turned off keeps the login that was already open", ()),
    ("B26", "privacy", "c_card", "/billing", "the billing page shows a full card number", ()),
    ("B27", "controls", "k_forward", None, "the forward arrow in the header does nothing", ()),
    ("B28", "controls", "k_dead", "Refresh numbers", "the Refresh numbers button on the dashboard does nothing", ()),
    ("B29", "controls", "k_broken", "Show details", "the Show details button on the team page ends in an error", ()),
    ("B30", "controls", "k_wrongpage", "Open orders", "the Open orders link opens the team page", ()),
    ("B31", "controls", "k_switch", None, "choosing another project in the project switcher changes nothing", ()),
]

STATE = {"sessions": {}, "disabled": set(), "updated": False}
LOCK = threading.Lock()
FAKE_KEY = "AKIA" + "BANKTEST" + "EXAMPLE1"                         # built in two parts so no secret scanner mistakes this file for a real key
CARD = "4111 1111 1111 1111"                                       # the well-known test card number

STYLE = """<style>body{font:16px/1.5 system-ui,sans-serif;margin:0;color:#1d1d1f;background:#fff}main{padding:16px 24px;max-width:960px}
nav{display:flex;flex-wrap:wrap;gap:8px;padding:12px 24px;background:#f4f4f6}nav a,nav button{display:inline-block;padding:10px 14px;color:#1d1d1f;font:inherit;
background:#fff;border:1px solid #c8c8cc;border-radius:8px;text-decoration:none;cursor:pointer}label{display:block;margin:12px 0 4px}
input{font:inherit;padding:8px;border:1px solid #8a8a8e;border-radius:6px;min-width:240px}img{display:block;margin:8px 0}
.bar{display:flex;gap:8px;align-items:center;padding:10px 24px}.bar .ic,.bar #swb,.sw [role=menuitemradio],main button,[role=tab]{display:inline-block;min-width:44px;padding:10px 14px;font:inherit;
color:#1d1d1f;background:#fff;border:1px solid #c8c8cc;border-radius:8px;text-decoration:none;cursor:pointer;text-align:center}.sw{position:relative}
.sw [role=menu]{position:absolute;top:48px;left:0;background:#fff;border:1px solid #c8c8cc;border-radius:8px;padding:6px;display:flex;flex-direction:column;gap:6px;z-index:2}
.sw [role=menu][hidden]{display:none}</style>"""
BAR = """<header class="bar"><button type="button" class="ic" aria-label="Back" onclick="history.back()">‹</button>
<button type="button" class="ic" aria-label="Forward" onclick="void 0">›</button>
<a class="ic" aria-label="Up" href="/dashboard">↑</a>
<div class="sw"><button type="button" id="swb" aria-haspopup="menu" aria-expanded="false" onclick="swOpen()">Project: <span id="swn">Alpha</span></button>
<div role="menu" id="swm" hidden><button role="menuitemradio" aria-checked="true" onclick="swPick()">Alpha</button><button role="menuitemradio" aria-checked="false" onclick="swPick()">Beta</button></div></div></header>
<script>function swOpen(){const m=document.getElementById('swm');m.hidden=!m.hidden;document.getElementById('swb').setAttribute('aria-expanded',String(!m.hidden))}
function swPick(){document.getElementById('swm').hidden=true;document.getElementById('swb').setAttribute('aria-expanded','false')}</script>"""
NAV = BAR + """<nav aria-label="Main"><a href="/dashboard">Dashboard</a><a href="/orders">Orders</a><a href="/team">Team</a><a href="/reports">Reports</a>
<a href="/profile">Profile</a><a href="/settings">Settings</a><a href="/billing">Billing</a><button type="button" onclick="out()">Sign out</button></nav>
<script>async function out(){if(!confirm('Sign out now?'))return;await fetch('/api/auth/logout',{method:'POST'});document.cookie='sid=; Max-Age=0; Path=/';location='/login'}</script>"""
PIC = "/static/logo.svg"


def page(title, body, desc=True, calls=(), head=""):
    meta = f'<meta name="description" content="{title} of the Bank Test product: the place where the team keeps its work.">' if desc else ""
    fetches = "".join(f"fetch('{c}');" for c in calls)
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
            f"<title>{title} · Bank Test</title>{meta}{STYLE}{head}</head><body>{NAV}<main>{body}</main><script>{fetches}</script></body></html>")


NAMES_A_KEY = ('<script>var FIELDS={CLIENT_SECRET:"client_secret",secretKey:"settings.secretKey"};'                  # names, not secrets
               'function looksLikeKey(t){return t.indexOf("-----BEGIN PRIVATE KEY-----")===0&&t.indexOf("-----END PRIVATE KEY-----")>0}</script>')
DRAWER = ('<style>html,body{overflow-x:hidden}</style><aside style="position:absolute;left:100%;top:0;width:300px">Quick notes</aside>')
ICON_LINK = ('<p><a href="/dashboard" style="display:inline-block;width:48px;height:48px"><svg role="img" aria-label="Back to the dashboard" width="40" height="40">'
             '<rect width="40" height="40" fill="#257de0"/></svg></a></p>')
INVITE = '<label for="iu">Email or username of a new member</label><input id="iu" name="email_or_username" type="text">'
LABELS = {"email": "Email", "password": "Password", "client_secret": "client_secret", "start": "/home/garden/", "hint": "A null result means nothing was found."}
PAGES = {
    "/dashboard": lambda: page("Dashboard", '<h1>Dashboard</h1><p>Welcome back. Here is what changed this week.</p>'
                               f'<img src="{PIC}" alt="Bank Test logo" width="64" height="64"><p><a href="/orders">See all orders</a></p>'
                               '<p><a href="/old-reports">Last year\'s reports</a></p>'                                         # B10: that page does not exist
                               '<p><a href="/orders" onclick="event.preventDefault();location.href=\'/team\'">Open orders</a></p>'   # B30: opens the team page
                               '<p><button type="button">Refresh numbers</button></p>',                                          # B28: does nothing
                               calls=("/api/me", "/api/stats", "/api/invoices", "/api/health", "/api/ping", "/api/i18n")),
    "/orders": lambda: page("Orders", "<h1>Orders</h1><p>Every order of the team, newest first.</p>" + NAMES_A_KEY, desc=False,               # B13: no description
                            calls=("/api/me", "/api/orders?limit=10", "/api/orders/7", "/api/products?limit=10", "/api/products/3", "/api/preview?view=list")),
    "/team": lambda: page("Team", "<h1>Team</h1><p>The people who work on this account.</p>"
                          '<img src="/static/missing-photo.png" alt="Photo of the team" width="64" height="64">'              # B11: the picture is not there
                          f'<img src="{PIC}" width="64" height="64">'                                                        # B17: no alt
                          '<p><button type="button" onclick="null.open()">Show details</button></p>',                        # B29: a crash in the page
                          calls=("/api/me", "/api/team")),
    "/reports": lambda: page("Reports", "<h2>Reports</h2><p>Monthly reports of the team.</p>" + DRAWER, calls=("/api/me", "/api/reports")),   # B12: no h1
    "/profile": lambda: page("Profile", '<h1>Profile</h1><form onsubmit="return false"><label for="nm">Full name</label><input id="nm" name="fullname" type="text">'
                             '<label for="em">Email address</label><input id="em" name="email" type="text" placeholder="name@company.com">'   # B14: not an email field
                             '<p>Phone</p><input name="phone" type="tel"><p><button type="submit" onclick="fetch(\'/api/profile\',{method:\'POST\',body:\'{}\'})">Save profile</button></p></form>',
                             calls=("/api/me",)),                                                                            # B18: no label
    "/settings": lambda: page("Settings", "<h1>Settings</h1><p>Choose how the product looks and what it sends you.</p>" + ICON_LINK + INVITE +
                              '<div role="tablist" aria-label="Settings"><button role="tab" id="t1" aria-selected="true" aria-controls="p1" onclick="tab(1)">General</button>'
                              '<button role="tab" id="t2" aria-selected="false" aria-controls="p2" onclick="tab(2)">Notifications</button></div>'
                              '<div role="tabpanel" id="p1" aria-labelledby="t1"><p>Theme: light. Language: English.</p></div><div role="tabpanel" id="p2" aria-labelledby="t2" hidden><p>E-mail me a weekly summary.</p></div>'
                              '<script>function tab(n){for(const k of [1,2]){document.getElementById("t"+k).setAttribute("aria-selected",String(k===n));document.getElementById("p"+k).hidden=k!==n}}</script>',
                              calls=("/api/me", "/api/settings"), head='<script src="/static/app.js"></script>'),           # B19: the script holds a key
    "/billing": lambda: page("Billing", f"<h1>Billing</h1><p>Card on file: {CARD}</p><p>Next invoice on the first of the month.</p><p><a href='/admin'>For administrators</a></p>",   # B26
                             calls=("/api/me",)),
}
LOGIN = page("Sign in", """<h1>Sign in</h1><form id="f" onsubmit="go(event)"><label for="e">Email</label><input id="e" type="email" name="email" autocomplete="username">
<label for="p">Password</label><input id="p" type="password" name="password" autocomplete="current-password"><p><button type="submit">Sign in</button></p>
<p id="msg" role="alert"></p></form><script>async function go(ev){ev.preventDefault();document.getElementById('msg').textContent='';
const r=await fetch('/api/auth/login',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({email:document.getElementById('e').value,password:document.getElementById('p').value})});
if(r.ok){location='/dashboard';return}const j=await r.json().catch(()=>({}));document.getElementById('msg').textContent=j.detail||'Could not sign in.'}</script>""").replace(NAV, "")
LOGO = '<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64"><rect width="64" height="64" rx="12" fill="#257de0"/></svg>'
APP_JS = f'window.CONFIG = {{ region: "eu-west-1", uploadKey: "{FAKE_KEY}" }};\n'
TRACE = "Traceback (most recent call last):\n  File \"/srv/app/views.py\", line 88, in show\n    raise KeyError(name)\nKeyError: 'atlas'"


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def out(self, code, body, ctype="application/json", cookie=None):
        b = body.encode() if isinstance(body, str) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("X-Content-Type-Options", "nosniff")                  # B15: but no Content-Security-Policy anywhere
        origin = self.headers.get("Origin")
        if origin and self.path.startswith("/api/"):
            self.send_header("Access-Control-Allow-Origin", origin)             # B21: any website, with the login
            self.send_header("Access-Control-Allow-Credentials", "true")
        if cookie:
            self.send_header("Set-Cookie", cookie)
        self.end_headers()
        self.wfile.write(b)

    def who(self):
        m = re.search(r"(?:^|;\s*)sid=([\w-]+)", self.headers.get("Cookie") or "")
        with LOCK:
            return STATE["sessions"].get(m.group(1)) if m else None             # B22 and B25: a session is never checked again after it is made

    def do_POST(self):
        raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        try:
            body = json.loads(raw or b"{}")
        except ValueError:
            body = {}
        if self.path == "/api/auth/login":
            email, pw = str(body.get("email", "")).lower(), str(body.get("password", ""))
            if email not in ACCOUNTS:
                return self.out(401, {"detail": "There is no account with this email."})            # B23: two different messages
            if ACCOUNTS[email] != pw:
                return self.out(401, {"detail": "The password is wrong."})                         # B24: never slowed down
            with LOCK:
                if email in STATE["disabled"]:
                    return self.out(403, {"detail": "This account is turned off."})                # a turned-off user cannot sign in again: right
                token = secrets.token_urlsafe(16)
                STATE["sessions"][token] = email
            return self.out(200, {"ok": True}, cookie=f"sid={token}; Path=/")                       # B16: no HttpOnly, no SameSite
        if self.path == "/api/auth/logout":
            return self.out(200, {"ok": True})                                                     # B22: the session stays valid on the server
        self.out(404, {"detail": "Not found."})

    def do_GET(self):
        path, _, query = self.path.partition("?")
        q = urllib.parse.parse_qs(query)
        if path in ("/", "/login"):
            return self.out(200, LOGIN, "text/html; charset=utf-8")
        if path == PIC:
            return self.out(200, LOGO, "image/svg+xml")
        if path == "/static/app.js":
            return self.out(200, APP_JS, "application/javascript")
        if path in PAGES:
            if not self.who():
                return self.out(200, LOGIN, "text/html; charset=utf-8")
            return self.out(200, PAGES[path](), "text/html; charset=utf-8")
        if path == "/admin":                                                                        # for administrators only: right
            return self.out(403, page("Not for you", "<h1>For administrators</h1><p>Ask an administrator for access.</p>"), "text/html; charset=utf-8")
        if path == "/api/health":
            return self.out(200, {"ok": True})                                                     # public on purpose: no bug
        if path == "/api/invoices":
            return self.out(200, [{"id": 31, "customer": "Northwind", "amount": 1200}])              # B01: no login asked
        if not path.startswith("/api/"):
            return self.out(404, f"<!doctype html><html lang=en><head><title>Error</title></head><body><h1>Server error</h1><pre>{TRACE}</pre></body></html>",
                            "text/html; charset=utf-8")                                            # B20
        user = self.who()
        if not user:
            return self.out(401, {"detail": "Sign in to continue."})
        limit = (q.get("limit") or [""])[0]
        if path == "/api/ping":
            return self.out(204, "")                                                               # done, nothing to say: right
        if path == "/api/i18n":
            return self.out(200, LABELS)                                                           # words for the screen, no secrets
        if path == "/api/me":
            return self.out(200, {"id": 1, "email": user, "role": "owner"})
        if path == "/api/stats":
            if STATE["updated"]:
                return self.out(200, "total=5; open=2", "text/plain")                              # B07
            return self.out(200, {"total": 5, "open": 2})
        if path == "/api/team":
            row = {"id": 1, "name": "Ada"} if STATE["updated"] else {"id": 1, "name": "Ada", "email": "ada@bank.test"}   # B08
            return self.out(200, [row])
        if path == "/api/orders":
            if limit.startswith("-"):
                return self.out(500, {"detail": "Internal Server Error"})                          # B02
            return self.out(200, [{"id": 7, "item": "Paper", "qty": 3}])
        if re.fullmatch(r"/api/orders/\d+", path):
            return self.out(200, {"id": 7, "item": "Paper", "qty": 3})                             # B05: any id gives the same order
        if path == "/api/products":
            if limit.startswith("-"):
                return self.out(400, {"detail": "limit must be 1 or more"})                       # right: a clean refusal
            if limit.isdigit() and int(limit) > 1000:
                return self.out(500, {"detail": "Internal Server Error"})                          # B03
            return self.out(200, [{"id": 3, "name": "Pens", "price": 2}])
        if re.fullmatch(r"/api/products/\d+", path):
            if path.endswith("/3"):
                return self.out(200, {"id": 3, "name": "Pens", "price": 2})
            return self.out(404, {"detail": "No product with this id."})                          # right: a clean "not found"
        if path == "/api/preview":
            shown = urllib.parse.unquote(query)
            return self.out(200, f"<div class=preview>Preview of {shown}</div>", "text/html; charset=utf-8")   # B09: repeats the address back
        if path == "/api/settings":
            return self.out(200, {"theme": "light", "last_error": TRACE})                          # B04
        if path == "/api/reports":
            time.sleep(SLOW_S)                                                                     # B06
            return self.out(200, [{"month": "May", "total": 12}])
        self.out(404, {"detail": "Not found."})


def update():
    """The site after its next release: the two drift bugs (B07, B08) appear. Called after Atlas has explored it."""
    STATE["updated"] = True


def turn_off(email):
    """What an administrator does in the revocation check: the user can no longer sign in (but B25 keeps old sessions alive)."""
    with LOCK:
        STATE["disabled"].add(email)


def reset():
    with LOCK:
        STATE["sessions"].clear()
        STATE["disabled"].clear()
        STATE["updated"] = False


def start():
    reset()
    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"
