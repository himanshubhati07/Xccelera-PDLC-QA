"""QA Studio backend (stdlib only). Run:  python studio/server.py  ->  http://localhost:8899"""
import json
import mimetypes
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import report as bugreport  # noqa: E402
import bugdoc  # noqa: E402
from utils import config as env_config  # noqa: E402

REPORTS = ROOT / "reports"
STUDIO = Path(__file__).resolve().parent
GEN = ROOT / "generated"
SUITES = ROOT / "suites"          # hand-written, tracked suites (e.g. suites/studio); generated/ is rebuilt by the generator


def tdir(pid):
    """Folder with the test files of a project: a hand-written suite if there is one, else the generated folder."""
    return SUITES / pid if (SUITES / pid).is_dir() else GEN / pid
PROJECTS_FILE = STUDIO / "projects.json"
SEED_FILE = STUDIO / "seed_projects.json"
LOW_MEMORY = os.getenv("LOW_MEMORY") == "1"   # Render free (512 MB): ek waqt me ek hi bhaari kaam
LIVE, COLLECTED, LOG = REPORTS / "live.jsonl", REPORTS / "collected.json", REPORTS / "run.log"
HISTORY = REPORTS / "history.json"
mimetypes.add_type("message/rfc822", ".eml")

state = {"proc": None, "started": None, "finished": None, "config": {}, "selected": 0, "project": None}
lock = threading.Lock()
jobs = {}   # project id -> autogen Popen

DEFAULT_PROJECT = {"id": "pdlc", "name": "Xccelera AI PDLC Suite", "url": env_config.BASE_URL, "builtin": True}


# ------------------------------------------------------------------ projects
def load_projects():
    try:
        extra = json.loads(PROJECTS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        extra = []
    return [DEFAULT_PROJECT] + extra


def get_project(pid):
    return next((p for p in load_projects() if p["id"] == pid), None)


def save_extra(projects):
    PROJECTS_FILE.write_text(json.dumps([p for p in projects if not p.get("builtin")], indent=1), encoding="utf-8")


def project_view(p):
    v = dict(p)
    if p.get("builtin"):
        v["job"] = {"state": "ready", "msg": "Hand-written suite"}
        return v
    sf = GEN / p["id"] / "_status.json"
    try:
        job = json.loads(sf.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        job = {"state": "crawling", "msg": "Starting..."}
    proc = jobs.get(p["id"])
    if job.get("state") == "queued":
        v["job"] = job
        return v
    if job.get("state") in ("crawling", "generating") and (
            (proc is not None and proc.poll() is not None) or time.time() - job.get("ts", 0) > 240):
        job = {"state": "failed", "error": "Generator stopped unexpectedly. Click Regenerate."}
    v["job"] = job
    return v


def is_private_host(host: str) -> bool:
    """Deploy ke liye: localhost / private / link-local addresses crawl nahi hone chahiye (SSRF se bachav)."""
    import ipaddress
    import socket
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError:
        return False        # resolve nahi hua: crawler khud fail karega
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            return True
    return False


def valid_url(u: str):
    pu = urlparse(u or "")
    ok = pu.scheme in ("http", "https") and bool(pu.netloc) and len(u) < 300
    if ok and os.getenv("BLOCK_PRIVATE_URLS") == "1" and is_private_host(pu.hostname or ""):
        return False
    return ok


def slug(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:30] or "site"


def autogen_busy() -> bool:
    return any(pr.poll() is None for pr in jobs.values())


def start_autogen(p, mode=""):
    """mode "" = full (re)generate, "update" = check the site for changes (tests untouched), "apply" = apply the approved changes."""
    (GEN / p["id"]).mkdir(parents=True, exist_ok=True)
    if not mode:
        (GEN / p["id"] / "_status.json").write_text(json.dumps({"state": "crawling", "msg": "Starting...", "ts": time.time()}))
    logf = open(GEN / p["id"] / "_autogen.log", "w", encoding="utf-8")
    jobs[p["id"]] = subprocess.Popen([sys.executable, str(STUDIO / "autogen.py")] + ([mode] if mode else []) + [p["id"], p["url"], p["name"]],
                                     cwd=ROOT, stdout=logf, stderr=subprocess.STDOUT,
                                     env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    logf.close()    # child ke paas apna handle hai; warna Windows par folder delete nahi hota


def create_project(name, url):
    name = (name or "").strip()
    if LOW_MEMORY and (running() or autogen_busy()):
        return None, "Server is busy (a test run or another project is being prepared). Try again in a minute."
    if not name or not valid_url(url):
        return None, ("Enter a project name and a full public URL starting with http:// or https:// "
                      "(localhost / private addresses are blocked on this server).")
    projects = load_projects()
    base = slug(name)
    pid, n = base, 2
    while any(p["id"] == pid for p in projects) or pid == "pdlc":
        pid, n = f"{base}-{n}", n + 1
    p = {"id": pid, "name": name[:60], "url": url.strip(), "created": time.time()}
    save_extra(projects + [p])
    start_autogen(p)
    return p, "Crawling the site and writing Playwright tests..."


def delete_project(pid):
    p = get_project(pid)
    if not p or p.get("builtin"):
        return False
    proc = jobs.pop(pid, None)
    if proc and proc.poll() is None:
        proc.terminate()
    save_extra([x for x in load_projects() if x["id"] != pid])
    for d in (GEN / pid, REPORTS / "projects" / pid):
        for _ in range(12):         # OneDrive/antivirus kabhi kuch pal folder pakad leta hai
            shutil.rmtree(d, ignore_errors=True)
            if not d.exists():
                break
            time.sleep(0.5)
    return True


def project_paths(pid):
    """pytest ke liye extra args + env + artifacts dir (default project = purane tests/)."""
    if pid == "pdlc":
        return [], {"TARGET_PROJECT": "pdlc"}, REPORTS / "artifacts"
    p = get_project(pid)
    suite = tdir(pid).relative_to(ROOT).as_posix()
    u = urlparse(p["url"])
    out = REPORTS / "projects" / pid
    out.mkdir(parents=True, exist_ok=True)
    return ([suite, "--base-url", f"{u.scheme}://{u.netloc}",
             "--output", f"reports/projects/{pid}/artifacts", f"--html=reports/projects/{pid}/report.html"],
            {"TARGET_PROJECT": pid}, out / "artifacts")


# ------------------------------------------------------------------ run state
CURRENT_RUN = REPORTS / "current_run.json"      # written when a run starts, removed when its report is saved
orphan = {"active": False}                      # True while we wait for a run that outlived a server restart
ORPHAN_QUIET = int(os.getenv("ORPHAN_QUIET", "90"))   # seconds without a new test result = the run is over


def running() -> bool:
    p = state["proc"]
    return (p is not None and p.poll() is None) or orphan["active"]


def read_live():
    rows = {}
    if LIVE.exists():
        for line in LIVE.read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(line)
                rows[r["id"]] = r  # same id across browsers: id already has [browser]
            except ValueError:
                pass
    return list(rows.values())


def norm(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


def art_dir():
    pid = (state.get("project") or DEFAULT_PROJECT)["id"]
    return REPORTS / "artifacts" if pid == "pdlc" else REPORTS / "projects" / pid / "artifacts"


def attach_artifacts(rows):
    art = art_dir()
    rel = art.relative_to(ROOT).as_posix()
    dirs = [d for d in art.iterdir() if d.is_dir()] if art.exists() else []
    for r in rows:
        if r["outcome"] != "failed":
            continue
        key = norm(r["id"])
        for d in dirs:
            if norm(d.name) == key or key.endswith(norm(d.name)) or norm(d.name).endswith(key):
                files = {f.suffix: f for f in d.iterdir()}
                r["artifacts"] = {
                    "screenshot": f"/{rel}/{d.name}/{files['.png'].name}" if ".png" in files else None,
                    "video": f"/{rel}/{d.name}/{files['.webm'].name}" if ".webm" in files else None,
                    "trace": f"/{rel}/{d.name}/{files['.zip'].name}" if ".zip" in files else None,
                }
                break
    return rows


LAB = REPORTS / "prompt_lab"
lab_job = {"proc": None, "id": None}


def lab_running() -> bool:
    return lab_job["proc"] is not None and lab_job["proc"].poll() is None


def lab_read(rid):
    f = LAB / f"{rid}.json"
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if d.get("state") == "running" and not (lab_running() and lab_job["id"] == rid):
        if time.time() - f.stat().st_mtime < 30:                      # server was restarted but the test process is still saving progress
            return d
        d["state"] = "interrupted"
        d.setdefault("error", "The test stopped before it finished (the dashboard server was restarted or the test process was closed).")
    return d


CASES_FILE = ROOT / "test_data" / "prompt_cases.json"       # saved prompt test cases (tracked in git, like any other test definition)


def cases_load():
    try:
        return json.loads(CASES_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def cases_save(rows):
    CASES_FILE.parent.mkdir(exist_ok=True)
    CASES_FILE.write_text(json.dumps(rows, indent=1, ensure_ascii=False), encoding="utf-8")


def cases_clean(body, existing=None):
    """Validates a prompt test case coming from the dashboard."""
    prompt = str(body.get("prompt") or "").strip()[:500]
    title = str(body.get("title") or "").strip()[:80]
    if not prompt or not title:
        return None, "A test case needs a title and a prompt."
    try:
        max_cost = min(200.0, max(0.1, float(body.get("max_cost") or 20)))
        timeout = min(3600, max(30, int(body.get("timeout") or 240)))
    except (TypeError, ValueError):
        return None, "Cost limit and wait time must be numbers."
    pri = str(body.get("priority") or "P2").upper()
    return {"title": title, "prompt": prompt, "project": str(body.get("project") or "")[:80], "priority": pri if pri in ("P1", "P2", "P3") else "P2",
            "keywords": ",".join(k.strip()[:40] for k in str(body.get("keywords") or "").split(",") if k.strip())[:300],
            "expect_gate": str(body.get("expect_gate") or "").strip()[:60], "max_cost": max_cost, "timeout": timeout,
            "watch_all": bool(body.get("watch_all")), "notes": str(body.get("notes") or "")[:300]}, ""


def cases_with_stats():
    rows = cases_load()
    runs = {}
    LAB.mkdir(parents=True, exist_ok=True)
    for f in sorted(LAB.glob("*.json")):
        d = lab_read(f.stem)
        if d and d.get("case"):
            cost = d.get("cost")
            if cost is None and isinstance(d.get("work_item"), dict):
                cost = d["work_item"].get("cost")
            runs.setdefault(d["case"], []).append({"id": d["id"], "state": d.get("state"), "cost": cost, "started": d.get("started"), "dry": d.get("dry"), "seconds": d.get("seconds")})
    for r in rows:
        real = [x for x in runs.get(r["id"], []) if not x["dry"]]
        r["runs"] = len(real)
        r["last"] = real[-1] if real else None
        r["history"] = [x["state"] for x in real[-5:]]
        costs = [x["cost"] for x in real if x["cost"] is not None]
        r["avg_cost"] = round(sum(costs) / len(costs), 2) if costs else None
    return rows


def lab_start(body):
    case = None
    if body.get("case_id"):
        case = next((c for c in cases_load() if c["id"] == body["case_id"]), None)
        if not case:
            return None, "That test case no longer exists."
        body = {**body, **{k: case[k] for k in ("prompt", "project", "keywords", "max_cost", "timeout", "watch_all")}}
    prompt = str(body.get("prompt") or "").strip()[:500]
    dry = bool(body.get("dry"))
    if not prompt:
        return None, "Write a prompt first."
    if not dry and not body.get("confirm"):
        return None, "Tick the confirmation: a real run creates a ticket on the site and costs money."
    if lab_running() or running():
        return None, "Another run is in progress. Wait for it to finish."
    try:
        max_cost = min(200.0, max(0.1, float(body.get("max_cost") or 20)))
        timeout = min(900, max(30, int(body.get("timeout") or 240)))
    except (TypeError, ValueError):
        return None, "Cost limit and timeout must be numbers."
    kws = ",".join(k.strip()[:40] for k in str(body.get("keywords") or "").split(",") if k.strip())[:300]
    rid = time.strftime("%Y%m%d-%H%M%S")
    LAB.mkdir(parents=True, exist_ok=True)
    (LAB / f"{rid}.json").write_text(json.dumps({"id": rid, "prompt": prompt, "state": "running", "started": time.time(), "dry": dry,
                                                 "timeline": [], "checks": [], "keywords": kws.split(",") if kws else [], "max_cost": max_cost,
                                                 "case": case["id"] if case else None, "case_title": case["title"] if case else None}), encoding="utf-8")
    cmd = [sys.executable, "-m", "pytest", "tests/test_ai_e2e.py", "-p", "no:cacheprovider", "--reruns", "0", "--video", "off", "--tracing", "off",
           "--screenshot", "off", f"--html=reports/prompt_lab/{rid}.html", "--output", "reports/prompt_lab/artifacts", "-q"]
    if body.get("headed"):
        cmd.append("--headed")
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1", "RUN_AI_E2E": "1", "PL_RUN_ID": rid, "AI_E2E_REQUEST": prompt,
           "AI_E2E_KEYWORDS": kws, "AI_E2E_MAX_COST": str(max_cost), "AI_E2E_TIMEOUT": str(timeout),
           "AI_E2E_PROJECT": str(body.get("project") or "")[:80], "PL_CASE_ID": case["id"] if case else "", "PL_CASE_TITLE": case["title"] if case else "",
           "AI_E2E_EXPECT_GATE": case["expect_gate"] if case else str(body.get("expect_gate") or "")[:60], "AI_E2E_WATCH_ALL": "1" if (body.get("watch_all") or body.get("ask_approve")) else "0", "AI_E2E_ASK_APPROVE": "1" if body.get("ask_approve") else "0",
           "AI_E2E_CONFIRM": "0" if dry else "1", "AI_E2E_DRY": "1" if dry else "0"}
    logf = open(LAB / f"{rid}.log", "w", encoding="utf-8")
    lab_job.update(proc=subprocess.Popen(cmd, cwd=ROOT, stdout=logf, stderr=subprocess.STDOUT, env=env), id=rid)
    logf.close()
    return rid, "Started"


def start_run(cfg: dict):
    with lock:
        if running():
            return False, "Already running"
        if LOW_MEMORY and autogen_busy():
            return False, "A project is being prepared right now. Wait until it shows Ready, then run."
        pid = cfg.get("project") or "pdlc"
        proj = get_project(pid)
        if not proj:
            return False, "Unknown project"
        if pid != "pdlc" and project_view(proj)["job"].get("state") != "ready":
            return False, "Tests for this project are not ready yet."
        extra, penv, _ = project_paths(pid)
        args = [sys.executable, "-m", "pytest"]
        ids = cfg.get("ids") or []
        args += [x for x in extra if not (ids and x == tdir(pid).relative_to(ROOT).as_posix())]   # run ONLY the chosen tests, not the whole folder
        if ids and pid == "pdlc":
            args += ids
        elif ids:                                   # generated project: many ids -> an args file (Windows command line limit)
            idf = REPORTS / "run_ids.txt"
            idf.write_text("\n".join(ids), encoding="utf-8")
            args += ["@" + str(idf)]
        if cfg.get("marker"):
            args += ["-m", cfg["marker"]]
        if cfg.get("keyword"):
            args += ["-k", cfg["keyword"]]
        for b in cfg.get("browsers") or ["chromium"]:
            args += ["--browser", b]
        workers = max(1, min(int(cfg.get("workers") or 1), 4))
        if workers > 1:
            args += ["-n", str(workers)]            # pytest-xdist: big public sites only (shared staging gets flaky under load)
        if cfg.get("headed") and os.getenv("HEADLESS_ONLY") != "1":
            args += ["--headed"]
        if cfg.get("slowmo"):
            args += ["--slowmo", str(int(cfg["slowmo"]))]
        args += ["--reruns", str(int(cfg.get("reruns", 1))), "-p", "no:logging", "-v"]
        if LOW_MEMORY or (pid != "pdlc" and not cfg.get("keep_video")):   # big public sites: videos/traces made 1 GB reports
            args += ["--video", "off", "--tracing", "off"]    # screenshot on failure stays   # -v: live console me har test ka naam
        REPORTS.mkdir(exist_ok=True)
        ai = bool(cfg.get("ai")) and pid == "pdlc"
        state["project"] = {"id": proj["id"], "name": proj["name"], "url": proj["url"]}
        # AI cost nap sirf PDLC project par (Cost & savings page us site ka hai)
        state["spend_before"], state["spend_after"] = (read_spend() if pid == "pdlc" else None), None
        state["budget_hit"] = None
        if ai and not state["spend_before"]:
            return False, "AI tests blocked: the site's Model spend could not be read, so the budget guard cannot be applied."
        state["measuring"] = bool(state["spend_before"])
        logf = open(LOG, "w", encoding="utf-8")
        logf.write("$ " + " ".join(args[2:]) + "\n")
        logf.flush()
        env = {"PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1", "RUN_AI_E2E": "1" if ai else "0", "STUDIO_RUN": "1", **penv}
        state["proc"] = subprocess.Popen(args, cwd=ROOT, stdout=logf, stderr=subprocess.STDOUT,
                                         env={**os.environ, **env})
        logf.close()
        state.update(started=time.time(), finished=None, config=cfg, selected=len(ids))
        try:
            CURRENT_RUN.write_text(json.dumps({"started": state["started"], "config": cfg, "project": state["project"]}), encoding="utf-8")
        except OSError:
            pass
        threading.Thread(target=watch, args=(state["proc"],), daemon=True).start()
        if ai and cfg.get("budget"):
            threading.Thread(target=budget_guard, args=(state["proc"], float(cfg["budget"]), state["spend_before"]),
                             daemon=True).start()
        return True, "started"


# ------------------------------------------------------------------ history + bug report
def load_history():
    try:
        return json.loads(HISTORY.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def record_history(rows):
    """Run khatam hone par summary history.json me jodta hai (max 30 runs). Issues hon to bug report khud banti hai."""
    if not rows:
        return
    cfg = state["config"] or {}
    run_dir = REPORTS / "history" / str(int(state["started"]))
    details = []
    for i, r in enumerate(rows[:2000]):
        shot = None
        src = (r.get("artifacts") or {}).get("screenshot")
        if src:  # artifacts folder agle run me saaf hota hai, isliye screenshot ki copy rakhte hain
            try:
                run_dir.mkdir(parents=True, exist_ok=True)
                shutil.copy(ROOT / src.lstrip("/"), run_dir / f"{i}.png")
                shot = f"/reports/history/{int(state['started'])}/{i}.png"
            except OSError:
                shot = None
        details.append({"id": r["id"], "outcome": r["outcome"], "duration": r["duration"],
                        "error": (r.get("error") or "")[:500], "shot": shot, "where": r.get("where")})
    count = lambda o: sum(1 for r in rows if r["outcome"] == o)
    entry = {
        "started": state["started"],
        "duration": round(max([r["ts"] for r in rows if "ts" in r] or [time.time()]) - state["started"], 1),
        "browsers": cfg.get("browsers") or ["chromium"], "headed": bool(cfg.get("headed")),
        "scope": cfg.get("marker") or ("selected" if cfg.get("keyword") else "all"),
        "total": len(rows), "passed": count("passed"), "failed": count("failed"),
        "other": len(rows) - count("passed") - count("failed"),
        "failures": [r["id"] for r in rows if r["outcome"] == "failed"][:20],
        "cost": cost_info(), "budget_hit": state.get("budget_hit"), "results": details,
        "project": state.get("project") or {k: DEFAULT_PROJECT[k] for k in ("id", "name", "url")},
    }
    if entry["failed"]:
        try:
            entry["report"] = bugreport.save(entry)    # auto: report taiyaar (bhejna user ke click par)
        except Exception as e:  # noqa: BLE001
            entry["report_error"] = str(e)[:200]
    HISTORY.write_text(json.dumps((load_history() + [entry])[-30:], indent=1), encoding="utf-8")


def read_spend():
    """studio/spend.py chalakar site ka 'Model spend' padhta hai. Fail ho to None."""
    try:
        out = subprocess.run([sys.executable, str(STUDIO / "spend.py")], capture_output=True, text=True,
                             timeout=60, cwd=ROOT, env={**os.environ, "PYTHONIOENCODING": "utf-8"}).stdout
        d = json.loads(out.strip().splitlines()[-1])
        return d if "spend" in d else None
    except Exception:
        return None


def cost_info():
    b, a = state.get("spend_before"), state.get("spend_after")
    if not b:
        return {"available": False}
    info = {"available": True, "before": b["spend"], "calls_before": b["calls"], "done": bool(a)}
    if a:
        info.update(after=a["spend"], delta=round(a["spend"] - b["spend"], 2), calls=a["calls"] - b["calls"])
    return info


def finish():
    """Run khatam hone par ek hi baar history likhta hai (watcher thread ya status dono se safe)."""
    with lock:
        if state["started"] and not state["finished"] and not running() and not state.get("measuring"):
            state["finished"] = time.time()
            record_history(attach_artifacts(read_live()))
            try:
                CURRENT_RUN.unlink()
            except OSError:
                pass


def budget_guard(proc, budget, before, every=15):
    """Run ke dauran har ~15s site ka spend padhta hai; budget paar hote hi run rok deta hai."""
    while proc.poll() is None:
        time.sleep(every)
        if proc.poll() is not None:
            break
        cur = read_spend()
        if cur and cur["spend"] - before["spend"] > budget:
            state["budget_hit"] = {"budget": budget, "spent": round(cur["spend"] - before["spend"], 2)}
            proc.terminate()
            break


def watch(proc):
    proc.wait()
    if state.get("spend_before"):
        state["spend_after"] = read_spend()
    state["measuring"] = False
    finish()


def case_info(pid, fn):
    """Everything about one test function: ID, priority, type, what it checks, steps, expected result and its code."""
    import ast
    if not re.fullmatch(r"test_\w+", fn or ""):
        return None
    if pid == "pdlc":
        from utils.test_catalog_data import CATALOG
        files = sorted((ROOT / "tests").glob("test_*.py"))
        meta = CATALOG.get(fn)
        info = {"id": meta[0], "priority": meta[1], "type": meta[2]} if meta else {"id": "", "priority": "", "type": ""}
        from utils.test_catalog_details import DETAILS
        d = DETAILS.get(fn)
        if d:
            info["objective"], info["steps"], info["expected"] = d[0], [x.strip() for x in d[1].split("|")], d[2]
    else:
        import autogen
        files = sorted(tdir(pid).glob("test_*.py"))
        c = autogen.CASES.get(fn)
        if c is None and (SUITES / pid / "catalog.py").exists():
            import importlib.util
            spec = importlib.util.spec_from_file_location("suite_catalog_" + pid, SUITES / pid / "catalog.py")
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            c = mod.CASES.get(fn)
        info = ({"id": c[0], "priority": c[1], "type": c[2], "suite": c[3], "title": c[4], "objective": c[5], "steps": c[6], "expected": c[7]}
                if c else {"id": "", "priority": "", "type": ""})
    for path in files:
        text = path.read_text(encoding="utf-8")
        for node in ast.parse(text).body:
            if isinstance(node, ast.FunctionDef) and node.name == fn:
                lines = text.split(chr(10))
                first = min([d.lineno for d in node.decorator_list] + [node.lineno])
                info["code"] = chr(10).join(lines[first - 1:node.end_lineno])
                info["file"] = path.relative_to(ROOT).as_posix()
                doc = ast.get_docstring(node)
                if doc and not info.get("objective"):
                    info["objective"] = doc.strip()
                info.setdefault("title", fn.replace("test_", "", 1).replace("_", " ").capitalize())
                return info
    return None


def project_of_results(rows):
    """Which project do these results belong to? The server forgets its state on restart, so work it out from the test ids:
    generated/<project>/... -> that project, tests/... -> the PDLC suite. None when there are no results."""
    if state.get("project"):
        return state["project"]
    if not rows:
        return None
    m = re.match(r"(?:generated|suites)/([^/]+)/", rows[0]["id"].replace("\\", "/"))
    if m:
        p = get_project(m.group(1))
        return {"id": m.group(1), "name": (p or {}).get("name", m.group(1)), "url": (p or {}).get("url", "")}
    return DEFAULT_PROJECT


def status():
    rows = attach_artifacts(read_live())
    proj = project_of_results(rows)
    bugreport.enrich_where((proj or DEFAULT_PROJECT)["id"], rows)
    if not running():
        finish()
    log = LOG.read_text(encoding="utf-8", errors="replace")[-6000:] if LOG.exists() else ""
    pid = (proj or DEFAULT_PROJECT)["id"]
    rep = REPORTS / "report.html" if pid == "pdlc" else REPORTS / "projects" / pid / "report.html"
    planned = 0
    try:
        planned = int(json.loads((REPORTS / "run_plan.json").read_text(encoding="utf-8")).get("total", 0)) if running() else 0
    except (OSError, ValueError):
        pass
    return {"running": running(), "started": state["started"], "finished": state["finished"], "planned": planned,
            "config": state["config"], "results": rows, "cost": cost_info(), "budget_hit": state.get("budget_hit"),
            "project": proj, "log": log,
            "report": ("/" + rep.relative_to(ROOT).as_posix()) if rep.exists() else None}


def entry_by_started(started):
    return next((e for e in load_history() if abs(e["started"] - float(started)) < 0.01), None)


# ------------------------------------------------------------------ http
def studio_workflows(h):
    """Read-only: every Studio workflow with the problems the functional tests catch (needs STUDIO_ADMIN_* in .env)."""
    import re as _re
    sys.path.insert(0, str(SUITES / "studio-demo"))
    try:
        import studio_helpers as S
        st, d, _ = S.login()
        if st != 200:
            return h.js({"error": f"Studio login failed (HTTP {st}). Check STUDIO_ADMIN_EMAIL / STUDIO_ADMIN_PASSWORD in .env."}, 200)
        tok = d["access_token"]
        G = lambda p: S.call("GET", p, tok)[1]
        skills = {x["key"] for x in G("/skills")}
        pbs = {x["key"]: G("/playbooks/" + x["key"])["published"] for x in G("/playbooks")}
        ev = S.verify_evidence(G, pbs)
        seen = {}  # (playbook, step label) -> evidence of the verifier in real runs
        for r in ev["runs"]:
            for lab, st in r["steps"].items():
                if st["verified"]:
                    seen[(r["playbook"], lab)] = {"ok": st["ok"], "message": st["message"], "run": r["title"]}
        agents = {a["key"] for a in G("/agents")} if isinstance(G("/agents"), list) else set()
        out = []
        for pl in G("/playbooks"):
            pb = pbs[pl["key"]]
            nodes, edges = pb["flow"]["nodes"], pb["flow"].get("edges") or []
            ids = [n["id"] for n in nodes]
            items, verified_steps = [], 0
            for i, n in enumerate(nodes):
                if n["type"] == "start":
                    continue
                if n["type"] == "step":
                    gates = []
                    j = i + 1
                    while j < len(nodes) and nodes[j]["type"] == "gate":
                        gates.append(nodes[j]); j += 1
                    node_ver = n.get("agent_key") == "verifier" or "verify" in (n.get("skill_key") or "") or any(g.get("kind") in ("M", "R") for g in gates)
                    e = seen.get((pl["key"], n["label"]))
                    probs = []
                    if n.get("skill_key") and n["skill_key"] not in skills:
                        probs.append({"id": "TC-STU-FUN-009", "text": f"Skill '{n['skill_key']}' does not exist, this step cannot run."})
                    if e and e["ok"] is False:
                        probs.append({"id": "TC-STU-FUN-011", "text": "The verifier ran after this step but gave no valid verdict ('" + e["message"][:110] + "'), so a person had to take over."})
                    state = "bad" if (e and e["ok"] is False) else "ok" if (e or node_ver) else "none"
                    auto = state != "none"
                    verified_steps += bool(e or node_ver)
                    items.append({"type": "step", "label": n["label"], "skill": n.get("skill_key"), "agent": n.get("agent_key"), "auto": auto, "ver": state, "ver_run": (e or {}).get("run"), "ver_msg": (e or {}).get("message"), "node_ver": node_ver, "problems": probs})
                elif n["type"] == "gate":
                    k = n.get("kind")
                    probs = []
                    if k == "H" and not n.get("roles"):
                        probs.append({"id": "TC-STU-FUN-009", "text": "Human gate without a role, nobody can approve it."})
                    items.append({"type": "gate", "label": n["label"], "kind": k, "roles": n.get("roles") or [], "quorum": (n.get("quorum") or {}).get("k"), "reject": (n.get("on_reject") or {}).get("action"), "problems": probs})
                else:
                    items.append({"type": n["type"], "label": n["label"], "problems": []})
            nsteps = sum(1 for x in items if x["type"] == "step")
            out.append({"key": pl["key"], "name": pb.get("name"), "when": pb.get("when_to_use"), "steps": nsteps, "verified": verified_steps,
                        "items": items, "pdf": pl["key"] in ("pdlc", "enhancement")})
        # runs whose agent said fail but that still finished "succeeded"
        runs = []
        for p in G("/projects"):
            for r in G(f"/projects/{p['id']}/runs"):
                if r["status"] != "succeeded":
                    continue
                run = G("/runs/" + r["id"])
                for stp in run["steps"]:
                    sm = stp.get("summary") or ""
                    if stp["status"] == "done" and _re.search(r"verdict(?: is|:)\s*\**\s*(?:fail|no-go)|back to build|\bno-go\b", sm, _re.I):
                        runs.append({"project": p["name"], "run": run["title"], "step": stp["node_id"], "said": sm[:220], "id": "TC-STU-FUN-003"})
        out.sort(key=lambda w: (not w["pdf"], w["key"]))
        return h.js({"workflows": out, "bad_runs": runs, "agents": sorted(agents)[:60], "verifier_since": ev["cutoff"]})
    except Exception as e:  # noqa: BLE001
        return h.js({"error": f"{type(e).__name__}: {e}"}, 200)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, body: bytes, ctype="application/json"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def js(self, obj, code=200):
        self.send(code, json.dumps(obj).encode())

    def do_GET(self):
        u = urlparse(self.path)
        path, q = unquote(u.path), {k: v[0] for k, v in parse_qs(u.query).items()}
        if path in ("/", "/index.html"):
            return self.send(200, (STUDIO / "index.html").read_bytes(), "text/html; charset=utf-8")
        if path == "/api/info":
            return self.js({"headless_only": os.getenv("HEADLESS_ONLY") == "1", "ok": True})
        if path == "/api/status":
            return self.js(status())
        if path == "/api/history":
            hist = load_history()
            for e in hist:
                bugreport.enrich_where((e.get("project") or {}).get("id"), e.get("results"))
            return self.send(200, json.dumps(hist).encode())
        if path == "/api/projects":
            return self.js([project_view(p) for p in load_projects()])
        if path == "/api/projects/update":
            pr = get_project(q.get("id"))
            f = GEN / (pr["id"] if pr else "_none") / "_update.json"
            try:
                return self.js(json.loads(f.read_text(encoding="utf-8")))
            except (OSError, ValueError):
                return self.js({"state": "none"})
        if path == "/api/prompt-lab/runs":
            LAB.mkdir(parents=True, exist_ok=True)
            out = []
            for f in sorted(LAB.glob("*.json"), reverse=True)[:30]:
                d = lab_read(f.stem)
                if d:
                    row = {k: d.get(k) for k in ("id", "prompt", "state", "started", "seconds", "cost", "dry")}
                    if row["cost"] is None and isinstance(d.get("work_item"), dict):
                        row["cost"] = d["work_item"].get("cost")
                    wi = d.get("work_item")
                    if isinstance(wi, dict):
                        row["cycle"] = {"status": wi.get("status"), "at": wi.get("curLabel"), "progress": wi.get("progress"), "key": wi.get("key"), "calls": wi.get("calls")}
                    out.append(row)
            return self.js(out)
        if path == "/api/prompt-lab/item":
            wid = q.get("wid", "")
            if not re.fullmatch(r"W\d{1,6}", wid):
                return self.js({"error": "bad id"}, 400)
            try:
                import urllib.request
                u = DEFAULT_PROJECT["url"].rstrip("/") + "/api/work/" + wid
                return self.js(json.loads(urllib.request.urlopen(u, timeout=20).read()))
            except Exception:  # noqa: BLE001
                return self.js({"error": "site not reachable"}, 502)
        if path == "/api/prompt-lab/traces":
            wid = q.get("wid", "")
            if not re.fullmatch(r"W\d{1,6}", wid):
                return self.js({"error": "bad id"}, 400)
            try:
                import urllib.request
                u = DEFAULT_PROJECT["url"].rstrip("/") + "/api/traces"
                rows = json.loads(urllib.request.urlopen(u, timeout=30).read())
                return self.js(sorted([r for r in rows if r.get("wi") == wid], key=lambda r: r.get("t", 0)))
            except Exception:  # noqa: BLE001
                return self.js({"error": "site not reachable"}, 502)
        if path == "/api/prompt-cases":
            return self.js(cases_with_stats())
        if path == "/api/prompt-lab/pending":
            rid = lab_job["id"]
            d = lab_read(rid) if (rid and lab_running()) else None
            return self.js({"id": rid, "pending": (d or {}).get("pending"), "prompt": (d or {}).get("prompt")})
        if path == "/api/studio/workflows":
            return studio_workflows(self)
        if path == "/api/studio/functional":
            f = ROOT / "reports" / "studio_functional_last.json"
            return self.js(json.loads(f.read_text(encoding="utf-8")) if f.exists() else {})
        if path == "/api/prompt-lab/gateway":
            try:
                import urllib.request
                u = DEFAULT_PROJECT["url"].rstrip("/") + "/api/gateway"
                gw = json.loads(urllib.request.urlopen(u, timeout=20).read())
            except Exception:  # noqa: BLE001
                return self.js({"error": "site not reachable"}, 502)
            strip = lambda m: re.sub(r"\s*\(.*\)$", "", str(m or ""))
            mism = []
            for tier, cfg in (gw.get("tiers") or {}).items():
                for ep, e in (gw.get("endpoints") or {}).items():
                    if e.get("phase"):                      # on-prem is a future target, not a live route
                        continue
                    used = (e.get("models") or {}).get(tier)
                    if used and strip(used) != strip(cfg.get("model")):
                        mism.append({"tier": tier, "setting": cfg.get("model"), "endpoint": e.get("label"), "endpoint_model": used})
            return self.js({"tiers": gw.get("tiers"), "use": gw.get("use"), "rules": gw.get("rules"), "mismatch": mism,
                            "endpoints": {k: {"label": v.get("label"), "models": v.get("models"), "inrPerCall": v.get("inrPerCall")} for k, v in (gw.get("endpoints") or {}).items()}})
        if path == "/api/prompt-lab/projects":
            try:
                import urllib.request
                u = DEFAULT_PROJECT["url"].rstrip("/") + "/api/bootstrap"
                bs = json.loads(urllib.request.urlopen(u, timeout=20).read())
                return self.js([{"id": x.get("id"), "name": x.get("name") or x.get("title")} for x in bs.get("projects", [])])
            except Exception:  # noqa: BLE001
                return self.js([])
        if path == "/api/prompt-lab/run":
            rid = q.get("id", "")
            d = lab_read(rid) if re.fullmatch(r"[\d-]{15}", rid) else None
            return self.js(d, 200) if d else self.js({"error": "not found"}, 404)
        if path == "/api/test-case":
            ci = case_info(q.get("project") or "pdlc", q.get("fn", ""))
            return self.js(ci, 200) if ci else self.js({"error": "test not found"}, 404)
        if path == "/api/project-file":
            name = q.get("name", "")
            if q.get("id") and get_project(q["id"]) and (name in ("test_auto.py", "site_map.json", "TEST_CASES.md") or re.fullmatch(r"(common|test_\w+)\.py", name)):
                f = tdir(q["id"]) / name
                if q["id"] == "pdlc":                       # hand-written suite: its catalogue lives in docs/
                    doc = ROOT / "docs" / "TEST_CASES_PDLC.md"
                    if name == "TEST_CASES.md" and doc.exists():
                        return self.send(200, doc.read_bytes(), "text/plain; charset=utf-8")
                    if name == "test_auto.py":              # read-only view of the hand-written test files and page objects
                        files = sorted((ROOT / "tests").glob("test_*.py")) + [ROOT / "conftest.py"]
                        txt = ("\n\n").join(f"# {'=' * 20} {p.relative_to(ROOT).as_posix()} {'=' * 20}\n" + p.read_text(encoding="utf-8")
                                             for p in files if p.exists() and p.name != "test_studio_ui.py")
                        return self.send(200, txt.encode("utf-8"), "text/plain; charset=utf-8")
                    return self.send(404, b"not found", "text/plain")
                if name == "test_auto.py":                  # one read-only view of all the generated modules
                    parts = [(tdir(q["id"]) / "common.py")] + sorted(tdir(q["id"]).glob("test_*.py"))
                    txt = ("\n\n").join(f"# {'=' * 20} {p.name} {'=' * 20}\n" + p.read_text(encoding="utf-8") for p in parts if p.exists())
                    return self.send(200, txt.encode("utf-8"), "text/plain; charset=utf-8")
                if f.exists():
                    return self.send(200, f.read_bytes(), "text/plain; charset=utf-8")
            return self.send(404, b"not found", "text/plain")
        if path == "/api/tests":
            pid = q.get("project") or "pdlc"
            if not running() and get_project(pid):
                extra, penv, _ = project_paths(pid)
                paths = [] if pid == "pdlc" else extra[:3]     # generated/<id> --base-url <url>
                subprocess.run([sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:logging", *paths],
                               cwd=ROOT, capture_output=True, env={**os.environ, **penv, "STUDIO_COLLECT": "1"})
            return self.send(200, COLLECTED.read_bytes() if COLLECTED.exists() else b"[]")
        if path == "/api/report":
            e = entry_by_started(q.get("started", "0"))
            if not e:
                return self.js({"error": "Run is still being recorded, try again in a few seconds."}, 404)
            b = bugreport.build(e)
            urls = e.get("report") or bugreport.save(e)
            shot_uri = lambda s: bugdoc.data_uri(ROOT / s.lstrip("/"))
            return self.js({"subject": b["subject"], "html": bugdoc.full_html(e, shot_loader=shot_uri, all_pages=False), "text": b["text"],
                            "short": bugdoc.short_email(e), "issues": b["issues"],
                            "urls": urls, "mail": bugreport.smtp_config(), "project": bugreport.project_of(e)})
        if path == "/api/report-file":            # full details as a download: md / html / pdf
            e = entry_by_started(q.get("started", "0"))
            fmt = q.get("fmt", "")
            if not e or fmt not in ("md", "html", "pdf"):
                return self.js({"error": "report or format not found"}, 404)
            stem = re.sub(r"[^A-Za-z0-9_-]+", "-", (bugreport.project_of(e)["name"] + "-bug-report")).strip("-")
            out = REPORTS / "bug_reports" / str(int(e["started"]))
            out.mkdir(parents=True, exist_ok=True)
            shot_uri = lambda s: bugdoc.data_uri(ROOT / s.lstrip("/"))
            if fmt == "md":
                data, ctype = bugdoc.markdown(e).encode("utf-8"), "text/markdown; charset=utf-8"
            else:
                htm = bugdoc.full_html(e, shot_loader=shot_uri)
                if fmt == "html":
                    data, ctype = htm.encode("utf-8"), "text/html; charset=utf-8"
                else:
                    src, dst = out / "report_full.html", out / "report.pdf"
                    src.write_text(htm, encoding="utf-8")
                    try:
                        subprocess.run([sys.executable, str(STUDIO / "make_pdf.py"), str(src), str(dst)], check=True,
                                       timeout=120, capture_output=True)
                    except Exception as ex:  # noqa: BLE001
                        return self.js({"error": "Could not make the PDF: " + str(ex)[:200]}, 500)
                    data, ctype = dst.read_bytes(), "application/pdf"
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Content-Disposition", f'attachment; filename="{stem}.{fmt}"')
            self.end_headers()
            self.wfile.write(data)
            return
        if path == "/api/coverage":
            pid = q.get("project") or "pdlc"
            if pid != "pdlc" and not get_project(pid):
                return self.send(200, b"{}")
            f = REPORTS / "control_coverage.json" if pid == "pdlc" else REPORTS / "projects" / pid / "control_coverage.json"
            return self.send(200, f.read_bytes() if f.exists() else b"{}")
        if path == "/api/live":
            f = REPORTS / "live" / "current.json"
            return self.send(200, f.read_bytes() if f.exists() else b"{}")
        if path.startswith("/reports/"):
            f = (ROOT / path.lstrip("/")).resolve()
            if REPORTS in f.parents and f.is_file():
                return self.send(200, f.read_bytes(), mimetypes.guess_type(f.name)[0] or "application/octet-stream")
        self.send(404, b'{"error":"not found"}')

    def do_POST(self):
        path = urlparse(self.path).path
        n = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(n) or b"{}")
        if path == "/api/run":
            ok, msg = start_run(body)
            return self.js({"ok": ok, "message": msg}, 200 if ok else 409)
        if path == "/api/stop":
            p = state["proc"]
            if p is not None and p.poll() is None:
                p.terminate()
            return self.js({"ok": True})
        if path == "/api/projects":
            p, msg = create_project(body.get("name"), body.get("url"))
            return self.js({"ok": bool(p), "message": msg, "project": p}, 200 if p else 400)
        if path == "/api/projects/regenerate":
            p = get_project(body.get("id"))
            if not p or p.get("builtin"):
                return self.js({"ok": False, "message": "Not found"}, 404)
            if LOW_MEMORY and (running() or autogen_busy()):
                return self.js({"ok": False, "message": "Server is busy, try again in a minute."}, 409)
            start_autogen(p)
            return self.js({"ok": True})
        if path in ("/api/projects/update-check", "/api/projects/update-apply"):
            pr = get_project(body.get("id"))
            if not pr or pr.get("builtin"):
                return self.js({"ok": False, "message": "Not found"}, 404)
            if running() or autogen_busy():
                return self.js({"ok": False, "message": "Something is already running (a test run or another project job). Try again in a minute."}, 409)
            if path.endswith("check"):
                sf = GEN / pr["id"] / "_status.json"
                try:
                    prev = json.loads(sf.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    prev = {}
                (GEN / pr["id"] / "_update.json").unlink(missing_ok=True)       # never show an old result for a new check
                sf.write_text(json.dumps({**prev, "state": "crawling", "msg": "Checking the site for changes (your tests are not touched)", "ts": time.time()}))
                start_autogen(pr, "update")
            else:
                ids = [x for x in (body.get("apply") or []) if isinstance(x, str)]
                (GEN / pr["id"] / "_update_decisions.json").write_text(json.dumps(ids), encoding="utf-8")
                (GEN / pr["id"] / "_status.json").write_text(json.dumps({"state": "generating", "msg": "Applying the approved changes", "ts": time.time()}))
                start_autogen(pr, "apply")
            return self.js({"ok": True})
        if path == "/api/prompt-cases":
            rows = cases_load()
            clean, err = cases_clean(body)
            if not clean:
                return self.js({"ok": False, "message": err}, 400)
            cur = next((c for c in rows if c["id"] == body.get("id")), None) if body.get("id") else None
            if cur:
                cur.update(clean)
            else:
                n = 1 + max([int(re.sub(r"\D", "", c["id"]) or 0) for c in rows] + [1])       # TC-AI-001 is the built-in prompt test
                cur = {"id": f"TC-AI-{n:03d}", "created": time.time(), **clean}
                rows.append(cur)
            cases_save(rows)
            return self.js({"ok": True, "case": cur})
        if path == "/api/prompt-cases/delete":
            cases_save([c for c in cases_load() if c["id"] != body.get("id")])
            return self.js({"ok": True})
        if path == "/api/prompt-lab/run":
            rid, msg = lab_start(body)
            return self.js({"ok": bool(rid), "id": rid, "message": msg}, 200 if rid else 400)
        if path == "/api/prompt-lab/decision":
            rid = str(body.get("id") or "")
            if not re.fullmatch(r"[\d-]{15}", rid) or not lab_running() or lab_job["id"] != rid:
                return self.js({"ok": False, "message": "That run is not waiting for an answer."}, 400)
            decision = "approve" if body.get("decision") == "approve" else "stop"
            (LAB / f"{rid}.decision.json").write_text(json.dumps({"decision": decision, "note": str(body.get("note") or "")[:300]}), encoding="utf-8")
            return self.js({"ok": True})
        if path == "/api/prompt-lab/stop":
            if lab_running():
                lab_job["proc"].terminate()
            return self.js({"ok": True})
        if path == "/api/projects/delete":
            return self.js({"ok": delete_project(body.get("id"))})
        if path == "/api/report-delete":
            try:
                started = float(body.get("started", 0))
            except (TypeError, ValueError):
                return self.js({"ok": False, "message": "Bad request"}, 400)
            if running() and abs((state.get("started") or 0) - started) < 0.01:
                return self.js({"ok": False, "message": "This run is still in progress."}, 409)
            hist = load_history()
            keep = [e for e in hist if abs(e["started"] - started) >= 0.01]
            if len(keep) == len(hist):
                return self.js({"ok": False, "message": "Report not found (already deleted?)."}, 404)
            HISTORY.write_text(json.dumps(keep, indent=1), encoding="utf-8")
            for sub in ("bug_reports", "history"):          # the report files and the failure screenshots of that run
                shutil.rmtree(REPORTS / sub / str(int(started)), ignore_errors=True)
            return self.js({"ok": True, "message": "Report deleted."})
        if path == "/api/mail-send":
            e = entry_by_started(body.get("started", 0))
            if not e:
                return self.js({"ok": False, "message": "Run not found"}, 404)
            try:
                return self.js({"ok": True, "message": bugreport.send(e, body.get("to", ""))})
            except Exception as ex:  # noqa: BLE001
                return self.js({"ok": False, "message": str(ex)[:300]}, 400)
        self.send(404, b"{}")


def bootstrap_seeds():
    """Render free plan: disk restart par saaf ho jati hai. Seed projects ko wapas jodo aur unke tests
    dobara banao (ek-ek karke, run ke beech me nahi). Sirf SEED_PROJECTS=1 par chalta hai."""
    if os.getenv("SEED_PROJECTS") != "1":
        return
    try:
        seeds = json.loads(SEED_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    projects = load_projects()
    known = {p["id"] for p in projects}
    added = [dict(s, created=time.time()) for s in seeds if s["id"] not in known and valid_url(s["url"])]
    if added:
        save_extra(projects + added)
    pending = [p for p in load_projects() if not p.get("builtin")
               and not list((GEN / p["id"]).glob("test_*.py"))]
    for p in pending:
        (GEN / p["id"]).mkdir(parents=True, exist_ok=True)
        (GEN / p["id"] / "_status.json").write_text(
            json.dumps({"state": "queued", "msg": "Queued: rebuilding tests after a server restart", "ts": time.time()}))

    def worker():
        for p in pending:
            while running():            # chalte test run ke beech me crawl nahi
                time.sleep(5)
            start_autogen(p)
            jobs[p["id"]].wait()
    if pending:
        threading.Thread(target=worker, daemon=True).start()


def recover_orphan_run():
    """If the server was restarted while a run was going, that run kept going but nobody was left to write its
    report. Pick it up: wait until it has gone quiet, then save its history entry and bug report."""
    if not CURRENT_RUN.exists():
        return
    try:
        info = json.loads(CURRENT_RUN.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    if any(abs(e["started"] - info["started"]) < 0.01 for e in load_history()):
        CURRENT_RUN.unlink(missing_ok=True)
        return
    orphan["active"] = True
    state.update(started=info["started"], finished=None, config=info.get("config") or {}, project=info.get("project"))
    state["spend_before"] = state["spend_after"] = None
    state["measuring"] = False

    def worker():
        deadline = time.time() + 3600
        while time.time() < deadline:
            last = LIVE.stat().st_mtime if LIVE.exists() else 0
            if time.time() - max(last, info["started"]) > ORPHAN_QUIET:
                break
            time.sleep(3)
        orphan["active"] = False
        finish()
    threading.Thread(target=worker, daemon=True).start()


if __name__ == "__main__":
    recover_orphan_run()
    bootstrap_seeds()
    port = int(os.getenv("PORT", "8899"))          # Render PORT deta hai
    host = os.getenv("HOST", "127.0.0.1")          # server par HOST=0.0.0.0
    print(f"QA Studio running -> http://{host}:{port}   (Ctrl+C to stop)", flush=True)
    ThreadingHTTPServer((host, port), Handler).serve_forever()
