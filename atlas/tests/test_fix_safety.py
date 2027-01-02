"""Safety on a live site: a yes belongs to one address and one kind of action, nothing is changed without it, and a login never
travels to another website. Each rule is tested from both sides: the unsafe thing no longer happens, and what was allowed (or
really is broken) still works and is still reported. Only local fake sites are used."""
import json
import sys
import threading
import time
import types
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import authcheck       # noqa: E402
import brain           # noqa: E402
import checked         # noqa: E402
import core            # noqa: E402
import flowrun         # noqa: E402
import loadcheck       # noqa: E402
import readguard       # noqa: E402
import revokecheck     # noqa: E402
import rolecheck       # noqa: E402
import seccheck        # noqa: E402
import server          # noqa: E402
import studio as S     # noqa: E402
import testgen         # noqa: E402


# ------------------------------------------------------------------ a local site
def serve(get=None, post=None, host="127.0.0.1"):
    """(base, log). get(path, handler) / post(path, body, handler) return (status, body, headers) or a body; log = [(method, path, headers, body)]."""
    log = []

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _out(self, got):
            status, body, extra = got if isinstance(got, tuple) else (200, got, {})
            data = (body or "").encode()
            self.send_response(status)
            self.send_header("Content-Type", extra.pop("Content-Type", "text/html; charset=utf-8"))
            self.send_header("Content-Length", str(len(data)))
            for k, v in extra.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):                                             # noqa: N802
            log.append(("GET", self.path, dict(self.headers), ""))
            self._out(get(self.path, self) if get else "<h1>Home</h1>")

        def do_POST(self):                                            # noqa: N802
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode("utf-8", "replace")
            log.append(("POST", self.path, dict(self.headers), body))
            self._out(post(self.path, body, self) if post else (200, "{}", {"Content-Type": "application/json"}))
    srv = ThreadingHTTPServer((host, 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return f"http://{host}:{srv.server_address[1]}", log


def posts(log, *skip):
    return [p for m, p, *_ in log if m == "POST" and p not in skip]


class Say:
    def __call__(self, msg):
        pass

    def emit(self, event):
        pass

    def shot(self, *a, **k):
        pass


def project(monkeypatch, tmp_path, url="https://shop.test", suite=None, screens=None, endpoints=None):
    cid = "safety-" + uuid.uuid4().hex[:8]
    monkeypatch.setattr(S, "API", server._studio_api())
    monkeypatch.setattr(core, "REPO", tmp_path)                        # never the real .env
    monkeypatch.setattr(brain, "available", lambda: False)
    server.save_conn({"id": cid, "name": cid, "url": url, "email": "qa@example.com"}, "Right-pw-1")
    core.save_json(server.cdir(cid) / "discovery.json", {"at": 1, "screens": screens or [], "endpoints": endpoints or [], "login": {"path": "/login"}})
    s = S.state(cid)
    s["suite"], s["parallel"] = suite or [], 0
    S.save(cid)
    return cid


def give_every_yes(cid):
    s = S.state(cid)
    s.update(allow_write=True, approved_agents=True, workflow_target="/orders/7", flow_urls={"F1": {"path": "/orders/7", "writes": True, "at": 1}}, **{k: True for k in S.PERMS})
    S.save(cid)


def no_yes_left(cid):
    s = S.state(cid)
    return s["allow_write"] is None and not s["approved_agents"] and not any(s.get(k) for k in S.PERMS) and not s.get("workflow_target") and not s.get("flow_urls")


# ------------------------------------------------------------------ 8: a yes belongs to one address
def test_another_environment_or_another_address_starts_without_any_yes(monkeypatch, tmp_path):
    cid = project(monkeypatch, tmp_path, "https://staging.shop.test")
    give_every_yes(cid)
    S.env_change(cid, "add", "Production", "https://www.shop.test")
    assert S.state(cid)["allow_load"] is True, "adding an environment changes nothing"
    S.env_change(cid, "use", "Production")
    assert no_yes_left(cid)

    h = types.SimpleNamespace(send=lambda code, body, *a: None)
    form = {"id": cid, "name": "Shop", "url": "https://www.shop.test", "email": "qa@example.com"}
    give_every_yes(cid)
    server.post_connections(h, {**form, "name": "Shop 2"}, "/api/connections")
    assert S.state(cid)["allow_load"] is True and S.state(cid)["allow_write"] is True, "the same address keeps what was said"
    server.post_connections(h, {**form, "url": "https://other.shop.test"}, "/api/connections")
    assert no_yes_left(cid)

    give_every_yes(cid)                                                # the address typed into the chat form
    monkeypatch.setattr(S, "ask_docs", lambda c: None)
    S.submit_access(cid, {"url": "https://third.shop.test", "email": "qa@example.com", "password": "x"})
    assert no_yes_left(cid)


# ------------------------------------------------------------------ 9: signing out has its own permission
def _security(monkeypatch, cid, tried):
    import secext
    for name in ("check_sources", "uploads"):
        monkeypatch.setattr(seccheck, name, lambda *a, **k: ([], ["fine"], []))
    monkeypatch.setattr(seccheck, "error_pages", lambda *a, **k: ([], ["fine"]))
    monkeypatch.setattr(seccheck, "cors", lambda *a, **k: ([], [], []))
    monkeypatch.setattr(seccheck, "rate_limit", lambda *a, **k: ([], [], []))
    monkeypatch.setattr(seccheck, "session_after_signout", lambda *a, **k: tried.append(1) or ([], ["the old login was refused"], []))
    monkeypatch.setattr(S, "unattended", lambda c: True)
    import studio_ext
    monkeypatch.setattr(studio_ext, "stay_signed_in", lambda *a, **k: False)
    monkeypatch.setattr(secext, "_headers", lambda ctx: {})
    ctx = {"c": {"url": "https://shop.test"}, "d": {}, "email": "qa@example.com", "pw": "x", "br": None, "page": None}
    return secext._exec_seccheck(cid, {"id": "SEC-extra"}, ctx, Say())


def test_the_security_check_signs_out_only_with_its_own_permission(monkeypatch, tmp_path):
    cid = project(monkeypatch, tmp_path)
    tried = []
    S.set_permission_settings(cid, {"allow_load": "allow", "allow_auth": "allow"})          # an earlier yes does not cover it
    out = _security(monkeypatch, cid, tried)
    assert not tried and "signing out was not tried" in out["summary"] and "ends on sign-out" not in out["summary"], out["summary"]
    assert set(out["checked"]["codes"]["x_session"].values()) == {"not"}
    assert S.permission_settings(cid)["allow_signout"] == "ask"
    S.set_permission_settings(cid, {"allow_signout": "allow"})
    out = _security(monkeypatch, cid, tried)
    assert tried and "not tried" not in out["summary"] and "ends on sign-out" in out["summary"], out["summary"]


# ------------------------------------------------------------------ 10: the load check asks only what the site itself was seen to ask
def test_the_load_check_leaves_out_documented_only_and_acting_addresses(monkeypatch, tmp_path):
    def ep(path, *sources):
        return {"method": "GET", "path": path, "sources": list(sources)}
    d = {"screens": [{"path": "/dashboard"}, {"path": "/account/logout"}],
         "endpoints": [ep("/api/auth/logout", "openapi", "browser"), ep("/api/admin/export", "browser"), ep("/api/only-in-the-document", "openapi"), {"method": "GET", "path": "/api/no-source"},
                       ep("https://other.test/api/x", "browser"), ep("/api/things", "browser"), ep("/api/payments", "openapi", "browser")]}
    assert S._load_targets({"d": d}) == ["/dashboard", "/api/things", "/api/payments"]


def test_addresses_that_act_are_told_from_addresses_that_show():
    acting = ("/api/auth/logout", "/users/sign_out", "/logOff", "/orders/7/delete", "/api/bulkDelete", "/admin/export", "/files/3/download", "/invoices/7/send", "/x?action=remove",
              "/account/deactivate", "/api/token/refresh", "/subscription/cancel", "/pay", "/api/resetPassword")
    showing = ("/api/things", "/api/payments", "/api/publishers", "/senders", "/orders/7", "/api/cancelled-orders", "/blog", "/api/offers", "/design/offset", "/api/refreshments", "/api/resettlement-areas")
    assert [p for p in acting if not core.acts_when_opened(p)] == [] and [p for p in showing if core.acts_when_opened(p)] == []


def test_the_load_check_is_signed_in_on_a_site_with_a_port(monkeypatch, tmp_path):
    cid = project(monkeypatch, tmp_path, "http://127.0.0.1:8123")
    S.set_permission_settings(cid, {"allow_load": "allow"})
    got = {}
    monkeypatch.setattr(loadcheck, "run", lambda base, paths, headers, *a: got.update(headers) or ([], [], ["nothing"]))
    jar = [{"name": "sid", "value": "abc", "domain": "127.0.0.1"}, {"name": "ga", "value": "1", "domain": ".tracker.test"}]
    page = types.SimpleNamespace(context=types.SimpleNamespace(cookies=lambda: jar))
    S._exec_loadcheck(cid, {"id": "LOAD-basic"}, {"c": {"url": "http://127.0.0.1:8123"}, "d": {}, "page": page}, Say())
    assert got == {"Cookie": "sid=abc"}


# ------------------------------------------------------------------ 11: the role comparison never opens a link that acts
def test_the_role_comparison_does_not_type_a_delete_address(monkeypatch):
    from playwright.sync_api import sync_playwright
    base, log = serve(get=lambda p, h: "<h1>Order record</h1><p>Every detail of this order is written out here for you.</p>")
    with sync_playwright() as pw:
        br = pw.chromium.launch()
        found = rolecheck.idor(br.new_page(), base, {"/orders/7/delete", "/orders/7"}, set())
        br.close()
    asked = [p for m, p, *_ in log]
    assert "/orders/7/delete" not in asked and "/orders/7" in asked
    assert [p for p, _ in found] == ["/orders/7"], "a record another user can open is still found"


# ------------------------------------------------------------------ 13: a login never follows a redirect to another website
def two_sites():
    other, other_log = serve(get=lambda p, h: (200, '{"ok":true}', {"Content-Type": "application/json"}), host="localhost")

    def get(p, h):
        if p.startswith("/away"):
            return 302, "", {"Location": other + "/collect"}
        if p.startswith("/moved"):
            return 302, "", {"Location": "/api/things"}
        return 200, json.dumps({"cookie": h.headers.get("Cookie", ""), "auth": h.headers.get("Authorization", "")}), {"Content-Type": "application/json"}
    base, log = serve(get=get)
    return base, log, other_log


SECRET = {"Cookie": "sid=SECRET", "Authorization": "Bearer SECRET-TOKEN", "X-Api-Key": "SECRET-KEY"}


def test_no_cookie_or_token_reaches_another_website_and_the_reply_is_not_judged():
    base, log, other = two_sites()
    assert seccheck.http(base + "/away", SECRET)[0] == 0
    _, rows, notes = loadcheck.run(base, ["/away"], SECRET, 1, 9)
    api = core.Http(base)
    api.headers.update(SECRET)
    r = api.call("GET", "/away")
    assert r["moved"] and r["status"] == 302 and api.moves == 1
    assert other == [], other
    assert rows == [] and any("another website" in n for n in notes)
    cases = [{"id": "T1", "tab": "t", "feature": "f", "endpoint": "GET /away", "check": "OPEN", "path": "/away", "priority": "P1", "type": "x", "title": "t", "skip": ""}]
    res = testgen.run_cases(base, {"path": "/login"}, core.NO_LOGIN, core.NO_LOGIN, cases)
    assert res[0]["status"] == "passed", "nothing secret was sent for a visitor, so the redirect is followed as before"
    old = core.Http.login
    core.Http.login = lambda self, *a: (self.headers.update(SECRET), (True, {"status": 200}))[1]
    try:
        res = testgen.run_cases(base, {"path": "/login"}, "a@b.test", "pw", cases)
    finally:
        core.Http.login = old
    assert res[0]["status"] == "skipped" and "another website" in res[0]["reason"], res


def test_a_redirect_inside_the_site_keeps_the_login():
    base, log, other = two_sites()
    code, _, text = seccheck.http(base + "/moved", SECRET)
    assert code == 200 and json.loads(text)["auth"] == "Bearer SECRET-TOKEN"
    api = core.Http(base)
    api.headers.update(SECRET)
    r = api.call("GET", "/moved")
    assert not r["moved"] and r["json"]["cookie"] == "sid=SECRET"
    assert core.same_origin("http://shop.test/a", "https://shop.test/a") and not core.same_origin("https://shop.test/a", "http://shop.test/a")
    assert not core.same_origin("http://shop.test:8000/a", "http://shop.test:9000/a")
    _, rows, _ = loadcheck.run(base, ["/moved"], SECRET, 1, 9)
    assert rows[0]["requests"] and rows[0]["failed"] == 0 and rows[0]["left"] == 0


# ------------------------------------------------------------------ 28: sent to the sign-in page is a refusal
def guarded_site(refuse):
    """A site whose data call answers the cookie sid=1; without it, `refuse`."""
    state = {"on": True}

    def get(p, h):
        if p == "/login":
            return "<h1>Sign in</h1><form><input type='password' name='pw'></form>"
        if state["on"] and "sid=1" in h.headers.get("Cookie", ""):
            return 200, '{"items":[]}', {"Content-Type": "application/json"}
        return refuse
    base, _ = serve(get=get)
    return base, state


def test_a_redirect_to_the_sign_in_page_is_a_refusal_and_a_working_login_is_still_found():
    base, state = guarded_site((302, "", {"Location": "/login?next=/api/things"}))
    cookie = {"Cookie": "sid=1"}
    assert revokecheck._calls_ok(base, ["/api/things"], cookie) == ["/api/things"], "still works: still reported"
    state["on"] = False
    got = revokecheck._calls_ok(base, ["/api/things"], cookie)
    assert got == [] and got.unknown == []
    assert seccheck.http(base + "/api/things", cookie)[0] == 401
    state["on"] = True
    assert seccheck._needs_login(base, ["/api/things"], cookie) == "/api/things"


def test_a_redirect_somewhere_else_is_neither_access_nor_refusal(monkeypatch):
    base, state = guarded_site((302, "", {"Location": "/welcome"}))
    state["on"] = False
    got = revokecheck._calls_ok(base, ["/api/things"], {"Cookie": "sid=1"})
    assert got == [] and got.unknown == ["/api/things"]
    monkeypatch.setattr(revokecheck, "_fresh", lambda *a: (False, set(), revokecheck.Calls()))
    b = types.SimpleNamespace(page=None, copy={"Cookie": "sid=1"}, screens=[], calls=["/api/things"], close=lambda: None)
    with checked.recording() as rec:
        cards, proof, notes = revokecheck.after(b, None, base, "u@x", "pw", "off", None)
    assert cards == [] and any("not known" in n for n in notes) and set(rec.codes["v_session"].values()) == {"not"}


# ------------------------------------------------------------------ 16: at most 3 wrong codes reach the server
def otp_site(client_checks=False, good="", limit=0):
    codes = []
    js = "if(!/^\\d{6}$/.test(c))return m('Enter 6 digits');" if client_checks else ""
    otp = ("<h1>Verification code</h1><div role=alert></div><form onsubmit=\"go(event)\"><label>Verification code <input name=code autocomplete=one-time-code maxlength=6></label><button>Verify</button></form>"
           "<script>function m(t){document.querySelector('[role=alert]').textContent=t}async function go(e){e.preventDefault();const c=document.querySelector('[name=code]').value;" + js +
           "const r=await fetch('/otp',{method:'POST',body:c});if(r.ok){location.href='/home'}else m('That code is wrong')}</script>")

    def post(p, body, h):
        if p == "/login":
            return otp
        codes.append(body)
        if limit and len([c for c in codes if len(c) == 6 and c.isdigit()]) >= limit:          # a badly formed code is refused without being counted
            return 429, "{}", {}
        return (200, "{}", {}) if good and len(body) == 6 and body.isdigit() else (401, "{}", {})
    def get(p, h):
        if p == "/home":
            return "<h1>Welcome home</h1><p>You are signed in now, have a good day.</p>"
        return "<form method=post action=/login><input name=email type=email><input name=password type=password><button>Sign in</button></form>"
    base, _ = serve(get=get, post=post)
    return base, codes


def _codes(base):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        br = pw.chromium.launch()
        with checked.recording() as rec:
            cards, proof, notes = authcheck.code_checks(br.new_page(), base, "a@b.test", "pw")
        br.close()
    return {c["key"] for c in cards}, rec


def test_no_more_wrong_codes_are_sent_than_were_promised_and_a_missing_limit_is_still_found():
    for client_checks in (False, True):
        base, codes = otp_site(client_checks)
        keys, rec = _codes(base)
        assert len(codes) == authcheck.MAX_CODES and keys == {"o_nolimit"}, (client_checks, codes, keys)
        assert all(len(c) == 6 and c.isdigit() for c in codes), "only real guesses say something about a limit"
    base, codes = otp_site(limit=3)
    keys, rec = _codes(base)
    assert keys == set() and set(rec.codes["o_nolimit"].values()) == {"ok"}, (codes, keys)
    base, codes = otp_site(good="any")
    keys, _ = _codes(base)
    assert "o_open" in keys and len(codes) <= authcheck.MAX_CODES, "a wrong code that signs in is still found"


# ------------------------------------------------------------------ 14: a read-only run changes nothing
def shop():
    def page(body):
        return "<h1>Orders</h1><p>The list of orders is shown on this page.</p>" + body
    post_js = "fetch('%s',{method:'POST'}).catch(()=>{})"
    pages = {
        "/plain": page(f"<button onclick=\"{post_js % '/w/plain'}\">Refresh totals</button>"),
        "/blur": page(f"<label>Note<input name=note onblur=\"{post_js % '/w/blur'}\"></label><p onclick=''>elsewhere</p>"),
        "/leave": page("<label>Draft<input name=d></label><script>const k=u=>fetch(u,{method:'POST',keepalive:true});"
                       "addEventListener('pagehide',()=>{k('/w/leave');navigator.sendBeacon('/w/beacon','x');fetch('/w/plainleave',{method:'POST'});const x=new XMLHttpRequest();x.open('POST','/w/xhr');x.send()});"
                       "addEventListener('beforeunload',()=>k('/w/unload'));addEventListener('unload',()=>k('/w/gone'));"
                       "addEventListener('visibilitychange',()=>{k('/w/hidden');navigator.sendBeacon('/w/hiddenbeacon','x')})</script>"),
        "/draft": page("<a href='/saved'>Next page</a><script>addEventListener('pagehide',()=>fetch('/w/draft',{method:'POST',keepalive:true}))</script>"),
        "/tracked": page("<a href='/saved'>Next page</a><script>addEventListener('pagehide',()=>navigator.sendBeacon('/api/analytics','x'))</script>"),
        "/saved": page("<p>Nothing is saved.</p>"),
        "/away": page("<a href='/menu'>Next page</a><script>addEventListener('pagehide',()=>{navigator.sendBeacon('/w/linkbeacon','x');fetch('/w/linkkeep',{method:'POST',keepalive:true})})</script>"),
        "/enter": page(f"<label>Search<input name=q onkeydown=\"if(event.key==='Enter'){post_js % '/w/enter'}\"></label>"),
        "/popup": page("<button onclick=\"window.open('/pop')\">Show report</button>"),
        "/pop": "<script>fetch('/w/popup',{method:'POST'})</script><p>popup</p>",
        "/sw": page("<script>navigator.serviceWorker.register('/sw.js').then(r=>{r.onupdatefound=null})</script>"
                    f"<button onclick=\"{post_js % '/w/sw'}\">Open ticket</button>"),
        "/reads": page("<div id=o></div><script>function load(){return fetch('/api/search',{method:'POST',body:'{}'}).then(r=>r.text()).then(t=>{document.getElementById('o').textContent='Loaded rows '+Date.now()})}load()</script>"
                       "<button onclick=\"load()\">Sort by name</button>"),
        "/menu": page("<a href='/reads'>Full list</a>"),
    }

    def get(p, h):
        p = p.split("?")[0]
        if p == "/sw.js":
            return 200, "self.addEventListener('install',e=>self.skipWaiting());self.addEventListener('activate',e=>e.waitUntil(clients.claim()));self.addEventListener('fetch',e=>e.respondWith(fetch(e.request)))", {"Content-Type": "text/javascript"}
        return pages.get(p, "<h1>Home</h1><p>Welcome to the shop.</p>")
    return serve(get=get)


def flow(path, *steps):
    return [{"do": "goto", "value": path}, *steps, {"do": "wait", "value": "1"}, {"do": "expect_text", "value": "Orders"}]


WRITING = {
    "plain": flow("/plain", {"do": "click", "target": "Refresh totals"}),
    "blur": flow("/blur", {"do": "fill", "target": "Note", "value": "hello"}, {"do": "click", "target": "elsewhere"}),
    "enter": flow("/enter", {"do": "fill", "target": "Search", "value": "abc"}, {"do": "press", "value": "Enter"}),
    "popup": flow("/popup", {"do": "click", "target": "Show report"}),
    "sw": flow("/sw", {"do": "wait", "value": "1"}, {"do": "click", "target": "Open ticket"}),
}
LEAVING = {"leave": flow("/leave", {"do": "fill", "target": "Draft", "value": "hello"}),
           "link": [{"do": "goto", "value": "/away"}, {"do": "click", "target": "Next page"}, {"do": "wait", "value": "1"}]}


def run_flows(flows, may_write):
    from playwright.sync_api import sync_playwright
    base, log = shop()
    got = {}
    with sync_playwright() as pw:
        br = pw.chromium.launch()
        page = readguard.new_context(br, may_write).new_page()
        if not may_write:
            readguard.guard_of(page.context).learn = False
        for name, steps in flows.items():
            got[name] = flowrun.run_flow(page, base, steps, hooks={"allow_write": may_write})
        page.wait_for_timeout(500)
        br.close()
    return got, log


def test_nothing_that_could_save_reaches_the_site_and_the_test_is_not_judged():
    got, log = run_flows(WRITING, False)
    assert posts(log) == [], posts(log)
    for name, r in got.items():
        assert any(x["status"] == "skipped" and flowrun.READ_ONLY in x["detail"] for x in r["steps"]), (name, r["steps"])
        assert not any(x["status"] == "failed" for x in r["steps"]), (name, r["steps"])
    assert not any("TypeError" in c for c in got["sw"]["evidence"]["console"]), got["sw"]["evidence"]["console"]


def test_nothing_is_saved_while_a_page_is_left():
    got, log = run_flows(LEAVING, False)
    assert posts(log) == [], posts(log)
    assert all(r["ok"] and not any(x["status"] == "failed" for x in r["steps"]) for r in got.values()), got


def test_what_is_missing_because_a_save_was_stopped_on_leaving_is_not_a_fault():
    def look(start):
        return [{"do": "goto", "value": start}, {"do": "click", "target": "Next page"}, {"do": "expect_text", "value": "Saved draft"}]
    got, log = run_flows({"draft": look("/draft"), "tracked": look("/tracked")}, False)
    assert posts(log) == [], posts(log)
    last = got["draft"]["steps"][-1]
    assert last["status"] == "skipped" and flowrun.READ_ONLY in last["detail"] and got["draft"]["held"], got["draft"]["steps"]
    assert got["tracked"]["steps"][-1]["status"] == "failed" and not got["tracked"]["ok"], "a visitor counter does not hide a missing text"


def test_with_permission_the_same_scenarios_reach_the_site():
    got, log = run_flows({**WRITING, **LEAVING}, True)
    assert {"/w/plain", "/w/blur", "/w/enter", "/w/popup", "/w/sw", "/w/leave", "/w/beacon", "/w/linkbeacon"} <= set(posts(log)), posts(log)
    assert all(r["ok"] and not r["held"] for r in got.values()), got


def test_a_yes_given_later_also_holds_for_a_browser_made_read_only():
    from playwright.sync_api import sync_playwright
    base, log = shop()
    with sync_playwright() as pw:
        br = pw.chromium.launch()
        page = readguard.new_context(br, False).new_page()
        for steps in LEAVING.values():
            flowrun.run_flow(page, base, steps, hooks={"allow_write": True})
        page.goto("about:blank")
        page.wait_for_timeout(500)
        br.close()
    assert {"/w/leave", "/w/beacon", "/w/linkbeacon"} <= set(posts(log)), posts(log)


def test_posts_that_only_load_a_page_still_work_read_only():
    got, log = run_flows({"sort": flow("/reads", {"do": "click", "target": "Sort by name"}, {"do": "expect_text", "value": "Loaded rows"}),
                          "link": flow("/menu", {"do": "click", "target": "Full list"}, {"do": "expect_text", "value": "Loaded rows"}),
                          "broken": [{"do": "goto", "value": "/menu"}, {"do": "expect_text", "value": "Invoice total"}]}, False)
    for name in ("sort", "link"):
        assert got[name]["ok"] and not got[name]["held"] and all(x["status"] == "passed" for x in got[name]["steps"]), (name, got[name]["steps"])
    assert not got["broken"]["ok"] and got["broken"]["steps"][-1]["status"] == "failed", "a real missing text is still a failure"
    assert len(posts(log)) == 3


# ------------------------------------------------------------------ 12, 14, 15 through a whole run
def app():
    login = "<h1>Sign in</h1><form method=post action=/login><input type=text name=user><input type=password name=pw><button>Log in</button></form>"
    home = "<h1>Dashboard</h1><p>Your things are listed here for you.</p>"
    order = home + "<button onclick=\"fetch('/w/order',{method:'POST'}).then(()=>document.body.insertAdjacentHTML('beforeend','<p>Order saved</p>'))\">Create order</button>"

    def get(p, h):
        return login if p.startswith("/login") else order if p.startswith("/orders") else home

    def post(p, body, h):
        return (303, "", {"Location": "/home", "Set-Cookie": "u=1; Path=/"}) if p == "/login" else (200, "{}", {"Content-Type": "application/json"})
    return serve(get=get, post=post)


ORDER = {"type": "flow", "title": "Create an order", "area": "Orders", "writes": True, "steps": [{"do": "goto", "value": "/orders"}, {"do": "click", "target": "Create order"}, {"do": "expect_text", "value": "Order saved"}]}


def quiet_run(monkeypatch):
    monkeypatch.setattr(S, "_diagnose", lambda *a, **k: None)
    monkeypatch.setattr(S, "looks_live", lambda url, conn=None: True)          # stands for a public host name; no real site is called


def results(cid):
    return {r["item"]: (r["status"], r.get("summary", "")) for r in S.state(cid)["run"]["results"]}


def test_allow_this_time_lasts_for_that_run_and_its_continuation_only(monkeypatch, tmp_path):
    base, log = app()
    cid = project(monkeypatch, tmp_path, base, [{"id": "S1", **ORDER}, {"id": "S2", **ORDER}])
    quiet_run(monkeypatch)
    asked = []
    monkeypatch.setattr(S, "_wait", lambda c, hours=6: asked.append(1) or {"cmd": "write_live"})
    keep = S.save_proof
    monkeypatch.setattr(S, "save_proof", lambda c, rid, item, res: (keep(c, rid, item, res), S.CTL[c].update(stop=True)))          # Stop after the first test
    S.run_suite(cid, Say())
    assert posts(log, "/login") == ["/w/order"] and S.state(cid)["run"]["state"] == "stopped"
    assert S.state(cid)["allow_write"] is None, "the yes ended with the run"
    monkeypatch.setattr(S, "save_proof", keep)
    S.run_suite(cid, Say(), only=["S2"], kind="resume")
    assert len(posts(log, "/login")) == 2 and len(asked) == 1, "continuing the same run does not ask again"
    assert S.state(cid)["allow_write"] is None
    monkeypatch.setitem(S.UNATTENDED, cid, time.time())
    S.run_suite(cid, Say())
    assert len(posts(log, "/login")) == 2 and results(cid)["S1"][0] == "skipped", "a scheduled run afterwards creates nothing"


def test_a_yes_saved_for_good_stays_and_a_lost_run_keeps_nothing(monkeypatch, tmp_path):
    cid = project(monkeypatch, tmp_path)
    S.state(cid).update(allow_write=True)
    S.drop_this_time(cid)
    assert S.state(cid)["allow_write"] is True
    S.state(cid).update(write_once="lost-run")
    S.save(cid)
    S.ST.pop(cid)                                                       # the server is started again
    assert S.state(cid)["allow_write"] is None


def test_a_read_only_run_skips_blocked_scenarios_and_record_changing_ai_items(monkeypatch, tmp_path):
    base, log = app()
    button = {"type": "flow", "title": "Refresh", "area": "Orders", "writes": False, "steps": [{"do": "goto", "value": "/orders"}, {"do": "click", "target": "Create order"}, {"do": "expect_text", "value": "Order saved"}]}
    items = [{"id": "F1", **button, "steps": [button["steps"][0], {"do": "click", "target": "Refresh list"}]},
             {"id": "WF", "type": "workflow", "title": "Workflow", "entry": "wf"}, {"id": "UP", "type": "agent", "title": "Upload agent", "entry": "up"},
             {"id": "AIQ", "type": "aiqual", "title": "AI quality", "entry": "up"}, {"id": "CHAT", "type": "agent", "title": "Chat agent", "entry": "chat"}]
    cid = project(monkeypatch, tmp_path, base, items)
    quiet_run(monkeypatch)
    ran = []
    entries = {"wf": {"kind": "workflow", "tab": "Orders"}, "up": {"kind": "upload", "tab": "Files"}, "chat": {"kind": "chat", "tab": "Help"}}
    monkeypatch.setattr(S, "_entry", lambda c, eid: (entries[eid], {}))
    monkeypatch.setattr(S, "_ok_agents", lambda c: True)
    for kind in ("workflow", "agent", "aiqual"):
        monkeypatch.setitem(S.EXEC, kind, lambda c, item, ctx, p: ran.append(item["id"]) or {"status": "passed", "summary": "ran"})
    monkeypatch.setitem(S.UNATTENDED, cid, time.time())
    S.run_suite(cid, Say(), only=["WF", "UP", "AIQ", "CHAT"])
    assert ran == ["CHAT"] and all(results(cid)[i][0] == "skipped" for i in ("WF", "UP", "AIQ")), results(cid)
    S.state(cid)["allow_write"] = True
    ran.clear()
    S.run_suite(cid, Say(), only=["WF", "UP", "AIQ", "CHAT"])
    assert ran == ["WF", "UP", "AIQ", "CHAT"]

    S.state(cid).update(allow_write=False, suite=[{"id": "F2", **button}])
    S.run_suite(cid, Say())
    assert posts(log, "/login") == [] and results(cid)["F2"][0] == "skipped", results(cid)
    S.state(cid).update(allow_write=True)
    S.run_suite(cid, Say())
    assert posts(log, "/login") == ["/w/order"] and results(cid)["F2"][0] == "passed", results(cid)
