"""Schedules fire once when due, never twice, and a run nobody watches never waits for an answer."""
import sys
import time
import types
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
import schedule   # noqa: E402
import studio   # noqa: E402


def _t(y, m, d, h, mi):
    return time.mktime((y, m, d, h, mi, 0, 0, 0, -1))


def test_due_once_per_slot():
    s = schedule.clean({"enabled": True, "every": "daily", "time": "02:00"})
    now = _t(2030, 5, 7, 9, 0)                                   # a Tuesday, 09:00
    assert schedule.due(s, now) and not schedule.due({**s, "last": _t(2030, 5, 7, 2, 1)}, now)
    assert schedule.due({**s, "last": _t(2030, 5, 6, 2, 1)}, now) and not schedule.due({**s, "enabled": False}, now)
    assert schedule.due({**s, "last": None}, _t(2030, 5, 7, 1, 0)) and not schedule.due({**s, "last": _t(2030, 5, 6, 2, 1)}, _t(2030, 5, 7, 1, 0)), "before today's time only yesterday's slot counts"
    w = schedule.clean({"enabled": True, "every": "weekly", "time": "08:00", "weekday": 0})   # Mondays
    assert schedule.due(w, now) and not schedule.due({**w, "last": _t(2030, 5, 6, 8, 5)}, now)
    h = schedule.clean({"enabled": True, "every": "hourly"})
    assert schedule.due(h, _t(2030, 5, 7, 9, 5)) and not schedule.due({**h, "last": _t(2030, 5, 7, 9, 1)}, _t(2030, 5, 7, 9, 5))
    assert schedule.due({**h, "last": _t(2030, 5, 7, 8, 40)}, _t(2030, 5, 7, 9, 20))
    assert schedule.next_run(s, now) > now and schedule.next_run({**s, "enabled": False}, now) is None


def test_bad_input_is_cleaned(tmp_path):
    s = schedule.write(tmp_path, {"enabled": "yes", "every": "never", "time": "99:99", "weekday": "x"})
    assert s["enabled"] is True and s["every"] == "daily" and s["time"] == "23:59" and s["weekday"] == 0
    schedule.mark_ran(tmp_path, 123.0)
    assert schedule.read(tmp_path)["last"] == 123.0 and schedule.write(tmp_path, {"enabled": False})["last"] == 123.0


def test_unattended_run_never_waits_and_stays_read_only(tmp_path, monkeypatch):
    cid = tmp_path.name
    studio.API = types.SimpleNamespace(cdir=lambda c: tmp_path, conn=lambda c: {"id": c, "name": "P", "url": "https://shop.example.com"}, creds=lambda c: ("a@b.c", "pw"))
    monkeypatch.setattr(studio, "say", lambda *a, **k: None)
    studio.UNATTENDED[cid] = time.time()
    assert studio._wait(cid) == {"cmd": "skip"}, "nobody is there to answer"
    assert studio._ok_write(cid) is False and studio.state(cid).get("allow_write") is None, "no silent 'no' is saved for later runs"
    studio.UNATTENDED.pop(cid)
    studio.UNATTENDED[cid] = time.time() - 99999
    assert studio.unattended(cid) is False and cid not in studio.UNATTENDED, "a leaked flag expires"
    assert studio.run_unattended(cid)[0] is False and studio.run_unattended("_home")[0] is False


def test_ci_status_exit_code(tmp_path):
    cid = tmp_path.name
    studio.API = types.SimpleNamespace(cdir=lambda c: tmp_path, conn=lambda c: {"id": c, "name": "P", "url": "https://x.test"})
    assert studio.ci_status(cid)["state"] == "never run" and studio.ci_status(cid)["exit"] == 1
    (tmp_path / "studio_runs").mkdir()
    import json
    (tmp_path / "studio_runs" / "r1.json").write_text(json.dumps({"id": "r1", "started": 1, "results": [{"status": "passed"}, {"status": "skipped"}]}), encoding="utf-8")
    assert studio.ci_status(cid)["exit"] == 0
    (tmp_path / "studio_runs" / "r2.json").write_text(json.dumps({"id": "r2", "started": 2, "results": [{"status": "passed"}, {"status": "failed"}]}), encoding="utf-8")
    assert studio.ci_status(cid)["exit"] == 1 and studio.ci_status(cid)["failed"] == 1
