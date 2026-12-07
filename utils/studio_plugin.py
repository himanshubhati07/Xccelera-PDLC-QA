"""Pytest plugin: QA Studio UI ke liye live results + collected tests JSON likhta hai."""
import json
import time

import pytest
from pathlib import Path

REPORTS = Path(__file__).resolve().parent.parent / "reports"
LIVE = REPORTS / "live.jsonl"
COLLECTED = REPORTS / "collected.json"


def pytest_sessionstart(session):
    REPORTS.mkdir(exist_ok=True)
    LIVE.write_text("", encoding="utf-8")


@pytest.hookimpl(tryfirst=True)  # -k / -m ke deselect se PEHLE chalao, taaki list hamesha poori rahe
def pytest_collection_modifyitems(session, config, items):
    data = [{
        "id": i.nodeid,
        "module": Path(i.nodeid.split("::")[0]).stem.replace("test_", ""),
        "name": i.name,
        "markers": sorted({m.name for m in i.iter_markers() if m.name in ("smoke", "regression", "xfail", "ai_e2e")}),
    } for i in items]
    COLLECTED.write_text(json.dumps(data, indent=1), encoding="utf-8")


def pytest_runtest_logreport(report):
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
    with LIVE.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row) + "\n")


# ---------------------------------------------------------------- Live view (Chromium screencast)
import base64
import os

import pytest

LIVE_DIR = REPORTS / "live"


def _write_atomic(path: Path, data: bytes):
    """Live view best-effort hai: Windows me reader file khole ho to replace fail ho sakta hai.
    Kuch bhi ho, test ko kabhi fail nahi karna chahiye."""
    try:
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_bytes(data)
        os.replace(tmp, path)
    except OSError:
        pass


@pytest.fixture(autouse=True)
def _studio_live_view(request):
    """Test chalte waqt browser ke frames reports/live/frame.jpg me likhta hai (QA Studio 'Watch live')."""
    if "page" not in request.fixturenames:
        yield
        return
    page = request.getfixturevalue("page")
    LIVE_DIR.mkdir(parents=True, exist_ok=True)
    meta = LIVE_DIR / "current.json"
    _write_atomic(meta, json.dumps({"test": request.node.nodeid, "state": "running", "ts": time.time()}).encode())
    cdp = None
    try:
        cdp = page.context.new_cdp_session(page)  # sirf Chromium; baaki browsers me skip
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
