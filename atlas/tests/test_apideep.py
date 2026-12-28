"""The newer API checks must fail on a server that misbehaves and pass on one that does not."""
import http.server
import json
import sys
import threading
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import testgen  # noqa: E402


def make_server(bad):
    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def send_j(self, code, obj, ctype="application/json"):
            body = obj if isinstance(obj, bytes) else json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            self.send_j(200, {"access_token": "t"})

        def do_GET(self):
            u = urlparse(self.path)
            if self.headers.get("Authorization") != "Bearer t":
                return self.send_j(401, {"error": "login"})
            if u.path.startswith("/api/items/"):
                if u.path.endswith("/999999999"):
                    return self.send_j(500, {"error": "boom"}) if bad else self.send_j(404, {"error": "not found"})
                return self.send_j(200, {"id": 5})
            if u.path == "/api/list":
                if bad and "limit=100000" in (u.query or ""):
                    return self.send_j(500, {"error": "too big"})
                return self.send_j(200, [{"id": 1}])
            if u.path == "/api/page":
                if bad and "alert" in unquote(u.query):
                    return self.send_j(200, b"<html><script>alert(1)</script></html>", "text/html")
                return self.send_j(200, b"<html>ok</html>", "text/html")
            return self.send_j(404, {})
    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


from urllib.parse import unquote  # noqa: E402


def _cases():
    base = {"tab": "T", "feature": "F", "priority": "P2", "type": "x", "title": "t", "skip": ""}
    return [{**base, "id": "A", "check": "NOTFOUND", "endpoint": "GET /api/items/{id}", "path": "/api/items/5"},
            {**base, "id": "B", "check": "PAGE", "endpoint": "GET /api/list", "path": "/api/list"},
            {**base, "id": "C", "check": "BADQ", "endpoint": "GET /api/page", "path": "/api/page"}]


SPEC = {"method": "POST", "path": "/login", "email_key": "e", "password_key": "p"}


def test_a_misbehaving_server_fails_all_three_checks():
    srv = make_server(True)
    res = testgen.run_cases(f"http://127.0.0.1:{srv.server_port}", SPEC, "a", "b", _cases(), {}, lambda m: None)
    srv.shutdown()
    assert [r["status"] for r in res] == ["failed", "failed", "failed"], [r["detail"] for r in res]


def test_a_clean_server_passes_all_three_checks():
    srv = make_server(False)
    res = testgen.run_cases(f"http://127.0.0.1:{srv.server_port}", SPEC, "a", "b", _cases(), {}, lambda m: None)
    srv.shutdown()
    assert [r["status"] for r in res] == ["passed", "passed", "passed"], [r["detail"] for r in res]


def test_new_checks_never_move_an_old_case_id():
    import json as _j
    d = _j.load(open(Path(__file__).resolve().parents[1] / "tests" / "fake_site.py", encoding="utf-8")) if False else None
    tabs = [{"name": "T", "features": [{"name": "F", "endpoints": [
        {"method": "GET", "path": "/api/items/{id}", "sample_path": "/api/items/5", "key": "GET /api/items/{id}", "params": [], "statuses": [200]},
        {"method": "GET", "path": "/api/list", "sample_path": "/api/list", "key": "GET /api/list", "params": [{"name": "limit", "in": "query"}], "statuses": [200]}]}]}]
    ids = [(c["id"], c["check"]) for c in testgen.make_cases(tabs)]
    old = [x for x in ids if x[1] in ("AUTH", "OPEN", "JSON", "FAST", "LEAK", "BAD")]
    assert [x[0] for x in old] == [f"TC-TXX-{i:03d}" for i in range(1, len(old) + 1)]


def test_a_big_valid_json_reply_is_not_called_broken():
    import core
    big = json.dumps({"rows": ["x" * 100] * 30000}).encode()                      # about 3 MB: more than the old 2 MB read limit

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(big)
    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    r = core.Http(f"http://127.0.0.1:{srv.server_port}").call("GET", "/x")
    srv.shutdown()
    assert len(big) > 2_000_000 and r["json"] is not None and not r["truncated"]


def test_the_small_crowd_check_fails_a_server_that_crashes_or_is_slow_and_passes_a_good_one():
    import time as _t

    class H(http.server.BaseHTTPRequestHandler):
        mode = "good"
        hits = 0

        def log_message(self, *a):
            pass

        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            self._j(200, {"access_token": "t"})

        def _j(self, code, obj):
            self.send_response(code); self.send_header("Content-Type", "application/json"); self.end_headers(); self.wfile.write(json.dumps(obj).encode())

        def do_GET(self):
            H.hits += 1
            if H.mode == "crash" and H.hits % 3 == 0:
                return self._j(500, {"e": 1})
            self._j(200, {"ok": 1})

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = {"tab": "T", "feature": "F", "priority": "P3", "type": "x", "title": "t", "skip": "", "id": "L", "check": "LOAD", "endpoint": "GET /api/x", "path": "/api/x"}
    url = f"http://127.0.0.1:{srv.server_port}"
    assert testgen.run_cases(url, SPEC, "a", "b", [base], {}, lambda m: None)[0]["status"] == "passed"
    H.mode = "crash"
    res = testgen.run_cases(url, SPEC, "a", "b", [base], {}, lambda m: None)[0]
    srv.shutdown()
    assert res["status"] == "failed" and "failed" in res["detail"]


def test_pages_that_start_alike_do_not_share_ids():
    ep = lambda p: {"method": "GET", "path": p, "sample_path": p, "key": f"GET {p}", "params": [], "statuses": [200]}
    tab = lambda n, p: {"name": n, "features": [{"name": "F", "endpoints": [ep(p)]}]}
    tabs = [tab("Dashboard", "/a"), tab("Dashboard \u2013 detail", "/b"), tab("Dada", "/c"), tab("Edge", "/d"), tab("\u65e5\u672c", "/e"), tab("\u4e2d\u56fd", "/f"), tab("Da", "/g"), tab("DAX", "/h")] + [tab(f"Dashboard {i}", f"/n{i}") for i in range(40)]
    ids = [c["id"] for c in testgen.make_cases(tabs)]
    codes = testgen.tab_codes(tabs)
    assert len(ids) == len(set(ids)) and all(len(c) == 3 for c in codes.values())
    assert codes["Dashboard"] == "DAS" and codes["Dada"] == "DAD", "a page keeps its own letters when no page before it has them"
    assert codes["Edge"] != "EDG" and codes["\u65e5\u672c"] == "XXX"
