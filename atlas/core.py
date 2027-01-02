"""Shared helpers for QA Atlas: paths, storage, path normalising, a tiny .env reader and an HTTP session.

QA Atlas is a standalone tool. It does not import anything from the older QA Testing dashboard.
Rules that every module follows:
  * discovery and generated tests are READ-ONLY (they navigate and send GET requests only; the single POST is the login);
  * passwords live in memory only, never in a file, a log or a report;
  * every stored text passes through `redact()` so tokens and passwords cannot leak into a report.
"""
import hashlib
import http.cookiejar
import json
import threading
import os
import re
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urljoin, urlparse

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parent
DATA = Path(os.environ["ATLAS_DATA"]) if os.environ.get("ATLAS_DATA") else ROOT / "data"       # git-ignored: connections, atlases, results, run records (tests point ATLAS_DATA at a temporary folder)
DATA.mkdir(exist_ok=True)

PROBLEMS = DATA / "_logs" / "problems.jsonl"
_PLOCK = threading.Lock()


def log_problem(where, what, exc=None, project=""):
    """Something went wrong and Atlas carried on. It is never silent: one line with where, what Atlas was doing, and the
    reason, in data/_logs/problems.jsonl (shown in Settings > Problems Atlas hit). Never raises."""
    import traceback
    try:
        rec = {"at": int(time.time()), "project": project or "", "where": where, "what": what,
               "error": (f"{type(exc).__name__}: {exc}" if exc is not None else "")[:600],
               "trace": (traceback.format_exc(limit=8)[-2000:] if exc is not None else "")}
        with _PLOCK:
            PROBLEMS.parent.mkdir(parents=True, exist_ok=True)
            if PROBLEMS.exists() and PROBLEMS.stat().st_size > 5_000_000:          # keep the last ~5 MB
                PROBLEMS.replace(PROBLEMS.with_suffix(".old.jsonl"))
            with open(PROBLEMS, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:                                                              # noqa: BLE001  logging must never break the work
        pass


def problems(limit=200, project=None):
    """The latest problems, newest first (optionally of one project)."""
    try:
        rows = [json.loads(x) for x in PROBLEMS.read_text(encoding="utf-8").splitlines() if x.strip()]
    except (OSError, ValueError):
        return []
    if project:
        rows = [r for r in rows if r.get("project") == project]
    return rows[-limit:][::-1]

ID_SEG = re.compile(r"^(\d+|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|[0-9a-f]{16,}|[A-Za-z]{1,6}[-_]\d{3,}|(?=[A-Za-z_-]*\d)[A-Za-z0-9_-]{20,})$", re.I)
SECRET = re.compile(r"(eyJ[\w-]{10,}\.[\w-]{10,}\.[\w-]{5,}|gh[pousr]_[A-Za-z0-9]{20,}|sk-[A-Za-z0-9_-]{16,}|"
                    r"(?i:(password|passwd|secret|token|api[_-]?key|authorization)\"?\s*[:=]\s*\"?)[^\s\",}]{4,})")


def norm_path(path: str) -> str:
    """/api/tenders/15/workspace -> /api/tenders/{id}/workspace ; {run_id} templates become {id} too."""
    path = re.sub(r"\{[^/}]+\}", "{id}", path.split("?")[0])
    return "/".join("{id}" if (s and s != "{id}" and ID_SEG.match(s)) else s for s in path.split("/")) or "/"


def redact(text, limit=None):
    """Remove anything that looks like a token or password before text is stored or shown."""
    out = SECRET.sub(lambda m: (m.group(2) + "=") + "[hidden]" if m.group(2) else "[hidden]", str(text))
    return out[:limit] if limit else out


PASSWORD_HASH = re.compile(r"^\$(2[abxy]?|argon2\w*|scrypt|pbkdf2[\w-]*|[156])\$|^pbkdf2_|^\{(SSHA|SHA|MD5)\}")


def secretish(value, name="") -> str:
    """Is this value, written next to a name such as client_secret or "password", really a secret?
    "secret" (digits or symbols, a password hash), "no" (the key name itself, a label, a mask, a placeholder) or "unsure" (a plain word)."""
    v = str(value or "").strip()
    if PASSWORD_HASH.search(v):
        return "secret"
    core = v.strip(" .,:;!?*()")
    if not core or re.fullmatch(r"[*\u2022\u25cf\u00b7xX._-]+|\[(hidden|redacted|removed|masked)\]\.?", v) or v[0] in "<%" or v.startswith(("${", "{{")):
        return "no"
    norm = lambda t: re.sub(r"[\W_]+", "", str(t)).lower()                      # noqa: E731
    if norm(name) and norm(name) in norm(v) and re.fullmatch(r"[\w.\- :]+", core) and sum(c.isdigit() for c in core) <= 2:
        return "no"                                                           # "client_secret", "settings.secretKey", "Password"
    if re.search(r"\s", core):
        return "no" if not re.search(r"\d", core) else "unsure"                  # words with spaces are a label or a sentence
    if re.fullmatch(r"[^\W\d_]+(?:[._\-:/'][^\W\d_]+)*", core):
        return "unsure"                                                       # one plain word: a label in another language, or a weak password
    return "secret"


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(text).lower()).strip("-") or "x"


def read_env_file():
    """Minimal .env reader (KEY=VALUE lines) for the repo root, so credentials never have to be pasted into the UI."""
    out = {}
    try:
        for line in (REPO / ".env").read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                out[k.strip()] = v.strip().strip('"').strip("'")
    except OSError:
        pass
    return out


def write_env(pairs):
    """Put KEY=VALUE lines into the repo's .env (existing keys are replaced, nothing else is touched). Refuses unless .env is git-ignored, so a secret can never be committed by accident."""
    import subprocess
    f = REPO / ".env"
    try:
        ignored = subprocess.run(["git", "check-ignore", "-q", ".env"], cwd=str(REPO), capture_output=True, timeout=15).returncode == 0
    except Exception:                                                  # noqa: BLE001
        ignored = False
    if not ignored:
        raise ValueError(".env is not ignored by git here, so I will not write a password into it")
    lines = f.read_text(encoding="utf-8").splitlines() if f.exists() else []
    for k, v in pairs.items():
        new = f"{k}={v}"
        for i, ln in enumerate(lines):
            if ln.split("=", 1)[0].strip() == k:
                lines[i] = new
                break
        else:
            lines.append(new)
    f.write_text("\n".join(lines) + "\n", encoding="utf-8")


def creds_from_env(prefix: str):
    """('email', 'password') from <PREFIX>_ADMIN_EMAIL / <PREFIX>_ADMIN_PASSWORD (process env wins over .env)."""
    env = {**read_env_file(), **os.environ}
    p = prefix.upper().rstrip("_")
    return env.get(f"{p}_ADMIN_EMAIL", ""), env.get(f"{p}_ADMIN_PASSWORD", "")


LONE = re.compile(r"[\ud800-\udfff]")


def whole_text(text):
    """Half an emoji (a page script that cut a string at a length limit) cannot be written as UTF-8, so it is left out before anything is stored or sent."""
    return LONE.sub("", text)


# folders of the data folder that are not a project's own, and names Windows keeps for itself
SHARED_FOLDERS = {"batches", "_backups", "_logs", "_claude_key_home", "_home"}
DEVICE = re.compile(r"(con|prn|aux|nul|conin\$|conout\$|com[0-9]|lpt[0-9])\s*(\..*)?", re.I)


def folder_ok(cid):
    """Can this id name one folder directly inside the data folder? (No path, no "..", no Windows device name.)"""
    return (isinstance(cid, str) and cid not in ("", ".", "..") and not re.search(r'[<>:"/\\|?*\x00-\x1f]', cid)
            and cid == cid.strip().rstrip(".") and not DEVICE.fullmatch(cid))


def reserved_id(cid):
    """True when a project may not be given this id (or be deleted as a folder): not a folder name, or a folder that Atlas itself uses."""
    return not folder_ok(cid) or cid.lower() in SHARED_FOLDERS


def safe_file(name):
    """The name under which a given file is stored: Latin letters, digits, “. _ -”, the rest becomes “_”. When that would lose letters of another script, or cut a long name,
    a short mark made from the full name is added, so two different files never overwrite each other. A stored name passes unchanged."""
    raw = whole_text(Path(str(name or "")).name) or "file"
    stem, ext = raw.rsplit(".", 1) if "." in raw else (raw, "")
    clean, ext = re.sub(r"[^A-Za-z0-9._-]", "_", stem), re.sub(r"[^A-Za-z0-9]", "", ext)[:8]       # the ending (.dwg) is never cut off
    if not raw.isascii() or len(clean) > 70:
        clean = clean[:61] + "-" + hashlib.blake2b(raw.encode("utf-8"), digest_size=4).hexdigest()
    if DEVICE.fullmatch(clean) or (not clean.strip(".") and not ext):
        clean = "file" + clean.strip(".")
    return clean + ("." + ext if ext else "")


def load_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def save_json(path: Path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    text = whole_text(json.dumps(obj, indent=1, ensure_ascii=False))
    tmp = path.with_suffix(path.suffix + f".{threading.get_ident()}.tmp")
    tmp.write_text(text, encoding="utf-8")
    for i in range(6):                                  # OneDrive / antivirus can hold a file for a moment on Windows
        try:
            tmp.replace(path)
            return
        except PermissionError:
            time.sleep(0.15 * (i + 1))
    path.write_text(text, encoding="utf-8")
    try:
        tmp.unlink()
    except OSError:
        pass


READ_MAX = 25_000_000          # replies are read up to 25 MB: a big but valid JSON answer must still parse


NO_LOGIN = "(no login)"                       # stands for the email and the password of a site that everybody may open: every sign-in step understands it


# ------------------------------------------------------------------ which addresses belong to the tested site
SITE = {}                     # host of the site -> {"hosts": API hosts the tester said yes to, "start": the page the site starts on (a site that lives under /app)}
SHARED_HOSTING = ("vercel.app", "netlify.app", "herokuapp.com", "onrender.com", "github.io", "web.app", "firebaseapp.com", "azurewebsites.net", "cloudfront.net", "amazonaws.com", "pages.dev", "workers.dev", "fly.dev",
                  "railway.app", "supabase.co", "appspot.com", "run.app", "cloudfunctions.net", "azure-api.net", "ngrok.io", "ngrok-free.app", "ngrok.app", "myshopify.com", "wpengine.com", "blogspot.com", "wixsite.com",
                  "surge.sh", "glitch.me", "replit.app", "repl.co", "render.com", "digitaloceanspaces.com", "ondigitalocean.app", "azurestaticapps.net", "lovable.app", "loca.lt", "trycloudflare.com")
NOT_API_HOST = re.compile(r"^(analytics|metrics|telemetry|track(ing|er)?|sentry|stats?|collect(or)?|events?|logs?|pixel|consent|cdn\d*|static|assets|img|images|media|fonts|ads?)[.-]", re.I)
THIRD_PARTY = re.compile(r"(google|gstatic|doubleclick|facebook|fbcdn|twitter|linkedin|tiktok|bing|clarity|hotjar|segment|mixpanel|amplitude|posthog|sentry|datadog|newrelic|nr-data|bugsnag|logrocket|fullstory|intercom|zendesk|"
                         r"drift|crisp|hubspot|hs-scripts|onetrust|cookiebot|cookielaw|usercentrics|stripe|paypal|braintree|adyen|klarna|razorpay|checkout\.com|auth0|okta|microsoftonline|appleid|clerk|recaptcha|hcaptcha|"
                         r"cloudflareinsights|jsdelivr|unpkg|cdnjs|launchdarkly|optimizely|algolia|mapbox|openstreetmap|youtube|vimeo|gravatar|matomo|plausible|yandex|criteo|taboola)", re.I)


def snap(progress, page, label):
    """Send the page's picture to the 'Watch live' panel. Never raises: a missing picture must not break a test."""
    send = getattr(progress, "shot", None)
    if send:
        try:
            send(page.screenshot(type="jpeg", quality=55), label)
        except Exception:                                              # noqa: BLE001
            pass


def host_of(url: str) -> str:
    return urlparse(url).netloc.lower()


def hostname_of(url: str) -> str:
    """The host without its port: cookies are matched on this."""
    return host_of(url).split(":")[0]


def site_root(host):
    """shop.com for www.shop.com, api.shop.com:8443 and shop.com; shop.co.uk for api.shop.co.uk. On shared hosting (x.vercel.app) every name is its own owner. A bare number address or localhost is itself."""
    h = host.lower().rsplit("@", 1)[-1].split(":")[0].strip(".")
    parts = h.split(".")
    if len(parts) < 3 or re.fullmatch(r"[\d.]+", h):
        return h
    for s in SHARED_HOSTING:
        if h.endswith("." + s):
            return h
    n = 3 if len(parts[-1]) == 2 and parts[-2] in ("co", "com", "org", "net", "gov", "gob", "gouv", "govt", "ac", "edu", "or", "ne", "go", "nom", "in", "id", "web") else 2
    return ".".join(parts[-n:])


def is_site_api(url, base):
    """Does this call belong to the tested site? Its own host, a sibling of its own domain (api.shop.com for www.shop.com), or a host the tester said yes to. Never a tracker or a file server."""
    h, own = host_of(url), host_of(base)
    if h == own:
        return True
    if h in SITE.get(own, {}).get("hosts", ()):
        return True
    return bool(h) and urlparse(url).scheme in ("http", "https") and site_root(h) == site_root(own) and not NOT_API_HOST.match(h)


def full_url(base, path):
    """The address to call. An API on another host is kept with its whole address, everything else as a path of the site."""
    return path if re.match(r"https?://", path or "") else base.rstrip("/") + (path or "")


def api_path(url, base):
    """How a call is named: "/api/x" on the site's own host, "https://api.shop.com/x" on another one. Without the query."""
    u = urlparse(url)
    return u.path if u.netloc.lower() == host_of(base) else f"{u.scheme}://{u.netloc.lower()}{u.path}"


def place_of(url):
    """Which page this is: /products, and for a site whose pages live behind the # sign, /#/products."""
    u = urlparse(url)
    return (u.path or "/") + ("#" + u.fragment if re.match(r"!?/", u.fragment) else "")


def go(page, url, **kw):
    """Open an address as a fresh page. When only the part after # changes a browser loads nothing, so the page is left first."""
    if "#" in url:
        page.goto("about:blank")
    return page.goto(url, **kw)


def pages_to_open(screens, limit):
    """The explored pages worth opening, each address once (a menu-driven site shows many screens on one address), at most `limit`."""
    todo, seen = [], set()
    for s in screens:
        key = (s.get("path") or "") + (s.get("route") or "")
        if not s.get("error") and s.get("path") and key not in seen:
            seen.add(key)
            todo.append(s)
    return todo[:limit]


def bare_path(path):
    """The path alone, without a host: for rules that look at the words of an address."""
    return re.sub(r"^https?://[^/]+", "", path or "") or "/"


# ------------------------------------------------------------------ addresses that act, not only show
ACTING_ANYWHERE = re.compile(r"log[-_]?out|sign[-_]?out|(?<![a-z])(?:log|sign)[-_]?off(?![a-z])|delete|remove|download|export|stream", re.I)      # also inside a word: /bulkDelete
ACTING_WORDS = frozenset("logoff signoff destroy purge wipe discard revoke deactivate disable unsubscribe reset refresh cancel archive publish approve reject send pay purchase checkout invite impersonate terminate shutdown restart trigger execute".split())


def acts_when_opened(path):
    """True when the words of an address (path and query) say that asking for it may do something: sign out, delete, export, send, pay... Atlas never asks for such an address by itself."""
    text = bare_path(str(path or ""))
    words = re.split(r"[^a-z]+", re.sub(r"([a-z])([A-Z])", r"\1 \2", text).lower())
    return bool(ACTING_ANYWHERE.search(text) or ACTING_WORDS.intersection(words))


# ------------------------------------------------------------------ a redirect must not carry the login away
PLAIN_HEADERS = ("user-agent", "accept", "accept-language", "accept-encoding", "content-type", "content-length", "origin", "referer", "host", "connection")          # every other header may be a login


def same_origin(a, b):
    """The same scheme, host and port. http to https on the same host and the usual ports counts too: the login goes to the same place, better protected."""
    def of(url):
        u = urlparse(url)
        return u.scheme.lower(), (u.hostname or "").lower(), u.port or (443 if u.scheme.lower() == "https" else 80)
    x, y = of(a), of(b)
    return x == y or (x[1] == y[1] and (x[0], x[2], y[0], y[2]) == ("http", 80, "https", 443))


class HomeOnly(urllib.request.HTTPRedirectHandler):
    """A redirect to another origin is not followed when the request carries a cookie, a token or any key (stay=True: never, whatever it carries).
    The caller then sees the 3xx answer itself, and `left_origin` tells it apart: such a reply says nothing about the address that was asked."""
    def __init__(self, stay=False):
        self.stay = stay

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not same_origin(req.full_url, newurl) and (self.stay or any(k.lower() not in PLAIN_HEADERS for k, _ in req.header_items())):
            return None
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def left_origin(status, headers, url):
    """True for a redirect that was not followed because it leads to another origin. headers: a mapping with a "location" (any case)."""
    to = next((v for k, v in (headers or {}).items() if k.lower() == "location"), "")
    return bool(to) and 300 <= (status or 0) < 400 and not same_origin(url, urljoin(url, to))


NOT_TAKEN = "not judged: the address sends the request on to another website, and Atlas does not take the login there"


def open_url(req, timeout, context=None, stay=False):
    """urlopen with the redirect rule above."""
    return urllib.request.build_opener(HomeOnly(stay), *([urllib.request.HTTPSHandler(context=context)] if context else [])).open(req, timeout=timeout)


TOKEN_KEYS = ("access_token", "accessToken", "token", "id_token", "idToken", "jwt", "authToken", "auth_token", "bearer")


def token_in(o, depth=0):
    """The sign-in token inside a login reply, also when it is one or two levels deep ({"data": {"token": ...}})."""
    if not isinstance(o, dict) or depth > 2:
        return ""
    return next((o[k] for k in TOKEN_KEYS if isinstance(o.get(k), str) and o[k]), "") or next((t for v in o.values() if (t := token_in(v, depth + 1))), "")


class Http:
    """One cookie session. call() never raises on HTTP errors; it returns a dict with status, ms, text and json."""

    def __init__(self, base: str, timeout=40):
        self.base, self.timeout = base.rstrip("/"), timeout
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar), HomeOnly())
        self.moves = 0                             # replies that pointed to another origin, so the login was not taken there
        self.headers = {"Accept": "application/json", "User-Agent": "QA-Atlas/1.0 (read-only)"}

    def call(self, method, path, body=None, headers=None):
        data = json.dumps(body).encode() if body is not None else None
        url = full_url(self.base, path)
        own = {k: v for k, v in self.headers.items() if k != "_hosts"}               # "_hosts" = what the browser sent to each other API host: every host gets only its own
        host, main = host_of(url), host_of(self.base)
        if host != main:
            trusted = site_root(host) == site_root(main)                             # the site's own domain may see its own token; a host the tester added gets it only when the browser sent it there
            own = {k: v for k, v in own.items() if k != "Cookie" and (trusted or k != "Authorization")} | (self.headers.get("_hosts") or {}).get(host, {})
            own.setdefault("Origin", self.base)
        h = {**own, **(headers or {}), **({"Content-Type": "application/json"} if data else {})}
        req = urllib.request.Request(url, data=data, method=method, headers=h)
        t0, status, text, ctype, cut, moved = time.time(), 0, "", "", False, False
        retry_after = ""
        try:
            with self.opener.open(req, timeout=self.timeout) as r:
                status, ctype = r.status, r.headers.get("Content-Type", "")
                raw, cut = self._body(r, t0 + (3 if "event-stream" in ctype.lower() else self.timeout))
                text = raw.decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            raw = e.read(READ_MAX + 1)
            status, text, ctype, cut = e.code, raw[:READ_MAX].decode("utf-8", "replace"), e.headers.get("Content-Type", ""), len(raw) > READ_MAX
            retry_after = e.headers.get("Retry-After", "")
            moved = left_origin(e.code, e.headers, e.geturl() or url)
            self.moves += moved
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            status, text = 0, f"connection error: {e}"
        try:
            parsed = json.loads(text)
        except ValueError:
            parsed = None
        return {"status": status, "ms": int((time.time() - t0) * 1000), "text": text, "json": parsed, "ctype": ctype, "truncated": cut, "moved": moved, "retry_after": retry_after}

    @staticmethod
    def _body(r, until):
        """(bytes, was it cut off). A live feed never ends, so reading stops at `until` or at READ_MAX, whichever comes first."""
        raw = b""
        while len(raw) <= READ_MAX:
            part = r.read1(65536)
            if not part:
                return raw, False
            raw += part
            if time.time() > until:
                break
        return raw[:READ_MAX], True

    def login(self, spec, email, password):
        """Replay the login call seen during discovery. Returns (ok, result)."""
        if email == NO_LOGIN:
            return True, {"status": 200, "text": "", "json": None}
        if not spec:
            return False, {"status": 0, "text": "no login call known - run discovery first", "json": None}
        body = {**spec.get("extra", {}), spec["email_key"]: email, spec["password_key"]: password}
        res = self.call(spec.get("method", "POST"), spec["path"], body)
        tok = token_in(res["json"])
        if tok:
            self.headers["Authorization"] = f"Bearer {tok}"
            at = host_of(full_url(self.base, spec["path"]))
            if at != host_of(self.base):                                             # the API that gave the token always gets it back
                self.headers.setdefault("_hosts", {}).setdefault(at, {})["Authorization"] = f"Bearer {tok}"
        return 200 <= res["status"] < 300, res


class JobStopped(RuntimeError):
    """The tester pressed Stop while a job (building, updating, exploring) was working."""


class NeedsTester(RuntimeError):
    """A helper browser reached something only the tester can answer (a name it cannot find, a file, a value, an approval): the main browser runs that test instead."""


class Progress:
    """What a background job reports to the UI: a status line, a live feed of events, and the latest browser screenshot."""

    def __init__(self, job, shot_path=None):
        self.job, self.shot_path = job, shot_path

    def __call__(self, msg):
        if self.job.get("stop"):
            raise JobStopped("Stopped by you")
        self.job["msg"], self.job["beat"] = str(msg), time.time()

    def emit(self, event):
        if self.job.get("stop"):
            raise JobStopped("Stopped by you")
        ev = self.job.setdefault("events", [])
        self.job["beat"] = time.time()
        seq = self.job.get("seq", 0)                                   # the running number of the event; "n" belongs to the event itself (step 3 of 5, item 2 of 29)
        self.job["seq"] = seq + 1
        ev.append({"n": seq, **event, "seq": seq})
        if len(ev) > 3000:
            del ev[:500]

    def shot(self, jpeg_bytes, label=""):
        if self.shot_path:
            self.shot_path.write_bytes(jpeg_bytes)
        self.job["beat"] = time.time()
        self.job["shot"] = {"label": label, "n": self.job.get("shot", {}).get("n", 0) + 1, "at": time.time(), "item": self.job.get("item", "")}


def keep_ids(cases, folder, part):
    """Give every API test the id it had before, however much exploring finds now. A new test gets a number that no test ever had. Kept per project in case_ids.json."""
    if not folder:
        return cases
    f = Path(folder) / "case_ids.json"
    books = load_json(f, {})
    book = books.setdefault(part, {})
    before, taken, seen, fresh = len(book), set(book.values()), {}, []
    for c in cases:
        k = f"{c['check']} {c['endpoint']}" + (f" {c.get('title', '')}" if part == "write" else "")
        seen[k] = seen.get(k, 0) + 1
        k += f" #{seen[k]}" if seen[k] > 1 else ""
        if k in book:
            c["id"] = book[k]
        else:
            fresh.append((k, c))
    for k, c in fresh:
        head, n = c["id"].rsplit("-", 1)
        n = int(n)
        while c["id"] in taken:
            n += 1
            c["id"] = f"{head}-{n:03d}"
        book[k] = c["id"]
        taken.add(c["id"])
    if len(book) != before:
        save_json(f, books)
    return cases
