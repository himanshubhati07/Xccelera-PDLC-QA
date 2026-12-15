"""Pytest plugin: writes live results and the collected-tests JSON for the QA Testing dashboard."""
import inspect
import json
import os
import re
import time

import pytest
from pathlib import Path

REPORTS = Path(__file__).resolve().parent.parent / "reports"
# The dashboard sets STUDIO_RUN=1 for the runs it starts, and STUDIO_COLLECT=1 when it lists tests.
# A pytest started by hand in a terminal must NOT overwrite the dashboard's numbers.
STUDIO_RUN = os.getenv("STUDIO_RUN") == "1"
STUDIO_COLLECT = STUDIO_RUN or os.getenv("STUDIO_COLLECT") == "1"
LIVE = REPORTS / "live.jsonl"
COLLECTED = REPORTS / "collected.json"
PLAN = REPORTS / "run_plan.json"


def pytest_sessionstart(session):
    if not STUDIO_RUN or hasattr(session.config, "workerinput"):   # xdist workers must not wipe the file
        return
    REPORTS.mkdir(exist_ok=True)
    LIVE.write_text("", encoding="utf-8")
    PLAN.unlink(missing_ok=True)                     # the plan of the previous run is stale


TYPE_MARKERS = {"functional", "ui", "accessibility_seo", "validation", "security", "responsive", "links", "completeness", "performance", "seo",
                "accessibility", "api", "navigation", "data_consistency", "quality", "dashboard", "ui_controls"}


def pytest_collection_finish(session):
    """After -k / -m / explicit ids were applied: how many tests will REALLY run. The dashboard shows it as the
    progress target, also after the page was refreshed (the browser cannot know what was ticked any more)."""
    if STUDIO_RUN and not hasattr(session.config, "workerinput"):
        PLAN.write_text(json.dumps({"total": len(session.items), "ts": time.time()}), encoding="utf-8")



def _cost(item) -> str:
    """What running this test can cost the platform's owners:
    "paid"  = real AI agents or a real run (tokens / money, and often Jira, GitHub or Vercel side effects),
    "write" = it creates data on the site (projects, users, invites) but starts no AI,
    ""      = free: it only reads."""
    if item.get_closest_marker("ai_e2e"):
        return "paid"
    reasons = " ".join(str(m.kwargs.get("reason", "")) for m in item.iter_markers("skipif"))
    try:
        src = inspect.getsource(item.function)
    except (OSError, TypeError):
        src = ""
    if "STUDIO_E2E_AI" in reasons or "STUDIO_E2E_FULL" in reasons or "need_ai()" in src:
        return "paid"
    if "STUDIO_E2E_WRITE" in reasons:
        return "write"
    return ""


def _costk(item) -> str:
    """Finer kind behind _cost: "ai" (small intake calls), "full" (a real run), "write" (creates data), or ""."""
    reasons = " ".join(str(m.kwargs.get("reason", "")) for m in item.iter_markers("skipif"))
    if "STUDIO_E2E_FULL" in reasons:
        return "full"
    c = _cost(item)
    return "ai" if c == "paid" else c

@pytest.hookimpl(tryfirst=True)  # -k / -m ke deselect se PEHLE chalao, taaki list hamesha poori rahe
def pytest_collection_modifyitems(session, config, items):
    if not STUDIO_COLLECT:
        return
    data = [{
        "id": i.nodeid,
        "module": Path(i.nodeid.split("::")[0]).stem.replace("test_", ""),
        "name": i.name,
        "markers": sorted({m.name for m in i.iter_markers() if m.name in ("smoke", "regression", "xfail", "ai_e2e", "p1", "p2", "p3")}),
        "type": next((m.name for m in i.iter_markers() if m.name in TYPE_MARKERS), ""),
        "tc": next((m.args[0] for m in i.iter_markers("tc") if m.args), ""),
        "cost": _cost(i),
        "costk": _costk(i),
    } for i in items]
    COLLECTED.write_text(json.dumps(data, indent=1), encoding="utf-8")


def _where(item):
    """Where on the website the problem is: the page address, the link itself, and the pages that contain that link.
    Only for generated (project) tests, which know the site address (BASE) and their page / link parameters."""
    mod = getattr(item, "module", None)
    base = (getattr(mod, "BASE", "") or "").rstrip("/")
    params = getattr(getattr(item, "callspec", None), "params", {}) or {}
    if not base:
        return None
    full = lambda p: base + (p if p.startswith("/") else "/" + p) if p else base + "/"
    w = {}
    pg = params.get("pg")
    if isinstance(pg, dict) and pg.get("path"):
        w["page"] = full(pg["path"])
    elif isinstance(params.get("path"), str):
        w["page"] = full(params["path"])
        src = (getattr(mod, "INTERNAL_SOURCES", {}) or {}).get(params["path"], [])
        if src:
            w["found_on"] = [full(p) for p in src]
    link = params.get("link")
    if isinstance(link, dict) and link.get("href"):
        w["link"] = link["href"]
        w["link_text"] = (link.get("text") or "")[:120]
        w["found_on"] = [full(p) for p in link.get("found_on", [])]
    return w or None


ROOT_DIR = Path(__file__).resolve().parents[1]


def _code_site(call):
    """Where in OUR code a failing test broke: file, line, function and the code line, plus the steps that led there.
    Only frames of this project are kept (not pytest or Playwright internals)."""
    ei = getattr(call, "excinfo", None)
    if ei is None:
        return None
    frames = []
    for entry in ei.traceback:
        try:
            rel = Path(str(entry.path)).resolve().relative_to(ROOT_DIR)
        except (ValueError, OSError):
            continue
        if ".venv" in rel.parts or "site-packages" in rel.parts:
            continue
        try:
            stmt = re.sub(r"\s+", " ", str(entry.statement)).strip()
        except Exception:                                   # noqa: BLE001
            stmt = ""
        frames.append({"file": rel.as_posix(), "line": entry.lineno + 1, "func": entry.name, "code": stmt[:240]})
    return {"exc": ei.typename, "frames": frames[-6:]} if frames else None


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    out = yield
    rep = out.get_result()
    if rep.failed and call.when in ("call", "setup"):
        try:
            rep.where = _where(item)
        except Exception:                                   # noqa: BLE001  (never break a test run for a label)
            rep.where = None
        try:
            rep.code_site = _code_site(call)
        except Exception:                                   # noqa: BLE001
            rep.code_site = None



def _skip_reason(report) -> str:
    """Why a test did not run: the skip message, or the reason given for a known issue (xfail)."""
    if hasattr(report, "wasxfail"):
        return str(report.wasxfail or "Known issue: this test is expected to fail until the site is fixed.")
    lr = report.longrepr
    if isinstance(lr, tuple) and len(lr) == 3:
        return str(lr[2]).replace("Skipped: ", "", 1)
    return str(lr)[:300]

def pytest_runtest_logreport(report):
    if not STUDIO_RUN:
        return
    if report.outcome == "rerun":
        return
    is_call = report.when == "call"
    failed_setup = report.when == "setup" and report.outcome != "passed"
    if not (is_call or failed_setup):
        return
    if hasattr(report, "wasxfail"):
        outcome = "xfailed" if report.outcome == "skipped" else "xpassed"
    else:
        outcome = report.outcome
    error = ""
    if report.failed:
        error = getattr(report.longrepr, "reprcrash", None)
        error = error.message if error else str(report.longrepr)[-600:]
    row = {"id": report.nodeid, "outcome": outcome, "duration": round(report.duration, 2),
           "error": error[:700], "ts": time.time()}
    if outcome in ("skipped", "xfailed"):
        row["skip"] = _skip_reason(report)[:400]
    if outcome == "failed" and getattr(report, "where", None):
        row["where"] = report.where
    if outcome == "failed" and getattr(report, "code_site", None):
        row["code"] = report.code_site
    with LIVE.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row) + "\n")


# ---------------------------------------------------------------- Live view (Chromium screencast)
import base64
import os

import pytest

LIVE_DIR = REPORTS / "live"


def _write_atomic(path: Path, data: bytes):
    """The live view is best effort: on Windows the replace can fail while the reader has the file open.
    Whatever happens, this must never fail a test."""
    try:
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_bytes(data)
        os.replace(tmp, path)
    except OSError:
        pass


@pytest.fixture(autouse=True)
def _studio_live_view(request):
    """While a test runs, write browser frames to reports/live/frame.jpg (the dashboard's 'Watch live')."""
    if not STUDIO_RUN or "page" not in request.fixturenames:
        yield
        return
    page = request.getfixturevalue("page")
    LIVE_DIR.mkdir(parents=True, exist_ok=True)
    meta = LIVE_DIR / "current.json"
    _write_atomic(meta, json.dumps({"test": request.node.nodeid, "state": "running", "ts": time.time()}).encode())
    cdp = None
    try:
        cdp = page.context.new_cdp_session(page)  # Chromium only; skipped for other browsers
        def on_frame(ev):
            _write_atomic(LIVE_DIR / "frame.jpg", base64.b64decode(ev["data"]))
            try:
                cdp.send("Page.screencastFrameAck", {"sessionId": ev["sessionId"]})
            except Exception:
                pass
        cdp.on("Page.screencastFrame", on_frame)
        cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 55, "maxWidth": 1280, "everyNthFrame": 2})
    except Exception:
        cdp = None
    yield
    try:
        if cdp:
            cdp.send("Page.stopScreencast")
    except Exception:
        pass
    _write_atomic(meta, json.dumps({"test": request.node.nodeid, "state": "idle", "ts": time.time()}).encode())


def pytest_sessionfinish(session, exitstatus):
    """A run that ends early must not leave the dashboard's live view on 'running'."""
    meta = LIVE_DIR / "current.json"
    if STUDIO_RUN and meta.exists():
        _write_atomic(meta, json.dumps({"state": "idle", "ts": time.time()}).encode())
