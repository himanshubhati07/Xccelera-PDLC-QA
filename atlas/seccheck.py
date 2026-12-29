"""Security checks beyond the browser-protection headers: what the browser downloads, what an error tells, who else may read
the data, whether signing out really ends the login, what an upload box takes, and whether a data call can be flooded.

Careful by design:
  - Only GET is sent to the site's data calls. Nothing is created, changed or deleted.
  - Signing out happens in a separate browser window with its own login, never in the window the run uses.
  - A program file is only given to an upload box when the tester allowed test records (allow_write); otherwise only the
    box's own settings are read. No form is ever submitted.
  - The "too many requests" check sends RATE_N quick GETs to one read-only call, and only with the tester's permission for
    load checks (allow_load).
Findings come back as cards in the same shape as the site-health cards, so bugs, reports and developer copy work unchanged.
"""
import contextlib
import re
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from core import go, host_of, hostname_of, redact
from sitecheck import BROWSER_UA, _card as _site_card

MAX_PAGES = 6
MAX_SCRIPTS = 12
MAX_BYTES = 3_000_000
HEAD_ONLY = 2_000          # enough of a reply when only its status and headers matter
RATE_N = 40
RATE_THREADS = 4
EVIL = "https://atlas-check.invalid"
SIGN_OUT = re.compile(r"^\s*(log ?out|sign ?out|log ?off|sign ?off)\b", re.I)
MENU_OPENERS = "[aria-haspopup]:visible, button[class*=avatar i]:visible, [class*=user-menu i]:visible, [class*=profile i]:visible, [aria-label*=account i]:visible, [aria-label*=profile i]:visible, [aria-label*=user i]:visible"
REFUSED_FILE = re.compile(r"not (allowed|supported|accepted|permitted)|unsupported|invalid (file|type|format)|wrong (file|type|format)|only .{0,40}(allowed|accepted|supported)|file type", re.I)

CAUSES = {
    "x_secret": ("security", "A secret key or password is written inside the page or its scripts, where every visitor can read it.",
                 ["A key was put in front-end code instead of on the server", "A build setting copied a private value into the page"],
                 "Frontend / Security", "Critical", "No secret keys or passwords in what the browser downloads"),
    "x_internal": ("security", "The page or its scripts name internal server addresses, which helps an attacker map the inside of the system.",
                   ["A development or internal address was left in the code", "A build setting points at an internal server"],
                   "Frontend / DevOps", "Low", "No internal server addresses in what the browser downloads"),
    "x_map": ("security", "The original source code of the site can be downloaded (its source map files are public).",
              ["Source maps are published together with the live site", "The build does not remove them for production"],
              "DevOps", "Low", "Source map files are not public on the live site"),
    "x_trace": ("security", "An error shows technical details from inside the server (a stack trace, file paths or database messages).",
                ["Debug mode is on in production", "Errors are passed to the visitor as they are"],
                "Backend", "Medium", "An error shows a short, calm message only"),
    "x_cors": ("security", "Another website can read this site's data with the visitor's login, because the site trusts any website that asks.",
               ["The server copies the asking website's address into its answer", "A too-wide setting for other websites (CORS)"],
               "Backend / Security", "High", "Only the site's own address may read its data with a login"),
    "x_session": ("security", "After signing out, the old login still works: anybody who copied it can keep using the account.",
                  ["Sign-out only clears the browser, the server never ends the login", "Login tokens are not cancelled on sign-out"],
                  "Backend / Security", "High", "After signing out, the old login is refused"),
    "x_upload": ("security", "An upload box accepted a program file (.exe), which can spread harmful files to other users.",
                 ["The server does not check the type of an uploaded file", "Only the file name is checked, not its content"],
                 "Backend / Security", "High", "Program and script files are refused"),
    "x_upload_any": ("security", "An upload box accepts any kind of file: it does not say which file types it takes.",
                     ["The upload box has no list of allowed types", "The type is only checked later, or never"],
                     "Frontend", "Low", "Each upload box lists the file types it takes"),
    "x_rate": ("security", "A data call can be asked for again and again very fast with no limit, so a program can flood it or copy all data quickly.",
               ["No limit on requests per minute on the server", "No gateway or firewall limit"],
               "Backend / DevOps", "Medium", "Very many calls in a short time are slowed down or refused (HTTP 429)"),
}

STEPS = {
    "x_secret": lambda p: [f"Open {p}", "Open the browser's developer tools, tab Sources (or view the page source)", "Search for the text named in the detail"],
    "x_internal": lambda p: [f"Open {p}", "Open the browser's developer tools, tab Sources", "Search for the address named in the detail"],
    "x_map": lambda p: [f"Open the address {p} in the browser", "The original source code is shown"],
    "x_trace": lambda p: [f"Open the address {p}", "Read the error that comes back"],
    "x_cors": lambda p: [f"Send GET {p} with the header Origin: {EVIL} and the login cookie", "Look at the answer's header Access-Control-Allow-Origin"],
    "x_session": lambda p: ["Sign in and keep a copy of the login (cookie or token)", "Sign out", f"Send GET {p} with the old copy of the login"],
    "x_upload": lambda p: [f"Open {p}", "Choose a file called ATLAS-TEST.exe in the upload box", "See that it is taken without a message"],
    "x_upload_any": lambda p: [f"Open {p}", "Open the file chooser of the upload box", "Every kind of file can be picked"],
    "x_rate": lambda p: [f"Send GET {p} {RATE_N} times within a few seconds", "Every call answers; none is refused with HTTP 429"],
}

SECRETS = [
    ("an AWS access key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("a secret API key (sk-…)", re.compile(r"\bsk-(?:proj-|live-|ant-)?[A-Za-z0-9_-]{24,}")),
    ("a Stripe secret key", re.compile(r"\b(?:sk|rk)_live_[A-Za-z0-9]{20,}")),
    ("a GitHub token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}")),
    ("a Slack token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}")),
    ("a private key", re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH )?PRIVATE KEY-----")),
    ("a service-account key file", re.compile(r"\"private_key_id\"\s*:\s*\"[0-9a-f]{20,}\"")),
    ("a password or client secret", re.compile(r"""["']?(?:db_?pass(?:word)?|admin_?pass(?:word)?|client_?secret|secret_?key|api_?secret)["']?\s*[:=]\s*["'][^"'\s]{8,}["']""", re.I)),
]
INTERNAL = re.compile(r"\bhttps?://(?:10\.\d{1,3}\.\d{1,3}\.\d{1,3}|192\.168\.\d{1,3}\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3}|[a-z0-9-]+\.(?:internal|local|corp|lan))(?::\d+)?\b", re.I)
TRACE = re.compile(r"Traceback \(most recent call last\)|\bat [\w$.<>]+ \([\w./\\-]+:\d+:\d+\)|java\.lang\.\w+Exception|System\.\w+Exception|SQLSTATE\[|\bORA-\d{5}\b"
                   r"|DEBUG = True|Werkzeug Debugger|node_modules[/\\]|/var/www/|/home/[a-z_][\w-]*/|[A-Z]:\\\\(?:inetpub|Users)\\\\|PG::\w+Error|psycopg2\.|sqlalchemy\.exc"
                   r"|Stack trace:|\"stack\"\s*:\s*\"\w*Error", re.I)


def card(key, path, detail, name=""):
    return _site_card(key, path, detail, name, table=CAUSES, feature="security", steps=STEPS[key](path))


def login_headers(cookies, url, authorization=None):
    """The Cookie (cookies of this host only) and Authorization headers that make a plain request look like the signed-in browser."""
    host = hostname_of(url)
    jar = "; ".join(f"{k['name']}={k['value']}" for k in cookies if host.endswith(k.get("domain", "").lstrip(".")) or not k.get("domain"))
    return {**({"Cookie": jar} if jar else {}), **({"Authorization": authorization} if authorization else {})}


def http(url, headers=None, timeout=12, limit=MAX_BYTES):
    """(status, headers as a lower-case dict, text). GET only. 0 when nothing answers. A certificate this computer cannot check is tried again without the check."""
    def once(ctx):
        req = urllib.request.Request(url, headers={"User-Agent": BROWSER_UA, "Accept": "*/*", **(headers or {})})
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:     # noqa: S310  GET only
                return r.status, {k.lower(): v for k, v in r.headers.items()}, r.read(limit).decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            try:
                body = e.read(limit).decode("utf-8", "replace")
            except Exception:                                                          # noqa: BLE001
                body = ""
            return e.code, {k.lower(): v for k, v in (e.headers or {}).items()}, body
    try:
        return once(None)
    except Exception as exc:                                                           # noqa: BLE001
        if re.search(r"CERTIFICATE_VERIFY_FAILED|certificate verify failed|SSL", str(getattr(exc, "reason", exc)), re.I):
            try:
                return once(ssl._create_unverified_context())                          # noqa: S323  read-only
            except Exception:                                                          # noqa: BLE001
                pass
        return 0, {}, ""


def _shown(text):
    """A secret is never copied whole into a bug: the first few letters are enough to find it."""
    return text[:8] + "…" if len(text) > 8 else text


def secrets_in(text):
    """[(what, the start of it)] for every kind of secret in the text (each kind once)."""
    out = []
    for what, rx in SECRETS:
        m = rx.search(text or "")
        if m:
            out.append((what, _shown(m.group(0))))
    return out


def internal_in(text):
    m = INTERNAL.search(text or "")
    return m.group(0) if m else ""


def trace_in(text):
    m = TRACE.search(text or "")
    return m.group(0) if m else ""


def _endpoint_paths(endpoints, n):
    """Plain GET data calls (no {id} in them), each once."""
    out = []
    for e in endpoints or []:
        p = str(e.get("path") or "")
        if e.get("method", "GET") == "GET" and p and "{" not in p and not re.search(r"/:\w", p) and not re.search(r"log-?out|sign-?out|delete|remove|stream|download|export", p, re.I) and p not in out:
            out.append(p)
    return out[:n]


# ------------------------------------------------------------------ what the browser downloads
def check_sources(page, base, paths, progress=lambda m: None):
    """(cards, proof, notes). The pages and the site's own scripts are searched for secret keys and internal addresses; a public source map is reported once."""
    cards, proof, notes, seen_js, kinds = [], [], set(), set(), set()
    host = host_of(base)
    for path in paths[:MAX_PAGES]:
        progress(f"Looking for secrets in {path}")
        try:
            go(page, base.rstrip("/") + path, wait_until="domcontentloaded", timeout=30000)
            page.wait_for_timeout(1200)
            html = page.content()
            srcs = page.eval_on_selector_all("script[src]", "els => els.map(e => e.src)")
        except Exception as exc:                                                       # noqa: BLE001
            notes.add(f"{path} could not be opened ({redact(str(exc).splitlines()[0], 80)})")
            continue
        found = [(w, s, path) for w, s in secrets_in(html)]
        inner = internal_in(html)
        for src in srcs:
            if host_of(src) != host or src in seen_js or len(seen_js) >= MAX_SCRIPTS:
                continue
            seen_js.add(src)
            code, hdr, js = http(src)
            if code != 200:
                continue
            found += [(w, s, urllib.parse.urlparse(src).path) for w, s in secrets_in(js)]
            inner = inner or internal_in(js)
            m = re.search(r"//# sourceMappingURL=([^\s'\"]+)", js[-2000:])
            if m and "x_map" not in kinds and not m.group(1).startswith("data:"):
                murl = urllib.parse.urljoin(src, m.group(1))
                mcode, _, mtext = http(murl, limit=400_000)
                if mcode == 200 and '"sources"' in mtext:
                    kinds.add("x_map")
                    cards.append(card("x_map", urllib.parse.urlparse(murl).path, "the source map of a script answers with the original code"))
        for what, start, where in found:
            if ("x_secret", what) not in kinds:
                kinds.add(("x_secret", what))
                cards.append(card("x_secret", where, f"{what} was found (it starts with “{start}”)"))
        if inner and "x_internal" not in kinds:
            kinds.add("x_internal")
            cards.append(card("x_internal", path, f"the internal address “{inner}” is written in the page or its scripts"))
    if not any(c["key"] == "x_secret" for c in cards):
        proof.append(f"no secret keys or passwords in {min(len(paths), MAX_PAGES)} page(s) and {len(seen_js)} script file(s)")
    return cards, proof, sorted(notes)


# ------------------------------------------------------------------ what an error tells
def error_pages(base, endpoints, headers=None):
    """(cards, proof). A wrong page address, a wrong data-call address and a data call with a broken id must not show server internals."""
    root = base.rstrip("/")
    tries = [root + "/atlas-check-no-such-page", root + "/api/atlas-check-no-such-call?id=%27%22"]
    with_id = next((e["path"] for e in endpoints or [] if e.get("method", "GET") == "GET" and re.search(r"\{[^}]+\}|/:\w+", e.get("path", ""))), None)
    if with_id:
        tries.append(root + re.sub(r"\{[^}]+\}|:\w+", "%27%22atlas", with_id, count=1))
    cards, proof = [], []
    for url in tries:
        code, _, text = http(url, headers)
        t = trace_in(text)
        if t:
            u = urllib.parse.urlparse(url)
            cards.append(card("x_trace", u.path + (f"?{u.query}" if u.query else ""),
                              f"HTTP {code}, and the answer shows “{redact(t, 80)}”"))
            break
    if not cards:
        proof.append(f"{len(tries)} wrong addresses answered without server internals")
    return cards, proof


# ------------------------------------------------------------------ other websites reading the data
def cors(base, endpoints, headers=None):
    """(cards, proof, notes). A data call asked by another website (Origin header) must not answer that website with the login allowed."""
    paths = _endpoint_paths(endpoints, 3)
    if not paths:
        return [], [], ["no plain read-only data call was seen, so the check for other websites was skipped"]
    for p in paths:
        for origin in (EVIL, "null"):
            code, hdr, _ = http(base.rstrip("/") + p, {**(headers or {}), "Origin": origin}, limit=HEAD_ONLY)
            if code and code < 400 and hdr.get("access-control-allow-origin") == origin and hdr.get("access-control-allow-credentials", "").lower() == "true":
                return [card("x_cors", p, f"asked by “{origin}”, the answer allows that website, with the login (Access-Control-Allow-Credentials: true)")], [], []
    return [], [f"{len(paths)} data call(s) do not let another website read them with the login"], []


# ------------------------------------------------------------------ signing out ends the login
def _needs_login(base, paths, headers):
    """The first data call that answers with the login and refuses without it, or None."""
    for p in paths:
        with_ = http(base.rstrip("/") + p, headers, limit=HEAD_ONLY)[0]
        without = http(base.rstrip("/") + p, limit=HEAD_ONLY)[0]
        if with_ and with_ < 300 and without in (401, 403):
            return p
    return None


def _sign_out(page):
    """Press the sign-out button, opening a user menu first when it is hidden in one. True when it was pressed."""
    for k in range(4):
        b = page.get_by_role("button", name=SIGN_OUT).or_(page.get_by_role("link", name=SIGN_OUT)).or_(page.get_by_role("menuitem", name=SIGN_OUT))
        vis = [b.nth(i) for i in range(min(b.count(), 5)) if b.nth(i).is_visible()]
        if vis:
            vis[0].click(timeout=4000)
            page.wait_for_timeout(1800)
            return True
        openers = page.locator(MENU_OPENERS)
        if not openers.count():
            return False
        try:
            (openers.nth(k) if openers.count() > k else openers.first).click(timeout=2500)
            page.wait_for_timeout(600)
        except Exception:                                                              # noqa: BLE001
            pass
    return False


def session_after_signout(br, base, email, password, endpoints, ui_login, progress=lambda m: None):
    """(cards, proof, notes). In a separate window: sign in, keep a copy of the login, sign out, then try the copy on a data call that needs a login."""
    if not email or not password:
        return [], [], ["no login is saved, so signing out could not be tried"]
    paths = _endpoint_paths(endpoints, 8)
    if not paths:
        return [], [], ["no plain read-only data call was seen, so the old login could not be tried after signing out"]
    progress("Signing in and out in a separate window")
    ctx = br.new_context(viewport={"width": 1366, "height": 800})
    auth = {}
    try:
        pg = ctx.new_page()
        pg.on("request", lambda r: auth.setdefault("h", r.headers.get("authorization")) if r.headers.get("authorization") else None)
        if not ui_login(pg, base, email, password):
            return [], [], ["the separate window could not sign in, so signing out was not tried"]
        pg.wait_for_timeout(1500)
        copy = login_headers(ctx.cookies(), base, auth.get("h"))
        target = _needs_login(base, paths, copy)
        if not target:
            return [], [], ["no data call refuses visitors and answers with the login, so the old login could not be tried after signing out"]
        if not _sign_out(pg):
            return [], [], ["no sign-out button was found, so signing out could not be tried"]
        after, _, _ = http(base.rstrip("/") + target, copy)
        if after and after < 300:
            return [card("x_session", target, f"after signing out, the old login still opened {target} (HTTP {after})")], [], []
        return [], [f"after signing out, the old login was refused on {target} (HTTP {after})"], []
    except Exception as exc:                                                           # noqa: BLE001
        return [], [], [f"signing out could not be tried ({redact(str(exc).splitlines()[0], 100)})"]
    finally:
        with contextlib.suppress(Exception):
            ctx.close()


# ------------------------------------------------------------------ upload boxes
def uploads(page, base, paths, allow_write, progress=lambda m: None):
    """(cards, proof, notes). Each upload box must say which file types it takes; with allow_write a program file is chosen (never submitted)
    and must be refused or not sent."""
    cards, proof, notes, boxes = [], [], [], 0
    for path in paths[:4]:
        try:
            go(page, base.rstrip("/") + path, wait_until="domcontentloaded", timeout=30000)
            page.wait_for_timeout(1200)
        except Exception:                                                              # noqa: BLE001
            continue
        inputs = page.locator("input[type=file]")
        n = min(inputs.count(), 2)
        for i in range(n):
            boxes += 1
            box = inputs.nth(i)
            accept = (box.get_attribute("accept") or "").strip()
            if not accept:
                cards.append(card("x_upload_any", path, "the upload box has no list of allowed file types (no accept setting)"))
            if not allow_write:
                continue
            progress(f"Choosing a program file in the upload box on {path}")
            sent = []
            on = lambda r: sent.append(r.status) if r.request.method in ("POST", "PUT", "PATCH") else None      # noqa: E731
            page.on("response", on)
            try:
                box.set_input_files({"name": "ATLAS-TEST.exe", "mimeType": "application/x-msdownload", "buffer": b"MZ" + b"\x00" * 126 + b"ATLAS-TEST"})
                page.wait_for_timeout(2500)
                said = page.inner_text("body")[:4000]
            except Exception:                                                          # noqa: BLE001
                said = ""
            finally:
                page.remove_listener("response", on)
            taken, refused = next((s for s in sent if 200 <= s < 300), None), bool(REFUSED_FILE.search(said))
            if taken and not refused:
                cards.append(card("x_upload", path, f"a file called ATLAS-TEST.exe was sent and taken (HTTP {taken}), with no message"))
            else:
                proof.append(f"on {path} a program file was " + ("refused with a message" if refused else "not sent"))
    if not boxes:
        notes.append("no upload box was found on the pages that take files")
    elif not allow_write:
        notes.append("a program file was not tried in the upload boxes, because Atlas asks first before it could save anything (allow test records)")
    if boxes and not any(c["key"].startswith("x_upload") for c in cards):
        proof.append(f"{boxes} upload box(es) list the file types they take")
    return cards, proof, notes


# ------------------------------------------------------------------ too many requests
def rate_limit(base, endpoints, headers, allowed, n=RATE_N):
    """(cards, proof, notes). RATE_N quick GETs to one read-only data call; some must be slowed down or refused (429)."""
    if not allowed:
        return [], [], ["the too-many-requests check was not run: it needs the permission for load checks"]
    paths = _endpoint_paths(endpoints, 1)
    if not paths:
        return [], [], ["no plain read-only data call was seen, so the too-many-requests check was skipped"]
    url, codes, lock = base.rstrip("/") + paths[0], [], threading.Lock()
    t0 = time.time()

    def worker(k):
        for _ in range(k):
            c, h, _ = http(url, headers, timeout=10, limit=2000)
            with lock:
                codes.append((c, h.get("retry-after")))
    per = [n // RATE_THREADS + (1 if i < n % RATE_THREADS else 0) for i in range(RATE_THREADS)]
    ts = [threading.Thread(target=worker, args=(k,), daemon=True) for k in per]
    for t in ts:
        t.start()
    for t in ts:
        t.join(60)
    secs = time.time() - t0
    limited = [c for c, ra in codes if c == 429 or (c == 503 and ra)]
    if limited:
        return [], [f"{paths[0]}: after quick calls, {len(limited)} of {len(codes)} were refused with “too many requests”"], []
    ok = sum(1 for c, _ in codes if c and c < 400)
    if ok >= n * 0.9:
        return [card("x_rate", paths[0], f"{len(codes)} calls in {secs:.1f} s were all answered; none was refused with HTTP 429")], [], []
    return [], [], [f"{paths[0]}: the quick calls did not answer normally ({len(codes) - ok} of {len(codes)} failed), so no limit could be seen"]
