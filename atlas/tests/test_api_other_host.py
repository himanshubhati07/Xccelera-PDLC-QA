"""A shop like many real ones: the pages on one address, the API on another, a bearer login, some data public on purpose, one call that forgot its login, and a stranger's service that must never be touched.
(127.0.0.1:A = the shop, 127.0.0.1:B = its API, localhost:C = the stranger.)"""
import json
import sys
import threading
import types
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import apidoc            # noqa: E402
import apiagent          # noqa: E402
import atlas as atlas_mod  # noqa: E402
import core              # noqa: E402
import discover          # noqa: E402
import explain           # noqa: E402
import testgen           # noqa: E402

TOKEN = "tok-shop-12345678"
NAV = '<nav><a href="products">Products</a> <a href="/authors">Authors</a> <a href="/orders">Orders</a></nav>'


def html(api, other, calls, private=False):
    go = "".join(f"get('{c}');" for c in calls)
    guard = "if(!localStorage.token){location='/login'}else{" if private else "{"
    return f"""<title>Shop</title>{NAV}<h1>Shop</h1><script>
function get(p){{return fetch('{api}'+p,{{headers:localStorage.token?{{Authorization:'Bearer '+localStorage.token,'x-shop-key':'k1'}}:{{'x-shop-key':'k1'}}}})}}
{guard}{go}fetch('{other}/v1/reviews');fetch('/i18n/en.json')}}</script>"""


LOGIN = """<title>Login</title><form onsubmit="go();return false"><input type=email name=email><input type=password name=password><button>Log in</button></form><script>
async function go(){const r=await fetch('__API__/users/login',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({email:document.querySelector('[name=email]').value,password:document.querySelector('[name=password]').value})});
if(r.ok){localStorage.token=(await r.json()).data.token;location='/products'}}</script>"""


@pytest.fixture()
def shop():
    log, urls = {"web": [], "api": [], "other": []}, {}

    def make(name, reply):
        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _do(self):
                n = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(n)
                log[name].append((self.command, self.path, dict(self.headers)))
                code, ctype, out = (204, "text/plain", "") if self.command == "OPTIONS" else reply(self, body)
                raw = out.encode() if isinstance(out, str) else json.dumps(out).encode()
                self.send_response(code)
                for k, v in (("Content-Type", ctype), ("Access-Control-Allow-Origin", "*"), ("Access-Control-Allow-Headers", "*, Authorization, Content-Type, x-shop-key"), ("Access-Control-Allow-Methods", "*")):
                    self.send_header(k, v)
                if code != 204:
                    self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                if code != 204:
                    self.wfile.write(raw)
            do_GET = do_POST = do_OPTIONS = _do
        srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        urls[name] = f"http://{'localhost' if name == 'other' else '127.0.0.1'}:{srv.server_port}"
        return srv
    J = "application/json"

    def web(h, _b):
        p = h.path.split("?")[0]
        if p == "/login":
            return 200, "text/html", LOGIN.replace("__API__", urls["api"])
        if p in ("/", "/products"):
            return 200, "text/html", html(urls["api"], urls["other"], ["/products?page=1"])
        if p == "/authors":
            return 200, "text/html", html(urls["api"], urls["other"], ["/authors"])
        if p == "/orders":
            return 200, "text/html", html(urls["api"], urls["other"], ["/orders", "/invoices"], private=True)
        return (200, J, {"hi": "hello"}) if p == "/i18n/en.json" else (404, "text/html", "nope")

    def api(h, b):
        p, ok = h.path.split("?")[0], h.headers.get("Authorization") == f"Bearer {TOKEN}"
        if h.headers.get("x-shop-key") != "k1" and p in ("/orders", "/products"):
            return 401, J, {"error": "no key"}
        if p == "/users/login":
            return (200, J, {"data": {"token": TOKEN}}) if json.loads(b or b"{}").get("password") == "pw" else (401, J, {})
        if p in ("/products", "/authors"):
            return 200, J, {"data": [{"id": 1, "name": "Pen"}]}
        if p == "/invoices":
            return 200, J, {"data": [{"id": 9, "total": 12}]}                      # planted: forgot to ask for a login
        if p == "/orders":
            return (200, J, {"data": [{"id": 5}]}) if ok else (401, J, {"error": "sign in"})
        return 404, J, {"error": "not found"}
    srvs = [make("web", web), make("api", api), make("other", lambda h, b: (200, J, [{"stars": 5}]))]
    yield urls, log
    core.SITE.clear()
    for s in srvs:
        s.shutdown()


def test_the_api_on_another_host_is_found_and_tested_fairly(shop):
    urls, log = shop
    base, api = urls["web"], urls["api"]
    b = discover.browse(base, "a@b.c", "pw")
    eps = {e["path"]: e for e in b["endpoints"]}
    assert b["signed_in"] and b["login"]["path"] == api + "/users/login"
    assert set(eps) == {f"{api}/products", f"{api}/authors", f"{api}/orders", f"{api}/invoices"}, "whole addresses for the other host, no translation file, no stranger"
    assert [s["path"] for s in b["screens"] if not s.get("error")] == ["/products", "/authors", "/orders"], "href='products' without a slash is resolved, and /authors is not a login page"
    assert b["public_area"] and eps[f"{api}/products"]["visitor"] == eps[f"{api}/authors"]["visitor"] == "open" and "visitor" not in eps[f"{api}/orders"] and "visitor" not in eps[f"{api}/invoices"]
    other = core.host_of(urls["other"])
    assert list(b["other_hosts"]) == [other] and b["other_hosts"][other]["calls"] >= 3

    tabs = atlas_mod.build(b["endpoints"], b["screens"], {})
    assert {f["name"] for t in tabs for f in t["features"]} == {"products", "authors", "orders", "invoices"}
    cases = testgen.make_cases(tabs)
    res = testgen.run_cases(base, b["login"], "a@b.c", "pw", cases, {e["key"]: e["shape"] for t in tabs for f in t["features"] for e in f["endpoints"]}, lambda m: None, lambda: discover.browser_session(base, "a@b.c", "pw"))
    bad = [(r["check"], r["path"]) for r in res if r["status"] == "failed"]
    assert bad == [("AUTH", f"{api}/invoices")], (bad, "only the planted open call: public data and calls that need the page's own key are no bugs")
    assert next(r for r in res if r["check"] == "AUTH" and r["path"] == f"{api}/orders")["status"] == "passed"
    assert "public on purpose" in next(r for r in res if r["check"] == "AUTH" and "/products" in r["path"])["reason"]
    assert next(r for r in res if r["check"] == "OPEN" and "/orders" in r["path"])["status"] == "passed", [(r["check"], r.get("http"), r.get("reason"), r.get("detail")) for r in res if "/orders" in r["path"]]
    assert f"Request: GET {api}/invoices " in explain.explain(next(r for r in res if r["status"] == "failed"), base=base)["copy"], "the address to reproduce with is right, not two hosts glued together"
    assert not any("QA-Atlas" in h.get("User-Agent", "") or TOKEN in str(h) for _, _, h in log["other"]), "the stranger is never called by the tests and never sees the token"


def test_a_host_the_tester_allows_gets_only_what_the_browser_sent_it(shop):
    urls, log = shop
    base, other = urls["web"], core.host_of(urls["other"])
    core.SITE[core.host_of(base)] = {"hosts": {other}, "start": ""}
    h = core.Http(base)
    h.headers.update({"Authorization": "Bearer main", "Cookie": "sid=1", "_hosts": {other: {"x-key": "only-here"}}})
    h.call("GET", urls["other"] + "/v1/reviews")
    got = log["other"][-1][2]
    assert "Authorization" not in got and "Cookie" not in got and got.get("X-Key") == "only-here"
    h.call("GET", "/products")
    assert log["web"][-1][2]["Cookie"] == "sid=1" and "X-Key" not in log["web"][-1][2]


def test_which_addresses_belong_to_the_site():
    for url, base, want in (("https://api.shop.com/x", "https://www.shop.com", True), ("https://shop.com:8443/x", "https://shop.com", True), ("https://api.shop.co.uk/x", "https://www.shop.co.uk", True),
                            ("https://other.co.uk/x", "https://shop.co.uk", False), ("https://a.vercel.app/x", "https://b.vercel.app", False), ("https://metrics.shop.com/x", "https://shop.com", False),
                            ("https://shop.com.evil.net/x", "https://shop.com", False), ("wss://api.shop.com/x", "https://shop.com", False), ("https://notshop.com/x", "https://shop.com", False)):
        assert core.is_site_api(url, base) is want, (url, base)
    assert core.norm_path("https://api.shop.com/orders/15?x=1") == "https://api.shop.com/orders/{id}"
    assert core.full_url("https://shop.com/", "/x") == "https://shop.com/x" and core.full_url("https://shop.com", "https://api.shop.com/x") == "https://api.shop.com/x"


def test_openapi_servers_and_open_calls():
    spec = {"servers": [{"url": "/api/v2"}], "security": [{"b": []}], "paths": {"/things": {"get": {}}, "/api/v2/full": {"get": {}}, "/news": {"get": {"security": []}}}}
    got = {e["path"]: e.get("visitor") for e in discover.from_openapi(spec, "https://shop.com/openapi.json", "https://shop.com")}
    assert got == {"/api/v2/things": None, "/api/v2/full": None, "/api/v2/news": "open"}
    on_api = discover.from_openapi({"servers": [{"url": "http://localhost:8000/v1"}], "paths": {"/a": {"get": {}}}}, "https://api.shop.com/openapi.json", "https://shop.com")
    assert [e["path"] for e in on_api] == ["https://api.shop.com/v1/a"], "a document that names the developer's own computer describes the host it was found on"
    assert [e["path"] for e in discover.from_openapi({"paths": {"/api/x": {"get": {}}}})] == ["/api/x"]


def test_documented_calls_are_placed_on_the_real_api_host():
    doc = [{"name": "guide", "text": "GET /products lists products.\nGET /stock shows the stock."}]
    new, known = apidoc.collect(doc, {"GET https://api.shop.com/products", "GET https://api.shop.com/orders"})
    assert known == 1 and list(new) == ["GET https://api.shop.com/stock"] and new["GET https://api.shop.com/stock"]["path"] == "https://api.shop.com/stock"
    assert apidoc.as_write_endpoint({"path": "https://api.shop.com/stock"})["feature"] == "stock"


def test_no_bug_when_the_test_itself_was_kept_out():
    c = {"check": "OPEN", "path": "/api/x", "worked": True}
    fair = lambda http, snip="", **k: testgen._fair({**c, **k}, {"status": "failed", "http": http, "snippet": snip})["status"]      # noqa: E731
    assert fair(403, "Just a moment...") == fair(429) == fair(401) == fair(422, worked=False) == fair(404, path="/api/x/5") == "skipped"
    assert fair(500) == fair(404) == fair(500, worked=False) == "failed"
    assert apiagent._judge({"expect": "noauth", "path": "/api/contact"}, {"status": 201})[0] == "skipped"
    assert apiagent._judge({"expect": "noauth", "path": "/api/projects", "open_site": True}, {"status": 201})[0] == "skipped"
    assert apiagent._judge({"expect": "noauth", "path": "/api/projects"}, {"status": 201})[0] == "failed"
    empty = types.SimpleNamespace(call=lambda *a: {"status": 200, "ms": 1, "text": '{"user": null}', "json": {"user": None}, "ctype": "application/json"})
    full = types.SimpleNamespace(call=lambda *a: {"status": 200, "ms": 1, "text": '{"user": {"id": 1}}', "json": {"user": {"id": 1}}, "ctype": "application/json"})
    auth = {"check": "AUTH", "path": "/api/me"}
    assert testgen._check(auth, empty, full, {}, {})["status"] == "passed" and testgen._check(auth, full, full, {}, {})["status"] == "failed"


def test_a_feed_that_never_ends_and_a_logout_call_do_not_spoil_the_run():
    import time

    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        out = []

        def log_message(self, *a):
            pass

        def do_GET(self):
            H.out.append(self.path)
            if self.path == "/api/feed":
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Connection", "close")
                self.end_headers()
                try:
                    for _ in range(200):
                        self.wfile.write(b"data: 1\n\n")
                        self.wfile.flush()
                        time.sleep(0.2)
                except OSError:
                    pass
                return
            b = b"[1]"
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_port}"
    eps = discover.from_openapi({"paths": {p: {"get": {}} for p in ("/api/feed", "/api/users/logout", "/api/users/refresh", "/api/things")}})
    t0 = time.time()
    res = testgen.run_cases(base, None, core.NO_LOGIN, core.NO_LOGIN, testgen.make_cases(atlas_mod.build(eps, []), public=True))
    assert time.time() - t0 < 25 and not [r for r in res if r["status"] == "failed"], [r for r in res if r["status"] == "failed"]
    assert not [p for p in H.out if "logout" in p or "refresh" in p] and any(r["status"] == "passed" and r["path"] == "/api/things" for r in res)
    srv.shutdown()
