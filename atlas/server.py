"""QA Atlas server (standard library only). Run:  python atlas/server.py   then open http://127.0.0.1:8910/

All state is in atlas/data/ (git-ignored). Passwords are kept in memory only. Anything that could cost money or create
data (recording a prompt, the AI judge) needs `confirm: true` in the request body.
"""
import base64
import json
import os
import re
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
import atlas as atlas_mod                       # noqa: E402
import covlist, modelcfg                                 # noqa: E402,E401
import core, store                                       # noqa: E402,E401
import compreport, factory, flowview, insights, mapflow  # noqa: E402,E401
import agentrun, agents, aieval, apiagent, apidoc, discover, explain, judge, schedule, studio, testgen, vault   # noqa: E402,E401
from core import DATA, NO_LOGIN, ROOT, SITE, Progress, creds_from_env, host_of, load_json, read_env_file, redact, save_json, slug   # noqa: E402

PORT = int(os.environ.get("ATLAS_PORT") or 8910)
MAX_UPLOAD = 400 * 1024 * 1024                   # drawings and BOQ files can be large
CONN_FILE = DATA / "connections.json"
PASSWORDS, JOBS, LOCK = {}, {}, threading.Lock()
CONN_LOCK = threading.RLock()                    # the project list: read, changed and written by one thread at a time


# ------------------------------------------------------------------ storage
class ProjectListUnreadable(RuntimeError):
    pass


def conns():
    """The projects. Only a missing file means there are none: a file that cannot be read is tried again and then raised, so it is never taken for an empty list and written back."""
    with CONN_LOCK:
        for i in range(5):
            try:
                got = json.loads(CONN_FILE.read_text(encoding="utf-8-sig"))
                if not isinstance(got, list):
                    raise ValueError("it does not hold a list of projects")
                return got
            except FileNotFoundError:
                return []
            except (OSError, ValueError) as exc:
                if i == 4:
                    raise ProjectListUnreadable(f"the project list could not be read, so nothing was changed. Look at {CONN_FILE} ({exc})") from exc
                time.sleep(0.15 * (i + 1))


ORDER_FILE = DATA / "project_order.json"


def ordered(items):
    """The projects in the order the tester chose on the Projects screen. A project not placed yet (a new one) comes after the placed ones."""
    pos = {pid: i for i, pid in enumerate(load_json(ORDER_FILE, []) or [])}
    return sorted(items, key=lambda c: (c["id"] not in pos, pos.get(c["id"], 0)))       # sorted() keeps the old order of the unplaced ones


def conn(cid):
    c = next((c for c in conns() if c["id"] == cid), None)
    if c and c.get("url"):
        SITE[host_of(c["url"])] = {"hosts": set(c.get("api_hosts") or []), "start": c.get("start") or ""}
    return c


def creds(c):
    """Memory first (typed in the UI), then <cred_prefix>_ADMIN_EMAIL/PASSWORD from .env or the environment."""
    if c.get("auth") == "none":                                              # a public site: there is nothing to sign in to
        return NO_LOGIN, NO_LOGIN
    if PASSWORDS.get(c["id"]):
        return c.get("email", ""), PASSWORDS[c["id"]]
    if c.get("cred_prefix"):
        e, p = creds_from_env(c["cred_prefix"])
        if p:
            return e or c.get("email", ""), p
    return saved_login(c) or (c.get("email", ""), "")


def saved_login(c):
    """The main login from the Credentials tab: the one with the project's own email, else the one named Admin / Main / Test login, else the only one. Never a guess between several."""
    folder = DATA / c["id"]
    have = [e for e in vault.listing(c["id"], folder) if e["kind"] == "login" and e["username"] and e["has_secret"]] if folder.is_dir() else []
    mail = (c.get("email") or "").strip().lower()
    hit = [e for e in have if e["username"].strip().lower() == mail] if mail else ([e for e in have if re.search(r"\b(admin|administrator|main|test login)\b", e["label"], re.I)] or have)
    return (hit[0]["username"].strip(), vault.secret_of(c["id"], folder, hit[0]["id"])) if len(hit) == 1 else None


class ProjectDeleted(RuntimeError):
    pass


class BadProjectId(ValueError):
    pass


def cdir(cid):
    if studio.cancelled(cid) or cid in studio.GONE:
        raise ProjectDeleted("this project was deleted while the job was running: the job stops here")      # a deleted project's job must not recreate its folder
    if not core.folder_ok(cid):
        raise BadProjectId("that is not a project id")                                                       # nothing outside the data folder is ever touched
    d = DATA / cid
    d.mkdir(exist_ok=True)
    return d


def public(c):
    d = load_json(cdir(c["id"]) / "discovery.json", None)
    r = load_json(cdir(c["id"]) / "results.json", None)
    e, p = creds(c)
    return {**c, "has_password": bool(p), "discovered": bool(d), "discovered_at": d and d.get("at"),
            "summary": d and d.get("summary"), "last_run": r and {"at": r["at"], "passed": r["passed"], "failed": r["failed"], "skipped": r["skipped"]}}


# ------------------------------------------------------------------ jobs
def start_job(cid, kind, fn):
    with LOCK:
        j = JOBS.get(cid)
        if j and j["state"] == "running":
            return None, "Atlas is already working on this project (a run or a build). Wait until it finishes, or stop it first."
        JOBS[cid] = {"cid": cid, "id": uuid.uuid4().hex[:6], "kind": kind, "state": "running", "msg": "Starting", "started": time.time(), "result": None, "events": []}
    job = JOBS[cid]

    def work():
        studio.JOB_LOCAL.job = job
        try:
            job["result"] = fn(Progress(job, cdir(cid) / "live.jpg"))
            job["state"], job["msg"] = "done", "Finished"
        except Exception as exc:                                                    # noqa: BLE001
            job["state"], job["msg"] = "error", redact(exc, 300)
    threading.Thread(target=work, daemon=True).start()
    return job, None


# ------------------------------------------------------------------ studio glue
def save_conn(c, password=""):
    with CONN_LOCK:
        if studio.cancelled(c.get("id")) or c.get("id") in studio.GONE:
            return                                                             # the project was deleted while this job ran: a late save must not bring it back
        if password:
            PASSWORDS[c["id"]] = password
        save_json(CONN_FILE, [x for x in conns() if x["id"] != c["id"]] + [c])


def drop_conn(cid):
    with CONN_LOCK:
        save_json(CONN_FILE, [x for x in conns() if x["id"] != cid])
    PASSWORDS.pop(cid, None)


def ci_ok(token):
    """CI is off unless ATLAS_CI_TOKEN is set in .env; then the token must match exactly."""
    import hmac
    want = {**read_env_file(), **os.environ}.get("ATLAS_CI_TOKEN", "")
    return bool(want) and len(want) >= 16 and hmac.compare_digest(str(token or ""), want)


def job_stop(cid):
    """Ask the job of this project to stop at its next step. False when no job is running."""
    j = JOBS.get(cid)
    if not (j and j["state"] == "running"):
        return False
    j["stop"] = True
    return True


def _studio_api():
    from types import SimpleNamespace
    return SimpleNamespace(conn=conn, creds=creds, cdir=cdir, start_job=start_job, do_discover=do_discover, usage_paths=usage_paths,
                           resolve_inputs=resolve_inputs, save_conn=save_conn, drop_conn=drop_conn,
                           job_state=lambda cid: (JOBS.get(cid) or {}).get("state"), job_stop=job_stop, job_info=JOBS.get)


def move_to_real_address(c):
    """shop.com that forwards to www.shop.com (or http to https) IS www.shop.com: without this every link of the site would look like a link to another site."""
    import urllib.request
    try:
        req = urllib.request.Request(c["url"], headers={"User-Agent": "Mozilla/5.0 (QA-Atlas)", "Accept": "text/html"})
        with urllib.request.urlopen(req, timeout=20) as r:
            to = urlparse(r.geturl())
    except (OSError, ValueError):
        return
    was = urlparse(c["url"])
    if was.path.strip("/"):                                                   # a site that lives under /app: links already carry the /app, so the address is the host and /app is where it starts
        c["start"], c["url"] = was.path.rstrip("/") + (f"?{was.query}" if was.query else ""), f"{was.scheme}://{was.netloc}"
        was = urlparse(c["url"])
        save_conn(c)
    bare = lambda h: h.lower().removeprefix("www.")                          # noqa: E731
    if (to.scheme, to.netloc) != (was.scheme, was.netloc) and bare(to.netloc) == bare(was.netloc) and not (was.scheme == "https" and to.scheme == "http"):
        old, c["url"] = c["url"], f"{to.scheme}://{to.netloc}{was.path}".rstrip("/")
        for e in c.get("envs") or []:
            if e.get("url") == old:
                e["url"] = c["url"]
        save_conn(c)


def keep_old_ids(cid):
    """Before a new map replaces the old one, note the id of every API test the old one gave."""
    old = load_json(cdir(cid) / "discovery.json", None)
    if not old:
        return
    tabs = tabs_of(cid, old)
    testgen.make_cases(tabs, public=old.get("public"), keep=cdir(cid))
    every = [e for t in tabs for f in t["features"] for e in f["endpoints"] if apiagent.testable(e) == ""]
    docs = [apidoc.as_write_endpoint(e) for i in studio.state(cid)["suite"] for e in i.get("doc_endpoints", [])]
    apiagent.make_cases(every + docs, keep=cdir(cid))


def do_discover(c, show=False, deep=False):
    def fn(progress):
        email, pw = creds(c)
        if not email or not pw:
            raise RuntimeError("no login for this connection - add an email and password (or a .env prefix)")
        move_to_real_address(c)
        conn(c["id"])                                                         # the site's own settings (its API hosts, its start page) are read again for the address it has now
        base = c["url"].rstrip("/")
        progress("Looking for an OpenAPI file")
        url, spec = discover.find_openapi(base)
        api_eps = discover.from_openapi(spec, url, base) if spec else []
        b = discover.browse(base, email, pw, max_pages=max(c.get("max_pages") or 0, 100) if deep else c.get("max_pages", 30), progress=progress, headless=not show, deep=deep)
        if not b["signed_in"]:
            raise RuntimeError("the site did not open, or it asks every visitor to sign in: open it yourself to see which" if email == NO_LOGIN else "the login form did not accept this email and password")
        for root in sorted({"/".join(e["path"].split("/")[:3]) for e in b["endpoints"] if e["path"].startswith("http")})[:3]:         # the API lives on another host: it may publish its own list there
            progress(f"Looking for an OpenAPI file on {root}")
            url2, spec2 = discover.find_openapi(root)
            if spec2:
                url = url or url2
                api_eps += discover.from_openapi(spec2, url2, base)
        eps = discover.merge(api_eps, b["endpoints"])
        if b["public_area"]:
            for e in eps:
                if "browser" not in e["sources"]:
                    e.setdefault("visitor", "unseen")
        tabs = atlas_mod.build(eps, b["screens"], load_json(cdir(c["id"]) / "overrides.json", {}))
        keep_old_ids(c["id"])
        d = {"at": int(time.time()), "openapi_url": url, "endpoints": eps, "screens": b["screens"], "left_pages": b["left_pages"], "login": b["login"], "public": email == NO_LOGIN, "public_area": b["public_area"], "other_hosts": b["other_hosts"],
             "summary": atlas_mod.summary(tabs, eps)}
        save_json(cdir(c["id"]) / "discovery.json", d)
        return d["summary"]
    return fn


def do_tests(c, ids):
    def fn(progress):
        d = load_json(cdir(c["id"]) / "discovery.json", None)
        if not d:
            raise RuntimeError("run discovery first")
        email, pw = creds(c)
        tabs = tabs_of(c["id"], d)
        cases = testgen.make_cases(tabs, public=d.get("public"), keep=cdir(c["id"]))
        if ids:
            cases = [x for x in cases if x["id"] in set(ids)]
        shapes = {e["key"]: e["shape"] for t in tabs for f in t["features"] for e in f["endpoints"] if e.get("shape")}
        res = testgen.run_cases(c["url"], d["login"], email, pw, cases, shapes, progress)
        out = {"at": int(time.time()), "results": res, "passed": sum(r["status"] == "passed" for r in res),
               "failed": sum(r["status"] == "failed" for r in res), "skipped": sum(r["status"] == "skipped" for r in res)}
        save_json(cdir(c["id"]) / "results.json", out)
        return {k: out[k] for k in ("passed", "failed", "skipped")}
    return fn


def usage_paths(d):
    """The product's own usage / cost / token numbers: safe GET endpoints with such a word in the path and no id."""
    out = []
    for e in d.get("endpoints", []):
        if e["method"] == "GET" and re.search(r"usage|cost|billing|spend|credit|token", e["path"], re.I) and "{id}" not in e["path"]:
            out.append((e.get("sample_path") or e["path"]).split("?")[0] if "?" not in (e.get("sample_path") or "") else e["sample_path"])
    return list(dict.fromkeys(out))[:6]


def resolve_inputs(c, plan_inputs, given):
    """Turn the plan + the tester's choices into concrete inputs. Auto files are made now; a file marked ASK must have been uploaded."""
    out = []
    folder = cdir(c["id"]) / "auto" / uuid.uuid4().hex[:6]
    for i in plan_inputs:
        g = given.get(i["name"]) or {}
        it = {k: v for k, v in i.items() if k != "hint"}
        if i["kind"] == "file":
            if g.get("file") or g.get("files"):
                paths = []
                for nm in (g.get("files") or [g.get("file")]):
                    path = cdir(c["id"]) / "uploads" / re.sub(r"[^A-Za-z0-9._-]", "_", nm)
                    if not path.exists():
                        raise ValueError(f"the uploaded file for '{i['label']}' is missing - upload it again")
                    paths.append(str(path))
                it["paths"], it["mime"], it["own"] = paths, "application/octet-stream", True        # the tester's own file: never compared with Atlas's sample
            elif i["mode"] == "auto" or g.get("mode") == "auto":
                if not i.get("format"):
                    raise ValueError(f"'{i['label']}' needs a real file ({i.get('accept') or 'type unknown'}): Atlas cannot make this type")
                name, data, mime = agents.sample_file(i["format"], i["label"])
                folder.mkdir(parents=True, exist_ok=True)
                (folder / name).write_bytes(data)
                it["paths"], it["mime"] = [str(folder / name)], mime
            else:
                raise ValueError(f"'{i['label']}' needs your file: upload one or choose the auto sample")
        elif i["kind"] in ("text", "number", "choice") and g.get("value") not in (None, ""):
            it["value"] = g["value"]
        out.append(it)
    return out


def learn(c, bt, entry):
    """Add the data-changing calls a run was seen making to the atlas (sources: run), so the API list grows from real use."""
    f = cdir(c["id"]) / "discovery.json"
    d = load_json(f, None)
    if not d:
        return
    have = {(e["method"], e["path"]) for e in d["endpoints"]}
    for r in bt["runs"]:
        for call in r["calls"]:
            if call["method"] != "GET" and (call["method"], call["norm"]) not in have and call["norm"] != (d.get("login") or {}).get("path"):
                have.add((call["method"], call["norm"]))
                d["endpoints"].append({"method": call["method"], "path": call["norm"], "sources": ["run"], "screens": [entry["tab"]], "statuses": [call["status"]],
                                       "sample_path": None, "shape": None, "params": [], "tag": None, "summary": "seen while running an agent", "has_body": True,
                                       "multipart": call.get("multipart", False), "stream": call.get("stream", False),
                                       "body": {"types": ["multipart/form-data"] if call.get("multipart") else ["application/json"], "fields": []}})
    save_json(f, d)


def cards(c):
    r = load_json(cdir(c["id"]) / "results.json", None)
    if not r:
        return None
    for x in r["results"]:
        if x["status"] == "failed":
            x["explain"] = explain.explain(x, base=c["url"].rstrip("/"))
    return r


# ------------------------------------------------------------------ http
class H(BaseHTTPRequestHandler):
    _answered = False

    def log_message(self, *a):
        pass

    def end_headers(self):
        self._answered = True
        self.send_header("X-Frame-Options", "DENY")                      # no other page may show Atlas inside a frame and have the tester click in it
        self.send_header("Content-Security-Policy", "frame-ancestors 'none'")
        super().end_headers()

    def answer(self, handle):
        """Run one request. Whatever is wrong with it, the page gets a reply: a connection that is just closed tells nobody anything."""
        self._answered = False
        try:
            return handle()
        except (ConnectionError, TimeoutError):
            self.close_connection = True
        except Exception as exc:                                                 # noqa: BLE001
            first = redact((str(exc).splitlines() or [type(exc).__name__])[0], 200)
            code, why = ((404, "this project was deleted") if isinstance(exc, ProjectDeleted) else
                         (400, f"the request is not understood: {first}") if isinstance(exc, (ValueError, KeyError)) else (500, first))
            if code != 404:
                core.log_problem("server.request", f"{self.command} {urlparse(self.path).path}", exc)
            self.close_connection = True
            if not self._answered:
                self.send(code, {"error": why})

    def send(self, code, obj, ctype="application/json"):
        body = obj if isinstance(obj, bytes) else core.whole_text(json.dumps(obj, ensure_ascii=False)).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype + ("; charset=utf-8" if ctype != "application/json" else ""))
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n < 0:
            raise ValueError("Content-Length is not a length")
        try:
            got = json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            return {}
        if not isinstance(got, dict):
            raise ValueError("a JSON object is expected")
        return got

    def refused(self):
        """Only Atlas's own page (and tools on this computer) may talk to Atlas.

        - The Host must be this computer (stops “DNS rebinding”: a web site that renames itself to 127.0.0.1).
        - A browser request sent by ANOTHER web site is refused (stops a page you happen to have open from starting runs or
          reading saved passwords). Browsers mark such requests with Origin / Sec-Fetch-Site; curl, ci.py and tests send neither.
        - Opening the Atlas page from a link elsewhere is still fine (a plain navigation, not an /api call)."""
        port = self.server.server_address[1]
        hosts = {f"127.0.0.1:{port}", f"localhost:{port}", f"[::1]:{port}"} | {h.strip() for h in os.environ.get("ATLAS_ALLOWED_HOSTS", "").split(",") if h.strip()}
        host = (self.headers.get("Host") or "").strip().lower()
        if host not in hosts:
            return self.send(403, {"error": "Atlas only answers on this computer (open it at http://127.0.0.1:%d/)" % port}) or True
        origin = (self.headers.get("Origin") or "").strip().lower()
        site = (self.headers.get("Sec-Fetch-Site") or "").strip().lower()
        is_api = urlparse(self.path).path.startswith("/api/")
        if origin and origin not in {"http://" + h for h in hosts}:            # "null" (sandboxed frames, files) is refused too
            return self.send(403, {"error": "refused: the request came from another web site"}) or True
        if is_api and site == "cross-site":
            return self.send(403, {"error": "refused: the request came from another web site"}) or True
        return False

    def do_GET(self):
        return self.answer(self.get)

    def do_POST(self):
        return self.answer(self.post)

    def get(self):
        if self.refused():
            return None
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        p = u.path
        if p.startswith("/ui/") and re.fullmatch(r"/ui/[a-z0-9_-]+\.(js|css)", p):
            f = ROOT / "ui" / p[4:]
            return self.send(200, f.read_bytes(), "text/javascript; charset=utf-8" if p.endswith(".js") else "text/css") if f.exists() else self.send(404, {"error": "not found"})
        if p in ("/", "/index.html"):
            return self.send(200, (ROOT / "ui" / "index.html").read_bytes(), "text/html")
        return self.route(p, q, GET, GET_ANY, GET_PROJECT)

    def discard_body(self, n, most=8 * 1048576):
        """Read and drop a body that is refused. Windows resets a connection that is closed with unread data, and the refusal would
        never reach the page. A body much bigger than `most` is left unread (the connection is closed instead)."""
        left = n if n <= most else 0
        while left > 0:
            got = self.rfile.read(min(left, 1 << 20))
            if not got:
                break
            left -= len(got)

    def upload_raw(self, q):
        """A file sent as it is (not base64 inside JSON): drawings are big. Written to disk in pieces, so memory stays small. Limit 400 MB."""
        c = conn(q.get("id", ""))
        n = int(self.headers.get("Content-Length") or 0)
        if not c:
            self.discard_body(n)
            return self.send(404, {"error": "project not found"})
        if n <= 0:
            return self.send(400, {"error": "the file is empty"})
        if n > MAX_UPLOAD:
            self.close_connection = True
            self.discard_body(n)
            return self.send(413, {"error": f"the file is {n / 1048576:.0f} MB; the limit is {MAX_UPLOAD // 1048576} MB"})
        name = core.safe_file(q.get("name"))
        folder = cdir(c["id"]) / "uploads"
        folder.mkdir(exist_ok=True)
        left = n
        with open(folder / name, "wb") as f:
            while left > 0:
                chunk = self.rfile.read(min(1 << 20, left))
                if not chunk:
                    break
                f.write(chunk)
                left -= len(chunk)
        if left:
            (folder / name).unlink(missing_ok=True)
            return self.send(400, {"error": "the upload was cut off before it finished: try again"})
        return self.send(200, {"file": name, "bytes": n})

    def post(self):
        if self.refused():
            return None
        u = urlparse(self.path)
        if u.path == "/api/upload-raw":
            return self.upload_raw({k: v[0] for k, v in parse_qs(u.query).items()})
        return self.route(u.path, self.body(), POST, POST_ANY, POST_PROJECT)

    def route(self, p, args, plain, any_, project):
        """Find the function for the address p: an exact address, then an address pattern, then an address that needs a project (args["id"])."""
        fn = plain.get(p) or next((f for test, f in any_ if test(p)), None)
        if fn:
            return fn(self, args, p)
        fn = project.get(p)
        if not fn:
            return self.send(404, {"error": "not found"})
        c = conn(args.get("id", ""))
        return fn(self, args, p, c) if c else self.send(404, {"error": "connection not found"})


def backup_loop(every=6 * 3600):
    """One copy of every project's database per day in data/_backups/<date>/, the last 14 days kept."""
    while True:
        try:
            store.backup_all(DATA)
        except Exception as exc:                                                 # noqa: BLE001
            core.log_problem("server.backup_loop", "making the daily backup", exc)
        time.sleep(every)


def _log_to_file():
    """When the server runs in the background (no window), its messages and any crash go to data/_logs/server.log,
    so a server that stopped can be explained afterwards. Kept under 5 MB (the older half is moved to server.log.1)."""
    try:
        if sys.stdout is not None and sys.stdout.isatty():
            return
        log = DATA / "_logs" / "server.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        if log.exists() and log.stat().st_size > 5_000_000:
            log.replace(log.with_suffix(".log.1"))
        f = open(log, "a", encoding="utf-8", buffering=1)
        f.write(f"\n--- server started {time.strftime('%Y-%m-%d %H:%M:%S')} (process {os.getpid()})\n")
        sys.stdout = sys.stderr = f
    except Exception:                                                          # noqa: BLE001
        pass



def tabs_of(cid, d):
    """The site's areas (tabs) with their API features, with the tester's own moves applied (the same as studio.tabs_of, without needing the studio)."""
    return atlas_mod.build(d["endpoints"], d["screens"], load_json(cdir(cid) / "overrides.json", {}))


# ------------------------------------------------------------------ the API, one function per address
# GET functions get (h = the request, q = the query values, p = the address); POST functions get the JSON body as b.
# Functions that need a project also get c, the project's connection (the request is refused with 404 when there is none).


def get_model_config(h, q, p):
    return h.send(200, modelcfg.public())


def get_health(h, q, p):
    return h.send(200, {"ok": True, "judge_available": judge.available()})


def each_project(projects, make, empty):
    """make(c) for every project. One that cannot be read is listed with `empty` and the reason, so it never hides the others (and can still be deleted)."""
    out = []
    for c in projects:
        try:
            out.append(make(c))
        except Exception as exc:                                                 # noqa: BLE001
            core.log_problem("server.each_project", f"reading the project “{c.get('name')}”", exc, c.get("id"))
            out.append({**c, **empty, "broken": redact(exc, 200)})
    return out


def get_connections(h, q, p):
    return h.send(200, each_project(conns(), public, {"has_password": False, "discovered": False, "discovered_at": None, "summary": None, "last_run": None}))


def get_studio_chat(h, q, p):
    if not q.get("id"):
        return h.send(400, {"error": "id is required"})
    if not known(q["id"]):                                                      # a poll still on its way when the project was deleted
        return h.send(404, {"error": "project not found"})
    held = [int(x) for x in str(q.get("open") or "").split(",") if x.isdigit()][:200]
    return h.send(200, studio.view(q["id"], int(q.get("since") or 0), held))


def get_studio_projects(h, q, p):
    nothing = {"docs": 0, "items": 0, "last_run": None, "cases": 0, "bugs_open": 0, "score": None, "env": "Main", "apis": 0, "pages": 0, "auto_approve": False}
    return h.send(200, each_project(ordered(conns()), studio.project_card, nothing))


def post_studio_projects_order(h, b, p):
    """The tester puts the projects in the order they want to see them."""
    known = [c["id"] for c in conns()]
    ids = [str(x) for x in b.get("ids") or [] if str(x) in known]
    if not ids or len(set(ids)) != len(ids):
        return h.send(400, {"error": "send every project once, in the new order"})
    save_json(ORDER_FILE, ids + [x for x in known if x not in ids])
    return h.send(200, {"ok": True, "order": load_json(ORDER_FILE, [])})


def get_studio_insights(h, q, p):
    cid = q.get("id", "")
    if not conn(cid):
        return h.send(404, {"error": "project not found"})
    return h.send(200, insights.project(studio.store.runs(cdir(cid)), studio.bugs_of(cid), tuple(set(studio.DONE_STATES) | {"invalid"}), studio.reviews(cid),
                                          {i["id"]: i.get("type") for i in studio.state(cid)["suite"]}))


def post_studio_review(h, b, p):
    """A person says whether Atlas was right about one result of a run (the human check in Insights)."""
    if not conn(b.get("id", "")):
        return h.send(404, {"error": "project not found"})
    saved, err = studio.review_set(b["id"], str(b.get("run", "")), str(b.get("item", "")), str(b.get("verdict", "")), str(b.get("note", "")), str(b.get("by") or "tester"))
    return h.send(409 if err else 200, {"error": err} if err else saved)


def get_factory(h, q, p):
    return h.send(200, factory.overview(ordered(conns())))


def post_factory_queue(h, b, p):
    try:
        if b.get("clear"):
            return h.send(200, {"queue": factory.clear_finished()})
        return h.send(200, {"queue": factory.enqueue([str(x) for x in b.get("ids") or []], str(b.get("action", "")), conn)})
    except ValueError as exc:
        return h.send(400, {"error": str(exc)})


def get_studio_suite(h, q, p):
    if not conn(q.get("id", "")):
        return h.send(404, {"error": "project not found"})
    return h.send(200, studio.suite_view(q["id"]))


def get_studio_cases(h, q, p):
    if not conn(q.get("id", "")):
        return h.send(404, {"error": "project not found"})
    return h.send(200, studio.structured(q["id"], with_api=q.get("api", "1") != "0"))


def get_studio_export_csv(h, q, p):
    if not conn(q.get("id", "")):
        return h.send(404, {"error": "project not found"})
    return h.send(200, studio.export_csv(q["id"]).encode("utf-8"), "text/csv")


def get_studio_report_html(h, q, p):
    if not conn(q.get("id", "")):
        return h.send(404, {"error": "project not found"})
    html = studio.report_html(q["id"], q.get("run"))
    if p.endswith(".html"):
        return h.send(200, html.encode("utf-8"), "text/html; charset=utf-8")
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw_:
        br = pw_.chromium.launch()
        pg = br.new_page()
        pg.set_content(html)
        pdf = pg.pdf(format="A4", print_background=True, margin={"top": "14mm", "bottom": "14mm", "left": "10mm", "right": "10mm"})
        br.close()
    return h.send(200, pdf, "application/pdf")


def get_studio_ai(h, q, p):
    if not conn(q.get("id", "")):
        return h.send(404, {"error": "project not found"})
    return h.send(200, studio.ai_view(q["id"]))


def get_studio_ai_run(h, q, p):
    if not conn(q.get("id", "")):
        return h.send(404, {"error": "project not found"})
    r = studio.ai_run_get(q["id"], q.get("run", ""))
    return h.send(200, r) if r else h.send(404, {"error": "run not found"})


def get_studio_traces(h, q, p):
    if not conn(q.get("id", "")):
        return h.send(404, {"error": "project not found"})
    return h.send(200, flowview.traces(q["id"]))


def get_studio_trace(h, q, p):
    if not conn(q.get("id", "")):
        return h.send(404, {"error": "project not found"})
    tr = flowview.one(q["id"], q.get("trace", ""))
    return h.send(200, tr) if tr else h.send(404, {"error": "agent flow not found"})


def get_studio_trace_compare(h, q, p):
    if not conn(q.get("id", "")):
        return h.send(404, {"error": "project not found"})
    r = flowview.compare(q["id"], q.get("a", ""), q.get("b", ""))
    return h.send(200, r) if r else h.send(404, {"error": "one of the two runs was not found"})


def get_studio_understanding(h, q, p):
    if not conn(q.get("id", "")):
        return h.send(404, {"error": "project not found"})
    return h.send(200, mapflow.view(q["id"]))


def get_studio_ai_report(h, q, p):
    if not conn(q.get("id", "")):
        return h.send(404, {"error": "project not found"})
    r = studio.ai_run_get(q["id"], q.get("run", ""))
    return h.send(200, studio.ai_report(q["id"], r)) if r else h.send(404, {"error": "run not found"})


def get_studio_ai_golden_xlsx(h, q, p):
    c = conn(q.get("id", ""))
    if not c:
        return h.send(404, {"error": "project not found"})
    import evalreport
    xl = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    if p.endswith("golden.xlsx"):
        gold = aieval.golden_load(cdir(q["id"]))
        last = next((studio.ai_run_get(q["id"], r["id"]) for r in studio.ai_runs(q["id"]) if r["kind"] == "golden"), None)
        meta = aieval.golden_version(cdir(q["id"]), gold, save=False)
        return h.send(200, evalreport.golden_xlsx(c.get("name", q["id"]), gold, meta, last), xl)
    r = studio.ai_run_get(q["id"], q.get("run", ""))
    return h.send(200, evalreport.report_xlsx(c.get("name", q["id"]), r, studio.ai_report(q["id"], r)), xl) if r else h.send(404, {"error": "run not found"})


def get_studio_ai_compare(h, q, p):
    if not conn(q.get("id", "")):
        return h.send(404, {"error": "project not found"})
    ra, rb = studio.ai_run_get(q["id"], q.get("a", "")), studio.ai_run_get(q["id"], q.get("b", ""))
    return h.send(200, aieval.compare_runs(ra, rb)) if ra and rb else h.send(404, {"error": "run not found"})


def get_studio_manual_session_summary(h, q, p):
    if not conn(q.get("id", "")):
        return h.send(404, {"error": "project not found"})
    try:
        return h.send(200, studio.session_summary(q["id"], q.get("session", "")))
    except ValueError as e:
        return h.send(404, {"error": str(e)})


def get_studio_readiness(h, q, p):
    if not conn(q.get("id", "")):
        return h.send(404, {"error": "project not found"})
    return h.send(200, studio.release_readiness(q["id"]))


def get_studio_rtm(h, q, p):
    if not conn(q.get("id", "")):
        return h.send(404, {"error": "project not found"})
    return h.send(200, studio.rtm_csv(q["id"]).encode("utf-8"), "text/csv") if p.endswith(".csv") else h.send(200, studio.rtm(q["id"]))


def get_studio_manual(h, q, p):
    if not conn(q.get("id", "")):
        return h.send(404, {"error": "project not found"})
    return h.send(200, studio.manual_view(q["id"], q.get("api") == "1"))


def get_studio_bug_retest_status(h, q, p):
    if not conn(q.get("id", "")):
        return h.send(404, {"error": "project not found"})
    try:
        return h.send(200, studio.retest_status(q["id"], q.get("bug", "")))
    except ValueError as exc:
        return h.send(404, {"error": str(exc)})


def get_studio_write_setting(h, q, p):
    if not conn(q.get("id", "")):
        return h.send(404, {"error": "project not found"})
    return h.send(200, studio.write_setting(q["id"]))


def get_studio_schedule(h, q, p):
    if not conn(q.get("id", "")):
        return h.send(404, {"error": "project not found"})
    sch = schedule.read(cdir(q["id"]))
    return h.send(200, {**sch, "next": schedule.next_run(sch), "warnings": studio.schedule_warnings(q["id"]) if sch.get("enabled") else []})


def get_studio_ci_status(h, q, p):
    if not ci_ok(q.get("token", "")) or not conn(q.get("id", "")):
        return h.send(403, {"error": "wrong token, or CI is not switched on (set ATLAS_CI_TOKEN in .env)"})
    return h.send(200, studio.ci_status(q["id"]))


def get_studio_quality(h, q, p):
    if not conn(q.get("id", "")):
        return h.send(404, {"error": "project not found"})
    return h.send(200, studio.quality(q["id"]))


def get_studio_testdata(h, q, p):
    if not conn(q.get("id", "")):
        return h.send(404, {"error": "project not found"})
    return h.send(200, studio.td_of(q["id"]))


def get_studio_code(h, q, p):
    if not conn(q.get("id", "")):
        return h.send(404, {"error": "project not found"})
    try:
        if p.endswith(".py"):
            data = studio.code_file(q["id"]).encode("utf-8")
            h.send_response(200)
            h.send_header("Content-Type", "text/x-python; charset=utf-8")
            h.send_header("Content-Disposition", f'attachment; filename="test_{slug(q["id"])}_atlas.py"')
            h.send_header("Content-Length", str(len(data)))
            h.end_headers()
            h.wfile.write(data)
            return
        return h.send(200, studio.code_for(q["id"], q.get("item", "")))
    except ValueError as e:
        return h.send(404, {"error": str(e)})


def get_studio_playbook_run(h, q, p):
    html = studio.studio_ext.run_page(q["id"], q.get("run", "")) if conn(q.get("id", "")) else None
    return h.send(200, html.encode(), "text/html") if html else h.send(404, {"error": "run not found"})


def get_studio_vault(h, q, p):
    if not conn(q.get("id", "")):
        return h.send(404, {"error": "project not found"})
    return h.send(200, {"items": studio.vault_list(q["id"])})


def get_studio_testdata_generate(h, q, p):
    if not conn(q.get("id", "")):
        return h.send(404, {"error": "project not found"})
    return h.send(200, studio.td_generate(q["id"], q.get("n", 10)))


def get_studio_testdata_records_csv(h, q, p):
    if not conn(q.get("id", "")):
        return h.send(404, {"error": "project not found"})
    return h.send(200, studio.td_records_csv(q["id"], int(q.get("form", 0)), q.get("n", 10)).encode("utf-8"), "text/csv")


def get_studio_testdata_csv(h, q, p):
    if not conn(q.get("id", "")):
        return h.send(404, {"error": "project not found"})
    return h.send(200, studio.td_csv(q["id"]).encode("utf-8"), "text/csv")


def get_studio_env(h, q, p):
    if not conn(q.get("id", "")):
        return h.send(404, {"error": "project not found"})
    return h.send(200, studio.env_view(q["id"]))


def get_studio_map(h, q, p):
    if not conn(q.get("id", "")):
        return h.send(404, {"error": "project not found"})
    return h.send(200, studio.app_map(q["id"]))


def get_studio_audit(h, q, p):
    if not conn(q.get("id", "")):
        return h.send(404, {"error": "project not found"})
    return h.send(200, studio.audit_of(q["id"]))


def get_studio_coverage(h, q, p):
    if not conn(q.get("id", "")):
        return h.send(404, {"error": "project not found"})
    cov = studio.coverage_of(q["id"])
    if p.endswith(".csv"):
        return h.send(200, covlist.as_csv(cov).encode("utf-8-sig"), "text/csv")
    return h.send(200, cov)


def get_studio_gaps(h, q, p):
    if not conn(q.get("id", "")):
        return h.send(404, {"error": "project not found"})
    return h.send(200, studio.gap_report_of(q["id"]) or {})


def get_studio_bugs(h, q, p):
    if not conn(q.get("id", "")):
        return h.send(404, {"error": "project not found"})
    return h.send(200, studio.bugs_view(q["id"]))


def get_studio_bugs_csv(h, q, p):
    if not conn(q.get("id", "")):
        return h.send(404, {"error": "project not found"})
    return h.send(200, studio.bugs_csv(q["id"]).encode("utf-8"), "text/csv")


def get_studio_bugs_jira_csv(h, q, p):
    if not conn(q.get("id", "")):
        return h.send(404, {"error": "project not found"})
    return h.send(200, studio.bugs_jira_csv(q["id"]).encode("utf-8"), "text/csv")


def get_studio_compliance(h, q, p):
    c = conn(q.get("id", ""))
    if not c:
        return h.send(404, {"error": "project not found"})
    rep = compreport.build(q["id"], studio)
    if p.endswith(".xlsx"):
        return h.send(200, compreport.xlsx(c.get("name", q["id"]), rep), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    return h.send(200, rep)


def get_studio_export_xlsx(h, q, p):
    if not conn(q.get("id", "")):
        return h.send(404, {"error": "project not found"})
    return h.send(200, studio.export_xlsx(q["id"]), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


def known(cid):
    """A project that exists (or the chat with none selected). Asking about any other id must not create a folder for it."""
    return cid == studio.HOME or bool(cid and conn(cid))


def get_studio_evidence(h, q, p):
    if not known(q.get("id", "")):
        return h.send(404, {"error": "project not found"})
    f = cdir(q["id"]) / "evidence" / re.sub(r"[^A-Za-z0-9._-]", "", q.get("file", ""))
    return h.send(200, f.read_bytes(), "image/png" if f.suffix == ".png" else "image/jpeg") if f.is_file() else h.send(404, {"error": "no screenshot"})


def get_studio_ailog(h, q, p):
    if not known(q.get("id", "")):
        return h.send(404, {"error": "project not found"})
    return h.send(200, studio.ai_log(q["id"]))


def get_studio_runs(h, q, p):
    if not conn(q.get("id", "")):
        return h.send(404, {"error": "project not found"})
    return h.send(200, store.runs(cdir(q["id"]), newest_first=True))


def get_problems(h, q, p):
    return h.send(200, core.problems(int(q.get("limit") or 200), q.get("id") or None))


def get_job(h, q, p):
    j = JOBS.get(q.get("id", ""))
    if not j:
        return h.send(200, {"state": "idle"})
    since = int(q.get("since") or 0)
    ev = j.get("events", [])
    first = ev[0].get("seq", 0) if ev else 0
    return h.send(200, {**{k: v for k, v in j.items() if k not in ("events", "seq")}, "events": [e for e in ev if e.get("seq", 0) >= since], "total": (ev[-1].get("seq", 0) + 1) if ev else 0, "first": first})


def get_live_jpg(h, q, p):
    if not known(q.get("id", "")):
        return h.send(404, {"error": "project not found"})
    f = cdir(q["id"]) / "live.jpg"
    return h.send(200, f.read_bytes(), "image/jpeg") if f.exists() else h.send(404, {"error": "no picture yet"})


def get_batch(h, q, p):
    bt = agentrun.load_batch(q.get("bid", ""))
    if not bt:
        return h.send(404, {"error": "batch not found"})
    for r in bt["runs"]:
        r["cards"] = [explain.explain(f, base=(conn(bt["conn"]) or {"url": ""})["url"]) for f in r["findings"]]
    return h.send(200, bt)


def get_batch_shot(h, q, p):
    f = agentrun.BATCHES / re.sub("[^a-z0-9]", "", q.get("bid", "")) / f"{int(q.get('n') or 0)}.jpg"
    return h.send(200, f.read_bytes(), "image/jpeg") if f.exists() else h.send(404, {"error": "no picture"})


def get_atlas(h, q, p, c):
    d = load_json(cdir(c["id"]) / "discovery.json", None)
    if not d:
        return h.send(200, {"discovered": False})
    tabs = tabs_of(c["id"], d)
    return h.send(200, {"discovered": True, "at": d["at"], "openapi_url": d["openapi_url"], "login_known": bool(d["login"]),
                           "summary": atlas_mod.summary(tabs, d["endpoints"]), "tabs": tabs, "screens": d["screens"]})


def get_tests(h, q, p, c):
    d = load_json(cdir(c["id"]) / "discovery.json", None)
    if not d:
        return h.send(200, {"discovered": False, "cases": []})
    tabs = tabs_of(c["id"], d)
    return h.send(200, {"discovered": True, "cases": testgen.make_cases(tabs, public=d.get("public"), keep=cdir(c["id"])), "checks": testgen.CHECKS})


def get_results(h, q, p, c):
    return h.send(200, cards(c) or {"results": []})


def get_agents(h, q, p, c):
    d = load_json(cdir(c["id"]) / "discovery.json", None)
    if not d:
        return h.send(200, {"discovered": False, "entries": []})
    return h.send(200, {"discovered": True, "entries": agents.detect(d["screens"], d["endpoints"]), "usage_paths": usage_paths(d),
                           "deep": any("deep" in s_ for s_ in d["screens"]), "has_surfaces": any("surfaces" in s_ for s_ in d["screens"])})


def get_agents_plan(h, q, p, c):
    d = load_json(cdir(c["id"]) / "discovery.json", {"screens": [], "endpoints": []})
    e = next((x for x in agents.detect(d["screens"], d["endpoints"]) if x["id"] == q.get("entry")), None)
    return h.send(200, {"entry": e, **agents.plan(e)}) if e else h.send(404, {"error": "entry point not found - explore again"})


def get_batches(h, q, p, c):
    return h.send(200, agentrun.list_batches(c["id"]))


def post_studio_testdata(h, b, p):
    if not conn(b.get("id", "")):
        return h.send(404, {"error": "project not found"})
    try:
        return h.send(200, {"values": studio.td_save(b["id"], b.get("values") or [])})
    except ValueError as e:
        return h.send(400, {"error": str(e)})


def post_studio_vault(h, b, p):
    if not conn(b.get("id", "")):
        return h.send(404, {"error": "project not found"})
    try:
        if p.endswith("/delete"):
            return h.send(200, studio.vault_delete(b["id"], b.get("item", "")))
        if p.endswith("/reveal"):
            return h.send(200, studio.vault_reveal(b["id"], b.get("item", "")))
        return h.send(200, studio.vault_save(b["id"], b.get("entry") or {}))
    except ValueError as e:
        return h.send(400, {"error": str(e)})


def post_studio_env(h, b, p):
    if not conn(b.get("id", "")):
        return h.send(404, {"error": "project not found"})
    try:
        return h.send(200, studio.env_change(b["id"], b.get("action", ""), b.get("name", ""), b.get("url", "")))
    except ValueError as e:
        return h.send(400, {"error": str(e)})


def post_studio_send(h, b, p):
    if b.get("id") != studio.HOME and not conn(b.get("id", "")):
        return h.send(404, {"error": "project not found"})
    return h.send(200, studio.handle(b["id"], b.get("event") or {}))


def post_connections(h, b, p):
    name, url = (b.get("name") or "").strip(), (b.get("url") or "").strip()
    if not name or not url.startswith(("http://", "https://")):
        return h.send(400, {"error": "a name and a full address (https://...) are needed"})
    with CONN_LOCK:
        cid = b.get("id") or slug(name)
        was = conn(cid)
        if not was:                                    # a new project: its id must be a folder of its own
            taken = {str(x["id"]).lower() for x in conns()}
            bad = lambda i: core.reserved_id(i) or i in studio.GONE or i.lower() in taken          # noqa: E731
            if b.get("id"):
                if not isinstance(cid, str) or bad(cid):
                    return h.send(400, {"error": "that project id cannot be used"})
            elif bad(cid):
                cid = f"{cid}-project"
                while bad(cid):
                    cid = f"{slug(name)}-{uuid.uuid4().hex[:4]}"
        c = {**(was or {}), "id": cid, "name": name, "url": url.rstrip("/"), "email": (b.get("email") or "").strip(),
             "cred_prefix": (b.get("cred_prefix") or "").strip(), "max_pages": int(b.get("max_pages") or 30)}
        if b.get("password"):
            PASSWORDS[cid] = b["password"]
        save_json(CONN_FILE, [x for x in conns() if x["id"] != cid] + [c])
    if was and was.get("url") != c["url"] and studio.API:
        studio.reset_permissions(cid, "the project's address was changed")
    return h.send(200, public(c))


def post_studio_manual_any(h, b, p):
    if not conn(b.get("id", "")):
        return h.send(404, {"error": "project not found"})
    try:
        return h.send(200, studio.manual_do(b["id"], p.rsplit("/", 1)[1], b))
    except (ValueError, KeyError) as e:
        return h.send(400, {"error": str(e)})


def post_studio_ai_any(h, b, p):
    if not conn(b.get("id", "")):
        return h.send(404, {"error": "project not found"})
    what = p.rsplit("/", 1)[1]
    try:
        if what == "start":
            return h.send(200, {"item": studio.ai_start(b["id"], b.get("kind") if b.get("kind") in ("security", "quality", "redteam") else "golden", max(1, min(5, int(b.get("repeat") or (2 if b.get("twice") else 1)))), bool(b.get("holdout")))})
        return h.send(200, studio.ai_do(b["id"], what, b))
    except (ValueError, KeyError) as e:
        return h.send(400, {"error": str(e)})
    except Exception as e:                                           # noqa: BLE001
        return h.send(500, {"error": redact(str(e).splitlines()[0], 200)})


def post_studio_bug_draft(h, b, p):
    if not conn(b.get("id", "")):
        return h.send(404, {"error": "project not found"})
    return h.send(200, studio.bug_draft(b["id"], str(b.get("case", "")), str(b.get("note", ""))))


def post_studio_bug_new(h, b, p):
    if not conn(b.get("id", "")):
        return h.send(404, {"error": "project not found"})
    try:
        return h.send(200, studio.bug_new(b["id"], b))
    except ValueError as e:
        return h.send(400, {"error": str(e)})


def post_studio_bug_status(h, b, p):
    if not conn(b.get("id", "")):
        return h.send(404, {"error": "project not found"})
    bug, err = studio.bug_set(b["id"], str(b.get("bug", "")), str(b.get("to", "")), str(b.get("note", "")), b.get("assignee"))
    return h.send(409 if err else 200, {"error": err} if err else bug)


def post_studio_bug_comment(h, b, p):
    if not conn(b.get("id", "")):
        return h.send(404, {"error": "project not found"})
    bug = studio.bug_comment(b["id"], str(b.get("bug", "")), b.get("text", ""))
    return h.send(200 if bug else 409, bug or {"error": "bug not found or the comment is empty"})


def post_studio_doc_delete(h, b, p):
    if not b.get("confirm") or not conn(b.get("id", "")):
        return h.send(400, {"error": "confirm and a project are required"})
    ok, msg = studio.remove_doc(b["id"], str(b.get("name", "")))
    return h.send(200 if ok else 409, {"ok": True, "message": msg} if ok else {"error": msg})


def post_model_any(h, b, p):
    try:
        what = p.rsplit("/", 1)[1]
        if what == "key":
            return h.send(200, modelcfg.save_key(str(b.get("provider", "")), b.get("key")))
        if what == "recheck":
            return h.send(200, modelcfg.recheck(str(b.get("provider", ""))))
        if what == "remove":
            return h.send(200, modelcfg.remove_key(str(b.get("provider", ""))))
        if what == "settings":
            return h.send(200, modelcfg.save_settings(b))
    except ValueError as e:
        return h.send(400, {"error": str(e)})
    except Exception as e:                                           # noqa: BLE001
        return h.send(400, {"error": modelcfg.explain(redact(str(e).splitlines()[0], 300))})
    return h.send(404, {"error": "unknown"})


def post_studio_bug_retest(h, b, p):
    if not conn(b.get("id", "")):
        return h.send(404, {"error": "project not found"})
    try:
        return h.send(200, studio.retest_bug(b["id"], b.get("bug", "")))
    except ValueError as exc:
        return h.send(400, {"error": str(exc)})


def get_studio_permissions(h, q, p):
    if not conn(q.get("id", "")):
        return h.send(404, {"error": "project not found"})
    return h.send(200, studio.permission_settings(q["id"]))


def post_studio_permissions(h, b, p):
    if not conn(b.get("id", "")):
        return h.send(404, {"error": "project not found"})
    try:
        return h.send(200, studio.set_permission_settings(b["id"], b.get("values") or {}))
    except ValueError as exc:
        return h.send(400, {"error": str(exc)})


def post_studio_write_setting(h, b, p):
    if not conn(b.get("id", "")):
        return h.send(404, {"error": "project not found"})
    try:
        return h.send(200, studio.set_write_setting(b["id"], b.get("mode", ""), bool(b.get("confirm")), bool(b.get("test_site"))))
    except ValueError as exc:
        return h.send(400, {"error": str(exc)})


def post_studio_schedule(h, b, p):
    if not conn(b.get("id", "")):
        return h.send(404, {"error": "project not found"})
    sch = schedule.write(cdir(b["id"]), b)
    studio.audit(b["id"], "schedule_saved", f"{'on' if sch['enabled'] else 'off'} {sch['every']} {sch['time']}", "tester")
    return h.send(200, {**sch, "next": schedule.next_run(sch), "warnings": studio.schedule_warnings(b["id"]) if sch.get("enabled") else []})


def post_studio_ci(h, b, p):
    if not ci_ok(b.get("token", "")) or not conn(b.get("id", "")):
        return h.send(403, {"error": "wrong token, or CI is not switched on (set ATLAS_CI_TOKEN in .env)"})
    ok, why = studio.run_unattended(b["id"], "started by CI")
    return h.send(200 if ok else 409, {"started": ok, "reason": why})


def post_connections_delete(h, b, p):
    if not b.get("confirm"):
        return h.send(400, {"error": "confirm is required"})
    cid = b.get("id")
    with CONN_LOCK:
        have = conns()
        if not isinstance(cid, str) or not any(x["id"] == cid for x in have):      # only a project of the list: never a path, "." or a folder Atlas uses itself
            return h.send(404, {"error": "there is no such project"})
        save_json(CONN_FILE, [x for x in have if x["id"] != cid])
    PASSWORDS.pop(cid, None)
    with LOCK:
        zombie = JOBS.pop(cid, None)
    if zombie:
        zombie["cancel"] = True                                    # its thread ends at the next touch of the project
    studio.forget(cid)
    return h.send(200, {"ok": True})


def post_judge(h, b, p):
    if not b.get("confirm"):
        return h.send(400, {"error": "confirm is required (this costs money)"})
    bt = agentrun.load_batch(b.get("bid", ""))
    run = next((r for r in (bt or {}).get("runs", []) if r["n"] == int(b.get("n") or 0)), None)
    try:
        return h.send(200, judge.judge(run)) if run else h.send(404, {"error": "run not found"})
    except RuntimeError as e:
        return h.send(400, {"error": str(e)})


def post_discover(h, b, p, c):
    job, err = start_job(c["id"], "discover", do_discover(c, bool(b.get("show")), bool(b.get("deep"))))
    return h.send(409 if err else 200, {"error": err} if err else job)


def post_atlas_move(h, b, p, c):
    ov = load_json(cdir(c["id"]) / "overrides.json", {})
    if b.get("tab"):
        ov[b["key"]] = b["tab"]
    else:
        ov.pop(b.get("key"), None)
    save_json(cdir(c["id"]) / "overrides.json", ov)
    return h.send(200, {"ok": True})


def post_tests_run(h, b, p, c):
    job, err = start_job(c["id"], "tests", do_tests(c, b.get("ids")))
    return h.send(409 if err else 200, {"error": err} if err else job)


def post_upload(h, b, p, c):
    raw = base64.b64decode(b.get("b64") or "")
    if not raw or len(raw) > 25_000_000:
        return h.send(400, {"error": "the file is empty or larger than 25 MB"})
    name = core.safe_file(b.get("name"))
    (cdir(c["id"]) / "uploads").mkdir(exist_ok=True)
    (cdir(c["id"]) / "uploads" / name).write_bytes(raw)
    return h.send(200, {"file": name, "bytes": len(raw)})


def post_agents_run(h, b, p, c):
    if not b.get("confirm"):
        return h.send(400, {"error": "confirm is required: this sends real input to the product and may cost money"})
    d = load_json(cdir(c["id"]) / "discovery.json", None)
    e = next((x for x in agents.detect((d or {}).get("screens", []), (d or {}).get("endpoints", [])) if x["id"] == b.get("entry")), None)
    if not e:
        return h.send(404, {"error": "entry point not found - explore again"})
    pl = agents.plan(e)
    prompts = [{"key": v.get("key", f"p{i}"), "label": v.get("label", "Prompt"), "text": str(v.get("text", ""))[:4000], "expect": v.get("expect", "")}
               for i, v in enumerate(b.get("prompts") or []) if str(v.get("text", "")).strip()]
    if any(i["kind"] == "prompt" for i in pl["inputs"]) and not prompts:
        return h.send(400, {"error": "choose at least one prompt"})
    if len(prompts) > agentrun.MAX_RUNS:
        return h.send(400, {"error": f"at most {agentrun.MAX_RUNS} prompts per batch"})
    try:
        inputs = resolve_inputs(c, pl["inputs"], b.get("inputs") or {})
    except ValueError as err:
        return h.send(400, {"error": str(err)})
    email, pw = creds(c)
    d_ = d

    def fn(progress):
        bt = agentrun.run_batch(c["url"], email, pw, e, inputs, prompts if any(i["kind"] == "prompt" for i in pl["inputs"]) else [],
                                max(10, min(int(b.get("wait_s") or 90), 300)), usage_paths(d_), not b.get("show"), progress, c["id"])
        learn(c, bt, e)
        return {"batch": bt["id"], "findings": bt["totals"]["findings"]}
    job, err = start_job(c["id"], "agent", fn)
    return h.send(409 if err else 200, {"error": err} if err else job)


GET = {
    "/api/model/config": get_model_config,
    "/api/health": get_health,
    "/api/connections": get_connections,
    "/api/studio/chat": get_studio_chat,
    "/api/studio/projects": get_studio_projects,
    "/api/studio/insights": get_studio_insights,
    "/api/factory": get_factory,
    "/api/studio/suite": get_studio_suite,
    "/api/studio/cases": get_studio_cases,
    "/api/studio/export.csv": get_studio_export_csv,
    "/api/studio/report.html": get_studio_report_html,
    "/api/studio/report.pdf": get_studio_report_html,
    "/api/studio/ai": get_studio_ai,
    "/api/studio/ai/run": get_studio_ai_run,
    "/api/studio/understanding": get_studio_understanding,
    "/api/studio/traces": get_studio_traces,
    "/api/studio/trace": get_studio_trace,
    "/api/studio/trace/compare": get_studio_trace_compare,
    "/api/studio/ai/report": get_studio_ai_report,
    "/api/studio/ai/golden.xlsx": get_studio_ai_golden_xlsx,
    "/api/studio/ai/report.xlsx": get_studio_ai_golden_xlsx,
    "/api/studio/ai/compare": get_studio_ai_compare,
    "/api/studio/manual/session_summary": get_studio_manual_session_summary,
    "/api/studio/readiness": get_studio_readiness,
    "/api/studio/rtm": get_studio_rtm,
    "/api/studio/rtm.csv": get_studio_rtm,
    "/api/studio/manual": get_studio_manual,
    "/api/studio/bug/retest_status": get_studio_bug_retest_status,
    "/api/studio/write_setting": get_studio_write_setting,
    "/api/studio/permissions": get_studio_permissions,
    "/api/studio/schedule": get_studio_schedule,
    "/api/studio/ci/status": get_studio_ci_status,
    "/api/studio/quality": get_studio_quality,
    "/api/studio/testdata": get_studio_testdata,
    "/api/studio/code": get_studio_code,
    "/api/studio/code.py": get_studio_code,
    "/api/studio/playbook_run": get_studio_playbook_run,
    "/api/studio/vault": get_studio_vault,
    "/api/studio/testdata/generate": get_studio_testdata_generate,
    "/api/studio/testdata/records.csv": get_studio_testdata_records_csv,
    "/api/studio/testdata.csv": get_studio_testdata_csv,
    "/api/studio/env": get_studio_env,
    "/api/studio/map": get_studio_map,
    "/api/studio/audit": get_studio_audit,
    "/api/studio/coverage": get_studio_coverage,
    "/api/studio/coverage.csv": get_studio_coverage,
    "/api/studio/gaps": get_studio_gaps,
    "/api/studio/bugs": get_studio_bugs,
    "/api/studio/bugs.csv": get_studio_bugs_csv,
    "/api/studio/bugs.jira.csv": get_studio_bugs_jira_csv,
    "/api/studio/export.xlsx": get_studio_export_xlsx,
    "/api/studio/compliance": get_studio_compliance,
    "/api/studio/compliance.xlsx": get_studio_compliance,
    "/api/studio/evidence": get_studio_evidence,
    "/api/studio/ailog": get_studio_ailog,
    "/api/studio/runs": get_studio_runs,
    "/api/problems": get_problems,
    "/api/job": get_job,
    "/api/live.jpg": get_live_jpg,
    "/api/batch": get_batch,
    "/api/batch-shot": get_batch_shot,
}
GET_ANY = [
]
GET_PROJECT = {
    "/api/atlas": get_atlas,
    "/api/tests": get_tests,
    "/api/results": get_results,
    "/api/agents": get_agents,
    "/api/agents/plan": get_agents_plan,
    "/api/batches": get_batches,
}

POST = {
    "/api/studio/testdata": post_studio_testdata,
    "/api/studio/vault": post_studio_vault,
    "/api/studio/vault/delete": post_studio_vault,
    "/api/studio/vault/reveal": post_studio_vault,
    "/api/studio/env": post_studio_env,
    "/api/studio/send": post_studio_send,
    "/api/connections": post_connections,
    "/api/studio/bug/draft": post_studio_bug_draft,
    "/api/studio/bug/new": post_studio_bug_new,
    "/api/studio/bug/status": post_studio_bug_status,
    "/api/studio/review": post_studio_review,
    "/api/studio/projects/order": post_studio_projects_order,
    "/api/studio/bug/comment": post_studio_bug_comment,
    "/api/studio/doc/delete": post_studio_doc_delete,
    "/api/studio/bug/retest": post_studio_bug_retest,
    "/api/studio/write_setting": post_studio_write_setting,
    "/api/studio/permissions": post_studio_permissions,
    "/api/studio/schedule": post_studio_schedule,
    "/api/studio/ci": post_studio_ci,
    "/api/connections/delete": post_connections_delete,
    "/api/judge": post_judge,
    "/api/factory/queue": post_factory_queue,
}
POST_ANY = [
    (lambda p: p.startswith("/api/studio/manual/") and p.count("/") == 4, post_studio_manual_any),
    (lambda p: p.startswith("/api/studio/ai/") and p.count("/") == 4, post_studio_ai_any),
    (lambda p: p.startswith("/api/model/"), post_model_any),
]
POST_PROJECT = {
    "/api/discover": post_discover,
    "/api/atlas/move": post_atlas_move,
    "/api/tests/run": post_tests_run,
    "/api/upload": post_upload,
    "/api/agents/run": post_agents_run,
}


class _Server(ThreadingHTTPServer):
    allow_reuse_address = os.name != "nt"              # on Windows "reuse" lets a second Atlas share the port and answer half the browser's requests


def main():
    _log_to_file()
    try:
        srv = _Server(("127.0.0.1", PORT), H)          # first: a second copy must stop here, before it touches any run
    except OSError:
        print(f"QA Atlas is already running on http://127.0.0.1:{PORT}/. To restart it: python atlas/restart.py")
        raise SystemExit(1)
    studio.API = _studio_api()
    studio.recover_runs()                                                      # a run the last server lost is shown as interrupted, with a button to go on from where it stopped
    try:
        projects = conns()
    except ProjectListUnreadable as exc:                                        # the page says so too; the file is left as it is
        core.log_problem("server.main", "reading the project list at start-up", exc)
        projects = []
    for c in projects:                                                          # suites built before same-reply addresses were grouped: drop the repeated API checks (no AI)
        try:
            studio.refresh_api_items(c["id"])
        except Exception as exc:                                                # noqa: BLE001  one broken project must not stop the server from starting
            studio.log_problem(c["id"], "making the API checks shorter", exc)
    threading.Thread(target=schedule.loop, args=(lambda: [x["id"] for x in conns()], cdir, lambda cid: studio.run_unattended(cid, "scheduled")), daemon=True).start()
    threading.Thread(target=schedule.loop, args=(lambda: [x["id"] for x in conns()], cdir, lambda cid: studio.run_ai_scheduled(cid)), kwargs={"name": "ai_schedule"}, daemon=True).start()
    threading.Thread(target=backup_loop, daemon=True, name="backups").start()
    print(f"QA Atlas on http://127.0.0.1:{PORT}/  (data in {DATA})")
    srv.serve_forever()


if __name__ == "__main__":
    main()
