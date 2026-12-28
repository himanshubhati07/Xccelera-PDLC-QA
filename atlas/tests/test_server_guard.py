"""Only Atlas's own page and tools on this computer may talk to Atlas: other web sites and renamed hosts are refused."""
import json
import sys
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import server  # noqa: E402


def _call(base, path, body=None, headers=None):
    req = urllib.request.Request(base + path, data=json.dumps(body).encode() if body is not None else None, method="POST" if body is not None else "GET",
                                 headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


def test_other_sites_and_renamed_hosts_are_refused_and_atlas_itself_works():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), server.H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    port = srv.server_address[1]
    base = f"http://127.0.0.1:{port}"
    try:
        assert _call(base, "/api/health") == 200                                                          # curl, ci.py, tests: no Origin
        assert _call(base, "/api/health", headers={"Origin": base, "Sec-Fetch-Site": "same-origin"}) == 200  # Atlas's own page
        assert _call(base, "/api/health", headers={"Host": f"localhost:{port}"}) == 200
        assert _call(base, "/api/studio/vault/reveal", {"id": "x", "item": "y"}, {"Origin": "https://evil.example"}) == 403
        assert _call(base, "/api/studio/vault/reveal", {"id": "x", "item": "y"}, {"Origin": "null"}) == 403      # a sandboxed frame
        assert _call(base, "/api/health", headers={"Sec-Fetch-Site": "cross-site"}) == 403                       # an <img> or form from another site
        assert _call(base, "/api/health", headers={"Host": f"evil.example:{port}"}) == 403                       # DNS rebinding
        assert _call(base, "/", headers={"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate"}) == 200  # opening Atlas from a link is fine
    finally:
        srv.shutdown()
