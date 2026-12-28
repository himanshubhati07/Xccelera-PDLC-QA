"""A public shop without a login (cookie question, newsletter box), and the same shop with a login in two parts (name, Next, password)."""
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

NAV = '<nav><a href="/">Home</a><a href="/products">Products</a><a href="/contact">Contact</a></nav>'
NEWS = '<form onsubmit="fetch(\'/api/subscribe\',{method:\'POST\'});return false"><label>Newsletter email <input type=email name=email></label><button>Continue</button><p>Subscribe to our newsletter</p></form>'
COOKIE = """<div id=cookie-banner style="position:fixed;inset:0;background:#fff">We use cookies. <button onclick="pick('all')">Accept all</button><button onclick="pick('needed')">Only necessary</button></div>
<script>function pick(v){document.cookie='consent='+v;document.getElementById('cookie-banner').remove()} if(document.cookie.includes('consent='))document.getElementById('cookie-banner').remove()</script>"""
LOGIN = """<h1>Welcome</h1><form id=f onsubmit="go();return false"><label>User name <input name=username autocomplete=username id=u></label><button>Next</button></form>
<script>let n='';async function go(){const u=document.getElementById('u');if(u){n=u.value;document.getElementById('f').innerHTML='<label>Password <input type=password id=p></label><button>Sign in</button>';return}
const r=await fetch('/api/session',{method:'POST',body:JSON.stringify({n,p:document.getElementById('p').value})});if(r.ok)location='/products'}</script>"""


def start(login=False):
    log = []

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def out(self, code, b, ctype="application/json", head=()):
            b = (b if isinstance(b, str) else json.dumps(b)).encode()
            self.send_response(code)
            for k, v in (("Content-Type", ctype), ("Content-Length", str(len(b))), *head):
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(b)

        def do_POST(self):
            b = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
            log.append(("POST", self.path, b, self.headers.get("Cookie") or ""))
            if self.path == "/api/session" and json.loads(b) == {"n": "tester", "p": "pw-1"}:
                return self.out(200, {}, head=[("Set-Cookie", "sid=1; Path=/")])
            self.out(401 if self.path == "/api/session" else 200, {})

        def do_GET(self):
            path = self.path.split("?")[0]
            log.append(("GET", self.path, "", self.headers.get("Cookie") or ""))
            ok = not login or "sid=1" in (self.headers.get("Cookie") or "")
            if path == "/api/products":
                return self.out(200, [{"id": 1, "name": "Lamp"}]) if ok else self.out(401, {"detail": "sign in"})
            if path == "/api/offers":
                return self.out(200, {"offers": ["Lamp sale"]})
            if login and path == "/account/enter":
                return self.out(200, LOGIN, "text/html")
            if path not in ("/", "/products", "/contact"):
                return self.out(404, f"<h1>Not found</h1>{NAV}{NEWS}", "text/html")
            if not ok and path != "/":
                return self.out(302, "", head=[("Location", "/account/enter")])
            name = {"/": "Home", "/products": "Products", "/contact": "Contact"}[path]
            api = {"/products": "/api/products"}.get(path, "/api/offers")
            link = '<a href="/account/enter">Log in</a>' if login else ""
            self.out(200, f"<title>Shop</title>{NAV}{link}<main><h1>{name}</h1><p>Lamps and chairs</p></main>{NEWS}{COOKIE}<script>fetch('{api}');fetch('/cdn-cgi/rum',{{method:'POST'}})</script>", "text/html")
    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    srv.log = log
    return srv, f"http://127.0.0.1:{srv.server_port}"


def posts(srv):
    return [x for x in srv.log if x[0] == "POST" and not re.search("session|cdn-cgi", x[1])]
