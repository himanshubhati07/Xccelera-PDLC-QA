"""Insights over time, the Test Factory (all projects at once), and the access-taken-away (revocation) check."""
import sys
import time
import types
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import factory   # noqa: E402
import insights   # noqa: E402
import revokecheck   # noqa: E402
import studio   # noqa: E402


def _run(i, results, at=None):
    return {"id": f"r{i}", "name": f"Run {i}", "started": at or 1_800_000_000 + i * 3600, "ended": (at or 1_800_000_000 + i * 3600) + 120,
            "results": [{"item": k, "title": f"Test {k}", "status": v} for k, v in results.items()]}


# ------------------------------------------------------------------ insights
def test_insights_find_flaky_tests_new_failures_and_the_trend():
    base = {f"T{n}": "passed" for n in range(6)}
    runs = [_run(1, {**base, "A": "passed", "B": "failed"}), _run(2, {**base, "A": "failed", "B": "failed"}),
            _run(3, {**base, "A": "passed", "B": "failed"}), _run(4, {**base, "A": "failed", "B": "passed", "T0": "failed"})]
    d = insights.project(runs, [])
    assert [r["pass_rate"] for r in d["runs"]] == [88, 75, 88, 75]
    assert [x["item"] for x in d["flaky"]] == ["A"] and d["flaky"][0]["history"] == ["passed", "failed", "passed", "failed"]
    assert d["failing"][0] == {"item": "B", "title": "Test B", "failed": 3, "ran": 4}
    assert {x["item"] for x in d["changes"]["new_failures"]} == {"A", "T0"} and [x["item"] for x in d["changes"]["fixed"]] == ["B"]
    text = " ".join(d["headline"])
    assert "went down: 88% then, 75%" in text and "passed in the run before and fail now" in text and "keep changing" in text


def test_small_runs_do_not_make_the_trend_and_bugs_are_counted_per_week():
    now = time.time()
    runs = [_run(1, {f"T{n}": "passed" for n in range(6)}), _run(2, {"T1": "failed"})]          # the second run has one test only
    bugs = [{"id": "BUG-1", "status": "open", "severity": "High", "first_seen": now}, {"id": "BUG-2", "status": "verified", "severity": "Low", "first_seen": now, "fixed_at": now}]
    d = insights.project(runs, bugs)
    assert "100% of the tests" in d["headline"][0]                                               # the one-test run is not "the pass rate went down to 0%"
    assert d["bugs"]["weeks"][-1] == {"week": insights._week(now), "found": 2, "fixed": 1} and len(d["bugs"]["weeks"]) == insights.WEEKS
    assert d["bugs"]["open"] == 1 and d["bugs"]["by_severity"] == {"High": 1} and "1 of them Critical or High" in d["headline"][-1]
    assert insights.project([], [])["headline"][0].startswith("There are no runs")


# ------------------------------------------------------------------ the Test Factory
def test_trust_counts_false_alarms_test_problems_and_the_human_check():
    runs = [_run(1, {f"T{n}": "passed" for n in range(14)} | {"F1": "failed", "F2": "test_problem", "S": "skipped"}),
            _run(2, {f"T{n}": "passed" for n in range(14)} | {"F1": "failed"})]
    bugs = [{"id": "BUG-1", "key": "page:s_meta:x", "status": "invalid", "runs": ["r1", "r2"]}, {"id": "BUG-2", "key": "api:x", "status": "open", "runs": ["r1"]},
            {"id": "BUG-3", "key": "manual:typo", "status": "invalid", "runs": ["manual"]}]
    picked = insights.sample(runs[0])
    assert len(picked) == insights.SAMPLE and picked == insights.sample(runs[0]), "the same run always offers the same results to check"
    assert all(x["status"] in ("passed", "failed", "test_problem") for x in picked)
    reviews = {"r1": {picked[0]["item"]: {"verdict": "right"}, picked[1]["item"]: {"verdict": "wrong", "note": "it was a real bug"}}}
    t = insights.project(runs, bugs, reviews=reviews)["trust"]
    assert t["total"] == {"bugs": 2, "invalid": 1, "false_alarm_pct": 50, "failures": 3, "test_problems": 1, "test_problem_pct": 33, "checked": 2, "right": 1, "right_pct": 50}, "a bug a person wrote is no alarm of Atlas"
    new, old = t["runs"]
    assert (old["id"], old["bugs_found"], old["bugs_invalid"], old["test_problems"], old["checked"], old["wrong"]) == ("r1", 2, 1, 1, 2, 1)
    assert (new["id"], new["bugs_found"], new["false_alarms_again"]) == ("r2", 0, 1)
    text = " ".join(t["headline"])
    assert "1 of the 2 bugs Atlas found were marked “not a bug”" in text and "1 of 3 failures" in text and "right in 1 of them" in text


def test_a_false_alarm_marked_not_a_bug_never_comes_back_as_a_new_bug(tmp_path):
    cid = tmp_path.name
    studio.API = types.SimpleNamespace(cdir=lambda c: tmp_path, conn=lambda c: {"id": c, "name": "P", "url": "https://x.test"})
    item = {"id": "PAGE-quality", "type": "pagecheck", "title": "Page quality", "area": "Site", "steps": []}
    studio._record(cid, item, "r1", "page:s_meta:/a", "No description", "Site", "site health", "Low", ["Open /a"], "a description", "none", "x")
    b, err = studio.bug_set(cid, "BUG-001", "invalid", "the page is private, search engines never see it")
    assert not err and b["status"] == "invalid" and not studio.bug_open(b)
    again, new = studio._record(cid, item, "r2", "page:s_meta:/a", "No description", "Site", "site health", "Low", ["Open /a"], "a description", "none", "x")
    assert not new and again["id"] == "BUG-001" and again["status"] == "invalid" and again["seen_again"] == 1 and again["runs"] == ["r1", "r2"]
    assert len(studio.bugs_of(cid)) == 1
    assert studio.bug_set(cid, "BUG-001", "reopened", "it was a real bug after all")[0]["status"] == "reopened"


def test_a_person_checks_a_result_and_can_take_the_answer_back(tmp_path):
    cid = tmp_path.name
    studio.API = types.SimpleNamespace(cdir=lambda c: tmp_path, conn=lambda c: {"id": c, "name": "P", "url": "https://x.test"})
    studio.store.save_run(tmp_path, _run(1, {"A": "passed", "B": "failed"}))
    assert studio.review_set(cid, "r1", "A", "maybe")[1] and studio.review_set(cid, "r1", "Z", "right")[1] and studio.review_set(cid, "r9", "A", "right")[1]
    saved, err = studio.review_set(cid, "r1", "B", "wrong", "the site was right")
    assert not err and saved["verdict"] == "wrong" and studio.reviews(cid)["r1"]["B"]["note"] == "the site was right"
    assert studio.review_set(cid, "r1", "B", "") == ({}, None) and studio.reviews(cid)["r1"] == {}


def test_the_screens_offer_not_a_bug_and_the_human_check():
    html = (HERE.parent / "ui" / "index.html").read_text(encoding="utf-8")
    assert 'invalid:"Not a bug (false alarm)"' in html and 'invalid:"Not a bug: a false alarm"' in html and '"closed","invalid"]' in html
    js = (HERE.parent / "ui" / "insights.js").read_text(encoding="utf-8")
    assert "Can we trust these results?" in js and "/api/studio/review" in js and "Atlas was right" in js and "Atlas was wrong" in js


def test_the_factory_queue_runs_one_project_after_the_other_and_never_twice(monkeypatch):
    factory.QUEUE.clear()
    started, busy = [], {"p1": False, "p2": False}
    monkeypatch.setattr(factory, "POLL", 0.01)
    monkeypatch.setattr(factory, "_busy", lambda cid: busy.get(cid, False))
    monkeypatch.setattr(studio, "API", types.SimpleNamespace(conn=lambda cid: {"id": cid, "name": cid.upper()} if cid in busy else None))
    monkeypatch.setattr(studio, "run_unattended", lambda cid, why: (started.append((cid, why)), (cid != "p2", "no suite"))[1])
    monkeypatch.setattr(studio, "log_problem", lambda *a: None)
    conn = lambda cid: {"id": cid, "name": cid.upper()} if cid in busy else None
    q = factory.enqueue(["p1", "p2", "nope"], "run", conn)
    assert [x["cid"] for x in q] == ["p1", "p2"]                                                  # an unknown project is not queued
    factory.WORKER["thread"].join(5)
    got = {x["cid"]: x for x in factory.queue_state()}
    assert started == [("p1", "Test Factory"), ("p2", "Test Factory")]
    assert got["p1"]["state"] == "done" and got["p2"]["state"] == "skipped" and "build it first" in got["p2"]["note"]
    import pytest
    with pytest.raises(ValueError):
        factory.enqueue(["p1"], "delete everything", conn)
    assert factory.clear_finished() == []


def test_the_factory_waits_for_a_busy_project(monkeypatch):
    factory.QUEUE.clear()
    calls = {"n": 0}

    def busy(cid):
        calls["n"] += 1
        return calls["n"] < 4                                                                       # busy for the first checks
    monkeypatch.setattr(factory, "POLL", 0.01)
    monkeypatch.setattr(factory, "_busy", busy)
    monkeypatch.setattr(studio, "API", types.SimpleNamespace(conn=lambda cid: {"id": cid}))
    monkeypatch.setattr(studio, "run_unattended", lambda cid, why: (True, "started"))
    factory.enqueue(["p1"], "run", lambda cid: {"id": cid, "name": "P1"})
    factory.WORKER["thread"].join(5)
    assert factory.queue_state()[0]["state"] == "done" and calls["n"] >= 4


# ------------------------------------------------------------------ access taken away
class _B:
    def __init__(self):
        self.page, self.copy, self.screens, self.calls, self.closed = object(), {}, [{"path": "/admin"}, {"path": "/home"}], ["/api/me"], False

    def close(self):
        self.closed = True


def test_a_turned_off_user_whose_open_login_still_works_is_a_bug(monkeypatch):
    monkeypatch.setattr(revokecheck, "_open_screens", lambda page, base, screens: {"/admin"})
    monkeypatch.setattr(revokecheck, "_calls_ok", lambda base, paths, h: ["/api/me"])
    monkeypatch.setattr(revokecheck, "_fresh", lambda *a: (True, {"/home"}, []))
    b = _B()
    cards, proof, notes = revokecheck.after(b, None, "https://x", "u@x", "pw", "off", None)
    assert [c["key"] for c in cards] == ["v_session", "v_login"] and b.closed
    assert "still opened /api/me" in cards[0]["actual"] and cards[1]["severity"] == "Critical"


def test_a_turned_off_user_who_is_locked_out_passes(monkeypatch):
    monkeypatch.setattr(revokecheck, "_open_screens", lambda page, base, screens: set())
    monkeypatch.setattr(revokecheck, "_calls_ok", lambda base, paths, h: [])
    monkeypatch.setattr(revokecheck, "_fresh", lambda *a: (False, set(), []))
    cards, proof, notes = revokecheck.after(_B(), None, "https://x", "u@x", "pw", "off", None)
    assert cards == [] and len(proof) == 2 and "could not sign in again" in proof[1]


def test_a_removed_role_that_still_works_in_the_open_login_is_a_bug(monkeypatch):
    monkeypatch.setattr(revokecheck, "_open_screens", lambda page, base, screens: {"/admin", "/home"})      # the open login
    monkeypatch.setattr(revokecheck, "_calls_ok", lambda base, paths, h: ["/api/me"])
    monkeypatch.setattr(revokecheck, "_fresh", lambda *a: (True, {"/home"}, ["/api/me"]))                    # a new sign-in lost /admin
    cards, _, _ = revokecheck.after(_B(), None, "https://x", "u@x", "pw", "role", None)
    assert [c["key"] for c in cards] == ["v_stale"] and "/admin" in cards[0]["actual"]
    monkeypatch.setattr(revokecheck, "_open_screens", lambda page, base, screens: {"/home"})
    cards, proof, _ = revokecheck.after(_B(), None, "https://x", "u@x", "pw", "role", None)
    assert cards == [] and "/admin closed" in proof[0]


def test_the_check_never_runs_without_the_tester_or_a_test_user(tmp_path, monkeypatch):
    import secext
    cid = tmp_path.name
    studio.API = types.SimpleNamespace(cdir=lambda c: tmp_path, conn=lambda c: {"id": cid, "url": "https://x"})
    studio.ST.pop(cid, None)
    ctx = {"email": "a@b.c", "pw": "pw", "c": {"url": "https://x"}, "br": None, "d": {}}
    monkeypatch.setitem(studio.UNATTENDED, cid, time.time())
    assert "while you are here" in secext._exec_revokecheck(cid, {}, ctx, lambda m: None)["summary"]
    studio.UNATTENDED.pop(cid)
    monkeypatch.setattr(studio, "gather_role_logins", lambda c, x, p: [])
    out = secext._exec_revokecheck(cid, {}, ctx, lambda m: None)
    assert out["status"] == "skipped" and "test user" in out["summary"]
    assert secext._exec_revokecheck(cid, {}, {**ctx, "email": studio.NO_LOGIN}, lambda m: None)["status"] == "skipped"


def test_the_screens_have_an_insights_tab_and_a_factory_panel():
    html = (HERE.parent / "ui" / "index.html").read_text(encoding="utf-8")
    assert '["insights","Insights","4 · Results"]' in html and 'id="insbox"' in html and "/ui/insights.js" in html and "/ui/factory.js" in html and "factoryPanel(" in html
    js = (HERE.parent / "ui" / "factory.js").read_text(encoding="utf-8")
    assert "/api/factory/queue" in js and "Nothing asks you anything" in js


# ------------------------------------------------------------------ the tester's own order of projects
def test_the_projects_keep_the_order_the_tester_chose(tmp_path, monkeypatch):
    import server
    monkeypatch.setattr(server, "CONN_FILE", tmp_path / "connections.json")
    monkeypatch.setattr(server, "ORDER_FILE", tmp_path / "project_order.json")
    server.save_json(server.CONN_FILE, [{"id": "a"}, {"id": "b"}, {"id": "c"}])

    class H:
        def send(self, code, body):
            self.code, self.body = code, body

    h = H()
    server.post_studio_projects_order(h, {"ids": ["c", "a"]}, {})
    assert h.code == 200 and h.body["order"] == ["c", "a", "b"], "a project left out keeps its place after the ones that were moved"
    server.save_json(server.CONN_FILE, [{"id": "b"}, {"id": "c"}, {"id": "a"}, {"id": "new"}])      # saving a project moves it to the end of the file
    assert [c["id"] for c in server.ordered(server.conns())] == ["c", "a", "b", "new"], "the chosen order stays, a new project comes last"
    for bad in ({"ids": []}, {"ids": ["a", "a"]}, {"ids": ["ghost"]}):
        server.post_studio_projects_order(h, bad, {})
        assert h.code == 400
    html = (HERE.parent / "ui" / "index.html").read_text(encoding="utf-8")
    assert 'draggable="true" data-p=' in html and "/api/studio/projects/order" in html and 'data-mv="-1"' in html
