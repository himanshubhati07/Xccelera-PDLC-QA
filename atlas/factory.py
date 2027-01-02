"""Test Factory: every project on one screen, and a queue that updates the suites or runs the tests of many projects, one project after the other.

  overview(projects)       one row per project: suite size, the latest run, the pass-rate trend, open bugs, whether it is busy
  enqueue(ids, action)     action "update" (add what is new on the site, fix what changed) or "run" (run the whole suite, unattended)
  queue_state()            what the queue is doing

Queued work never asks anything (it runs unattended): a test that needs a decision or a file is skipped, as in a scheduled run.
One project runs at a time, so the computer and the sites are not overloaded; a project that is busy is waited for.
"""
import threading
import time

import insights
import studio as S

ACTIONS = {"update": "Update the test suite", "run": "Run the whole suite"}
POLL = 5
LOCK = threading.Lock()
QUEUE = []            # [{cid, name, action, state: waiting|running|done|skipped, note, at, ended}]
WORKER = {"thread": None}


def _busy(cid):
    return S.live(cid) or (S.API.job_state(cid) == "running" if hasattr(S.API, "job_state") else False)


def row(c):
    """One project's line in the factory table."""
    cid = c["id"]
    s = S.state(cid)
    runs = S.store.runs(S.API.cdir(cid))
    ins = insights.project(runs, S.bugs_of(cid), tuple(set(S.DONE_STATES) | {"invalid"}), kinds={i["id"]: i.get("type") for i in s["suite"]})
    judged = [r for r in ins["runs"] if r["pass_rate"] is not None]
    big = [r for r in judged if r["total"] >= 5] or judged                  # a run of one or two tests says little about the whole product
    latest = [r for r in ins["runs"] if r["total"] >= 5] or ins["runs"]     # the latest run is shown as it is, also when it could judge nothing
    last = latest[-1] if latest else None
    sev = ins["bugs"]["by_severity"]
    return {"id": cid, "name": c.get("name") or cid, "url": c.get("url", ""), "items": len(s["suite"]),
            "last": {"at": last["at"], "name": last["name"], "pass_rate": last["pass_rate"], "passed": last["passed"], "failed": last["failed"], "unproven": last["unproven"], "total": last["total"]} if last else None,
            "trend": [r["pass_rate"] for r in big[-6:]], "open_bugs": ins["bugs"]["open"], "high_bugs": sev.get("Critical", 0) + sev.get("High", 0),
            "flaky": len(ins["flaky"]), "new_failures": len(ins["changes"]["new_failures"]), "busy": _busy(cid)}


def overview(projects):
    out = []
    for c in projects:
        try:
            out.append(row(c))
        except Exception as exc:                                              # noqa: BLE001  one broken project must not hide the others
            S.log_problem(c["id"], "reading the project for the Test Factory", exc)
            out.append({"id": c["id"], "name": c.get("name") or c["id"], "url": c.get("url", ""), "error": "could not be read (see Settings > Problems Atlas hit)"})
    return {"projects": out, "queue": queue_state()}


def queue_state():
    with LOCK:
        return [dict(q) for q in QUEUE[-40:]]


def enqueue(ids, action, conn):
    """Add projects to the queue. conn(cid) -> the project or None. Returns the queue."""
    if action not in ACTIONS:
        raise ValueError("choose update or run")
    added = 0
    with LOCK:
        for cid in dict.fromkeys(ids or []):
            c = conn(cid)
            if not c or any(q["cid"] == cid and q["action"] == action and q["state"] in ("waiting", "running") for q in QUEUE):
                continue
            QUEUE.append({"cid": cid, "name": c.get("name") or cid, "action": action, "state": "waiting", "note": "", "at": int(time.time()), "ended": None})
            added += 1
        if added and not (WORKER["thread"] and WORKER["thread"].is_alive()):
            WORKER["thread"] = threading.Thread(target=_work, daemon=True)
            WORKER["thread"].start()
    if not added:
        raise ValueError("nothing new to add: the chosen projects are already waiting in the queue")
    return queue_state()


def clear_finished():
    with LOCK:
        QUEUE[:] = [q for q in QUEUE if q["state"] in ("waiting", "running")]
    return queue_state()


def _set(q, **kw):
    with LOCK:
        q.update(kw)


def _wait_idle(cid, limit):
    t0 = time.time()
    while _busy(cid):
        if time.time() - t0 > limit:
            return False
        time.sleep(POLL)
    return True


def _update(cid):
    def fn(p):
        S.UNATTENDED[cid] = time.time()                                     # never asks: a question would stop the whole queue
        try:
            return S.update_suite(cid, p)
        finally:
            S.UNATTENDED.pop(cid, None)
    S._start(cid, "studio", fn, "Update the test suite (Test Factory)", echo=True)
    return True, "started"


def _one(q):
    cid, limit = q["cid"], (S.MAX_RUN_MINUTES + 15) * 60
    if not S.API.conn(cid):
        return _set(q, state="skipped", note="the project was deleted", ended=int(time.time()))
    if not _wait_idle(cid, limit):
        return _set(q, state="skipped", note="the project stayed busy with other work", ended=int(time.time()))
    _set(q, state="running", note="")
    started, why = (S.run_unattended(cid, "Test Factory") if q["action"] == "run" else _update(cid))
    if not started:
        return _set(q, state="skipped", note={"no suite": "there is no test suite yet: build it first", "no login saved for this project": "no login is saved for this project",
                                              "busy": "the project was busy"}.get(why, why), ended=int(time.time()))
    time.sleep(POLL)                                                         # the job needs a moment to show as running
    _wait_idle(cid, limit)
    _set(q, state="done", note="finished", ended=int(time.time()))


def _work():
    while True:
        with LOCK:
            q = next((x for x in QUEUE if x["state"] == "waiting"), None)
        if not q:
            return
        try:
            _one(q)
        except Exception as exc:                                              # noqa: BLE001  the next project still runs
            S.log_problem(q["cid"], "Test Factory queue", exc)
            _set(q, state="skipped", note=f"it went wrong ({S.redact(str(exc), 100)})", ended=int(time.time()))
