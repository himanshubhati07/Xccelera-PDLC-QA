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
import brain, covlist, modelcfg                          # noqa: E402,E401
import core, store                                       # noqa: E402,E401
import agentrun, agents, aieval, apiagent, apidoc, discover, explain, judge, schedule, studio, testgen, vault   # noqa: E402,E401
from core import DATA, NO_LOGIN, ROOT, SITE, Progress, creds_from_env, host_of, load_json, read_env_file, redact, save_json, slug   # noqa: E402

PORT = 8910
MAX_UPLOAD = 400 * 1024 * 1024                   # drawings and BOQ files can be large
CONN_FILE = DATA / "connections.json"
PASSWORDS, JOBS, LOCK = {}, {}, threading.Lock()


# ------------------------------------------------------------------ storage
def conns():
    return load_json(CONN_FILE, [])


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


def cdir(cid):
    if studio.cancelled(cid):
        raise ProjectDeleted("this project was deleted while the job was running: the job stops here")      # a deleted project's job must not recreate its folder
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
            return None, f"a {j['kind']} job is already running for this connection"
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
    if studio.cancelled(c.get("id")):
        return                                                                 # the project was deleted while this job ran: a late save must not bring it back
    if password:
        PASSWORDS[c["id"]] = password
    save_json(CONN_FILE, [x for x in conns() if x["id"] != c["id"]] + [c])


def drop_conn(cid):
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
                           job_state=lambda cid: (JOBS.get(cid) or {}).get("state"), job_stop=job_stop)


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
    tabs = atlas_mod.build(old["endpoints"], old["screens"], load_json(cdir(cid) / "overrides.json", {}))
    testgen.make_cases(tabs, public=old.get("public"), keep=cdir(cid))
    every = [e for t in tabs for f in t["features"] for e in f["endpoints"] if apiagent.testable(e) == ""]
    docs = [apidoc.as_write_endpoint(e) for i in load_json(cdir(cid) / "studio.json", {}).get("suite", []) for e in i.get("doc_endpoints", [])]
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
        tabs = atlas_mod.build(d["endpoints"], d["screens"], load_json(cdir(c["id"]) / "overrides.json", {}))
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
    def log_message(self, *a):
        pass

    def send(self, code, obj, ctype="application/json"):
        body = obj if isinstance(obj, bytes) else json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype + ("; charset=utf-8" if ctype != "application/json" else ""))
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        try:
            return json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            return {}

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
        if p == "/api/model/config":
            return self.send(200, modelcfg.public())
        if p == "/api/health":
            return self.send(200, {"ok": True, "judge_available": judge.available()})
        if p == "/api/connections":
            return self.send(200, [public(c) for c in conns()])
        if p == "/api/studio/chat":
            if not q.get("id"):
                return self.send(400, {"error": "id is required"})
            return self.send(200, studio.view(q["id"], int(q.get("since") or 0)))
        if p == "/api/studio/projects":
            return self.send(200, [studio.project_card(x) for x in conns()])
        if p == "/api/studio/suite":
            if not conn(q.get("id", "")):
                return self.send(404, {"error": "project not found"})
            return self.send(200, studio.suite_view(q["id"]))
        if p == "/api/studio/cases":
            if not conn(q.get("id", "")):
                return self.send(404, {"error": "project not found"})
            return self.send(200, studio.structured(q["id"], with_api=q.get("api", "1") != "0"))
        if p == "/api/studio/export.csv":
            if not conn(q.get("id", "")):
                return self.send(404, {"error": "project not found"})
            return self.send(200, studio.export_csv(q["id"]).encode("utf-8"), "text/csv")
        if p in ("/api/studio/report.html", "/api/studio/report.pdf"):
            if not conn(q.get("id", "")):
                return self.send(404, {"error": "project not found"})
            html = studio.report_html(q["id"], q.get("run"))
            if p.endswith(".html"):
                return self.send(200, html.encode("utf-8"), "text/html; charset=utf-8")
            from playwright.sync_api import sync_playwright
            with sync_playwright() as pw_:
                br = pw_.chromium.launch()
                pg = br.new_page()
                pg.set_content(html)
                pdf = pg.pdf(format="A4", print_background=True, margin={"top": "14mm", "bottom": "14mm", "left": "10mm", "right": "10mm"})
                br.close()
            return self.send(200, pdf, "application/pdf")
        if p == "/api/studio/ai":
            if not conn(q.get("id", "")):
                return self.send(404, {"error": "project not found"})
            return self.send(200, studio.ai_view(q["id"]))
        if p == "/api/studio/ai/run":
            r = studio.ai_run_get(q.get("id", "x"), q.get("run", ""))
            return self.send(200, r) if r else self.send(404, {"error": "run not found"})
        if p == "/api/studio/ai/compare":
            ra, rb = studio.ai_run_get(q.get("id", "x"), q.get("a", "")), studio.ai_run_get(q.get("id", "x"), q.get("b", ""))
            return self.send(200, aieval.compare_runs(ra, rb)) if ra and rb else self.send(404, {"error": "run not found"})
        if p == "/api/studio/manual/session_summary":
            if not conn(q.get("id", "")):
                return self.send(404, {"error": "project not found"})
            try:
                return self.send(200, studio.session_summary(q["id"], q.get("session", "")))
            except ValueError as e:
                return self.send(404, {"error": str(e)})
        if p == "/api/studio/readiness":
            if not conn(q.get("id", "")):
                return self.send(404, {"error": "project not found"})
            return self.send(200, studio.release_readiness(q["id"]))
        if p in ("/api/studio/rtm", "/api/studio/rtm.csv"):
            if not conn(q.get("id", "")):
                return self.send(404, {"error": "project not found"})
            return self.send(200, studio.rtm_csv(q["id"]).encode("utf-8"), "text/csv") if p.endswith(".csv") else self.send(200, studio.rtm(q["id"]))
        if p == "/api/studio/manual":
            if not conn(q.get("id", "")):
                return self.send(404, {"error": "project not found"})
            return self.send(200, studio.manual_view(q["id"], q.get("api") == "1"))
        if p == "/api/studio/bug/retest_status":
            if not conn(q.get("id", "")):
                return self.send(404, {"error": "project not found"})
            try:
                return self.send(200, studio.retest_status(q["id"], q.get("bug", "")))
            except ValueError as exc:
                return self.send(404, {"error": str(exc)})
        if p == "/api/studio/write_setting":
            if not conn(q.get("id", "")):
                return self.send(404, {"error": "project not found"})
            return self.send(200, studio.write_setting(q["id"]))
        if p == "/api/studio/schedule":
            if not conn(q.get("id", "")):
                return self.send(404, {"error": "project not found"})
            sch = schedule.read(cdir(q["id"]))
            return self.send(200, {**sch, "next": schedule.next_run(sch), "warnings": studio.schedule_warnings(q["id"]) if sch.get("enabled") else []})
        if p == "/api/studio/ci/status":
            if not ci_ok(q.get("token", "")) or not conn(q.get("id", "")):
                return self.send(403, {"error": "wrong token, or CI is not switched on (set ATLAS_CI_TOKEN in .env)"})
            return self.send(200, studio.ci_status(q["id"]))
        if p == "/api/studio/quality":
            if not conn(q.get("id", "")):
                return self.send(404, {"error": "project not found"})
            return self.send(200, studio.quality(q["id"]))
        if p == "/api/studio/testdata":
            if not conn(q.get("id", "")):
                return self.send(404, {"error": "project not found"})
            return self.send(200, studio.td_of(q["id"]))
        if p in ("/api/studio/code", "/api/studio/code.py"):
            if not conn(q.get("id", "")):
                return self.send(404, {"error": "project not found"})
            try:
                if p.endswith(".py"):
                    data = studio.code_file(q["id"]).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "text/x-python; charset=utf-8")
                    self.send_header("Content-Disposition", f'attachment; filename="test_{slug(q["id"])}_atlas.py"')
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    return
                return self.send(200, studio.code_for(q["id"], q.get("item", "")))
            except ValueError as e:
                return self.send(404, {"error": str(e)})
        if p == "/api/studio/playbook_run":
            html = studio.studio_ext.run_page(q["id"], q.get("run", "")) if conn(q.get("id", "")) else None
            return self.send(200, html.encode(), "text/html") if html else self.send(404, {"error": "run not found"})
        if p == "/api/studio/vault":
            if not conn(q.get("id", "")):
                return self.send(404, {"error": "project not found"})
            return self.send(200, {"items": studio.vault_list(q["id"])})
        if p == "/api/studio/testdata/generate":
            if not conn(q.get("id", "")):
                return self.send(404, {"error": "project not found"})
            return self.send(200, studio.td_generate(q["id"], q.get("n", 10)))
        if p == "/api/studio/testdata/records.csv":
            if not conn(q.get("id", "")):
                return self.send(404, {"error": "project not found"})
            return self.send(200, studio.td_records_csv(q["id"], int(q.get("form", 0)), q.get("n", 10)).encode("utf-8"), "text/csv")
        if p == "/api/studio/testdata.csv":
            if not conn(q.get("id", "")):
                return self.send(404, {"error": "project not found"})
            return self.send(200, studio.td_csv(q["id"]).encode("utf-8"), "text/csv")
        if p == "/api/studio/env":
            if not conn(q.get("id", "")):
                return self.send(404, {"error": "project not found"})
            return self.send(200, studio.env_view(q["id"]))
        if p == "/api/studio/map":
            if not conn(q.get("id", "")):
                return self.send(404, {"error": "project not found"})
            return self.send(200, studio.app_map(q["id"]))
        if p == "/api/studio/audit":
            if not conn(q.get("id", "")):
                return self.send(404, {"error": "project not found"})
            return self.send(200, studio.audit_of(q["id"]))
        if p in ("/api/studio/coverage", "/api/studio/coverage.csv"):
            if not conn(q.get("id", "")):
                return self.send(404, {"error": "project not found"})
            cov = studio.coverage_of(q["id"])
            if p.endswith(".csv"):
                return self.send(200, covlist.as_csv(cov).encode("utf-8-sig"), "text/csv")
            return self.send(200, cov)
        if p == "/api/studio/gaps":
            if not conn(q.get("id", "")):
                return self.send(404, {"error": "project not found"})
            return self.send(200, studio.gap_report_of(q["id"]) or {})
        if p == "/api/studio/bugs":
            if not conn(q.get("id", "")):
                return self.send(404, {"error": "project not found"})
            return self.send(200, studio.bugs_view(q["id"]))
        if p == "/api/studio/bugs.csv":
            if not conn(q.get("id", "")):
                return self.send(404, {"error": "project not found"})
            return self.send(200, studio.bugs_csv(q["id"]).encode("utf-8"), "text/csv")
        if p == "/api/studio/bugs.jira.csv":
            if not conn(q.get("id", "")):
                return self.send(404, {"error": "project not found"})
            return self.send(200, studio.bugs_jira_csv(q["id"]).encode("utf-8"), "text/csv")
        if p == "/api/studio/export.xlsx":
            if not conn(q.get("id", "")):
                return self.send(404, {"error": "project not found"})
            return self.send(200, studio.export_xlsx(q["id"]), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        if p == "/api/studio/evidence":
            f = cdir(q.get("id", "x")) / "evidence" / re.sub(r"[^A-Za-z0-9._-]", "", q.get("file", ""))
            return self.send(200, f.read_bytes(), "image/png" if f.suffix == ".png" else "image/jpeg") if f.exists() else self.send(404, {"error": "no screenshot"})
        if p == "/api/studio/ailog":
            return self.send(200, studio.ai_log(q.get("id", "")))
        if p == "/api/studio/runs":
            if not conn(q.get("id", "")):
                return self.send(404, {"error": "project not found"})
            return self.send(200, store.runs(cdir(q["id"]), newest_first=True))
        if p == "/api/problems":
            return self.send(200, core.problems(int(q.get("limit") or 200), q.get("id") or None))
        c = conn(q.get("id", ""))
        if p == "/api/job":
            j = JOBS.get(q.get("id", ""))
            if not j:
                return self.send(200, {"state": "idle"})
            since = int(q.get("since") or 0)
            ev = j.get("events", [])
            first = ev[0].get("seq", 0) if ev else 0
            return self.send(200, {**{k: v for k, v in j.items() if k not in ("events", "seq")}, "events": [e for e in ev if e.get("seq", 0) >= since], "total": (ev[-1].get("seq", 0) + 1) if ev else 0, "first": first})
        if p == "/api/live.jpg":
            f = cdir(q.get("id", "x")) / "live.jpg"
            return self.send(200, f.read_bytes(), "image/jpeg") if f.exists() else self.send(404, {"error": "no picture yet"})
        if p == "/api/batch":
            bt = agentrun.load_batch(q.get("bid", ""))
            if not bt:
                return self.send(404, {"error": "batch not found"})
            for r in bt["runs"]:
                r["cards"] = [explain.explain(f, base=(conn(bt["conn"]) or {"url": ""})["url"]) for f in r["findings"]]
            return self.send(200, bt)
        if p == "/api/batch-shot":
            f = agentrun.BATCHES / re.sub("[^a-z0-9]", "", q.get("bid", "")) / f"{int(q.get('n') or 0)}.jpg"
            return self.send(200, f.read_bytes(), "image/jpeg") if f.exists() else self.send(404, {"error": "no picture"})
        if not c:
            return self.send(404, {"error": "connection not found"})
        if p == "/api/atlas":
            d = load_json(cdir(c["id"]) / "discovery.json", None)
            if not d:
                return self.send(200, {"discovered": False})
            tabs = atlas_mod.build(d["endpoints"], d["screens"], load_json(cdir(c["id"]) / "overrides.json", {}))
            return self.send(200, {"discovered": True, "at": d["at"], "openapi_url": d["openapi_url"], "login_known": bool(d["login"]),
                                   "summary": atlas_mod.summary(tabs, d["endpoints"]), "tabs": tabs, "screens": d["screens"]})
        if p == "/api/tests":
            d = load_json(cdir(c["id"]) / "discovery.json", None)
            if not d:
                return self.send(200, {"discovered": False, "cases": []})
            tabs = atlas_mod.build(d["endpoints"], d["screens"], load_json(cdir(c["id"]) / "overrides.json", {}))
            return self.send(200, {"discovered": True, "cases": testgen.make_cases(tabs, public=d.get("public"), keep=cdir(c["id"])), "checks": testgen.CHECKS})
        if p == "/api/results":
            return self.send(200, cards(c) or {"results": []})
        if p == "/api/agents":
            d = load_json(cdir(c["id"]) / "discovery.json", None)
            if not d:
                return self.send(200, {"discovered": False, "entries": []})
            return self.send(200, {"discovered": True, "entries": agents.detect(d["screens"], d["endpoints"]), "usage_paths": usage_paths(d),
                                   "deep": any("deep" in s_ for s_ in d["screens"]), "has_surfaces": any("surfaces" in s_ for s_ in d["screens"])})
        if p == "/api/agents/plan":
            d = load_json(cdir(c["id"]) / "discovery.json", {"screens": [], "endpoints": []})
            e = next((x for x in agents.detect(d["screens"], d["endpoints"]) if x["id"] == q.get("entry")), None)
            return self.send(200, {"entry": e, **agents.plan(e)}) if e else self.send(404, {"error": "entry point not found - explore again"})
        if p == "/api/batches":
            return self.send(200, agentrun.list_batches(c["id"]))
        self.send(404, {"error": "not found"})

    def upload_raw(self, q):
        """A file sent as it is (not base64 inside JSON): drawings are big. Written to disk in pieces, so memory stays small. Limit 400 MB."""
        c = conn(q.get("id", ""))
        n = int(self.headers.get("Content-Length") or 0)
        if not c:
            return self.send(404, {"error": "project not found"})
        if n <= 0:
            return self.send(400, {"error": "the file is empty"})
        if n > MAX_UPLOAD:
            self.close_connection = True
            return self.send(413, {"error": f"the file is {n / 1048576:.0f} MB; the limit is {MAX_UPLOAD // 1048576} MB"})
        raw = Path(q.get("name") or "file").name
        stem, ext = (raw.rsplit(".", 1) + [""])[:2] if "." in raw else (raw, "")
        name = re.sub(r"[^A-Za-z0-9._-]", "_", stem)[:70] + ("." + re.sub(r"[^A-Za-z0-9]", "", ext)[:8] if ext else "")       # the ending (.dwg) is never cut off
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

    def do_POST(self):
        if self.refused():
            return None
        u = urlparse(self.path)
        if u.path == "/api/upload-raw":
            return self.upload_raw({k: v[0] for k, v in parse_qs(u.query).items()})
        p, b = u.path, self.body()
        if p == "/api/studio/testdata":
            if not conn(b.get("id", "")):
                return self.send(404, {"error": "project not found"})
            try:
                return self.send(200, {"values": studio.td_save(b["id"], b.get("values") or [])})
            except ValueError as e:
                return self.send(400, {"error": str(e)})
        if p in ("/api/studio/vault", "/api/studio/vault/delete", "/api/studio/vault/reveal"):
            if not conn(b.get("id", "")):
                return self.send(404, {"error": "project not found"})
            try:
                if p.endswith("/delete"):
                    return self.send(200, studio.vault_delete(b["id"], b.get("item", "")))
                if p.endswith("/reveal"):
                    return self.send(200, studio.vault_reveal(b["id"], b.get("item", "")))
                return self.send(200, studio.vault_save(b["id"], b.get("entry") or {}))
            except ValueError as e:
                return self.send(400, {"error": str(e)})
        if p == "/api/studio/env":
            if not conn(b.get("id", "")):
                return self.send(404, {"error": "project not found"})
            try:
                return self.send(200, studio.env_change(b["id"], b.get("action", ""), b.get("name", ""), b.get("url", "")))
            except ValueError as e:
                return self.send(400, {"error": str(e)})
        if p == "/api/studio/send":
            if b.get("id") != studio.HOME and not conn(b.get("id", "")):
                return self.send(404, {"error": "project not found"})
            return self.send(200, studio.handle(b["id"], b.get("event") or {}))
        if p == "/api/connections":
            name, url = (b.get("name") or "").strip(), (b.get("url") or "").strip()
            if not name or not url.startswith(("http://", "https://")):
                return self.send(400, {"error": "a name and a full address (https://...) are needed"})
            cid = b.get("id") or slug(name)
            c = {**(conn(cid) or {}), "id": cid, "name": name, "url": url.rstrip("/"), "email": (b.get("email") or "").strip(),
                 "cred_prefix": (b.get("cred_prefix") or "").strip(), "max_pages": int(b.get("max_pages") or 30)}
            if b.get("password"):
                PASSWORDS[cid] = b["password"]
            allc = [x for x in conns() if x["id"] != cid] + [c]
            save_json(CONN_FILE, allc)
            return self.send(200, public(c))
        if p.startswith("/api/studio/manual/") and p.count("/") == 4:
            if not conn(b.get("id", "")):
                return self.send(404, {"error": "project not found"})
            try:
                return self.send(200, studio.manual_do(b["id"], p.rsplit("/", 1)[1], b))
            except (ValueError, KeyError) as e:
                return self.send(400, {"error": str(e)})
        if p.startswith("/api/studio/ai/") and p.count("/") == 4:
            if not conn(b.get("id", "")):
                return self.send(404, {"error": "project not found"})
            what = p.rsplit("/", 1)[1]
            try:
                if what == "start":
                    return self.send(200, {"item": studio.ai_start(b["id"], b.get("kind") if b.get("kind") in ("security", "quality") else "golden", max(1, min(5, int(b.get("repeat") or (2 if b.get("twice") else 1)))))})
                return self.send(200, studio.ai_do(b["id"], what, b))
            except (ValueError, KeyError) as e:
                return self.send(400, {"error": str(e)})
            except Exception as e:                                           # noqa: BLE001
                return self.send(500, {"error": redact(str(e).splitlines()[0], 200)})
        if p == "/api/studio/bug/draft":
            if not conn(b.get("id", "")):
                return self.send(404, {"error": "project not found"})
            return self.send(200, studio.bug_draft(b["id"], str(b.get("case", "")), str(b.get("note", ""))))
        if p == "/api/studio/bug/new":
            if not conn(b.get("id", "")):
                return self.send(404, {"error": "project not found"})
            try:
                return self.send(200, studio.bug_new(b["id"], b))
            except ValueError as e:
                return self.send(400, {"error": str(e)})
        if p == "/api/studio/bug/status":
            if not conn(b.get("id", "")):
                return self.send(404, {"error": "project not found"})
            bug, err = studio.bug_set(b["id"], str(b.get("bug", "")), str(b.get("to", "")), str(b.get("note", "")), b.get("assignee"))
            return self.send(409 if err else 200, {"error": err} if err else bug)
        if p == "/api/studio/bug/comment":
            if not conn(b.get("id", "")):
                return self.send(404, {"error": "project not found"})
            bug = studio.bug_comment(b["id"], str(b.get("bug", "")), b.get("text", ""))
            return self.send(200 if bug else 409, bug or {"error": "bug not found or the comment is empty"})
        if p == "/api/studio/doc/delete":
            if not b.get("confirm") or not conn(b.get("id", "")):
                return self.send(400, {"error": "confirm and a project are required"})
            ok, msg = studio.remove_doc(b["id"], str(b.get("name", "")))
            return self.send(200 if ok else 409, {"ok": True, "message": msg} if ok else {"error": msg})
        if p.startswith("/api/model/"):
            try:
                what = p.rsplit("/", 1)[1]
                if what == "key":
                    return self.send(200, modelcfg.save_key(str(b.get("provider", "")), b.get("key")))
                if what == "recheck":
                    return self.send(200, modelcfg.recheck(str(b.get("provider", ""))))
                if what == "remove":
                    return self.send(200, modelcfg.remove_key(str(b.get("provider", ""))))
                if what == "settings":
                    return self.send(200, modelcfg.save_settings(b))
            except ValueError as e:
                return self.send(400, {"error": str(e)})
            except Exception as e:                                           # noqa: BLE001
                return self.send(400, {"error": modelcfg.explain(redact(str(e).splitlines()[0], 300))})
            return self.send(404, {"error": "unknown"})
        if p == "/api/studio/bug/retest":
            if not conn(b.get("id", "")):
                return self.send(404, {"error": "project not found"})
            try:
                return self.send(200, studio.retest_bug(b["id"], b.get("bug", "")))
            except ValueError as exc:
                return self.send(400, {"error": str(exc)})
        if p == "/api/studio/write_setting":
            if not conn(b.get("id", "")):
                return self.send(404, {"error": "project not found"})
            try:
                return self.send(200, studio.set_write_setting(b["id"], b.get("mode", ""), bool(b.get("confirm")), bool(b.get("test_site"))))
            except ValueError as exc:
                return self.send(400, {"error": str(exc)})
        if p == "/api/studio/schedule":
            if not conn(b.get("id", "")):
                return self.send(404, {"error": "project not found"})
            sch = schedule.write(cdir(b["id"]), b)
            studio.audit(b["id"], "schedule_saved", f"{'on' if sch['enabled'] else 'off'} {sch['every']} {sch['time']}", "tester")
            return self.send(200, {**sch, "next": schedule.next_run(sch), "warnings": studio.schedule_warnings(b["id"]) if sch.get("enabled") else []})
        if p == "/api/studio/ci":
            if not ci_ok(b.get("token", "")) or not conn(b.get("id", "")):
                return self.send(403, {"error": "wrong token, or CI is not switched on (set ATLAS_CI_TOKEN in .env)"})
            ok, why = studio.run_unattended(b["id"], "started by CI")
            return self.send(200 if ok else 409, {"started": ok, "reason": why})
        if p == "/api/connections/delete":
            if not b.get("confirm"):
                return self.send(400, {"error": "confirm is required"})
            save_json(CONN_FILE, [x for x in conns() if x["id"] != b.get("id")])
            PASSWORDS.pop(b.get("id"), None)
            with LOCK:
                zombie = JOBS.pop(b.get("id"), None)
            if zombie:
                zombie["cancel"] = True                                    # its thread ends at the next touch of the project
            studio.forget(b.get("id"))
            return self.send(200, {"ok": True})
        if p == "/api/judge":
            if not b.get("confirm"):
                return self.send(400, {"error": "confirm is required (this costs money)"})
            bt = agentrun.load_batch(b.get("bid", ""))
            run = next((r for r in (bt or {}).get("runs", []) if r["n"] == int(b.get("n") or 0)), None)
            try:
                return self.send(200, judge.judge(run)) if run else self.send(404, {"error": "run not found"})
            except RuntimeError as e:
                return self.send(400, {"error": str(e)})
        c = conn(b.get("id", ""))
        if not c:
            return self.send(404, {"error": "connection not found"})
        if p == "/api/discover":
            job, err = start_job(c["id"], "discover", do_discover(c, bool(b.get("show")), bool(b.get("deep"))))
            return self.send(409 if err else 200, {"error": err} if err else job)
        if p == "/api/atlas/move":
            ov = load_json(cdir(c["id"]) / "overrides.json", {})
            if b.get("tab"):
                ov[b["key"]] = b["tab"]
            else:
                ov.pop(b.get("key"), None)
            save_json(cdir(c["id"]) / "overrides.json", ov)
            return self.send(200, {"ok": True})
        if p == "/api/tests/run":
            job, err = start_job(c["id"], "tests", do_tests(c, b.get("ids")))
            return self.send(409 if err else 200, {"error": err} if err else job)
        if p == "/api/upload":
            raw = base64.b64decode(b.get("b64") or "")
            if not raw or len(raw) > 25_000_000:
                return self.send(400, {"error": "the file is empty or larger than 25 MB"})
            name = re.sub(r"[^A-Za-z0-9._-]", "_", b.get("name") or "file")[:80]
            (cdir(c["id"]) / "uploads").mkdir(exist_ok=True)
            (cdir(c["id"]) / "uploads" / name).write_bytes(raw)
            return self.send(200, {"file": name, "bytes": len(raw)})
        if p == "/api/agents/run":
            if not b.get("confirm"):
                return self.send(400, {"error": "confirm is required: this sends real input to the product and may cost money"})
            d = load_json(cdir(c["id"]) / "discovery.json", None)
            e = next((x for x in agents.detect((d or {}).get("screens", []), (d or {}).get("endpoints", [])) if x["id"] == b.get("entry")), None)
            if not e:
                return self.send(404, {"error": "entry point not found - explore again"})
            pl = agents.plan(e)
            prompts = [{"key": v.get("key", f"p{i}"), "label": v.get("label", "Prompt"), "text": str(v.get("text", ""))[:4000], "expect": v.get("expect", "")}
                       for i, v in enumerate(b.get("prompts") or []) if str(v.get("text", "")).strip()]
            if any(i["kind"] == "prompt" for i in pl["inputs"]) and not prompts:
                return self.send(400, {"error": "choose at least one prompt"})
            if len(prompts) > agentrun.MAX_RUNS:
                return self.send(400, {"error": f"at most {agentrun.MAX_RUNS} prompts per batch"})
            try:
                inputs = resolve_inputs(c, pl["inputs"], b.get("inputs") or {})
            except ValueError as err:
                return self.send(400, {"error": str(err)})
            email, pw = creds(c)
            d_ = d

            def fn(progress):
                bt = agentrun.run_batch(c["url"], email, pw, e, inputs, prompts if any(i["kind"] == "prompt" for i in pl["inputs"]) else [],
                                        max(10, min(int(b.get("wait_s") or 90), 300)), usage_paths(d_), not b.get("show"), progress, c["id"])
                learn(c, bt, e)
                return {"batch": bt["id"], "findings": bt["totals"]["findings"]}
            job, err = start_job(c["id"], "agent", fn)
            return self.send(409 if err else 200, {"error": err} if err else job)
        self.send(404, {"error": "not found"})


def backup_loop(every=6 * 3600):
    """One copy of every project's database per day in data/_backups/<date>/, the last 14 days kept."""
    while True:
        try:
            store.backup_all(DATA)
        except Exception as exc:                                                 # noqa: BLE001
            core.log_problem("server.backup_loop", "making the daily backup", exc)
        time.sleep(every)


def main():
    studio.API = _studio_api()
    studio.recover_runs()                                                      # a run the last server lost is shown as interrupted, with a button to go on from where it stopped
    threading.Thread(target=schedule.loop, args=(lambda: [x["id"] for x in conns()], cdir, lambda cid: studio.run_unattended(cid, "scheduled")), daemon=True).start()
    threading.Thread(target=schedule.loop, args=(lambda: [x["id"] for x in conns()], cdir, lambda cid: studio.run_ai_scheduled(cid)), kwargs={"name": "ai_schedule"}, daemon=True).start()
    threading.Thread(target=backup_loop, daemon=True, name="backups").start()
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), H)
    print(f"QA Atlas on http://127.0.0.1:{PORT}/  (data in {DATA})")
    srv.serve_forever()


if __name__ == "__main__":
    main()
