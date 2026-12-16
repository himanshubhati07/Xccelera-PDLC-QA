"""QA Studio backend (stdlib only). Run:  python studio/server.py  ->  http://localhost:8899"""
import datetime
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


def cost_switches(pid: str, cfg: dict) -> dict:
    """The three cost switches of a Studio run. Always set explicitly (0 or 1), so .env can never turn one on silently."""
    if pid == "pdlc":
        return {}
    return {"STUDIO_E2E_AI": "1" if cfg.get("st_ai") else "0", "STUDIO_E2E_WRITE": "1" if cfg.get("st_write") else "0",
            "STUDIO_E2E_FULL": "1" if cfg.get("st_full") else "0"}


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


LIVE_META = REPORTS / "live" / "current.json"


def live_state() -> bytes:
    """Live-view metadata. A leftover 'running' from a stopped or crashed run must never look live."""
    try:
        d = json.loads(LIVE_META.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return b"{}"
    if d.get("state") == "running" and (not running() or time.time() - float(d.get("ts") or 0) > 900):
        d["state"] = "idle"
    return json.dumps(d).encode()


def live_reset() -> None:
    """Mark the live view idle (the run was stopped, or the server just started)."""
    try:
        d = json.loads(LIVE_META.read_text(encoding="utf-8"))
        d["state"] = "idle"
        LIVE_META.write_text(json.dumps(d), encoding="utf-8")
    except (OSError, ValueError):
        pass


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
                                                 "case": case["id"] if case else None, "case_title": case["title"] if case else None,
                                                 "test_project": str(body.get("test_project") or "")[:60] or None}), encoding="utf-8")
    cmd = [sys.executable, "-m", "pytest", "tests/test_ai_e2e.py", "-p", "no:cacheprovider", "--reruns", "0", "--video", "off", "--tracing", "off",
           "--screenshot", "off", f"--html=reports/prompt_lab/{rid}.html", "--output", "reports/prompt_lab/artifacts", "-q"]
    if body.get("headed"):
        cmd.append("--headed")
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1", "RUN_AI_E2E": "1", "PL_RUN_ID": rid, "AI_E2E_REQUEST": prompt,
           "AI_E2E_KEYWORDS": kws, "AI_E2E_MAX_COST": str(max_cost), "AI_E2E_TIMEOUT": str(timeout),
           "AI_E2E_PROJECT": str(body.get("project") or "")[:80], "PL_CASE_ID": case["id"] if case else "", "PL_CASE_TITLE": case["title"] if case else "",
           "AI_E2E_TEST_PROJECT": str(body.get("test_project") or "")[:60], "AI_E2E_EXPECT_GATE": case["expect_gate"] if case else str(body.get("expect_gate") or "")[:60], "AI_E2E_WATCH_ALL": "1" if (body.get("watch_all") or body.get("ask_approve")) else "0", "AI_E2E_ASK_APPROVE": "1" if body.get("ask_approve") else "0",
           "AI_E2E_CONFIRM": "0" if dry else "1", "AI_E2E_DRY": "1" if dry else "0"}
    logf = open(LAB / f"{rid}.log", "w", encoding="utf-8")
    lab_job.update(proc=subprocess.Popen(cmd, cwd=ROOT, stdout=logf, stderr=subprocess.STDOUT, env=env), id=rid)
    logf.close()
    return rid, "Started"


TP_FILE = ROOT / "test_data" / "test_projects.json"      # level 2: a "test project" = one testing effort inside a project (tracked in git)


def tp_load() -> dict:
    try:
        d = json.loads(TP_FILE.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def tp_save(d: dict) -> None:
    TP_FILE.parent.mkdir(parents=True, exist_ok=True)
    TP_FILE.write_text(json.dumps(d, indent=1, ensure_ascii=False), encoding="utf-8")


def tp_list(pid: str) -> list:
    """Test projects of one project, each with its own run stats (read from history, filtered by test_project)."""
    hist = load_history()
    out = []
    for t in tp_load().get(pid, []):
        runs = [e for e in hist if (e.get("project") or {}).get("id", "pdlc") == pid and e.get("test_project") == t["id"]]
        last = runs[-1] if runs else None
        out.append({**t, "runs": len(runs),
                    "last": ({"started": last["started"], "passed": last["passed"], "failed": last["failed"], "total": last["total"]} if last else None)})
    return out


# ---------------------------------------------------------------- manual test cases (written by a tester, results marked by hand)
MAN_FILE = Path(os.getenv("MANUAL_CASES_FILE") or ROOT / "test_data" / "manual_cases.json")
MAN_PRI = ("P1", "P2", "P3")
MAN_TYPES = ("functional", "ui", "api", "security", "performance", "accessibility", "data", "regression", "other")
MAN_STATUS = ("passed", "failed", "blocked", "skipped")


def man_load() -> dict:
    try:
        d = json.loads(MAN_FILE.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def man_save(d: dict) -> None:
    MAN_FILE.parent.mkdir(parents=True, exist_ok=True)
    MAN_FILE.write_text(json.dumps(d, indent=1, ensure_ascii=False), encoding="utf-8")


def man_list(pid: str) -> list:
    return man_load().get(pid, [])


def _clean(v, n: int) -> str:
    return re.sub(r"[ \t]+", " ", str(v or "")).strip()[:n]


def man_upsert(body: dict):
    pid = str(body.get("project") or "")
    if not get_project(pid):
        return None, "Unknown project"
    title = _clean(body.get("title"), 150)
    if len(title) < 5:
        return None, "Give the test case a clear title (at least 5 characters)."
    steps = [_clean(x, 300) for x in (body.get("steps") or []) if _clean(x, 300)][:30]
    if not steps:
        return None, "Add at least one step."
    expected = _clean(body.get("expected"), 500)
    if len(expected) < 3:
        return None, "Write the expected result."
    pri = str(body.get("priority") or "P2").upper()
    typ = str(body.get("type") or "functional").lower()
    if pri not in MAN_PRI or typ not in MAN_TYPES:
        return None, "Bad priority or type."
    tp = str(body.get("tp") or "")
    if tp and tp not in {t["id"] for t in tp_load().get(pid, [])}:
        tp = ""
    data = man_load()
    rows = data.setdefault(pid, [])
    cid = str(body.get("id") or "")
    row = next((r for r in rows if r["id"] == cid), None)
    if row is None:
        n = max([int(m.group(1)) for r in rows for m in [re.fullmatch(r"TC-MAN-(\d+)", r["id"])] if m] + [0]) + 1
        row = {"id": f"TC-MAN-{n:03d}", "created": int(time.time()), "results": []}
        rows.append(row)
    row.update({"title": title, "priority": pri, "type": typ, "tp": tp, "objective": _clean(body.get("objective"), 300),
                "preconditions": _clean(body.get("preconditions"), 300), "steps": steps, "expected": expected,
                "updated": int(time.time())})
    man_save(data)
    return row, "Saved."


def man_delete(pid: str, cid: str) -> bool:
    data = man_load()
    rows = data.get(pid, [])
    keep = [r for r in rows if r["id"] != cid]
    if len(keep) == len(rows):
        return False
    data[pid] = keep
    man_save(data)
    return True


def man_result(body: dict):
    pid, cid = str(body.get("project") or ""), str(body.get("id") or "")
    status = str(body.get("status") or "")
    note = _clean(body.get("note"), 500)
    if status not in MAN_STATUS:
        return None, "Pick Passed, Failed, Blocked or Skipped."
    if status in ("failed", "blocked") and len(note) < 5:
        return None, "Say what went wrong (at least a few words) so the bug can be understood."
    data = man_load()
    row = next((r for r in data.get(pid, []) if r["id"] == cid), None)
    if row is None:
        return None, "Test case not found."
    row.setdefault("results", []).append({"at": int(time.time()), "status": status, "note": note})
    row["results"] = row["results"][-20:]
    man_save(data)
    return row, "Result saved."



def tp_upsert(body: dict):
    pid = str(body.get("project") or "")
    if not get_project(pid):
        return None, "Unknown project"
    name = re.sub(r"\s+", " ", str(body.get("name") or "")).strip()[:60]
    if len(name) < 2:
        return None, "Give the test project a name (at least 2 characters)."
    data = tp_load()
    rows = data.setdefault(pid, [])
    cases = [str(c)[:120] for c in (body.get("cases") or [])][:2000]
    tid = str(body.get("id") or "")
    row = next((r for r in rows if r["id"] == tid), None)
    if row is None:
        if any(r["name"].lower() == name.lower() for r in rows):
            return None, "A test project with this name already exists."
        tid = "tp-" + re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:24] + "-" + str(int(time.time()))[-5:]
        row = {"id": tid, "created": int(time.time())}
        rows.append(row)
    row.update({"name": name, "goal": str(body.get("goal") or "")[:200], "cases": cases if "cases" in body else row.get("cases", [])})
    tp_save(data)
    return row, "Saved."


def tp_delete(pid: str, tid: str) -> bool:
    data = tp_load()
    rows = data.get(pid, [])
    keep = [r for r in rows if r["id"] != tid]
    if len(keep) == len(rows):
        return False
    data[pid] = keep
    tp_save(data)
    return True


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
        # Studio Demo: the three cost switches of the Run options decide this run only. They override .env, so a forgotten
        # "=1" in .env can never spend money silently.
        sw = cost_switches(pid, cfg)
        env = {"PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1", "RUN_AI_E2E": "1" if ai else "0", "STUDIO_RUN": "1", **sw, **penv}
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
                        "error": (r.get("error") or "")[:500], "shot": shot, "where": r.get("where"), "code": r.get("code"), "skip": r.get("skip")})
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
        "test_project": str(cfg.get("test_project") or "")[:60] or None,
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


_HI_CACHE = {}


def _case_hinglish(pid, fn):
    """Roman-Hinglish text of one test case (title, objective, steps, expected, plain), or None when not written."""
    if pid not in _HI_CACHE:
        import importlib.util
        src = (ROOT / "utils" / "test_catalog_hi.py") if pid == "pdlc" else (SUITES / pid / "catalog_hi.py")
        data = {}
        if src.exists():
            try:
                spec = importlib.util.spec_from_file_location("hi_" + pid.replace("-", "_"), src)
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                data = getattr(mod, "HI", {})
            except Exception:
                data = {}
        _HI_CACHE[pid] = data
    return _HI_CACHE[pid].get(fn)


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
        from utils.test_catalog_plain import PLAIN as _PDLC_PLAIN
        if _PDLC_PLAIN.get(fn):
            info["plain"] = _PDLC_PLAIN[fn]
    else:
        import autogen
        files = sorted(tdir(pid).glob("test_*.py"))
        plain = None
        c = autogen.CASES.get(fn)
        if c is None and (SUITES / pid / "catalog.py").exists():
            import importlib.util
            spec = importlib.util.spec_from_file_location("suite_catalog_" + pid, SUITES / pid / "catalog.py")
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            c = mod.CASES.get(fn)
            plain = getattr(mod, "PLAIN", {}).get(fn)
        info = ({"id": c[0], "priority": c[1], "type": c[2], "suite": c[3], "title": c[4], "objective": c[5], "steps": c[6], "expected": c[7]}
                if c else {"id": "", "priority": "", "type": ""})
        if plain:
            info["plain"] = plain
    hi = _case_hinglish(pid, fn)
    if hi:
        info["hi"] = hi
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
_ART_CACHE = {}


def _run_defects(G, rid, det, events):
    """Defects the platform's own agents reported about the feature they built (code review + QA + a PII finding)."""
    import re as _re
    out, qa = [], None
    for a in det.get("artifacts", []):
        t = a.get("title") or a.get("name") or ""
        if t not in ("out/07-code-review.md", "out/08-regression-and-qa.md"):
            continue
        if a["id"] not in _ART_CACHE:
            doc = G(f"/runs/{rid}/artifacts/{a['id']}")
            _ART_CACHE[a["id"]] = (doc.get("content", "") if isinstance(doc, dict) else str(doc))
        txt = _ART_CACHE[a["id"]]
        if t.startswith("out/07"):
            seen = set()
            for m in _re.finditer(r"^\W*(CR-\d+)\s*[\u00b7|]\s*(Blocking|Warning[^\u00b7|]*|Suggestion)\s*[\u00b7|]\s*(.+?)\s*$", txt, _re.M):
                if m.group(1) in seen:
                    continue
                seen.add(m.group(1))
                out.append({"id": m.group(1), "sev": m.group(2).split(" ")[0].strip(), "title": m.group(3)[:150]})
        else:
            m = _re.search(r"(\d+) of them fail|\*\*(\d+) of them fail|(\d+) fail", txt)
            m2 = _re.search(r"added (\d+) end-to-end", txt)
            if m and m2:
                qa = {"failed": int(next(g for g in m.groups() if g)), "total": int(m2.group(1))}
    for e in events:
        m = _re.search(r"commit \(?([0-9a-f]{7})\)?[^.]{0,200}(mobile number|phone number)", e.get("message", ""))
        if e.get("kind") == "question" and m:
            out.append({"id": "PII", "sev": "Blocking", "title": f"The test customer's full mobile number was committed to git (commit {m.group(1)}) and stays in history"})
            break
    return out, qa


E2E_DIR = REPORTS / "studio_e2e"
E2E_PROCS: dict = {}


def e2e_projects(h):
    """Read-only: the projects on Studio a tester can start a run in, with their GitHub connector status."""
    sys.path.insert(0, str(SUITES / "studio-demo"))
    try:
        import studio_helpers as S
        st, d, _ = S.login()
        if st != 200:
            return h.js({"error": "Studio login failed (check STUDIO_ADMIN_* in .env)."})
        tok = d["access_token"]
        out = []
        for p in S.call("GET", "/projects", tok)[1] or []:
            cn = S.call("GET", f"/projects/{p['id']}/connectors", tok)[1] or []
            conn = {str(c.get("key") or c.get("name") or "").lower(): c.get("status") for c in cn if isinstance(c, dict)}
            out.append({"id": p["id"], "key": p.get("key"), "name": p.get("name"),
                        "github": conn.get("github") == "connected", "connectors": conn})
        return h.js({"projects": out})
    except Exception as e:  # noqa: BLE001
        return h.js({"error": str(e)[:200]})


def e2e_jobs() -> list:
    E2E_DIR.mkdir(parents=True, exist_ok=True)
    out = []
    for f in sorted(E2E_DIR.glob("*.json"), reverse=True)[:30]:
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        pr = E2E_PROCS.get(d.get("job"))
        fresh = time.time() - float(d.get("updated") or d.get("started") or 0) < 90     # the helper rewrites its job file every ~12 s
        alive = (pr is not None and pr.poll() is None) or fresh
        if d.get("state") in ("starting", "running") and not alive:
            d["state"], d["message"] = "interrupted", "The helper stopped (dashboard restarted?). The run itself may still be going on Studio."
        out.append(d)
    return out


def e2e_start(body: dict):
    prompt = re.sub(r"\s+", " ", str(body.get("prompt") or "")).strip()
    if len(prompt) < 20:
        return None, "Write the requirement in at least a sentence (20+ characters)."
    if not body.get("confirm"):
        return None, "Tick the red confirmation first: a real run is created on Studio and uses AI."
    if any(d.get("state") in ("starting", "running") for d in e2e_jobs()):
        return None, "Another Studio run started from here is still going. Wait for it or stop it first."
    pid, pkey = str(body.get("studio_project_id") or ""), str(body.get("studio_project_key") or "")
    if not pid:
        return None, "Choose the Studio project."
    job = time.strftime("%Y%m%d-%H%M%S")
    title = re.sub(r"\s+", " ", str(body.get("title") or "")).strip()[:70] or prompt[:50]
    cfg = {"job": job, "title": title + " (QA E2E)", "prompt": prompt[:4000], "studio_project_id": pid, "studio_project_key": pkey,
           "playbook": str(body.get("playbook") or "")[:60], "auto_approve": bool(body.get("auto_approve", True)),
           "answer_hint": str(body.get("answer_hint") or "")[:300],
           "max_minutes": max(5, min(int(body.get("max_minutes") or 90), 240)), "max_approvals": 60,
           "test_project": str(body.get("test_project") or "")[:60], "started": time.time(), "state": "starting", "message": "Starting"}
    E2E_DIR.mkdir(parents=True, exist_ok=True)
    jf = E2E_DIR / f"{job}.json"
    jf.write_text(json.dumps(cfg, indent=1), encoding="utf-8")
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    E2E_PROCS[job] = subprocess.Popen([sys.executable, str(ROOT / "studio" / "e2e_driver.py"), str(jf)], cwd=str(ROOT), env=env,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return cfg, "Started."


def e2e_stop(job: str) -> bool:
    if not re.fullmatch(r"\d{8}-\d{6}", job or ""):
        return False
    (E2E_DIR / f"{job}.stop").write_text("stop", encoding="utf-8")
    return True


def _iso_ts(v) -> float:
    import datetime as _dt
    try:
        return _dt.datetime.fromisoformat(str(v).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def _agg(rows, key):
    out = {}
    for r in rows:
        k = r.get(key) or "-"
        o = out.setdefault(k, {"key": k, "calls": 0, "spend": 0.0})
        o["calls"] += 1
        o["spend"] += float(r.get("cost") or 0)
        if r.get("tin") is not None or r.get("tout") is not None:
            o["tin"] = o.get("tin", 0) + int(r.get("tin") or 0)
            o["tout"] = o.get("tout", 0) + int(r.get("tout") or 0)
    return sorted(out.values(), key=lambda x: -x["spend"])


_EXACT_CACHE = {}


def _studio_exact(S, tok, pj, only=None):
    """Exact tokens and USD per workflow step (Studio reports them on every step), summed per run."""
    ck = pj["id"]
    if only is None and ck in _EXACT_CACHE and time.time() - _EXACT_CACHE[ck][0] < 45:
        return _EXACT_CACHE[ck][1]
    res = _studio_exact_read(S, tok, pj, only)
    if only is None:
        _EXACT_CACHE[ck] = (time.time(), res)
    return res


def _studio_exact_read(S, tok, pj, only=None):
    rl = S.call("GET", f"/projects/{pj['id']}/runs", tok)[1]
    rl = rl if isinstance(rl, list) else (rl or {}).get("items", [])
    runs, rows = [], []
    for r0 in rl[:40]:
        if only is not None and r0["id"] not in only:
            continue
        r = S.call("GET", f"/runs/{r0['id']}", tok)[1]
        if not isinstance(r, dict):
            continue
        tin = tout = 0
        cost = 0.0
        models = set()
        for stp in r.get("steps") or []:
            u = stp.get("usage") or {}
            c, a, b = float(u.get("cost") or 0), int(u.get("input_tokens") or 0), int(u.get("output_tokens") or 0)
            if not (c or a or b):
                continue
            m = (u.get("model") or "").replace("anthropic/", "") or "not reported"
            rows.append({"model": m, "what": stp.get("node_id"), "cost": c, "tin": a, "tout": b, "tier": None})
            tin, tout, cost = tin + a, tout + b, cost + c
            if m != "not reported":
                models.add(m)
        runs.append({"run_id": r0["id"], "title": r.get("title"), "status": r.get("status"), "tin": tin, "tout": tout, "spend": cost,
                     "models": sorted(models), "steps": len(r.get("steps") or [])})
    return runs, rows


def ai_usage(h, project: str, studio_key: str, tp: str = ""):
    """Read-only: which models were called, how many calls and what they cost, as the website itself reports it."""
    import urllib.request
    try:
        if project == "pdlc":
            base = DEFAULT_PROJECT["url"].rstrip("/")
            get = lambda p: json.loads(urllib.request.urlopen(base + p, timeout=30).read())
            c, tr = get("/api/costs"), get("/api/traces")
            llm = [r for r in tr if r.get("kind") == "llm"]
            rows = [{"t": r.get("t"), "model": (r.get("data") or {}).get("model"), "tier": (r.get("data") or {}).get("tier"),
                     "what": (r.get("data") or {}).get("agent") or r.get("node"), "cost": (r.get("data") or {}).get("inr"),
                     "tin": (r.get("data") or {}).get("in"), "tout": (r.get("data") or {}).get("out"),
                     "run": r.get("wkey") or (r.get("data") or {}).get("wkey")} for r in llm]
            rows.sort(key=lambda x: -(x["t"] or 0))
            tpn = ""
            if tp:
                tpn = next((x["name"] for x in tp_load().get(project, []) if x["id"] == tp), tp)
                keys = set()
                for f in LAB.glob("*.json"):
                    d_ = lab_read(f.stem) or {}
                    if d_.get("test_project") == tp and isinstance(d_.get("work_item"), dict) and d_["work_item"].get("key"):
                        keys.add(d_["work_item"]["key"])
                rows = [r for r in rows if r.get("run") in keys]
                spend = sum(float(r.get("cost") or 0) for r in rows)
                return h.js({"source": "pdlc", "name": "Xccelera AI PDLC Suite › " + tpn, "unit": "INR as the site reports it", "scoped": True,
                             "totals": {"calls": len(rows), "spend": spend, "baseline": None, "saved": None, "saved_pct": None,
                                        "per_call": (spend / len(rows)) if rows else None, "budget": None},
                             "cur": "₹", "tokens": {"tin": sum(int(r.get("tin") or 0) for r in rows), "tout": sum(int(r.get("tout") or 0) for r in rows)},
                             "by_tier": _agg(rows, "tier"), "by_model": _agg(rows, "model"), "by_what": _agg(rows, "what"), "daily": [],
                             "recent": rows[:25], "note": "Only the AI calls of prompt runs saved to this test project." if rows else "No prompt run in this test project has made an AI call yet."})
            return h.js({"source": "pdlc", "name": "Xccelera AI PDLC Suite", "unit": "INR as the site reports it", "cur": "₹",
                         "tokens": {"tin": sum(int(r.get("tin") or 0) for r in rows), "tout": sum(int(r.get("tout") or 0) for r in rows)},
                         "totals": {"calls": c.get("calls"), "spend": c.get("spend"), "baseline": c.get("baseline"), "saved": c.get("saved"),
                                    "saved_pct": c.get("savedPct"), "per_call": c.get("perCall"), "budget": c.get("budget")},
                         "by_tier": [{"key": x["key"], "calls": x["calls"], "spend": x["spend"]} for x in c.get("byTier", [])],
                         "by_model": _agg(rows, "model"), "by_what": [{"key": x.get("name") or x["key"], "calls": x["calls"], "spend": x["spend"]} for x in c.get("byAgent", [])],
                         "daily": [{"day": str(x[0]), "spend": x[1]} for x in (c.get("daily") or []) if isinstance(x, (list, tuple)) and len(x) > 1][-14:],
                         "recent": rows[:25]})
        if project != "studio-demo":
            return h.js({"error": "AI usage is read for the PDLC site and Studio only."})
        sys.path.insert(0, str(SUITES / "studio-demo"))
        import studio_helpers as S
        st, d, _ = S.login()
        if st != 200:
            return h.js({"error": "Studio login failed (check STUDIO_ADMIN_* in .env)."})
        tok = d["access_token"]
        projs = S.call("GET", "/projects", tok)[1] or []
        if tp:
            tpn = next((x["name"] for x in tp_load().get(project, []) if x["id"] == tp), tp)
            jobs_tp = [j for j in e2e_jobs() if j.get("test_project") == tp]
            allrows, jobs_out = [], []
            for key in sorted({j.get("studio_project_key") for j in jobs_tp}):
                pj = next((p for p in projs if p.get("key") == key), None)
                if not pj:
                    continue
                b = S.call("GET", f"/projects/{pj['id']}/costs", tok)[1]
                rws = [{"t": _iso_ts(x.get("at")), "model": (x.get("model") or "").replace("anthropic/", ""), "tier": x.get("tier"),
                        "what": x.get("kind"), "cost": x.get("cost")} for x in (b or {}).get("recent", [])]
                for j in [j for j in jobs_tp if j.get("studio_project_key") == key]:
                    t0, t1 = float(j.get("started") or 0) - 30, float(j.get("updated") or time.time()) + 90
                    mine = [r for r in rws if t0 <= (r["t"] or 0) <= t1]
                    allrows += mine
                    jobs_out.append({"job": j["job"], "title": j.get("title"), "calls": len(mine), "spend": sum(float(r.get("cost") or 0) for r in mine),
                                     "models": sorted({r["model"] for r in mine if r["model"]})})
            ids = {j.get("run_id") for j in jobs_tp if j.get("run_id")}
            xruns, xrows = [], []
            for key in sorted({j.get("studio_project_key") for j in jobs_tp}):
                pj = next((p for p in projs if p.get("key") == key), None)
                if pj and ids:
                    a_, b_ = _studio_exact(S, tok, pj, ids)
                    xruns += a_
                    xrows += b_
            if xrows:
                xs = sum(r["cost"] for r in xrows)
                return h.js({"source": "studio", "name": "Studio Demo › " + tpn, "key": "", "unit": "exact per workflow step, USD as Studio reports it (not the provider's bill)",
                             "scoped": True, "cur": "$", "calls_label": "AI steps",
                             "totals": {"calls": len(xrows), "spend": xs, "baseline": None, "saved": None, "saved_pct": None,
                                        "per_call": xs / len(xrows), "budget": None},
                             "tokens": {"tin": sum(r["tin"] for r in xrows), "tout": sum(r["tout"] for r in xrows)},
                             "by_tier": [], "by_model": _agg(xrows, "model"), "by_what": _agg(xrows, "what"), "daily": [], "recent": [], "runs": xruns,
                             "note": "Only this test project's runs. Intake calls are not included."})
            spend = sum(float(r.get("cost") or 0) for r in allrows)
            return h.js({"source": "studio", "name": "Studio Demo › " + tpn, "key": "", "unit": "as Studio reports it (not the provider's bill)", "scoped": True, "cur": "$",
                         "totals": {"calls": len(allrows), "spend": spend, "baseline": None, "saved": None, "saved_pct": None,
                                    "per_call": (spend / len(allrows)) if allrows else None, "budget": None},
                         "by_tier": _agg(allrows, "tier"), "by_model": _agg(allrows, "model"), "by_what": _agg(allrows, "what"), "daily": [],
                         "recent": sorted(allrows, key=lambda x: -(x["t"] or 0))[:25], "jobs": jobs_out,
                         "note": ("Calls made while this test project's runs were going (a time-window estimate)." if allrows else "No run in this test project has made an AI call yet.")})
        per, detail, ex = [], None, {}
        for p in projs:
            b = S.call("GET", f"/projects/{p['id']}/costs", tok)[1]
            if not isinstance(b, dict):
                continue
            er, ers = ([], [])
            if (b.get("calls") or 0) > 0 or (b.get("spend") or 0) > 0:
                er, ers = _studio_exact(S, tok, p)
            ex[p.get("key")] = (er, ers)
            per.append({"key": p.get("key"), "name": p.get("name"), "calls": b.get("calls", 0), "spend": b.get("spend", 0),
                        "tin": sum(r["tin"] for r in ers), "tout": sum(r["tout"] for r in ers), "runs": len(er),
                        "step_spend": sum(r["cost"] for r in ers)})
            if (studio_key or "ACME") == p.get("key"):
                detail = (p, b)
        if not detail:
            return h.js({"error": "Studio project not found: " + str(studio_key)})
        p, b = detail
        rows = [{"t": _iso_ts(x.get("at")), "model": (x.get("model") or "").replace("anthropic/", ""), "tier": x.get("tier"),
                 "what": x.get("kind"), "cost": x.get("cost")} for x in b.get("recent", [])]
        xruns, xrows = ex.get(p.get("key")) or _studio_exact(S, tok, p)
        xmap = {x["run_id"]: x for x in xruns}
        jobs = []
        for j in e2e_jobs():
            if j.get("studio_project_key") != p.get("key"):
                continue
            t0, t1 = float(j.get("started") or 0) - 30, float(j.get("updated") or time.time()) + 90
            mine = [r for r in rows if t0 <= (r["t"] or 0) <= t1]
            jobs.append({"job": j["job"], "title": j.get("title"), "calls": len(mine), "spend": sum(float(r.get("cost") or 0) for r in mine),
                         "models": sorted({r["model"] for r in mine if r["model"]})})
            x = xmap.get(j.get("run_id"))
            if x:
                jobs[-1].update({"spend": x["spend"], "tin": x["tin"], "tout": x["tout"], "models": x["models"], "calls": x["steps"], "exact": True})
        return h.js({"source": "studio", "name": p.get("name"), "key": p.get("key"), "unit": "USD as Studio reports it (not the provider's bill)", "cur": "$",
                     "tokens": {"tin": sum(r["tin"] for r in xrows), "tout": sum(r["tout"] for r in xrows)}, "runs": xruns,
                     "totals": {"calls": b.get("calls"), "spend": b.get("spend"), "baseline": b.get("baseline"), "saved": b.get("saved"),
                                "saved_pct": b.get("saved_pct"), "per_call": b.get("per_call"), "budget": (b.get("month") or {}).get("budget")},
                     "by_tier": [{"key": x.get("tier"), "calls": x.get("calls"), "spend": x.get("spend")} for x in b.get("tiers", [])], "by_model": _agg(xrows or rows, "model"), "by_what": _agg(rows, "what"),
                     "daily": [{"day": x["day"], "spend": x["spend"]} for x in b.get("series", [])][-14:],
                     "recent": sorted(rows, key=lambda x: -(x["t"] or 0))[:25], "recent_note": ("Models and tokens: exact, from the workflow steps of this project's runs (intake calls not included)." if xrows else f"model breakdown is from the latest {len(rows)} calls"),
                     "projects": per, "jobs": jobs})
    except Exception as e:  # noqa: BLE001
        return h.js({"error": str(e)[:200]})


DOCS_DIR = ROOT / "docs"


def docs_list():
    """Read-only: the Studio test reports in docs/ (markdown and PDF) so they can be read inside the dashboard."""
    out = []
    for f in sorted(DOCS_DIR.glob("*")):
        if not (re.fullmatch(r"STUDIO_[A-Z0-9_]+\.md", f.name) or f.name == "Studio_E2E_Bug_Report.pdf"):
            continue
        title = f.stem.replace("_", " ")
        if f.suffix == ".md":
            try:
                title = next((l.lstrip("# ").strip() for l in f.read_text(encoding="utf-8").splitlines() if l.startswith("#")), title)
            except OSError:
                pass
        out.append({"name": f.name, "title": title, "kind": f.suffix[1:], "size": f.stat().st_size, "modified": f.stat().st_mtime})
    return out


def ai_engine(h, project: str, studio_key: str, tp: str = ""):
    """Read-only 'agent engine' view: which agent did each piece of work, with which model, how many tries, tokens and cost."""
    import urllib.request
    try:
        if project == "pdlc":
            base = DEFAULT_PROJECT["url"].rstrip("/")
            tr = json.loads(urllib.request.urlopen(base + "/api/traces", timeout=30).read())
            rows = []
            for r in tr:
                if r.get("kind") != "llm":
                    continue
                d = r.get("data") or {}
                rows.append({"t": r.get("t"), "run": r.get("wkey") or d.get("wkey"), "step": r.get("node"), "agent": d.get("agent"), "skill": d.get("skill"),
                             "model": d.get("model"), "tier": d.get("tier"), "effort": d.get("effort"), "endpoint": d.get("endpoint"),
                             "tin": d.get("in"), "tout": d.get("out"), "cost": d.get("inr"), "ms": d.get("ms")})
            if tp:
                keys = set()
                for f in LAB.glob("*.json"):
                    d_ = lab_read(f.stem) or {}
                    if d_.get("test_project") == tp and isinstance(d_.get("work_item"), dict) and d_["work_item"].get("key"):
                        keys.add(d_["work_item"]["key"])
                rows = [r for r in rows if r["run"] in keys]
            rows.sort(key=lambda x: -(x["t"] or 0))
            by = {}
            for r in rows:
                a = by.setdefault(r["agent"] or "-", {"agent": r["agent"] or "-", "calls": 0, "tin": 0, "tout": 0, "cost": 0.0, "models": set()})
                a["calls"] += 1
                a["tin"] += int(r.get("tin") or 0)
                a["tout"] += int(r.get("tout") or 0)
                a["cost"] += float(r.get("cost") or 0)
                if r.get("model"):
                    a["models"].add(r["model"])
            agents = sorted(({**a, "models": sorted(a["models"])} for a in by.values()), key=lambda x: -x["cost"])
            return h.js({"source": "pdlc", "cur": "\u20b9", "name": "Xccelera AI PDLC Suite", "calls": len(rows), "agents": agents, "rows": rows[:200],
                         "note": "Every row is one AI call, exactly as the site's trace reports it."})
        if project != "studio-demo":
            return h.js({"error": "The agent engine view is available for the PDLC site and Studio only."})
        sys.path.insert(0, str(SUITES / "studio-demo"))
        import studio_helpers as S
        st, d, _ = S.login()
        if st != 200:
            return h.js({"error": "Studio login failed (check STUDIO_ADMIN_* in .env)."})
        tok = d["access_token"]
        G = lambda path: S.call("GET", path, tok)[1]
        projs = G("/projects") or []
        agents_cfg = {a["key"]: a for a in (G("/agents") or [])}
        skills = {x["key"]: x for x in (G("/skills") or [])}
        only = None
        keys = {studio_key or "ACME"}
        if tp:
            jobs_tp = [j for j in e2e_jobs() if j.get("test_project") == tp]
            only = {j.get("run_id") for j in jobs_tp if j.get("run_id")}
            keys = {j.get("studio_project_key") for j in jobs_tp}
        rows, runs_out, pbcache = [], [], {}
        for pj in [x for x in projs if x.get("key") in keys]:
            rl = G(f"/projects/{pj['id']}/runs")
            rl = rl if isinstance(rl, list) else (rl or {}).get("items", [])
            for r0 in rl[:40]:
                if only is not None and r0["id"] not in only:
                    continue
                r = G(f"/runs/{r0['id']}")
                if not isinstance(r, dict):
                    continue
                pk = r.get("playbook_key")
                if pk not in pbcache:
                    try:
                        pbcache[pk] = {n["id"]: n for n in G("/playbooks/" + pk)["published"]["flow"]["nodes"]}
                    except Exception:  # noqa: BLE001
                        pbcache[pk] = {}
                runs_out.append({"run_id": r0["id"], "title": r.get("title"), "status": r.get("status"), "project": pj.get("key")})
                for stp in r.get("steps") or []:
                    u = stp.get("usage") or {}
                    if not (u.get("cost") or u.get("input_tokens") or u.get("output_tokens")):
                        continue
                    node = pbcache[pk].get(stp["node_id"], {})
                    sk = skills.get(node.get("skill_key") or "", {})
                    akey = node.get("agent_key") or sk.get("agent_key")
                    ac = agents_cfg.get(akey or "", {})
                    used = (u.get("model") or "").replace("anthropic/", "")
                    cfg = (ac.get("model") or "").replace("anthropic/", "")
                    secs = None
                    try:
                        secs = int((datetime.datetime.fromisoformat(stp["finished_at"].replace("Z", "+00:00")) - datetime.datetime.fromisoformat(stp["started_at"].replace("Z", "+00:00"))).total_seconds())
                    except Exception:  # noqa: BLE001
                        pass
                    rows.append({"run": r0["id"], "run_title": r.get("title"), "step": node.get("label") or stp["node_id"], "skill": node.get("skill_key"),
                                 "agent": akey, "agent_name": ac.get("name"), "model": used or None, "configured": cfg or None, "tier": ac.get("tier"),
                                 "tries": stp.get("attempts"), "tin": int(u.get("input_tokens") or 0), "tout": int(u.get("output_tokens") or 0),
                                 "cost": float(u.get("cost") or 0), "secs": secs, "status": stp.get("status"), "at": stp.get("started_at")})
        by = {}
        for r in rows:
            a = by.setdefault(r["agent"] or "-", {"agent": r["agent"] or "-", "name": r.get("agent_name"), "steps": 0, "tries": 0, "tin": 0, "tout": 0, "cost": 0.0,
                                                  "models": set(), "configured": r.get("configured"), "differs": False})
            a["steps"] += 1
            a["tries"] += int(r.get("tries") or 0)
            a["tin"] += r["tin"]
            a["tout"] += r["tout"]
            a["cost"] += r["cost"]
            if r.get("model"):
                a["models"].add(r["model"])
                if r.get("configured") and r["model"] != r["configured"]:
                    a["differs"] = True
        agents = sorted(({**a, "models": sorted(a["models"])} for a in by.values()), key=lambda x: -x["cost"])
        return h.js({"source": "studio", "cur": "$", "name": ("Studio Demo \u203a " + tp) if tp else (studio_key or "ACME"), "calls": len(rows), "agents": agents,
                     "rows": rows, "runs": runs_out,
                     "note": "One row per AI step (intake calls not included). Studio gives tokens and cost per step, so tries are shown, not calls."})
    except Exception as e:  # noqa: BLE001
        return h.js({"error": str(e)[:200]})


def e2e_runs(h):
    """Read-only, fast: every run on Studio whose title says QA E2E (also the ones started before this dashboard could start runs)."""
    sys.path.insert(0, str(SUITES / "studio-demo"))
    try:
        import studio_helpers as S
        st, d, _ = S.login()
        if st != 200:
            return h.js({"error": "Studio login failed"})
        tok = d["access_token"]
        out = []
        for p in S.call("GET", "/projects", tok)[1] or []:
            rl = S.call("GET", f"/projects/{p['id']}/runs", tok)[1]
            rl = rl if isinstance(rl, list) else (rl or {}).get("items", [])
            for r in rl:
                if re.search(r"QA E2E", r.get("title") or "", re.I):
                    out.append({"run_id": r["id"], "title": r.get("title"), "state": r.get("status"), "studio_project_id": p["id"], "studio_project_key": p.get("key"),
                                "playbook": r.get("playbook_name") or r.get("playbook_key"), "created": r.get("created_at"), "finished": r.get("finished_at")})
        out.sort(key=lambda x: x["created"] or "", reverse=True)
        return h.js({"runs": out[:30]})
    except Exception as e:  # noqa: BLE001
        return h.js({"error": str(e)[:200]})


def e2e_live(h, job: str, run: str = "", pid: str = ""):
    """Read-only: the full live picture of one run started from the dashboard (steps, events, questions, gates)."""
    if run:
        if not (re.fullmatch(r"[0-9a-f-]{36}", run) and re.fullmatch(r"[0-9a-f-]{36}", pid or "")):
            return h.js({"error": "bad run id"}, 400)
        jd = {"job": "", "title": "Studio run", "run_id": run, "studio_project_id": pid, "state": "running", "auto_approve": False}
    else:
        if not re.fullmatch(r"\d{8}-\d{6}", job or ""):
            return h.js({"error": "bad job id"}, 400)
        try:
            jd = json.loads((E2E_DIR / f"{job}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return h.js({"error": "job not found"}, 404)
    out = {"job": jd, "run": None}
    rid = jd.get("run_id")
    if not rid:
        return h.js(out)
    sys.path.insert(0, str(SUITES / "studio-demo"))
    try:
        import studio_helpers as S
        st, d, _ = S.login()
        if st != 200:
            out["error"] = "Studio login failed"
            return h.js(out)
        tok = d["access_token"]
        G = lambda p: S.call("GET", p, tok)[1]
        det = G(f"/runs/{rid}")
        try:
            nodes = {n["id"]: n for n in G("/playbooks/" + det.get("playbook_key"))["published"]["flow"]["nodes"]}
        except Exception:  # noqa: BLE001
            nodes = {}
        events = G(f"/runs/{rid}/events")
        events = events if isinstance(events, list) else []
        ver, cur = {}, None
        for e in events:
            m = re.match(r"Verifying '(.+)'", e.get("message", ""))
            if m:
                cur = m.group(1)
                ver[cur] = "none"
            elif e.get("kind") == "verify" and cur:
                ver[cur] = "invalid" if re.search(r"needs a person|did not give a valid|could not decide", e.get("message", ""), re.I) else "ok"
        qs = G(f"/runs/{rid}/questions")
        qs = qs if isinstance(qs, list) else []
        ap = [a for a in (G("/approvals") if det.get("status") == "waiting_approval" else []) if isinstance(a, dict) and a.get("run_id") == rid]
        steps = []
        for s_ in det.get("steps", []):
            n = nodes.get(s_["node_id"], {})
            label = n.get("label") or s_["node_id"]
            steps.append({"id": s_["node_id"], "label": label, "type": n.get("type", "step"), "status": s_["status"], "attempts": s_.get("attempts", 0),
                          "verifier": ver.get(label) if n.get("type") == "step" else None})
        out["run"] = {"id": rid, "title": det.get("title"), "status": det.get("status"), "current": det.get("current_node_id"), "created": det.get("created_at"),
                      "finished": det.get("finished_at"), "error": det.get("error"), "jira": (det.get("jira") or {}).get("key"),
                      "steps": steps, "artifacts": [a.get("title") or a.get("name") for a in det.get("artifacts", [])],
                      "open_approvals": [{"q": a.get("question"), "roles": a.get("roles")} for a in ap],
                      "questions": [{"node": q.get("node_id"), "status": q.get("status"), "attempt": q.get("attempt"), "q": (q.get("question") or "")[:300]} for q in qs][-12:],
                      "events": [{"t": (e.get("created_at") or "")[11:19], "kind": e.get("kind"), "msg": (e.get("message") or "")[:420]} for e in events][-120:],
                      "event_total": len(events)}
        return h.js(out)
    except Exception as e:  # noqa: BLE001
        out["error"] = str(e)[:200]
        return h.js(out)


def studio_runs(h):
    """Read-only: recent Studio runs with steps, verifier evidence, gates, questions and the bugs the run itself shows."""
    import re as _re
    sys.path.insert(0, str(SUITES / "studio-demo"))
    try:
        import studio_helpers as S
        st, d, _ = S.login()
        if st != 200:
            return h.js({"error": f"Studio login failed (HTTP {st}). Check STUDIO_ADMIN_EMAIL / STUDIO_ADMIN_PASSWORD in .env."}, 200)
        tok = d["access_token"]
        G = lambda p: S.call("GET", p, tok)[1]
        projects = G("/projects")
        cand = []
        for p in projects if isinstance(projects, list) else []:
            rl = G(f"/projects/{p['id']}/runs")
            rl = rl if isinstance(rl, list) else (rl or {}).get("items", [])
            for r in rl:
                cand.append((r.get("created_at") or "", p, r))
        cand.sort(key=lambda x: x[0], reverse=True)
        pbcache, out = {}, []
        bad_summary = _re.compile(r"^\W*(not|nothing)\b", _re.I)
        for _, p, r in cand[:8]:
            det = G("/runs/" + r["id"])
            key = det.get("playbook_key")
            if key not in pbcache:
                try:
                    pbcache[key] = {n["id"]: n for n in G("/playbooks/" + key)["published"]["flow"]["nodes"]}
                except Exception:
                    pbcache[key] = {}
            nodes = pbcache[key]
            events = G(f"/runs/{r['id']}/events")
            events = events if isinstance(events, list) else []
            label_ver, cur = {}, None
            for e in events:
                m = _re.match(r"Verifying '(.+)'", e.get("message", ""))
                if m:
                    cur = m.group(1); label_ver[cur] = {"ran": True, "verdict": "none", "msg": ""}
                elif e.get("kind") == "verify" and cur:
                    msg = e.get("message", "")
                    bad = bool(S.NO_VALID.search(msg)) if hasattr(S, "NO_VALID") else "needs a person" in msg.lower()
                    label_ver[cur].update({"verdict": "invalid" if bad else "ok", "msg": msg})
            qs = G(f"/runs/{r['id']}/questions")
            qs = qs if isinstance(qs, list) else []
            ap = [a for a in (G("/approvals") if det.get("status") == "waiting_approval" else []) if isinstance(a, dict) and a.get("run_id") == r["id"]]
            steps, bugs = [], []
            for s_ in det.get("steps", []):
                n = nodes.get(s_["node_id"], {})
                label = n.get("label") or s_["node_id"]
                v = label_ver.get(label) or {}
                steps.append({"id": s_["node_id"], "label": label, "type": n.get("type", "step"), "status": s_["status"],
                              "attempts": s_.get("attempts", 0), "summary": (s_.get("summary") or "")[:300],
                              "verifier": v.get("verdict") if v else ("not_run" if n.get("type") == "step" else None),
                              "verifier_msg": v.get("msg", "")})
                if v.get("verdict") == "invalid":
                    bugs.append({"id": "TC-STU-FUN-011", "type": "Verifier gave no valid pass or fail", "step": label, "text": v.get("msg", "")})
                if (s_.get("attempts") or 0) >= 3:
                    bugs.append({"id": "", "type": "Step retried 3+ times", "step": label, "text": f"{s_['attempts']} tries"})
                if det.get("status") == "succeeded" and n.get("type") == "step" and bad_summary.search(s_.get("summary") or ""):
                    bugs.append({"id": "TC-STU-FUN-003", "type": "Run succeeded but a step says it did nothing", "step": label, "text": (s_.get("summary") or "")[:140]})
            defects, qa = _run_defects(G, r["id"], det, events)
            out.append({"id": r["id"], "title": det.get("title"), "defects": defects, "qa": qa, "project": p.get("key"), "playbook": det.get("playbook_name") or key,
                        "status": det.get("status"), "current": det.get("current_node_id"), "created": det.get("created_at"),
                        "finished": det.get("finished_at"), "error": det.get("error"),
                        "class": det.get("classification"), "jira": (det.get("jira") or {}).get("key"),
                        "steps": steps, "artifacts": [a.get("title") or a.get("name") for a in det.get("artifacts", [])],
                        "open_approvals": [{"q": a.get("question"), "roles": a.get("roles")} for a in ap],
                        "questions": {"open": sum(1 for q in qs if q.get("status") == "open"), "answered": sum(1 for q in qs if q.get("status") != "open")},
                        "events": [{"t": (e.get("created_at") or "")[11:19], "kind": e.get("kind"), "msg": (e.get("message") or "")[:200]} for e in events][-40:],
                        "bugs": bugs})
        return h.js({"runs": out})
    except Exception as e:
        return h.js({"error": f"{type(e).__name__}: {e}"}, 200)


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
            nodes = pb["flow"]["nodes"]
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


def _needs_login(handler, path: str) -> bool:
    """True when DASHBOARD_PASSWORD is set and this request does not carry it (HTTP Basic: any user name, that password).
    Off by default, so the dashboard on your own computer is unchanged. /api/info stays open for the host's health check."""
    pw = os.getenv("DASHBOARD_PASSWORD") or ""
    if not pw or path == "/api/info":
        return False
    import base64
    import hmac
    head = handler.headers.get("Authorization") or ""
    if head.startswith("Basic "):
        try:
            given = base64.b64decode(head[6:]).decode("utf-8", "replace").partition(":")[2]
        except ValueError:
            given = ""
        if hmac.compare_digest(given.encode(), pw.encode()):
            return False
    return True



def _cross_site(handler) -> bool:
    """True when a POST comes from another website (CSRF) or from a rebound host name (DNS rebinding).
    The dashboard has no login, so a page in the user's browser must not be able to start real runs or delete things."""
    host = (handler.headers.get("Host") or "").split(":")[0].lower()
    origin = handler.headers.get("Origin")
    if origin and urlparse(origin).netloc.lower() != (handler.headers.get("Host") or "").lower():
        return True
    return os.getenv("HOST", "127.0.0.1") in ("127.0.0.1", "localhost") and host not in ("127.0.0.1", "localhost", "[::1]")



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
        if _needs_login(self, path):
            self.send_response(401)
            self.send_header("WWW-Authenticate", 'Basic realm="QA Testing"')
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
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
        if path == "/api/ai-engine":
            return ai_engine(self, q.get("project") or "pdlc", q.get("key") or "", q.get("tp") or "")
        if path == "/api/docs":
            return self.js(docs_list())
        if path == "/api/doc":
            name = q.get("name") or ""
            f = DOCS_DIR / name
            if name in {d["name"] for d in docs_list()} and f.is_file():
                return self.send(200, f.read_bytes(), "application/pdf" if f.suffix == ".pdf" else "text/plain; charset=utf-8")
            return self.send(404, b'{"error":"not found"}')
        if path == "/api/test-projects":
            return self.js(tp_list(q.get("project") or "pdlc"))
        if path == "/api/manual-cases":
            return self.js(man_list(q.get("project") or "pdlc"))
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
        if path == "/api/studio/e2e/projects":
            return e2e_projects(self)
        if path == "/api/ai-usage":
            return ai_usage(self, q.get("project", "pdlc"), q.get("key", ""), q.get("tp", ""))
        if path == "/api/studio/e2e/live":
            return e2e_live(self, q.get("job", ""), q.get("run", ""), q.get("pid", ""))
        if path == "/api/studio/e2e/runs":
            return e2e_runs(self)
        if path == "/api/studio/e2e/jobs":
            return self.js(e2e_jobs())
        if path == "/api/studio/runs":
            return studio_runs(self)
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
                for e in (gw.get("endpoints") or {}).values():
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
            return self.send(200, live_state())
        if path.startswith("/reports/"):
            f = (ROOT / path.lstrip("/")).resolve()
            if REPORTS in f.parents and f.is_file():
                return self.send(200, f.read_bytes(), mimetypes.guess_type(f.name)[0] or "application/octet-stream")
        self.send(404, b'{"error":"not found"}')

    def do_POST(self):
        path = urlparse(self.path).path
        if _needs_login(self, path):
            self.send_response(401)
            self.send_header("WWW-Authenticate", 'Basic realm="QA Testing"')
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if _cross_site(self):
            return self.js({"ok": False, "message": "Blocked: this request did not come from the dashboard itself."}, 403)
        n = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(n) or b"{}")
        if path == "/api/run":
            ok, msg = start_run(body)
            return self.js({"ok": ok, "message": msg}, 200 if ok else 409)
        if path == "/api/studio/e2e/start":
            try:
                cfg, msg = e2e_start(body)
            except (TypeError, ValueError):
                cfg, msg = None, "Bad request"
            return self.js({"ok": bool(cfg), "message": msg, "job": cfg}, 200 if cfg else 400)
        if path == "/api/studio/e2e/stop":
            return self.js({"ok": e2e_stop(str(body.get("job") or ""))})
        if path == "/api/studio/e2e/delete":
            job = str(body.get("job") or "")
            f = E2E_DIR / f"{job}.json"
            if not body.get("confirmed") or not re.fullmatch(r"[\w-]{6,40}", job) or not f.exists():
                return self.js({"ok": False, "message": "Run record not found."}, 404)
            pr = E2E_PROCS.get(job)
            if (pr is not None and pr.poll() is None) or any(d.get("job") == job and d.get("state") in ("starting", "running") for d in e2e_jobs()):
                return self.js({"ok": False, "message": "This run is still being helped. Press Stop helping first."}, 409)
            f.unlink(missing_ok=True)          # only the dashboard's own record; the run stays on Studio
            return self.js({"ok": True, "message": "Run record deleted."})
        if path == "/api/prompt-lab/delete":
            rid = str(body.get("id") or "")
            if not body.get("confirmed") or not re.fullmatch(r"[\d-]{15}", rid):
                return self.js({"ok": False, "message": "Bad request."}, 400)
            if lab_running() and lab_job.get("id") == rid:
                return self.js({"ok": False, "message": "This run is still in progress. Stop it first."}, 409)
            gone = 0
            for f in LAB.glob(f"{rid}.*"):      # its json, log, html report and screenshot
                f.unlink(missing_ok=True)
                gone += 1
            shutil.rmtree(LAB / "artifacts" / rid, ignore_errors=True)
            return self.js({"ok": bool(gone), "message": "Prompt run deleted." if gone else "Prompt run not found."})
        if path == "/api/test-projects":
            row, msg = tp_upsert(body)
            return self.js({"ok": bool(row), "message": msg, "test_project": row}, 200 if row else 400)
        if path == "/api/manual-cases":
            row, msg = man_upsert(body)
            return self.js({"ok": bool(row), "message": msg, "case": row}, 200 if row else 400)
        if path == "/api/manual-cases/result":
            row, msg = man_result(body)
            return self.js({"ok": bool(row), "message": msg, "case": row}, 200 if row else 400)
        if path == "/api/manual-cases/delete":
            if not body.get("confirmed"):
                return self.js({"ok": False, "message": "Not confirmed."}, 400)
            return self.js({"ok": man_delete(str(body.get("project") or ""), str(body.get("id") or ""))})
        if path == "/api/test-projects/delete":
            if not body.get("confirmed"):
                return self.js({"ok": False, "message": "Not confirmed."}, 400)
            return self.js({"ok": tp_delete(str(body.get("project") or ""), str(body.get("id") or ""))})
        if path == "/api/stop":
            p = state["proc"]
            if p is not None and p.poll() is None:
                p.terminate()
            live_reset()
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
            if not body.get("confirmed"):
                return self.js({"ok": False, "message": "Not confirmed."}, 400)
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
            if not body.get("confirmed"):
                return self.js({"ok": False, "message": "Not confirmed."}, 400)
            return self.js({"ok": delete_project(body.get("id"))})
        if path == "/api/docs/delete":
            if not body.get("confirmed"):
                return self.js({"ok": False, "message": "Not confirmed."}, 400)
            name = str(body.get("name") or "")
            f = DOCS_DIR / name
            if name not in {d["name"] for d in docs_list()} or not f.is_file():      # only the listed Studio reports can be deleted
                return self.js({"ok": False, "message": "No such report."}, 404)
            f.unlink()
            return self.js({"ok": True})
        if path == "/api/report-delete":
            if not body.get("confirmed"):
                return self.js({"ok": False, "message": "Not confirmed."}, 400)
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
    if not running():
        live_reset()                               # nothing is running, so an old 'running' marker is stale
    bootstrap_seeds()
    port = int(os.getenv("PORT", "8899"))          # Render sets PORT
    host = os.getenv("HOST", "127.0.0.1")          # on a server use HOST=0.0.0.0
    print(f"QA Testing running -> http://{host}:{port}   (Ctrl+C to stop)", flush=True)
    ThreadingHTTPServer((host, port), Handler).serve_forever()
