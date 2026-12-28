"""Every run leaves a named record (even a cut-off one); bugs and reports belong to a run; a bug is re-tested in place; 'rebuild' only adds what is new."""
import json
import sys
import types
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import brain   # noqa: E402
import studio   # noqa: E402


def _project(tmp_path, monkeypatch, suite=None):
    cid = tmp_path.name
    saved = {"id": cid, "name": "Shop", "url": "https://shop.example.com", "email": "a@b.c", "cred_prefix": ""}
    studio.API = types.SimpleNamespace(cdir=lambda c: tmp_path, conn=lambda c: dict(saved), save_conn=lambda c, pw="": saved.update(c), creds=lambda c: ("a@b.c", "pw"))
    studio.ST.pop(cid, None)
    studio.state(cid)["suite"] = suite if suite is not None else []
    return cid, saved


def _flow(i, steps, title=None):
    return {"id": f"S{i}", "type": "flow", "title": title or f"Scenario {i}", "area": "Notes", "steps": steps}


def test_a_run_record_is_written_at_the_start_and_a_lost_run_is_marked_interrupted(tmp_path, monkeypatch):
    cid, _ = _project(tmp_path, monkeypatch)
    run = {"id": "r1", "no": 1, "kind": "full", "name": "Run 1 · First full run", "state": "running", "started": 1000, "results": [{"item": "S1", "title": "x", "status": "passed"}], "scope": "all"}
    studio._save_run(cid, run)
    assert json.loads((tmp_path / "studio_runs" / "r1.json").read_text(encoding="utf-8"))["name"] == "Run 1 · First full run"
    monkeypatch.setattr(studio, "DATA", tmp_path.parent)
    studio.recover_runs()
    got = json.loads((tmp_path / "studio_runs" / "r1.json").read_text(encoding="utf-8"))
    assert got["state"] == "interrupted" and got["results"][0]["status"] == "passed" and got["ended"]      # what it did stays
    assert studio.last_status(cid)["S1"]["status"] == "passed"                                         # and counts as the latest result


def test_run_kinds_have_plain_names():
    assert set(studio.RUN_KINDS) >= {"full", "rerun", "update_run", "partial", "retest", "new", "scheduled", "ci", "workflow", "ai"}
    assert all(v[0].isupper() for v in studio.RUN_KINDS.values())


def test_a_bug_is_retested_in_place_without_the_chat(tmp_path, monkeypatch):
    import pytest
    cid, _ = _project(tmp_path, monkeypatch, [_flow(1, [{"do": "goto", "value": "/"}])])
    (tmp_path / "bugs.json").write_text(json.dumps([{"id": "BUG-001", "item": "S1", "status": "open", "key": "k"}]), encoding="utf-8")
    monkeypatch.setattr(studio, "_bugs_file", lambda c: tmp_path / "bugs.json")
    started = []
    monkeypatch.setattr(studio, "_start", lambda c, k, fn, label, echo=True: started.append((label, echo)))
    assert studio.retest_bug(cid, "BUG-001") == {"started": True, "item": "S1"}
    assert started == [("Re-test BUG-001", False)]                                  # echo off: nothing is posted into the chat
    with pytest.raises(ValueError, match="no such bug"):
        studio.retest_bug(cid, "BUG-999")
    st = studio.retest_status(cid, "BUG-001")
    assert st["running"] is False and st["status"] == "open"
    (tmp_path / "bugs.json").write_text(json.dumps([{"id": "BUG-002", "item": "GONE", "status": "open", "key": "k2"}]), encoding="utf-8")
    with pytest.raises(ValueError, match="not in the suite"):
        studio.retest_bug(cid, "BUG-002")


def test_a_renamed_label_is_renamed_in_the_tests_and_a_gone_page_is_flagged():
    suite = [_flow(1, [{"do": "goto", "value": "/notes"}, {"do": "click", "target": "Free only"}, {"do": "expect_text", "value": "Free only"}]),
             _flow(2, [{"do": "goto", "value": "/old"}, {"do": "click", "target": "Free only"}]),
             _flow(3, [{"do": "goto", "value": "/blog"}, {"do": "click", "target": "Free only"}])]
    dff = {"changed_pages": {"/notes": {"name": "Notes", "added": ["Free notes"], "removed": ["Free only"]}}, "gone_pages": {"/old": "Old"}, "added_pages": {}, "added_eps": [], "gone_eps": [], "changed_eps": {}}
    changed, stale = studio.apply_site_changes(suite, dff)
    assert [x["item"] for x in changed] == ["S1", "S1"] and suite[0]["steps"][1]["target"] == "Free notes" and suite[0]["steps"][2]["value"] == "Free notes"
    assert suite[1]["steps"][1]["target"] == "Free only" and suite[2]["steps"][1]["target"] == "Free only"      # other pages are untouched
    assert stale == ["S2"] and suite[1]["stale"] and not suite[0]["stale"]
    assert "Free notes" in suite[0]["steps_text"][1]


def _discovery(pages, endpoints=()):
    return {"screens": [{"path": p, "name": p.strip("/").title() or "Home", "surfaces": {"btns": [{"text": b} for b in bs]}} for p, bs in pages.items()],
            "endpoints": [{"method": "GET", "path": e} for e in endpoints], "public": True}


def _update(tmp_path, monkeypatch, old, new, ai):
    cid, _ = _project(tmp_path, monkeypatch, [_flow(1, [{"do": "goto", "value": "/"}, {"do": "click", "target": "Buy"}], "Buy something")])
    (tmp_path / "discovery.json").write_text(json.dumps(old), encoding="utf-8")
    monkeypatch.setattr(studio, "_explore", lambda c, conn, p: (tmp_path / "discovery.json").write_text(json.dumps(new), encoding="utf-8"))
    monkeypatch.setattr(brain, "available", lambda: True)
    calls = []
    monkeypatch.setattr(brain, "ask_json", lambda *a, **k: calls.append(1) or ai)
    monkeypatch.setattr(studio, "_brief_prompt", lambda *a, **k: "prompt")
    monkeypatch.setattr(studio.atlas_mod, "build", lambda e, s, o: [])
    monkeypatch.setattr(studio.testgen, "make_cases", lambda *a, **k: [])
    monkeypatch.setattr(studio.agents, "detect", lambda s, e: [])
    return cid, calls


def test_updating_a_suite_with_nothing_new_uses_no_ai_and_keeps_every_test(tmp_path, monkeypatch):
    same = _discovery({"/": ["Buy"]})
    cid, calls = _update(tmp_path, monkeypatch, same, same, {})
    out = studio.update_suite(cid, lambda m: None)
    assert out == {"added": 0, "changed": 0, "stale": 0, "ai_calls": 0} and calls == []
    assert [i["id"] for i in studio.state(cid)["suite"]] == ["S1"]
    assert "up to date" in " ".join(studio.state(cid)["msgs"][-1]["lines"])


def test_updating_a_suite_adds_only_what_is_new_with_ids_that_never_clash(tmp_path, monkeypatch):
    brief = {"scenarios": [{"title": "Open the new Blog page", "area": "Blog", "steps": [{"do": "goto", "value": "/blog"}, {"do": "expect_text", "value": "Blog"}], "expected": "Blog opens"},
                           {"title": "Buy something", "area": "Home", "steps": [{"do": "goto", "value": "/"}, {"do": "click", "target": "Buy"}], "expected": "x"}]}
    cid, calls = _update(tmp_path, monkeypatch, _discovery({"/": ["Buy"]}), _discovery({"/": ["Buy"], "/blog": []}), brief)
    out = studio.update_suite(cid, lambda m: None)
    ids = [i["id"] for i in studio.state(cid)["suite"]]
    assert out["added"] == 1 and len(calls) == 1 and ids[0] == "S1" and ids[1].startswith("U1-")       # the duplicate of "Buy something" was dropped
    assert studio.state(cid)["suite"][1]["new"] is True and studio.state(cid)["last_update"]["added"] == [ids[1]]
    out2 = studio.update_suite(cid, lambda m: None)                                                      # a second update with nothing new
    assert out2["added"] == 0 and len(calls) == 1 and [i["id"] for i in studio.state(cid)["suite"]] == ids and "up to date" in " ".join(studio.state(cid)["msgs"][-1]["lines"])
    brief["scenarios"][0]["title"], brief["scenarios"][0]["steps"] = "Open the Pricing page", [{"do": "goto", "value": "/pricing"}, {"do": "expect_text", "value": "Pricing"}]
    (tmp_path / "discovery.json").write_text(json.dumps(_discovery({"/": ["Buy"], "/blog": []})), encoding="utf-8")
    monkeypatch.setattr(studio, "_explore", lambda c, conn, p: (tmp_path / "discovery.json").write_text(json.dumps(_discovery({"/": ["Buy"], "/blog": [], "/pricing": []})), encoding="utf-8"))
    studio.update_suite(cid, lambda m: None)                                                              # a third update adds again: ids U2-…, the earlier U1 item is a normal test now
    suite = studio.state(cid)["suite"]
    assert [i["id"] for i in suite][:2] == ids and suite[1]["new"] is False and suite[2]["id"].startswith("U2-") and suite[2]["new"] is True


def test_stop_ends_a_job_that_is_not_a_test_run(tmp_path, monkeypatch):
    """Stop must work for building / updating too, and Atlas must not say 'nothing is running' while the banner shows work."""
    import core
    job = {"cid": "c", "state": "running", "msg": "x"}
    pr = core.Progress(job)
    pr("fine")
    job["stop"] = True
    import pytest
    with pytest.raises(core.JobStopped):
        pr("next step")
    with pytest.raises(core.JobStopped):
        pr.emit({"kind": "x"})


def test_a_cut_off_run_can_go_on_with_only_the_tests_that_never_ran(tmp_path, monkeypatch):
    suite = [_flow(i, [{"do": "goto", "value": "/"}]) for i in (1, 2, 3, 4)]
    cid, _ = _project(tmp_path, monkeypatch, suite)
    studio._save_run(cid, {"id": "r1", "no": 1, "kind": "full", "name": "Run 1 · First full run", "state": "running", "started": 1000, "scope": "all",
                           "ids": ["S1", "S2", "S3", "S4"], "results": [{"item": "S1", "title": "x", "status": "passed"}, {"item": "S2", "title": "y", "status": "failed"}]})
    monkeypatch.setattr(studio, "DATA", tmp_path.parent)                          # recover_runs walks every project folder under DATA
    monkeypatch.setattr(studio.API, "conn", lambda c: {"id": c, "name": "Shop", "url": "https://shop.example.com"}, raising=False)
    studio.recover_runs()
    run, left = studio.stopped_run(cid)
    assert run["state"] == "interrupted" and left == ["S3", "S4"]
    card = studio.state(cid)["msgs"][-1]
    assert card["title"] == "The run was cut off" and card["buttons"][0]["action"] == "resume_run" and "2 test(s)" in card["buttons"][0]["label"]
    started = []
    monkeypatch.setattr(studio, "_start", lambda c, k, fn, label, echo=True: started.append(label))
    monkeypatch.setattr(studio, "run_suite", lambda *a, **k: None)
    studio.resume_run(cid)
    assert started and "2 test(s) left" in started[0]
    monkeypatch.setattr(studio.brain, "available", lambda: False)
    assert studio.view(cid, 0)["resume_run"] == 2


def test_the_chat_ai_is_told_the_whole_last_run_and_the_conversation(tmp_path, monkeypatch):
    """The tester asks about “the 12 skipped”: the AI must see the same counts the Result card showed, the reasons, and what was just said."""
    suite = [_flow(i, [{"do": "goto", "value": "/"}]) for i in range(1, 15)]
    cid, _ = _project(tmp_path, monkeypatch, suite)
    res = [{"item": f"S{i}", "title": f"Scenario {i}", "status": "passed"} for i in range(1, 3)]
    res += [{"item": f"S{i}", "title": f"Scenario {i}", "status": "test_problem", "summary": f"test problem: reason {i}"} for i in range(3, 14)]
    res += [{"item": "S14", "title": "Scenario 14", "status": "skipped", "summary": "Skipped: needs your permission"}]
    studio.state(cid)["run"] = {"id": "r9", "name": "Run 9 · Re-run", "state": "done", "total": 14, "results": res}
    studio.say(cid, "Finished.", "card", title="Result", lines=["2 passed, 0 had problems, 12 skipped or test problems"])
    studio.say(cid, "test 12 skipped test case", "text", who="user")
    seen = {}
    monkeypatch.setattr(studio.brain, "ask_json", lambda prompt, *a, **k: seen.setdefault("p", prompt) and {"intent": "redo_unclean", "reply": ""})
    monkeypatch.setattr(studio.brain, "available", lambda: True)
    started = []
    monkeypatch.setattr(studio, "_start", lambda c, k, fn, label, echo=True: started.append(label))
    studio._route(cid, "test 12 skipped test case")
    p = seen["p"]
    assert "11 test problems" in p and "1 skipped" in p and "12 of them" in p                       # the same numbers as the card
    assert "S13 [test problems" in p and "reason 13" in p                                            # every one, not only the last 8
    assert "Tester: test 12 skipped test case" in p and "Atlas: Result" in p                          # the conversation
    assert started and "did not run cleanly" in started[0]                                           # and the request is understood
