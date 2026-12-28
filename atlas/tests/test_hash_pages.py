"""Many single-page sites keep their pages behind the # sign (/#/products). Each of those is a page of its own."""
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import core            # noqa: E402
import discover        # noqa: E402
import flowrun         # noqa: E402

APP = """<title>App</title><nav><a href="#/products">Products</a> <a href="#/news">News</a> <a href="#top">Top</a></nav><main id=m></main><script>
function show(){const p=location.hash.slice(2)||'home';m.innerHTML='<h1>'+p+' page</h1>'+(p=='products'?'<a href="#/product/7">Lamp</a>':'');fetch('/api/'+p.split('/')[0])}
addEventListener('hashchange',show);setTimeout(show,50)</script>"""


def test_pages_behind_the_hash_are_found_opened_and_tested():
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            b, t = (b'{"ok":1}', "application/json") if self.path.startswith("/api/") else (APP.encode(), "text/html")
            self.send_response(200)
            self.send_header("Content-Type", t)
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_port}"
    d = discover.browse(base, core.NO_LOGIN, core.NO_LOGIN)
    assert [s["path"] for s in d["screens"]] == ["/", "/#/products", "/#/news", "/#/product/7"] and "news page" in d["screens"][2]["shows"]
    assert {e["path"]: e["screens"] for e in d["endpoints"]}["/api/news"] == ["News"]
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        pg = p.chromium.launch().new_page()
        r = flowrun.run_flow(pg, base, [{"do": "goto", "value": "/#/products"}, {"do": "expect_text", "value": "products page"}, {"do": "goto", "value": "/#/news"}, {"do": "expect_text", "value": "news page"}, {"do": "expect_url", "value": "/news"}])
        assert r["ok"], r["steps"]
        pg.goto(base + "/#/auth/login")
        assert discover.is_login_page(pg)
    srv.shutdown()
