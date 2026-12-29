"""The test map (every kind of testing, and where a project stands) and the AI's extra test ideas."""
import json
import sys
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import aieval   # noqa: E402
import brain   # noqa: E402
import manual as manual_mod   # noqa: E402
import mapflow   # noqa: E402
import studio   # noqa: E402
import testmap   # noqa: E402
import understand   # noqa: E402


def test_catalogue_is_complete_and_unique():
    ids = [t["id"] for t in testmap.TOPICS]
    assert len(ids) == len(set(ids))
    assert {t["group"] for t in testmap.TOPICS} == set(testmap.GROUPS)
    for g, n in {"B": 16, "C": 32, "D": 16, "G": 14, "E": 14, "F": 16, "H": 14, "I": 19, "K": 12, "L": 14, "M": 10, "J": 10}.items():
        assert sum(1 for t in testmap.TOPICS if t["group"] == g and t["id"].split(".")[1].isdigit() and int(t["id"].split(".")[1]) <= n) == n, g
    assert sum(1 for t in testmap.TOPICS if t["group"] == "W") >= 34
    for t in testmap.TOPICS:
        assert t["kind"] in (testmap.TEST, testmap.INSIDE, testmap.ATLAS, testmap.CONCEPT)
        assert t["needs"] in ("",) + tuple(testmap.NEEDS_TEXT), t["id"]


def test_status_follows_flags_and_coverage():
    by = {t["id"]: t for t in testmap.TOPICS}
    proj = {"role_logins": [], "inbox": False, "allow_load": False, "allow_write": False}
    flags = {"chat": "yes", "ai": "yes", "roles": "yes", "rag": "no", "login": "yes"}
    assert testmap.topic_status(by["E.10"], flags, {}, proj)[1] == "n/a"                 # no RAG on the site: citations do not apply
    assert testmap.topic_status(by["C.26"], flags, {}, proj)[1] == "missing"
    assert testmap.topic_status(by["C.26"], flags, {"aisec": "planned"}, proj)[1] == "planned"
    assert testmap.topic_status(by["C.26"], flags, {"aisec": "ran"}, proj)[1] == "tested"
    a, st, det = testmap.topic_status(by["W.14"], flags, {}, proj)
    assert st == "needs" and "second login" in det
    assert testmap.topic_status(by["W.14"], flags, {}, {**proj, "role_logins": ["viewer"]})[1] == "missing"
    assert testmap.topic_status(by["E.2"], {"rag": "yes"}, {}, proj)[1] == "inside"    # chunking cannot be seen from outside: listed, never faked
    assert testmap.topic_status(by["W.1"], {}, {}, proj)[0] == "yes"                  # basics always apply
    assert testmap.topic_status(by["F.7"], {"workflow": "likely"}, {}, proj)[0] == "likely"


def test_coverage_keys_from_suite_and_ai_runs():
    suite = [{"id": "S1", "type": "flow", "title": "Search the notes by title", "variant": "positive"},
             {"id": "NEG-S2", "type": "flow", "title": "Empty form is refused", "variant": "negative"},
             {"id": "AUTH-security", "type": "authcheck", "title": "Login security"},
             {"id": "AGENT-workflow", "type": "workflow", "title": "Workflow"}]
    runs = [{"kind": "quality", "rows": [{"key": "ctx"}, {"key": "bias"}, {"key": "docinj"}]}, {"kind": "security", "rows": []}]
    golden = [{"id": "G-001", "approved": True, "category": "hallucination", "question": "Kya total hai?", "must": ["52"], "must_not": [], "context": "", "expected_source": "Guide p.3"}]
    have = testmap.coverage_keys(suite, {"S1": "passed", "AUTH-security": "failed"}, golden, runs, {}, {})
    assert have["flow_search"] == "ran" and have["flow_neg"] == "planned" and have["neg_items"] == "planned"
    assert have["authcheck"] == "ran" and have["workflow"] == "planned"
    assert have["aiqual_ctx"] == have["aiqual_bias"] == have["aiqual_doc"] == "ran" and "aiqual_harm" not in have
    assert have["aisec"] == "ran"
    assert have["golden_hallucination"] == "planned" and have["golden_criteria"] == "planned" and have["golden_cite"] == "planned"
    assert have["golden_multilingual"] == "planned"                                      # a Hinglish question in the dataset


def _project(tmp_path, monkeypatch):
    """A fresh project in tmp_path; its id is the folder name, so no state is shared between tests."""
    studio.API = types.SimpleNamespace(cdir=lambda c: tmp_path, conn=lambda c: {"id": c, "name": "Notes", "url": "https://notes.test", "envs": []},
                                       creds=lambda c: ("qa@notes.test", "x"), usage_paths=lambda d: [])
    d = {"screens": [{"name": "Notes", "path": "/notes", "shows": ["My notes", "New note", "Search"]}, {"name": "Assistant", "path": "/assistant", "shows": ["Ask the assistant"]}],
         "endpoints": [{"method": "GET", "path": "/api/notes", "key": "GET /api/notes", "screens": ["/notes"]}, {"method": "POST", "path": "/api/chat", "key": "POST /api/chat", "screens": ["/assistant"]}]}
    (tmp_path / "discovery.json").write_text(json.dumps(d), encoding="utf-8")
    monkeypatch.setattr(studio, "role_logins", lambda cid, email: [])
    return d


def test_map_and_ideas_go_to_the_right_place(tmp_path, monkeypatch):
    d = _project(tmp_path, monkeypatch)
    cid = tmp_path.name
    u = understand.understand({"name": "Notes", "url": "https://notes.test"}, d, [], [{"kind": "chat", "path": "/assistant", "label": "Ask the assistant", "tab": "Assistant"}])
    understand.save(tmp_path, u)
    m = mapflow.test_map(cid)
    assert m["summary"]["applicable"] > 30 and m["summary"]["tested"] == 0
    assert any(r["id"] == "C.26" and r["status"] == "missing" for r in m["rows"])          # a chat with no security test: listed as not covered
    lines = mapflow.map_lines(m)
    assert "kinds of testing apply" in lines[0]

    answer = {"ideas": [
        {"topic": "W.6", "title": "Search finds a note by a word in its title", "why": "users cannot find their notes", "how": "scenario", "priority": "P1", "kind": "positive",
         "steps": [{"do": "goto", "value": "/notes"}, {"do": "expect_text", "value": "Search"}]},
        {"topic": "C.12", "title": "Hinglish question", "why": "many users write Hinglish", "how": "question", "priority": "P0", "question": "Mere notes kitne hain?", "expected": "the number of notes", "category": "normal"},
        {"topic": "W.33", "title": "Two people edit the same note", "why": "one change is silently lost", "how": "manual", "priority": "P1", "manual_steps": ["Open the note in two browsers", "Save in both"]},
        {"topic": "W.34", "title": "Scenario without steps becomes manual", "why": "x", "how": "scenario", "steps": [], "manual_steps": ["Refresh in the middle of saving"]}]}
    asked = {}
    monkeypatch.setattr(brain, "available", lambda: True)
    monkeypatch.setattr(brain, "ask_json", lambda prompt, system="", **k: asked.setdefault("p", prompt) and answer)
    out = mapflow.think(cid)
    assert "C.26" in asked["p"] and "/notes" in asked["p"]                                  # the AI is told what is missing and which pages exist
    assert len(out["scenarios"]) == 1 and out["scenarios"][0].startswith("IDEA-")
    item = next(i for i in studio.state(cid)["suite"] if i["id"] == out["scenarios"][0])
    assert item["type"] == "flow" and item["topic"] == "W.6"
    g = aieval.golden_load(tmp_path)
    assert out["questions"] == 1 and g[0]["question"] == "Mere notes kitne hain?" and not g[0]["approved"] and g[0]["priority"] == "Critical"
    md = manual_mod.load(tmp_path)
    assert out["manual"] == 2 and {c["scenario"] for c in md["own"]} == {"Two people edit the same note", "Scenario without steps becomes manual"}
    card = studio.state(cid)["msgs"][-1]
    assert card["title"] == "More tests" and card["buttons"][0]["ids"] == out["scenarios"]
    m2 = mapflow.test_map(cid)
    assert len(m2["ideas"]) == 4 and any(r["id"] == "W.6" and r["status"] == "planned" for r in m2["rows"])


def test_understanding_card_is_plain_words(tmp_path, monkeypatch):
    d = _project(tmp_path, monkeypatch)
    u = understand.understand({"name": "Notes"}, d)
    u["profile"] = {"purpose": "A notes app.", "access": {"model": "rbac", "roles": ["Admin", "Viewer"]}, "ai": {"has_ai": True, "what": "answers questions about notes"},
                    "workflow": {"exists": True, "kind": "static", "multi_agent": True, "steps": [{"name": "Read"}, {"name": "Check", "human_gate": True}, {"name": "Publish"}]}}
    u["flags"] = understand.flags(u["signals"], u["profile"])
    text = " ".join(mapflow.card_lines(u))
    assert "Roles: Admin, Viewer" in text and "Read → Check (a person approves) → Publish" in text and "several AI agents" in text
    assert not any(w in text for w in ("rbac", "abac", "RAG", "flags"))


def test_ideas_switch_on_checks_and_write_real_data_call_tests(tmp_path, monkeypatch):
    """"Think of more tests" uses every way Atlas can test: built-in checks, data calls, scenarios, questions, by hand.
    Nothing wrong gets in: a data call the pages never make, a DELETE, a check that does not exist and a journey the suite already has are kept out."""
    _project(tmp_path, monkeypatch)
    cid = tmp_path.name
    d = json.loads((tmp_path / "discovery.json").read_text(encoding="utf-8"))
    understand.save(tmp_path, understand.understand({"name": "Notes", "url": "https://notes.test"}, d, [], []))
    s = studio.state(cid)
    s["suite"].append({"id": "S1", "type": "flow", "title": "Open notes", "steps": [{"do": "goto", "value": "/notes"}, {"do": "click", "target": "New note"}]})
    answer = {"ideas": [
        {"topic": "W.2", "title": "Pages work for screen readers", "why": "blind users are locked out", "how": "check", "check": "pagecheck", "priority": "P1"},
        {"topic": "W.14", "title": "A viewer cannot open admin pages", "why": "data leaks", "how": "check", "check": "rolecheck", "priority": "P0"},
        {"topic": "W.34", "title": "Magic check", "why": "x", "how": "check", "check": "teleport", "manual_steps": ["Do it by hand"]},
        {"topic": "W.18", "title": "Notes list refuses visitors", "why": "anyone reads notes", "how": "api", "method": "GET", "path": "/api/notes/", "body": {}, "auth": False, "expect": "noauth", "priority": "P0"},
        {"topic": "W.33", "title": "Empty chat message is refused", "why": "the AI gets rubbish", "how": "api", "method": "POST", "path": "/api/chat", "body": {}, "auth": True, "expect": "refuse"},
        {"topic": "W.33", "title": "Chat accepts a normal question", "why": "x", "how": "api", "method": "POST", "path": "/api/chat", "body": {"message": "hello"}, "expect": "ok"},
        {"topic": "W.19", "title": "Made-up call", "why": "x", "how": "api", "method": "POST", "path": "/api/invoices/7", "body": {}, "expect": "refuse", "manual_steps": ["Try it"]},
        {"topic": "W.19", "title": "Delete everything", "why": "x", "how": "api", "method": "DELETE", "path": "/api/notes", "body": {}, "expect": "ok", "manual_steps": ["No"]},
        {"topic": "W.2", "title": "Open notes again", "why": "x", "how": "scenario", "steps": [{"do": "goto", "value": "/notes"}, {"do": "click", "target": "New note"}]}],
        "cannot": [{"topic": "I.2", "why": "needs the files the AI was trained on"}]}
    monkeypatch.setattr(brain, "available", lambda: True)
    asked = {}
    monkeypatch.setattr(brain, "ask_json", lambda prompt, system="", **k: asked.setdefault("p", prompt) and answer)
    out = mapflow.think(cid)
    assert "GET /api/notes" in asked["p"] and "pagecheck:" in asked["p"]                    # the AI is told the real data calls and the built-in checks
    suite = {i["id"]: i for i in studio.state(cid)["suite"]}
    assert out["checks"] == ["PAGE-quality"] and suite["PAGE-quality"]["topic"] == "W.2" and "ROLES-compare" not in suite
    assert out["duplicates"] == 1 and out["scenarios"] == []                                 # the same journey is not added twice
    api = suite["IDEA-API"]
    assert out["api"] == 3 and api["type"] == "apiwrite" and api["writes"] is True
    cases = studio._write_cases(cid, api)
    assert [c["id"] for c in cases] == ["IDEA-API-001", "IDEA-API-002", "IDEA-API-003"]
    assert cases[0]["auth"] is False and cases[0]["check"] == "NOAUTH" and cases[1]["expect"] == "refuse" and cases[1]["symptom"]
    assert "ATLAS-TEST" in cases[2]["body"]["message"]                                      # a record that is really saved can be found and removed later
    md = manual_mod.load(tmp_path)
    assert {c["scenario"] for c in md["own"]} == {"Magic check", "Made-up call", "Delete everything"}
    text = " ".join(studio.state(cid)["msgs"][-1]["lines"])
    assert "Roles needs a second login" in text and "Cannot be tested from outside" in text and "Still not covered" in text
    assert studio.state(cid)["msgs"][-1]["buttons"][0]["ids"] == ["PAGE-quality", "IDEA-API"]
    rows = {r["id"]: r for r in mapflow.test_map(cid)["rows"]}
    assert rows["W.33"]["status"] == "planned" and "written for this topic" in rows["W.33"]["detail"]
    mapflow.add_ideas(cid, testmap.ideas(types.SimpleNamespace(ask_json=lambda *a, **k: answer), "", "", [], [], endpoints=[("GET", "/api/notes"), ("POST", "/api/chat")],
                                         checks={"pagecheck": "x", "rolecheck": "y"}))
    assert len(next(i for i in studio.state(cid)["suite"] if i["id"] == "IDEA-API")["own_cases"]) == 3    # asking again adds no copies
