"""Scheduled testing: a project can be tested by itself every hour, every day or every week. Nobody has to be there.

A schedule is saved per project in schedule.json. A small thread in the server looks every 30 seconds and starts the runs that are due.
"""
import time

from core import load_json, save_json

EVERY = ("hourly", "daily", "weekly")


def default():
    return {"enabled": False, "every": "daily", "time": "02:00", "weekday": 0, "last": None}


def clean(raw):
    """Only known values, so a bad request cannot save nonsense."""
    r = {**default(), **{k: v for k, v in (raw or {}).items() if k in default()}}
    r["enabled"] = bool(r["enabled"])
    r["every"] = r["every"] if r["every"] in EVERY else "daily"
    try:
        h, m = str(r["time"]).split(":")
        r["time"] = f"{min(23, max(0, int(h))):02d}:{min(59, max(0, int(m))):02d}"
    except (ValueError, TypeError):
        r["time"] = "02:00"
    try:
        r["weekday"] = min(6, max(0, int(r["weekday"])))
    except (ValueError, TypeError):
        r["weekday"] = 0
    return r


def _target(sch, now):
    """The most recent moment this schedule should have fired (a timestamp), at or before `now`."""
    lt = time.localtime(now)
    if sch["every"] == "hourly":
        return now - lt.tm_min * 60 - lt.tm_sec                  # the start of the current local hour
    h, m = (int(x) for x in sch["time"].split(":"))
    day = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, h, m, 0, 0, 0, -1))
    if sch["every"] == "daily":
        return day if day <= now else day - 86400
    back = (lt.tm_wday - sch["weekday"]) % 7
    t = day - back * 86400
    return t if t <= now else t - 7 * 86400


def due(sch, now=None):
    now = now or time.time()
    if not sch.get("enabled"):
        return False
    last = sch.get("last") or 0
    return last < _target(sch, now) and (not last or now - last > 600)


def next_run(sch, now=None):
    now = now or time.time()
    if not sch.get("enabled"):
        return None
    t = _target(sch, now)
    step = {"hourly": 3600, "daily": 86400, "weekly": 7 * 86400}[sch["every"]]
    return t + step


def read(folder, name="schedule"):
    return clean(load_json(folder / f"{name}.json", default()))


def write(folder, raw, name="schedule"):
    cur = read(folder, name)
    new = clean({**raw, "last": cur.get("last")})
    save_json(folder / f"{name}.json", new)
    return new


def mark_ran(folder, when=None, name="schedule"):
    cur = read(folder, name)
    cur["last"] = when or time.time()
    save_json(folder / f"{name}.json", cur)


def loop(project_ids, folder_of, run, stop=lambda: False, every=30, name="schedule"):
    """Forever: start every run that is due. `run(cid)` returns (started, why)."""
    while not stop():
        try:
            ids = list(project_ids())
        except Exception as exc:                                          # noqa: BLE001  a list that cannot be read now is read again next time
            __import__("core").log_problem("schedule.loop", "reading the project list", exc)
            ids = []
        for cid in ids:
            try:
                f = folder_of(cid)
                sch = read(f, name)
                if due(sch):
                    ok, why = run(cid)
                    if ok or why == "no suite":
                        mark_ran(f, None, name)                     # no suite: nothing to run, do not retry every 30 seconds
            except Exception as exc:                                      # noqa: BLE001
                __import__("core").log_problem("schedule.loop", "a scheduled run", exc, cid)
                pass
        time.sleep(every)
