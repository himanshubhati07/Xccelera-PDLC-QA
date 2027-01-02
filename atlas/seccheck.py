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
import base64
import contextlib
import re
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import checked
from core import acts_when_opened, go, host_of, hostname_of, left_origin, open_url, redact, secretish
from sitecheck import BROWSER_UA, SESSION_COOKIE, _card as _site_card

MAX_PAGES = 6
MAX_SCRIPTS = 12
MAX_BYTES = 3_000_000
HEAD_ONLY = 2_000          # enough of a reply when only its status and headers matter
LOGIN_PAGE = 200_000       # enough to find the password box of a sign-in page
RATE_N = 40
RATE_THREADS = 4
EVIL = "https://atlas-check.invalid"
SIGN_OUT = re.compile(r"^\s*(log ?out|sign ?out|log ?off|sign ?off)\b", re.I)
SIGN_IN_WORDS = re.compile(r"^\s*(log ?in|sign ?in|log ?on)\b", re.I)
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
    ("a secret API key (sk-…)", re.compile(r"\bsk-(?:proj-|live-|ant-)?(?=[A-Za-z_-]*\d)[A-Za-z0-9_-]{24,}")),           # without a digit it is a style class
    ("a Stripe secret key", re.compile(r"\b(?:sk|rk)_live_[A-Za-z0-9]{20,}")),
    ("a GitHub token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}")),
    ("a Slack token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}")),
    ("a private key", re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |ENCRYPTED )?PRIVATE KEY-----(?P<pem>[\s\S]{40,8000}?)-----END [A-Z ]*PRIVATE KEY-----")),
    ("a service-account key file", re.compile(r"\"private_key_id\"\s*:\s*\"[0-9a-f]{20,}\"")),
    ("a password or client secret", re.compile(r"""["']?(?P<name>db_?pass(?:word)?|admin_?pass(?:word)?|client_?secret|secret_?key|api_?secret)["']?\s*[:=]\s*["'](?P<value>[^"'\s]{8,})["']""", re.I)),
]
INTERNAL = re.compile(r"\bhttps?://(?:10\.\d{1,3}\.\d{1,3}\.\d{1,3}|192\.168\.\d{1,3}\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3}|(?:[a-z0-9-]+\.)+(?:internal|local|corp|lan))(?::\d+)?\b(?![\w-]|\.[a-z0-9])", re.I)     # www.corp.example.com is a public address
TRACE = re.compile(r"Traceback \(most recent call last\)|\bat [\w$.<>]+ \([\w./\\-]+:\d+:\d+\)|java\.lang\.\w+Exception|System\.\w+Exception|SQLSTATE\[|\bORA-\d{5}\b"
                   r"|DEBUG = True|Werkzeug Debugger|node_modules[/\\][^\s\"'<>()]+\.[cm]?[jt]sx?:\d+|/var/www/|/home/[a-z_][\w-]*/[\w./-]*\.(?:py|js|mjs|cjs|ts|php|rb|java|go|cs|jsp|pl|so|log|conf)\b|[A-Z]:\\\\(?:inetpub|Users)\\\\|PG::\w+Error|psycopg2\.|sqlalchemy\.exc"
                   r"|Stack trace:|\"stack\"\s*:\s*\"\w*Error", re.I)


def card(key, path, detail, name=""):
    return _site_card(key, path, detail, name, table=CAUSES, feature="security", steps=STEPS[key](path))


def login_headers(cookies, url, authorization=None):
    """The Cookie (cookies of this host only) and Authorization headers that make a plain request look like the signed-in browser."""
    host = hostname_of(url)
    jar = "; ".join(f"{k['name']}={k['value']}" for k in cookies if host.endswith(k.get("domain", "").lstrip(".")) or not k.get("domain"))
    return {**({"Cookie": jar} if jar else {}), **({"Authorization": authorization} if authorization else {})}


SIGN_IN_AT = re.compile(r"/(log[-_]?in|sign[-_]?in|sso)([/.?#]|$)|/auth/?(\?|$)|^https?://(login|signin|sso|auth)\.", re.I)
PASSWORD_BOX = re.compile(r"<input\b[^>]*\btype\s*=\s*[\"']?password", re.I)


def _moved_to(url, at, text):
    """"", "signin" or "elsewhere": where a followed redirect ended."""
    a, b = urllib.parse.urlsplit(url), urllib.parse.urlsplit(at)
    if a.path.rstrip("/") == b.path.rstrip("/") and a.netloc.lower() == b.netloc.lower():
        return ""
    return "signin" if PASSWORD_BOX.search(text) or (SIGN_IN_AT.search(at) and not SIGN_IN_AT.search(url)) else "elsewhere"


def http(url, headers=None, timeout=12, limit=MAX_BYTES, stay=False, same=False):
    """(status, headers as a lower-case dict, text). GET only. 0 when nothing answers. A certificate this computer cannot check is tried again without the check.
    A redirect to the sign-in page is a refusal (401). A login is never carried to another origin (stay=True: nothing goes there): that reads 0, "not judged".
    same=True: only an answer from this very address counts, so any other redirect reads 0 too."""
    def once(ctx):
        req = urllib.request.Request(url, headers={"User-Agent": BROWSER_UA, "Accept": "*/*", **(headers or {})})
        try:
            with open_url(req, timeout, ctx, stay) as r:
                status, hdr, body, at = r.status, {k.lower(): v for k, v in r.headers.items()}, r.read(limit).decode("utf-8", "replace"), r.geturl()
        except urllib.error.HTTPError as e:
            try:
                body = e.read(limit).decode("utf-8", "replace")
            except Exception:                                                          # noqa: BLE001
                body = ""
            status, hdr, at = e.code, {k.lower(): v for k, v in (e.headers or {}).items()}, e.geturl() or url
        if left_origin(status, hdr, at):
            to = urllib.parse.urljoin(at, hdr["location"])
            return (401 if SIGN_IN_AT.search(to) else 0), hdr, ""
        moved = _moved_to(url, at, body)
        if moved == "signin":
            return 401, hdr, ""
        return (0, hdr, "") if same and moved else (status, hdr, body)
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


def _key_body(body):
    """True when the text between BEGIN and END is a real key: base64, also as written in a script (\\n, joined strings). A program that only reads keys names the two lines, not a key."""
    b = re.sub(r"""["'`]\s*\+\s*["'`]""", "", body.replace("\\/", "/"))
    b = re.sub(r"\\[rnt]", "\n", b)
    b = re.sub(r"(?m)^\s*(Proc-Type|DEK-Info):.*$", "", b)
    b = re.sub(r"""[\s"'`,]+""", "", b)
    return len(b) >= 60 and bool(re.fullmatch(r"[A-Za-z0-9+/=]+", b))


def _judge_secret(m):
    groups = m.groupdict()
    if "pem" in groups:
        return "secret" if _key_body(groups["pem"]) else "no"
    return secretish(groups["value"], groups["name"]) if "value" in groups else "secret"


def secrets_in(text, unsure=None):
    """[(what, the start of it)] for every kind of secret in the text (each kind once). A key name, a label or a header line alone is none.
    `unsure` (a list) gets the kinds where only a plain word stands next to the name: it may be a password, so it is not said to be clean."""
    out = []
    for what, rx in SECRETS:
        for m in rx.finditer(text or ""):
            judged = _judge_secret(m)
            if judged == "secret":
                out.append((what, _shown(m.group(0))))
                break
            if judged == "unsure" and unsure is not None and what not in unsure:
                unsure.append(what)
    return out


def internal_in(text):
    m = INTERNAL.search(text or "")
    return m.group(0) if m else ""


LINK_ATTR = re.compile(r"""\b(href|src|action|to)\s*=\s*("[^"]*"|'[^']*')""", re.I)


def trace_in(text):
    m = TRACE.search(LINK_ATTR.sub("", text or ""))          # a link to /home/garden/ is a page of the site, not a folder on the server
    return m.group(0) if m else ""


def _endpoint_paths(endpoints, n):
    """Plain GET data calls (no {id} in them), each once."""
    out = []
    for e in endpoints or []:
        p = str(e.get("path") or "")
        if e.get("method", "GET") == "GET" and p and "{" not in p and not re.search(r"/:\w", p) and not acts_when_opened(p) and p not in out:
            out.append(p)
    return out[:n]


# ------------------------------------------------------------------ what the browser downloads
def check_sources(page, base, paths, progress=lambda m: None):
    """(cards, proof, notes). The pages and the site's own scripts are searched for secret keys and internal addresses; a public source map is reported once."""
    cards, proof, notes, seen_js, kinds = [], [], set(), set(), set()
    opened, read_js, unsure_seen = 0, 0, False
    host = host_of(base)
    codes, scripts = ("x_secret", "x_internal", "x_map"), {}          # script address -> the codes it shows, None when it could not be read
    doubts = {}                                                       # script address -> the plain words in it that may be secrets
    for path in paths[:MAX_PAGES]:
        progress(f"Looking for secrets in {path}")
        try:
            go(page, base.rstrip("/") + path, wait_until="domcontentloaded", timeout=30000)
            page.wait_for_timeout(1200)
            html = page.content()
            srcs = page.eval_on_selector_all("script[src]", "els => els.map(e => e.src)")
        except Exception as exc:                                                       # noqa: BLE001
            notes.add(f"{path} could not be opened ({redact(str(exc).splitlines()[0], 80)})")
            checked.skip(codes, path)
            continue
        opened += 1
        doubt = []
        found = [(w, s, path) for w, s in secrets_in(html, doubt)]
        inner = internal_in(html)
        here, whole = {c for c, hit in (("x_secret", found), ("x_internal", inner)) if hit}, True
        for src in srcs:
            if host_of(src) != host:
                continue
            if src in seen_js or len(seen_js) >= MAX_SCRIPTS:          # read for an earlier page, or left out
                if scripts.get(src) is None:
                    whole = False
                else:
                    here |= scripts[src]
                    doubt += doubts.get(src, [])
                continue
            seen_js.add(src)
            code, hdr, js = http(src)
            if code != 200:
                scripts[src], whole = None, False
                continue
            read_js += 1
            doubts[src] = []
            found += [(w, s, urllib.parse.urlparse(src).path) for w, s in secrets_in(js, doubts[src])]
            doubt += doubts[src]
            inner = inner or internal_in(js)
            scripts[src] = {c for c, hit in (("x_secret", secrets_in(js)), ("x_internal", internal_in(js))) if hit}
            here |= scripts[src]
            m = re.search(r"//# sourceMappingURL=([^\s'\"]+)", js[-2000:])
            if m and not m.group(1).startswith("data:"):
                murl = urllib.parse.urljoin(src, m.group(1))
                mcode, _, mtext = http(murl, limit=400_000)
                if mcode == 200 and '"sources"' in mtext:
                    scripts[src] = scripts[src] | {"x_map"}
                    here.add("x_map")
                    if "x_map" not in kinds:
                        kinds.add("x_map")
                        cards.append({**card("x_map", urllib.parse.urlparse(murl).path, "the source map of a script answers with the original code"), "page": path})
                elif mcode == 0:
                    whole = False
        for code in codes:
            (checked.found if code in here else checked.ok if whole else checked.skip)(code, path)
        if doubt and "x_secret" not in here:          # a plain word next to "client_secret": neither a bug nor clean
            unsure_seen = True
            checked.skip("x_secret", path)
            notes.add(f"{path} has a plain word next to the name of {doubt[0]}: look at it, it may be a label or a password")
        for what, start, where in found:
            if ("x_secret", what) not in kinds:
                kinds.add(("x_secret", what))
                cards.append({**card("x_secret", where, f"{what} was found (it starts with “{start}”)"), "page": path})          # a script's name changes with each build: the page stays
        if inner and "x_internal" not in kinds:
            kinds.add("x_internal")
            cards.append(card("x_internal", path, f"the internal address “{inner}” is written in the page or its scripts"))
    if opened and not unsure_seen and not any(c["key"] == "x_secret" for c in cards):
        proof.append(f"no secret keys or passwords in {opened} page(s) and {read_js} script file(s)")
    return cards, proof, sorted(notes)


# ------------------------------------------------------------------ what an error tells
def error_pages(base, endpoints, headers=None):
    """(cards, proof). A wrong page address, a wrong data-call address and a data call with a broken id must not show server internals."""
    root = base.rstrip("/")
    tries = [root + "/atlas-check-no-such-page", root + "/api/atlas-check-no-such-call?id=%27%22"]
    with_id = next((e["path"] for e in endpoints or [] if e.get("method", "GET") == "GET" and re.search(r"\{[^}]+\}|/:\w+", e.get("path", "")) and not acts_when_opened(e["path"])), None)
    if with_id:
        tries.append(root + re.sub(r"\{[^}]+\}|:\w+", "%27%22atlas", with_id, count=1))
    cards, proof, answered = [], [], 0
    for url in tries:
        code, _, text = http(url, headers)
        u = urllib.parse.urlparse(url)
        where = u.path + (f"?{u.query}" if u.query else "")
        if not code:
            checked.skip("x_trace", where)
            continue
        answered += 1
        t = trace_in(text)
        if t:
            cards.append(card("x_trace", where,
                              f"HTTP {code}, and the answer shows “{redact(t, 80)}”"))
            break
        checked.ok("x_trace", where)
    if not cards:
        if answered == len(tries):
            checked.ok("x_trace")
        if answered:
            proof.append(f"{answered} wrong addresses answered without server internals")
    return cards, proof


# ------------------------------------------------------------------ other websites reading the data
def cors(base, endpoints, headers=None):
    """(cards, proof, notes). A data call asked by another website (Origin header) must not answer that website with the login allowed."""
    paths = _endpoint_paths(endpoints, 3)
    if not paths:
        checked.skip("x_cors")
        return [], [], ["no plain read-only data call was seen, so the check for other websites was skipped"]
    seen = 0
    for p in paths:
        answered = True
        for origin in (EVIL, "null"):
            code, hdr, _ = http(base.rstrip("/") + p, {**(headers or {}), "Origin": origin}, limit=HEAD_ONLY)
            if code and code < 400 and hdr.get("access-control-allow-origin") == origin and hdr.get("access-control-allow-credentials", "").lower() == "true":
                return [card("x_cors", p, f"asked by “{origin}”, the answer allows that website, with the login (Access-Control-Allow-Credentials: true)")], [], []
            answered = answered and 0 < code < 500 and code not in (401, 404, 429)          # else the call was not seen working, so nothing is known about it
        if answered:
            seen += 1
            checked.ok("x_cors", p)
    if not seen:
        checked.skip("x_cors")
        return [], [], [f"none of {len(paths)} data call(s) answered, so the check for other websites could not be done"]
    return [], [f"{seen} data call(s) do not let another website read them with the login"], []


# ------------------------------------------------------------------ signing out ends the login
def _needs_login(base, paths, headers):
    """The first data call that answers with the login and refuses without it, or None."""
    for p in paths:
        with_ = http(base.rstrip("/") + p, headers, limit=LOGIN_PAGE, same=True)[0]
        without = http(base.rstrip("/") + p, limit=LOGIN_PAGE, same=True)[0]
        if with_ and with_ < 300 and without in (401, 403):
            return p
    return None


CONFIRM_OUT = re.compile(r"^\s*(yes|ok(ay)?|confirm|continue|leave|log ?out|sign ?out|log ?off|sign ?off)\b", re.I)
DANGER = re.compile(r"delete|remove|erase|discard", re.I)


def _accept_confirm(dialog):
    """The browser's own "Sign out?" box: say yes. Anything that talks about deleting is refused."""
    with contextlib.suppress(Exception):
        dialog.accept() if dialog.type in ("confirm", "beforeunload") and not DANGER.search(dialog.message or "") else dialog.dismiss()


def _confirm_in_page(page):
    """A "Really sign out?" box drawn by the page itself: press its yes button."""
    box = page.locator("[role=dialog]:visible, [role=alertdialog]:visible, dialog[open], [aria-modal=true]:visible")
    with contextlib.suppress(Exception):
        if not box.count() or DANGER.search(box.last.inner_text()):
            return
        yes = box.last.get_by_role("button", name=CONFIRM_OUT).or_(box.last.get_by_role("link", name=CONFIRM_OUT))
        if yes.count():
            yes.first.click(timeout=3000)
            page.wait_for_timeout(1500)


def _session_cookies(ctx):
    return {(k["name"], k["value"]) for k in ctx.cookies() if k.get("httpOnly") or SESSION_COOKIE.search(k["name"])}


def _signed_out(page, ctx, had):
    """The browser shows that the sign-out happened: the sign-in form is there, the login cookie is gone or changed, or a "Sign in" took the place of "Sign out"."""
    for _ in range(10):
        with contextlib.suppress(Exception):
            if page.locator('input[type="password"]:visible').count() or (had and not had & _session_cookies(ctx)):
                return True
            out = page.get_by_role("button", name=SIGN_OUT).or_(page.get_by_role("link", name=SIGN_OUT))
            back = page.get_by_role("button", name=SIGN_IN_WORDS).or_(page.get_by_role("link", name=SIGN_IN_WORDS))
            if not any(out.nth(i).is_visible() for i in range(min(out.count(), 5))) and any(back.nth(i).is_visible() for i in range(min(back.count(), 5))):
                return True
        page.wait_for_timeout(500)
    return False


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
        checked.skip("x_session")
        return [], [], ["no login is saved, so signing out could not be tried"]
    paths = _endpoint_paths(endpoints, 8)
    if not paths:
        checked.skip("x_session")
        return [], [], ["no plain read-only data call was seen, so the old login could not be tried after signing out"]
    progress("Signing in and out in a separate window")
    ctx = br.new_context(viewport={"width": 1366, "height": 800})
    auth = {}
    try:
        pg = ctx.new_page()
        pg.on("request", lambda r: auth.setdefault("h", r.headers.get("authorization")) if r.headers.get("authorization") else None)
        if not ui_login(pg, base, email, password):
            checked.skip("x_session")
            return [], [], ["the separate window could not sign in, so signing out was not tried"]
        pg.wait_for_timeout(1500)
        copy = login_headers(ctx.cookies(), base, auth.get("h"))
        target = _needs_login(base, paths, copy)
        if not target:
            checked.skip("x_session")
            return [], [], ["no data call refuses visitors and answers with the login, so the old login could not be tried after signing out"]
        had = _session_cookies(ctx)
        pg.on("dialog", _accept_confirm)
        if not _sign_out(pg):
            checked.skip("x_session")
            return [], [], ["no sign-out button was found, so signing out could not be tried"]
        _confirm_in_page(pg)
        if not _signed_out(pg, ctx, had):          # a box that was not answered, a button that did nothing: nothing is known about the old login
            checked.skip("x_session")
            return [], [], ["the sign-out button was pressed, but the browser still looks signed in, so it is not known if the old login survives a sign-out"]
        after, _, _ = http(base.rstrip("/") + target, copy, same=True)
        if after and after < 300:
            return [card("x_session", target, f"after signing out, the old login still opened {target} (HTTP {after})")], [], []
        if not 300 <= after < 500 or after == 429:                                     # no answer or a server error is not a refusal
            checked.skip("x_session")
            return [], [], [f"after signing out, {target} did not answer normally (HTTP {after or 'nothing'}), so it is not known if the old login is refused"]
        checked.ok("x_session")
        return [], [f"after signing out, the old login was refused on {target} (HTTP {after})"], []
    except Exception as exc:                                                           # noqa: BLE001
        checked.skip("x_session")
        return [], [], [f"signing out could not be tried ({redact(str(exc).splitlines()[0], 100)})"]
    finally:
        with contextlib.suppress(Exception):
            ctx.close()


# ------------------------------------------------------------------ upload boxes
PROBE = b"MZ" + b"\x00" * 126 + b"ATLAS-UPLOAD-PROBE"                # its own words: the file name alone, in a statistics call, is not the file
PROBE_B64 = base64.b64encode(PROBE)[-40:]
PROBE_TYPE = "application/x-msdownload"
FAILED_REPLY = re.compile(r"\"(success|ok|accepted)\"\s*:\s*false|\"errors?\"\s*:\s*(\"|\[\s*[^\]\s]|\{\s*[^}\s]|true)|\"status\"\s*:\s*\"(error|fail|failed|rejected)\"", re.I)


TAKEN_FILE = re.compile(r"(upload(ed)? (successful|complete)|successfully uploaded|file (was |has been )?uploaded)", re.I)


def _answer(r):
    """What the answer to a request with the file shows: "taken", "refused", "page" (a whole page came back) or "" (nothing is known)."""
    if 400 <= r.status < 500:
        return "" if r.status in (401, 403, 429) else "refused"          # "sign in first" or "too many" says nothing about the file
    if not 200 <= r.status < 300:
        return ""
    if r.status in (204, 205):
        return "taken"
    try:
        reply = r.text()[:4000]
    except Exception:                                                               # noqa: BLE001
        return ""
    if "html" in (r.headers.get("content-type") or "").lower():          # a page may have refused the file, or only show its standing hints again
        return "page"
    return "refused" if FAILED_REPLY.search(reply) or REFUSED_FILE.search(reply) else "taken"


def _carries_file(request):
    """Did this request really take the file along? A browser does not show the bytes of a body that holds a file: such a body is multipart, or has the file's own type."""
    if request.method not in ("POST", "PUT", "PATCH"):
        return False
    body = request.post_data_buffer
    if body is not None:
        return b"ATLAS-UPLOAD-PROBE" in body or PROBE_B64 in body
    kind = (request.headers.get("content-type") or "").lower()
    return kind.startswith(("multipart/form-data", PROBE_TYPE))


def uploads(page, base, paths, allow_write, progress=lambda m: None):
    """(cards, proof, notes). Each upload box must say which file types it takes; with allow_write a program file is chosen (never submitted)
    and must be refused or not sent."""
    cards, proof, notes, boxes = [], [], [], 0
    codes = ("x_upload", "x_upload_any")
    if not paths:
        checked.na(codes)
    elif len(paths) > 4:
        checked.skip(codes)
    for path in paths[:4]:
        try:
            go(page, base.rstrip("/") + path, wait_until="domcontentloaded", timeout=30000)
            page.wait_for_timeout(1200)
        except Exception:                                                              # noqa: BLE001
            checked.skip(codes, path)
            continue
        inputs = page.locator("input[type=file]")
        n = min(inputs.count(), 2)
        if not n or inputs.count() > n:                                                # the box was not found, or there are more than are tried
            checked.skip(codes, path)
        for i in range(n):
            boxes += 1
            box = inputs.nth(i)
            accept = (box.get_attribute("accept") or "").strip()
            if not accept:
                cards.append(card("x_upload_any", path, "the upload box has no list of allowed file types (no accept setting)"))
            checked.ok("x_upload_any", path)
            if not allow_write:
                checked.skip("x_upload", path)
                continue
            progress(f"Choosing a program file in the upload box on {path}")
            sent = []                                    # the answers to the requests that carried the file

            def on(r):
                with contextlib.suppress(Exception):
                    if _carries_file(r.request):
                        sent.append(r)
            page.on("response", on)
            try:
                text = page.inner_text("body")
                before, had = len(REFUSED_FILE.findall(text)), len(TAKEN_FILE.findall(text))  # a standing "only PNG files are accepted" is no refusal of this file
                box.set_input_files({"name": "ATLAS-TEST.exe", "mimeType": PROBE_TYPE, "buffer": PROBE})
                page.wait_for_timeout(2500)
                text = page.inner_text("body")
                said = len(REFUSED_FILE.findall(text)) > before
                shown = len(TAKEN_FILE.findall(text)) > had                         # a page that now says the file arrived
                answers = [(_answer(r), r.status) for r in sent]
                taken = next((st for a, st in answers if a == "taken" or (a == "page" and shown)), None)
            except Exception:                                                          # noqa: BLE001
                said, taken, answers = False, None, []
                sent.clear()
            finally:
                page.remove_listener("response", on)
            refused = said or (bool(answers) and all(a == "refused" for a, _ in answers))          # only a clear no is a refusal
            if taken and not said:
                checked.ok("x_upload", path)
                cards.append(card("x_upload", path, f"a file called ATLAS-TEST.exe was sent and taken (HTTP {taken}), with no message"))
            elif refused:
                checked.ok("x_upload", path)
                proof.append(f"on {path} a program file was refused")
            else:                                        # no request carried it (or none was answered): neither taken nor refused is shown
                checked.skip("x_upload", path)
                notes.append(f"on {path} a program file was sent, but the answer (HTTP {sent[-1].status}) does not show whether it was taken or refused" if sent
                             else f"on {path} a program file was chosen but no request carrying it was seen, so it is not known if the box takes it")
    if not boxes:
        notes.append("no upload box was found on the pages that take files")
    elif not allow_write:
        notes.append("a program file was not tried in the upload boxes, because Atlas asks first before it could save anything (allow test records)")
    if boxes and not any(c["key"].startswith("x_upload") for c in cards):
        proof.append(f"{boxes} upload box(es) list the file types they take")
    return cards, proof, notes


# ------------------------------------------------------------------ too many requests
def rate_limit(base, endpoints, headers, allowed, n=RATE_N):
    """(cards, proof, notes). RATE_N quick GETs to one read-only data call. A refusal (429) shows there is a limit. No refusal
    shows nothing: a limit above RATE_N calls (say 100 a minute) is normal, so it is "not known", never a bug."""
    if not allowed:
        checked.skip("x_rate")
        return [], [], ["the too-many-requests check was not run: it needs the permission for load checks"]
    paths = _endpoint_paths(endpoints, 1)
    if not paths:
        checked.skip("x_rate")
        return [], [], ["no plain read-only data call was seen, so the too-many-requests check was skipped"]
    url, codes, lock = base.rstrip("/") + paths[0], [], threading.Lock()
    t0 = time.time()

    def worker(k):
        for _ in range(k):
            c, h, _ = http(url, headers, timeout=10, limit=2000, stay=True)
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
        checked.ok("x_rate")
        return [], [f"{paths[0]}: after quick calls, {len(limited)} of {len(codes)} were refused with “too many requests”"], []
    ok = sum(1 for c, _ in codes if c and c < 400)
    checked.skip("x_rate")
    if ok >= n * 0.9:
        return [], [], [f"{paths[0]}: {ok} of {len(codes)} quick calls in {secs:.1f} s were answered and none was refused as too many. A higher limit may exist, so it is not known whether there is one"]
    return [], [], [f"{paths[0]}: the quick calls did not answer normally ({len(codes) - ok} of {len(codes)} failed), so no limit could be seen"]
