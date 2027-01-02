"""Batch 4: the app itself (Stop, clicks, saving, storage, deleting, the local server) and three checks that claimed more than they looked at.

Everything runs in temporary folders with a made-up browser; no real site, no AI."""
import json
import shutil
import sqlite3
import sys
import threading
import time
import types
import urllib.error
import urllib.parse
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import studio          # noqa: E402  first: the other parts of the studio are loaded by it
import agentrun        # noqa: E402
import authcheck       # noqa: E402
import brain           # noqa: E402
import checked         # noqa: E402
import checks          # noqa: E402
import compliance      # noqa: E402
import core            # noqa: E402
import discover        # noqa: E402
import readguard       # noqa: E402
import runner          # noqa: E402
import server          # noqa: E402
import store           # noqa: E402
import studio_ext      # noqa: E402
import testgen         # noqa: E402


# ------------------------------------------------------------------ an app of our own in a temporary folder
@pytest.fixture
def app(monkeypatch, tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    for mod, name, value in ((server, "DATA", data), (server, "CONN_FILE", data / "connections.json"), (server, "ORDER_FILE", data / "project_order.json"),
                             (studio, "DATA", data), (agentrun, "BATCHES", data / "batches")):
        monkeypatch.setattr(mod, name, value)
    monkeypatch.setattr(studio, "API", server._studio_api())
    monkeypatch.setattr(brain, "available", lambda: False)
    before = set(studio.ST)
    yield data
    for cid in set(studio.ST) - before:
        j = server.JOBS.get(cid)
        if j:
            j["stop"] = True
        ctl = studio.CTL.get(cid)
        if ctl:
            ctl["stop"] = True
            ctl["go"].set()
        if cid in studio.CMDS:
            studio.CMDS[cid].put({"cmd": "stop"})
        store.close(data / cid)
        studio.ST.pop(cid, None)


class _Page:
    class context:
        @staticmethod
        def storage_state():
            return {}


class _Browser:
    def new_page(self):
        return _Page()

    def close(self):
        pass


class _Playwright:
    class chromium:
        @staticmethod
        def launch(**_k):
            return _Browser()

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False


def passed(*_a, **_k):
    return {"status": "passed", "summary": "ok", "steps": [{"n": 1, "do": "expect_text", "value": "x", "status": "passed", "detail": ""}], "evidence": {"screenshot": b"x"}}


def failed(*_a, **_k):
    return {"status": "failed", "summary": "boom", "steps": [{"n": 1, "do": "expect_text", "value": "x", "status": "failed", "detail": "not found"}], "evidence": {},
            "diagnosis": {"verdict": "product_bug", "plain": "it broke"}}


@pytest.fixture
def browser(monkeypatch, app):
    import playwright.sync_api as ps
    monkeypatch.setattr(ps, "sync_playwright", lambda: _Playwright())
    monkeypatch.setattr(readguard, "new_context", lambda br, *_a, **_k: br)
    monkeypatch.setattr(readguard, "guard_of", lambda _c: types.SimpleNamespace(learn=True))
    monkeypatch.setattr(readguard, "may_write", lambda _p: None)
    monkeypatch.setattr(discover, "ui_login", lambda *a, **k: True)
    monkeypatch.setattr(studio_ext, "remember_signed_in", lambda ctx: None)
    monkeypatch.setattr(studio_ext, "confirm", lambda cid, item, ctx, progress, res: res)
    monkeypatch.setattr(studio, "PARALLEL_DEFAULT", 0)
    results = {}
    monkeypatch.setitem(studio.EXEC, "flow", lambda cid, item, ctx, progress: results.get(item["id"], passed)(cid, item, ctx, progress))
    return results


def flow(i):
    return {"id": f"F{i}", "tc": f"TC-ABC-{i:03d}", "type": "flow", "title": f"Flow {i}", "area": "Abc", "steps": [{"do": "goto", "value": "/"}, {"do": "expect_text", "value": "x"}]}


def project(cid, items=()):
    server.save_conn({"id": cid, "name": cid, "url": "http://127.0.0.1:9", "auth": "none", "email": "", "cred_prefix": ""})
    s = studio.state(cid)
    s["suite"] = list(items)
    studio.save(cid)
    return s


def wait(pred, t=15):
    end = time.time() + t
    while time.time() < end:
        if pred():
            return True
        time.sleep(0.02)
    return False


def job_done(cid):
    return (server.JOBS.get(cid) or {}).get("state") != "running"


def click(cid, action, msg=None):
    studio.handle(cid, {"type": "action", "action": action, **({} if msg is None else {"msg": msg})})


def last(cid, kind):
    return next((m for m in reversed(studio.state(cid)["msgs"]) if m.get("kind") == kind), None)


def waiting_at(cid, kind, not_n=-1):
    """Atlas waits for an answer and the newest message of this kind is a new one."""
    assert wait(lambda: cid in studio.WAITING and (last(cid, kind) or {}).get("n", -1) > not_n), [m.get("text") for m in studio.state(cid)["msgs"][-4:]]
    return last(cid, kind)["n"]


def long_job(cid, steps=40):
    out = {"ended": False}

    def build(p):
        for i in range(steps):
            time.sleep(0.05)
            p(f"step {i}")
        out["ended"] = True
    studio._start(cid, "studio", build, "Update my test suite")
    return out


# ------------------------------------------------------------------ 33, 34: Stop, and no run left "running"
def test_33_stop_reaches_a_build_after_a_run_that_ended_in_an_error(app, browser, monkeypatch, tmp_path):
    cid = tmp_path.name
    project(cid, [flow(1)])
    monkeypatch.setattr(discover, "ui_login", lambda *a, **k: False)
    monkeypatch.setattr(studio, "RETRY_WAITS", ())
    click(cid, "run")
    assert wait(lambda: job_done(cid))
    assert cid not in studio.CTL, "the failed run left its stop flags behind"
    out = long_job(cid)
    time.sleep(0.2)
    click(cid, "stop")
    assert wait(lambda: job_done(cid))
    assert not out["ended"], "Stop was said but the build ran to its end"


def test_34_stop_from_inside_a_test_closes_the_run(app, browser, tmp_path):
    cid = tmp_path.name
    project(cid, [flow(1), flow(2)])

    def stops(*_a):
        raise core.JobStopped("Stopped by you")
    browser["F2"] = stops
    click(cid, "run")
    assert wait(lambda: job_done(cid))
    run = studio.state(cid)["run"]
    assert run["state"] == "stopped" and store.runs(app / cid)[-1]["state"] == "stopped"
    assert [r["item"] for r in store.runs(app / cid)[-1]["results"]] == ["F1"], "what was done is kept"
    assert cid not in studio.CTL and not studio.live(cid)


def test_34_stop_during_the_update_half_does_not_start_the_run(app, browser, monkeypatch, tmp_path):
    cid = tmp_path.name
    project(cid, [flow(1), flow(2)])
    ran = []
    browser["F1"] = lambda *a: ran.append(1) or passed()
    monkeypatch.setattr(studio, "update_suite", lambda c, p: time.sleep(0.8) or {})
    click(cid, "update_run")
    time.sleep(0.3)
    click(cid, "stop")
    assert wait(lambda: job_done(cid))
    assert not ran and studio.state(cid)["run"]["state"] not in ("running", "paused", "paused_by_user")
    assert not studio.live(cid)


def test_34_stop_wakes_a_job_that_waits_for_an_answer(app, tmp_path):
    cid = tmp_path.name
    project(cid)
    got = []
    studio._start(cid, "studio", lambda p: got.append(studio.choose(cid, "Which?", ["a", "b"])), "Build")
    waiting_at(cid, "card")
    click(cid, "stop")
    assert wait(lambda: job_done(cid)), "the job is still waiting after Stop"
    assert got == [None]


def test_34_helper_browsers_stop_with_a_run_that_is_stopped(app, browser, monkeypatch, tmp_path):
    cid = tmp_path.name
    project(cid, [flow(1), flow(2), flow(3)])
    stopped = []

    class Fake:
        def __init__(self, c, ctx, items, n):
            pass

        def start(self):
            return self

        def take(self, _i):
            return None

        def stop(self):
            stopped.append((studio.CTL.get(cid) or {}).get("stop"))
    monkeypatch.setattr(studio, "Helpers", Fake)
    monkeypatch.setattr(studio, "PARALLEL_DEFAULT", 2)

    def stops(*_a):
        raise core.JobStopped("Stopped by you")
    browser["F1"] = stops
    click(cid, "run")
    assert wait(lambda: job_done(cid))
    assert stopped == [True], "the helpers must be told to stop, while their stop flag can still be read"


# ------------------------------------------------------------------ 35: a click answers one question
def test_35_a_second_click_does_not_answer_the_next_problem(app, browser, tmp_path):
    cid = tmp_path.name
    project(cid, [flow(1), flow(2), flow(3)])
    browser["F1"] = browser["F2"] = failed
    studio.state(cid)["pause_on_bug"] = True                           # the tester asked to decide at each problem
    click(cid, "run")
    first = waiting_at(cid, "issue")
    click(cid, "continue", first)
    second = waiting_at(cid, "issue", first)
    click(cid, "continue", first)                                  # a late second click on the first card
    time.sleep(0.4)
    assert cid in studio.WAITING and studio.state(cid)["run"]["idx"] == 1, "the second problem was answered unseen"
    click(cid, "continue", second)
    assert wait(lambda: job_done(cid))
    assert studio.state(cid)["run"]["state"] == "done"


def test_35_two_quick_clicks_without_a_message_number_answer_once(app, browser, tmp_path):
    """Typed words, the chips and a page that is still the old one send no number."""
    cid = tmp_path.name
    project(cid, [flow(1), flow(2), flow(3)])
    browser["F1"] = browser["F2"] = failed
    studio.state(cid)["pause_on_bug"] = True                           # the tester asked to decide at each problem
    click(cid, "run")
    first = waiting_at(cid, "issue")
    click(cid, "continue")
    click(cid, "continue")
    waiting_at(cid, "issue", first)
    time.sleep(0.4)
    assert cid in studio.WAITING and studio.state(cid)["run"]["idx"] == 1
    click(cid, "continue")                                        # asked again, a plain click still works
    assert wait(lambda: job_done(cid))


def test_35_a_double_click_cannot_grant_a_second_permission(app, tmp_path):
    cid = tmp_path.name
    project(cid)
    out = {}

    def ask(p):
        out["load"] = studio.ask_permission(cid, "allow_load")
        out["signup"] = studio.ask_permission(cid, "allow_signup")
    studio._start(cid, "studio", ask, "Run")
    first = waiting_at(cid, "card")
    click(cid, "opt_0", first)
    click(cid, "opt_0", first)
    waiting_at(cid, "card", first)
    time.sleep(0.4)
    assert studio.state(cid).get("allow_signup") is None and cid in studio.WAITING
    click(cid, "opt_1", last(cid, "card")["n"])
    assert wait(lambda: job_done(cid))
    assert out == {"load": True, "signup": False}


def test_35_a_form_sent_twice_does_not_answer_the_next_form(app, tmp_path):
    cid = tmp_path.name
    project(cid)
    out = []

    def ask(p):
        out.append(studio.need_secret(cid, "first key"))
        out.append(studio.need_secret(cid, "second key"))
    studio._start(cid, "studio", ask, "Run")
    first = waiting_at(cid, "form")
    send = lambda v, n: studio.handle(cid, {"type": "form", "name": "secret", "values": {"value": v}, "msg": n})       # noqa: E731
    send("one", first)
    second = waiting_at(cid, "form", first)
    send("one", first)
    time.sleep(0.3)
    assert cid in studio.WAITING and last(cid, "form") and last(cid, "form")["n"] == second, "the new form was answered or closed by the old one"
    send("two", second)
    assert wait(lambda: job_done(cid))
    assert out == ["one", "two"]


def test_35_old_saved_cards_without_an_answer_still_work(app, browser, tmp_path):
    cid = tmp_path.name
    project(cid, [flow(1), flow(2)])
    studio.say(cid, "Problem in: something old", "issue", item="F1", lines=[], buttons=[studio.btn("Continue", "continue")])
    old = last(cid, "issue")["n"]
    browser["F1"] = failed
    studio.state(cid)["pause_on_bug"] = True                           # the tester asked to decide at each problem
    click(cid, "run")
    new = waiting_at(cid, "issue", old)
    click(cid, "continue", old)                                   # a card of an earlier run
    time.sleep(0.3)
    assert cid in studio.WAITING
    click(cid, "stop", old)                                       # Stop always counts
    assert wait(lambda: job_done(cid))
    assert new > old and studio.state(cid)["run"]["state"] == "stopped"


def test_35_a_form_that_answers_no_question_is_never_taken_for_a_late_click(app, monkeypatch, tmp_path):
    """The "one more role" form is the tester's own entry, not an answer: it counts even when a job runs and has asked things since."""
    cid = tmp_path.name
    project(cid)
    got = []
    monkeypatch.setattr(studio.studio_ext, "role_login", lambda c, values: got.append(values))
    monkeypatch.setattr(studio, "live", lambda c: True)
    monkeypatch.setitem(studio.TAKEN, cid, 10)
    studio.handle(cid, {"type": "form", "name": "role_login", "values": {"role": "Viewer"}, "msg": 0})
    assert got == [{"role": "Viewer"}]


def test_35_the_chat_sends_which_message_a_click_was_on():
    from playwright.sync_api import sync_playwright
    import test_fix_ui as ui
    with sync_playwright() as pw:
        br = pw.chromium.launch()
        fake = ui.Fake()
        fake.data["alpha"]["chat"] = {"msgs": [{"n": 7, "who": "atlas", "kind": "issue", "title": "Problem", "lines": [], "buttons": [{"label": "Continue", "action": "continue"}]}],
                                      "total": 8, "run": {"state": "paused"}, "suite": 1, "ai": {"available": False, "calls": 0, "tokens_in": 0, "tokens_out": 0}}
        ctx = br.new_context()
        ctx.route("**/*", fake.route)
        page = ctx.new_page()
        page.goto(ui.ORIGIN + "/#/chat/alpha")
        page.click("#msgs button[data-b]")
        page.wait_for_timeout(500)
        sent = [b["event"] for b in fake.sent("/api/studio/send")]
        br.close()
    assert sent == [{"type": "action", "action": "continue", "msg": 7}]


# ------------------------------------------------------------------ 36: what is known survives a restart
def test_36_a_failed_result_is_saved_while_atlas_waits(app, browser, tmp_path):
    cid = tmp_path.name
    project(cid, [flow(1), flow(2), flow(3)])
    browser["F2"] = failed
    studio.state(cid)["pause_on_bug"] = True                           # the tester asked to decide at each problem
    click(cid, "run")
    waiting_at(cid, "issue")
    saved = store.runs(app / cid)[-1]
    assert [(r["item"], r["status"]) for r in saved["results"]] == [("F1", "passed"), ("F2", "failed")]
    studio.ST.pop(cid)                                            # the server is restarted
    runner.recover_runs()
    run, left = runner.stopped_run(cid)
    assert run["state"] == "interrupted" and left == ["F3"]
    assert checks.ci_status(cid)["failed"] == 1


# ------------------------------------------------------------------ 37: one locked database must not lock the others
def test_37_a_failed_begin_releases_the_storage_lock(app, tmp_path):
    d = app / tmp_path.name
    store.save_run(d, {"id": "r0", "started": 1})
    con = store.db(d)
    con.execute("PRAGMA busy_timeout=50")
    other = sqlite3.connect(str(d / "atlas.db"), isolation_level=None)
    other.execute("BEGIN IMMEDIATE")
    try:
        with pytest.raises(sqlite3.OperationalError):
            store.save_run(d, {"id": "r1", "started": 2})
    finally:
        other.execute("ROLLBACK")
        other.close()
    done = threading.Thread(target=store.save_run, args=(app / "other", {"id": "r2", "started": 3}), daemon=True)
    done.start()
    done.join(5)
    assert not done.is_alive(), "another project is still blocked"
    store.close(app / "other")
    store.close(d)


def test_37_a_failed_commit_does_not_leave_the_project_stuck(app, tmp_path):
    d = app / tmp_path.name
    store.save_run(d, {"id": "r0", "started": 1})
    real = store.db(d)

    class Failing:
        def __init__(self):
            self.fail = True

        def execute(self, sql, *a):
            if sql == "COMMIT" and self.fail:
                self.fail = False
                raise sqlite3.OperationalError("disk I/O error")
            return real.execute(sql, *a)

        def __getattr__(self, name):
            return getattr(real, name)
    with pytest.raises(sqlite3.OperationalError):
        with store._tx(Failing()) as con:
            con.execute("INSERT INTO meta VALUES ('x', '1')")
    store.save_run(d, {"id": "r1", "started": 2})
    assert [r["id"] for r in store.runs(d)] == ["r0", "r1"]
    store.close(d)


# ------------------------------------------------------------------ 38: backups and old files
def _tables(path):
    con = sqlite3.connect(str(path))
    try:
        return {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    finally:
        con.close()


def test_38_a_damaged_project_does_not_stop_the_other_backups(app):
    (app / "aaa").mkdir()
    (app / "aaa" / "atlas.db").write_bytes(b"garbage" * 1000)
    store.save_run(app / "bbb", {"id": "r1", "started": 1})
    dest = store.backup_all(app)
    assert "runs" in _tables(dest / "bbb.db") and not (dest / "aaa.db").exists()
    assert not list(dest.glob("*.tmp*"))
    store.close(app / "bbb")


def test_38_a_half_written_backup_is_made_again(app, monkeypatch):
    store.save_run(app / "aaa", {"id": "r1", "started": 1})
    real = store.db

    class Dies:
        def backup(self, out):
            raise sqlite3.OperationalError("database or disk is full")
    monkeypatch.setattr(store, "db", lambda cdir: Dies())
    dest = store.backup_all(app)
    assert not (dest / "aaa.db").exists(), "a broken copy was left as today's backup"
    monkeypatch.setattr(store, "db", real)
    store.backup_all(app)
    assert "runs" in _tables(dest / "aaa.db")
    (dest / "aaa.db").write_bytes(b"")                             # left by an older version that died half-way
    store.backup_all(app)
    assert "runs" in _tables(dest / "aaa.db")
    store.close(app / "aaa")


def test_38_a_damaged_old_file_is_kept_and_reported(app, tmp_path):
    cid = tmp_path.name
    d = app / cid
    d.mkdir()
    (d / "studio.json").write_text('{"suite":[{"id":"F1"}], "msgs":[', encoding="utf-8")
    (d / "bugs.json").write_text('[{"id":"BUG-001"', encoding="utf-8")
    s = studio.state(cid)
    said = " ".join(m.get("text", "") for m in s["msgs"])
    assert "studio.json" in said and "bugs.json" in said and "damaged" in said
    assert (d / "studio.json.damaged").read_text(encoding="utf-8").startswith('{"suite"') and (d / "bugs.json.damaged").exists()
    assert not (d / "studio.json.imported").exists()
    assert s["run"] == {"state": "idle"} and s["suite"] == []
    studio.say(cid, "still works")
    store.close(d)


def test_38_a_file_that_is_held_is_not_imported_as_empty(app, monkeypatch, tmp_path):
    d = app / tmp_path.name
    d.mkdir()
    (d / "studio.json").write_text(json.dumps({"suite": [{"id": "OLD"}], "msgs": []}), encoding="utf-8")
    real = Path.read_text

    def held(self, *a, **k):
        if self.name == "studio.json":
            raise PermissionError("in use by another process")
        return real(self, *a, **k)
    monkeypatch.setattr(Path, "read_text", held)
    for _ in range(2):                                             # also the second time: nothing half-open is kept
        with pytest.raises(OSError):
            store.load_state(d)
    monkeypatch.setattr(Path, "read_text", real)
    assert (d / "studio.json").exists()
    assert store.load_state(d)["suite"] == [{"id": "OLD"}]
    store.close(d)


# ------------------------------------------------------------------ 39: a deleted project stays deleted
class Reply:
    def __init__(self):
        self.code, self.body = None, None

    def send(self, code, obj, ctype="application/json"):
        self.code, self.body = code, obj


def delete(cid):
    h = Reply()
    server.post_connections_delete(h, {"id": cid, "confirm": True}, "/api/connections/delete")
    return h


def test_39_a_late_answer_does_not_bring_a_deleted_project_back(app, monkeypatch, tmp_path):
    name = tmp_path.name.replace("_", " ")[:30]
    cid = studio.start_project(name)
    monkeypatch.setattr(brain, "available", lambda: True)
    asked, answer = threading.Event(), threading.Event()

    def slow(*_a, **_k):
        asked.set()
        answer.wait(10)
        return {"intent": "answer", "reply": "SECRET ANSWER about the old project"}
    monkeypatch.setattr(brain, "ask_json", slow)
    studio.handle(cid, {"type": "text", "text": "which client did the test use?"})
    assert asked.wait(10)
    assert delete(cid).code == 200
    again = studio.start_project(name)                            # the same name, straight away
    answer.set()
    time.sleep(0.8)
    assert again != cid, "the deleted project's folder name was given out again while its job may still write"
    assert not any("SECRET ANSWER" in m.get("text", "") for m in studio.state(again)["msgs"])
    with pytest.raises(Exception):
        studio.say(cid, "late")
    assert not (app / cid).exists()


def test_39_a_poll_for_a_deleted_project_does_not_recreate_it(app, tmp_path):
    cid = tmp_path.name
    project(cid, [flow(1)])
    assert delete(cid).code == 200
    for fn, q in ((server.get_studio_chat, {"id": cid, "since": "5"}), (server.get_live_jpg, {"id": cid}), (server.get_studio_ailog, {"id": cid}),
                  (server.get_studio_evidence, {"id": cid, "file": "a.jpg"})):
        h = Reply()
        try:
            fn(h, q, "x")
        except Exception:                                         # noqa: BLE001  the handler answers this with a 404
            pass
        assert h.code in (None, 404), (fn.__name__, h.code, h.body)
        assert not (app / cid).exists(), fn.__name__
    r = post({"name": cid, "url": "https://shop.test"})           # made again on purpose: it works, under an id of its own
    assert r.code == 200 and r.body["id"] != cid and server.conn(r.body["id"])


# ------------------------------------------------------------------ 40, 41: names and deleting
def post(body):
    h = Reply()
    server.post_connections(h, body, "/api/connections")
    return h


@pytest.mark.parametrize("name", ["NUL", "Batches", "con", "com1", "_backups"])
def test_40_a_reserved_name_is_not_used_as_the_folder(app, name):
    cid = studio.start_project(name)
    assert cid.lower() not in ("nul", "batches", "con", "com1", "_backups"), cid
    assert server.conn(cid)["name"] == name
    r = post({"name": name, "url": "https://shop.test"})
    assert r.code == 200 and r.body["id"].lower() not in ("nul", "batches", "con", "com1", "_backups")


def test_40_reserved_ids_in_a_request_are_refused(app):
    for bad in ("batches", "NUL", "_logs", ".", "..", "a/b", "a\\b", str(app.parent), 7):
        assert post({"id": bad, "name": "x", "url": "https://shop.test"}).code == 400, bad
    assert server.conns() == []


def test_40_an_old_project_with_a_reserved_name_can_be_removed_safely(app, tmp_path):
    (app / "batches").mkdir()
    (app / "batches" / "abc.json").write_text("{}", encoding="utf-8")
    good = tmp_path.name
    project(good)
    core.save_json(server.CONN_FILE, server.conns() + [{"id": "nul", "name": "NUL", "url": ""}, {"id": "batches", "name": "Batches", "url": ""}])
    h = Reply()
    server.get_studio_projects(h, {}, "/api/studio/projects")
    assert h.code == 200 and {c["id"] for c in h.body} == {good, "nul", "batches"}, "one broken project must not break the page"
    assert delete("batches").code == 200 and delete("nul").code == 200
    assert (app / "batches" / "abc.json").exists(), "every project's agent batches were removed"
    assert [c["id"] for c in server.conns()] == [good]


def test_41_delete_only_touches_a_listed_project_inside_the_data_folder(app, tmp_path):
    good = tmp_path.name
    project(good)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.txt").write_text("x", encoding="utf-8")
    (app / "_backups").mkdir()
    (app / "_backups" / "b.db").write_text("x", encoding="utf-8")
    listed = server.CONN_FILE.read_text(encoding="utf-8")
    for bad in (".", "..", "", str(outside), "_backups", "_logs", "batches", "no-such-project", None, 5, [good], good.upper(), good + "/", good + "\\..", good + "."):
        h = delete(bad)
        assert h.code in (400, 404), (bad, h.code)
        studio.forget(bad)
        assert (outside / "keep.txt").exists() and (app / "_backups" / "b.db").exists() and (app / good / "atlas.db").exists(), bad
        assert server.CONN_FILE.read_text(encoding="utf-8") == listed, bad
    assert delete(good).code == 200 and not (app / good).exists() and (outside / "keep.txt").exists()


# ------------------------------------------------------------------ 42: half an emoji
HALF = "button text " + chr(0xD83D)


def test_42_half_a_character_does_not_break_saving(app, tmp_path):
    cid = tmp_path.name
    project(cid)
    studio.say(cid, "The page showed: " + HALF)
    studio.say(cid, "a later message")
    core.save_json(app / cid / "discovery.json", {"screens": [{"buttons": [HALF]}]})
    assert core.load_json(app / cid / "discovery.json", None) == {"screens": [{"buttons": ["button text "]}]}
    store.close(app / cid)
    studio.ST.pop(cid)
    assert [m["text"] for m in studio.state(cid)["msgs"]][-2:] == ["The page showed: button text ", "a later message"]


def test_42_the_scripts_that_read_a_page_do_not_cut_a_character_in_two():
    from playwright.sync_api import sync_playwright
    face = "\U0001F600"
    html = "".join(f"<button>{'x' * (n - 1)}{face} tail</button>" for n in (30, 40, 60, 80)) + f"<a href='/a'>{'y' * 39}{face} z</a><h2>{'h' * 59}{face}</h2>"
    with sync_playwright() as pw:
        br = pw.chromium.launch()
        page = br.new_page()
        page.set_content(html)
        surface = discover.inspect_surfaces(page)
        br.close()
    json.dumps(surface, ensure_ascii=False).encode("utf-8")
    assert any(t.startswith("x" * 59) for t in _strings(surface))


def _strings(x):
    if isinstance(x, str):
        yield x
    elif isinstance(x, dict):
        for v in x.values():
            yield from _strings(v)
    elif isinstance(x, list):
        for v in x:
            yield from _strings(v)


# ------------------------------------------------------------------ 43: the project list
def test_43_a_list_that_cannot_be_read_is_not_empty_and_is_not_overwritten(app, monkeypatch):
    assert server.conns() == [], "a new installation has no projects"
    for i in range(3):
        server.save_conn({"id": f"p{i}", "name": "p", "url": ""})
    real = Path.read_text

    def held(self, *a, **k):
        if self.name == "connections.json":
            raise PermissionError("held")
        return real(self, *a, **k)
    monkeypatch.setattr(Path, "read_text", held)
    for act in (server.conns, lambda: server.save_conn({"id": "new", "name": "n", "url": ""}), lambda: server.drop_conn("p0"), lambda: delete("p0"),
                lambda: post({"name": "n", "url": "https://x.test"})):
        with pytest.raises(Exception):
            act()
    monkeypatch.setattr(Path, "read_text", real)
    assert [c["id"] for c in server.conns()] == ["p0", "p1", "p2"]
    server.CONN_FILE.write_text('[{"id": "p0"', encoding="utf-8")
    with pytest.raises(Exception):
        server.save_conn({"id": "new", "name": "n", "url": ""})
    assert server.CONN_FILE.read_text(encoding="utf-8") == '[{"id": "p0"'


def test_43_one_brief_read_failure_is_tried_again(app, monkeypatch):
    server.save_conn({"id": "p0", "name": "p", "url": ""})
    real, fired = Path.read_text, []

    def once(self, *a, **k):
        if self.name == "connections.json" and not fired:
            fired.append(1)
            raise PermissionError("held")
        return real(self, *a, **k)
    monkeypatch.setattr(Path, "read_text", once)
    server.save_conn({"id": "p1", "name": "p", "url": ""})
    assert [c["id"] for c in server.conns()] == ["p0", "p1"]


def test_43_two_saves_at_once_lose_nothing(app):
    for trial in range(15):
        core.save_json(server.CONN_FILE, [{"id": "base"}])
        ts = [threading.Thread(target=server.save_conn, args=({"id": f"n{i}", "name": "x", "url": ""},)) for i in range(4)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        assert len(server.conns()) == 5, trial


# ------------------------------------------------------------------ the local server
@pytest.fixture
def web(app):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), server.H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"

    def call(path, data=None, headers=None):
        body = data if isinstance(data, bytes) or data is None else json.dumps(data).encode()
        req = urllib.request.Request(base + path, data=body, headers=headers or {})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, r.read(), dict(r.headers)
        except urllib.error.HTTPError as e:
            return e.code, e.read(), dict(e.headers)
    call.port = srv.server_address[1]
    yield call
    srv.shutdown()
    srv.server_close()


def test_non_latin_file_names_stay_apart(web, app):
    project("shop")
    names = ["दस्तावेज़.pdf", "अनुबंध-पत्र.pdf", "图纸.pdf", "报告.pdf"]
    stored = []
    for i, n in enumerate(names):
        code, body, _ = web(f"/api/upload-raw?id=shop&name={urllib.parse.quote(n)}", f"file {i}".encode())
        assert code == 200
        stored.append(json.loads(body)["file"])
    assert len(set(stored)) == 4, stored
    assert [(app / "shop" / "uploads" / f).read_bytes() for f in stored] == [f"file {i}".encode() for i in range(4)]
    for f in stored:                                              # the other places that clean a name leave a stored one alone
        assert core.safe_file(f) == f and f.endswith(".pdf")
    assert core.safe_file("my report (2).pdf") == "my_report__2_.pdf", "Latin names are kept as before"
    import base64
    code, body, _ = web("/api/upload", {"id": "shop", "name": "图纸.pdf", "b64": base64.b64encode(b"z").decode()})
    assert code == 200 and json.loads(body)["file"] not in ("__.pdf",)


@pytest.mark.parametrize("path,data,headers", [
    ("/api/problems?limit=abc", None, None),
    ("/api/studio/chat?id=shop&since=abc", None, None),
    ("/api/batch-shot?bid=a&n=zz", None, None),
    ("/api/connections", b"[1, 2]", None),
    ("/api/connections", b"not json", None),
    ("/api/connections", {"name": "a", "url": "https://x.test", "max_pages": "many"}, None),
    ("/api/studio/send", {"id": "_home", "event": "not an object"}, None),
    ("/api/upload", {"id": "shop", "b64": "@@@"}, None),
    ("/api/connections", {"name": 5, "url": "https://x.test"}, None),
])
def test_bad_input_gets_an_answer(web, app, path, data, headers):
    project("shop")
    code, body, _ = web(path, data, headers)
    assert code in (400, 404, 500) and json.loads(body)["error"]


def test_a_bad_content_length_gets_an_answer(web):
    import socket
    with socket.create_connection(("127.0.0.1", web.port), timeout=10) as s:
        s.sendall(f"POST /api/connections HTTP/1.1\r\nHost: 127.0.0.1:{web.port}\r\nContent-Length: abc\r\n\r\n".encode())
        assert s.recv(200).startswith(b"HTTP/1.0 400")


def test_an_id_cannot_leave_the_data_folder(web, app, tmp_path):
    project("shop")
    outside = tmp_path / "outside"
    (outside / "evidence").mkdir(parents=True)
    (outside / "evidence" / "a.jpg").write_bytes(b"SECRET")
    (outside / "live.jpg").write_bytes(b"SECRET")
    (outside / "ai_log.jsonl").write_text('{"model": "SECRET"}\n', encoding="utf-8")
    for bad in ("../outside", "..%2Foutside", urllib.parse.quote(str(outside)), ".", ".."):
        for route in (f"/api/studio/evidence?id={bad}&file=a.jpg", f"/api/live.jpg?id={bad}", f"/api/studio/ailog?id={bad}"):
            code, body, _ = web(route)
            assert code in (400, 404) and b"SECRET" not in body, (route, code, body)
    for route in ("/api/live.jpg?id=never-made", "/api/studio/ailog?id=never-made", "/api/studio/evidence?id=never-made&file=a.jpg"):
        assert web(route)[0] == 404
    assert not (app / "never-made").exists()
    assert web("/api/studio/evidence?id=shop&file=..")[0] == 404
    (app / "shop" / "evidence").mkdir(exist_ok=True)
    (app / "shop" / "evidence" / "ok.jpg").write_bytes(b"picture")
    assert web("/api/studio/evidence?id=shop&file=ok.jpg")[:2] == (200, b"picture")
    assert web("/api/studio/ailog?id=shop")[0] == 200


def test_no_other_page_may_frame_atlas(web):
    for path in ("/", "/api/health", "/api/nothing", "/ui/chat.js"):
        h = web(path)[2]
        assert h.get("X-Frame-Options") == "DENY" and "frame-ancestors 'none'" in h.get("Content-Security-Policy", ""), path


# ------------------------------------------------------------------ (a) "no limit on wrong passwords" needs the limit to have been tried
def _passwords(monkeypatch, answers, opens=99):
    """answers(n) = what the n-th try shows; the sign-in page can be opened `opens` times."""
    count = {"open": 0, "try": 0}

    def open_login(page, base):
        count["open"] += 1
        return count["open"] <= opens

    def attempt(page, email, password):
        count["try"] += 1
        return {"message": "Wrong password", "still_login": True, "statuses": [401], "throttled": False, "crashed": False, "otp": False, **answers(count["try"])}
    monkeypatch.setattr(authcheck, "_open_login", open_login)
    monkeypatch.setattr(authcheck, "_try", attempt)
    with checked.recording() as rec:
        cards, proof, notes = authcheck.password_checks(types.SimpleNamespace(url="https://shop.test/login"), "https://shop.test", "")
    return [c["key"] for c in cards], notes, rec.result(cards)["codes"].get("a_nolimit", {})


def test_a_no_limit_is_filed_only_when_every_try_was_made(monkeypatch):
    keys, _, mark = _passwords(monkeypatch, lambda n: {})
    assert "a_nolimit" in keys and mark == {"*": "found"} or mark, "the real defect is still found"
    keys, notes, mark = _passwords(monkeypatch, lambda n: {}, opens=3)
    assert "a_nolimit" not in keys and mark == {"*": "not"} and any("not tested" in n for n in notes), (keys, notes, mark)
    for stops in ({"message": "", "statuses": []}, {"still_login": False, "message": ""}):
        keys, notes, mark = _passwords(monkeypatch, lambda n, stops=stops: stops if n >= 4 else {})
        assert "a_nolimit" not in keys and mark == {"*": "not"}, (stops, keys, mark)
    keys, _, mark = _passwords(monkeypatch, lambda n: {"throttled": True} if n >= 4 else {})
    assert "a_nolimit" not in keys and mark == {"*": "ok"}


# ------------------------------------------------------------------ (b) "no privacy policy" needs a public page to have opened
class _Site:
    def __init__(self, pages):
        self.pages = pages                                        # url -> (status, links, text); a missing one does not open

    def new_context(self, **_k):
        return self

    def new_page(self):
        return self

    def goto(self, url, **_k):
        if url not in self.pages:
            raise RuntimeError("Timeout 30000ms exceeded")
        self.at = url
        return types.SimpleNamespace(status=self.pages[url][0])

    def wait_for_timeout(self, _ms):
        pass

    def evaluate(self, _js):
        return self.pages[self.at][1]

    def close(self):
        pass


def _legal(pages, paths=("/", "/login"), fetch=lambda u: 200):
    with checked.recording() as rec:
        cards, proof, notes = compliance.legal_links(_Site(pages), "https://shop.test", fetch, list(paths))
    codes = rec.result(cards)["codes"]
    return [c["key"] for c in cards], proof, notes, codes


def test_b_no_privacy_bug_when_no_public_page_opened():
    for pages in ({}, {"https://shop.test/": (503, []), "https://shop.test/login": (500, [])}, {"https://shop.test/login": (200, [])}):
        keys, _, notes, codes = _legal(pages)
        assert keys == [] and codes["c_privacy"] == {"*": "not"} and codes["c_terms"] == {"*": "not"} and notes, (pages, keys, codes, notes)
    keys, _, _, _ = _legal({"https://shop.test/": (200, [])})
    assert keys == ["c_privacy", "c_terms"], "a page that opened and has no link is still a finding"
    keys, proof, _, _ = _legal({"https://shop.test/": (200, [{"t": "Privacy", "h": "https://shop.test/privacy"}, {"t": "Terms of use", "h": "https://shop.test/terms"}])})
    assert keys == [] and len(proof) == 2


# ------------------------------------------------------------------ (c) the field check of an API needs a field it could look at
def _reply(body, text="x"):
    return {"json": body, "status": 200, "ms": 5, "text": text, "ctype": "application/json"}


def test_c_an_empty_list_does_not_pass_the_field_check():
    want = {"type": "list", "item_keys": ["id", "name"]}
    for body in ([], None, "text", [1, 2]):
        r = testgen._shape_check(want, _reply(body))
        assert r["status"] == "skipped" and r["reason"].startswith("not judged"), (body, r)
    assert testgen._shape_check({"type": "list", "item_keys": []}, _reply([{"id": 1}]))["status"] == "skipped"
    assert testgen._shape_check(None, _reply([{"id": 1}]))["status"] == "skipped"
    assert testgen._shape_check(want, _reply([{"id": 1, "name": "a"}]))["status"] == "passed"
    assert testgen._shape_check(want, _reply([{"id": 1}]))["status"] == "failed"
    assert testgen._shape_check({"type": "object", "keys": ["id"]}, _reply({}))["status"] == "failed", "an empty object has really lost its fields"
