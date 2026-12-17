"""End-to-end proof that QA Atlas works, against the fake product in fake_site.py (no real site is touched).

Run from the atlas folder:   python -m pytest -c pytest.ini -q
"""
import json
import sys
import threading
import time
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
import atlas as atlas_mod          # noqa: E402
import discover, explain, fake_site, recorder, testgen   # noqa: E402,E401
from core import norm_path, redact    # noqa: E402


@pytest.fixture(scope="module")
def site():
    srv, base = fake_site.start()
    yield base
    srv.shutdown()


@pytest.fixture(scope="module")
def found(site):
    url, spec = discover.find_openapi(site)
    api = discover.from_openapi(spec)
    b = discover.browse(site, fake_site.USER, fake_site.PASSWORD, max_pages=10)
    return {"url": url, "api": api, "browser": b, "eps": discover.merge(api, b["endpoints"])}


def test_norm_path_and_redact():
    assert norm_path("/api/tenders/15/workspace") == "/api/tenders/{id}/workspace"
    assert norm_path("/api/v1/runs/{run_id}/events") == "/api/v1/runs/{id}/events"
    assert norm_path("/api/users/3f2b8c1e-1111-2222-3333-444455556666") == "/api/users/{id}"
    assert norm_path("/api/me") == "/api/me"
    assert "eyJ" not in redact("token eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.abcdefghij")
    assert "hunter2" not in redact('{"password": "hunter2"}')


def test_openapi_found_and_spa_rejected(site, found):
    assert found["url"].endswith("/openapi.json") and len(found["api"]) == 5


def test_browser_capture_finds_screens_login_and_calls(found):
    b = found["browser"]
    assert b["signed_in"]
    assert {s["name"] for s in b["screens"]} >= {"Dashboard", "Team", "Items"}
    assert b["login"] and b["login"]["path"] == "/api/auth/login" and b["login"]["password_key"] == "password"
    paths = {e["path"] for e in b["endpoints"]}
    assert {"/api/me", "/api/stats", "/api/team", "/api/items", "/api/items/{id}", "/api/open", "/api/debug"} <= paths
    assert not any("logout" in s["path"].lower() for s in b["screens"]), "must never open a log-out link"


def test_atlas_groups_by_tab(found):
    tabs = atlas_mod.build(found["eps"], found["browser"]["screens"])
    by = {t["name"]: t for t in tabs}
    assert "Shared by every page" in by and any(e["path"] == "/api/me" for f in by["Shared by every page"]["features"] for e in f["endpoints"])
    assert any(e["path"] == "/api/stats" for f in by["Dashboard"]["features"] for e in f["endpoints"])
    assert any(t["kind"] == "api-only" and any(e["path"] == "/api/hidden" for f in t["features"] for e in f["endpoints"]) for t in tabs), \
        "an API the UI never calls must land in an 'API only' group"
    moved = atlas_mod.build(found["eps"], found["browser"]["screens"], {"GET /api/stats": "Team"})
    assert any(e["path"] == "/api/stats" for f in {t["name"]: t for t in moved}["Team"]["features"] for e in f["endpoints"])


def test_generated_tests_find_every_planted_bug(site, found):
    fake_site.STATE["fields_dropped"] = False
    tabs = atlas_mod.build(found["eps"], found["browser"]["screens"])
    cases = testgen.make_cases(tabs)
    assert all(c["id"].startswith("TC-") and c["steps"] and c["expected"] for c in cases)
    assert len({c["id"] for c in cases}) == len(cases)
    shapes = {e["key"]: e["shape"] for t in tabs for f in t["features"] for e in f["endpoints"] if e.get("shape")}
    res = testgen.run_cases(site, found["browser"]["login"], fake_site.USER, fake_site.PASSWORD, cases, shapes)
    failed = {(r["check"], r["endpoint"]) for r in res if r["status"] == "failed"}
    assert ("AUTH", "GET /api/open") in failed          # bug 1
    assert ("BAD", "GET /api/items") in failed          # bug 2
    assert ("LEAK", "GET /api/debug") in failed         # bug 3
    assert not any(r["status"] == "failed" and r["endpoint"] in ("GET /api/me", "GET /api/stats") for r in res), "healthy calls must pass"
    fake_site.STATE["fields_dropped"] = True            # bug 4 appears later: a regression
    res2 = testgen.run_cases(site, found["browser"]["login"], fake_site.USER, fake_site.PASSWORD, cases, shapes)
    fake_site.STATE["fields_dropped"] = False
    assert ("SHAPE", "GET /api/team") in {(r["check"], r["endpoint"]) for r in res2 if r["status"] == "failed"}
    for r in res2:
        if r["status"] == "failed":
            card = explain.explain(r, base=site)
            assert card["tester"] and card["tester_hi"] and card["causes"] and "Likely causes" in card["copy"]
            assert fake_site.PASSWORD not in card["copy"]


def test_explain_classes():
    a = explain.explain({"check": "AUTH", "http": 200, "path": "/x", "title": "t", "endpoint": "GET /x"})
    b = explain.explain({"check": "BAD", "http": 500, "path": "/x", "title": "t", "endpoint": "GET /x"})
    c = explain.explain({"check": "FAST", "http": 200, "ms": 9000, "path": "/x"})
    assert a["class"] == "product bug" and "Backend" in a["owner"] and b["key"] == "bad_5xx" and c["class"] == "flaky"


def test_record_rules_and_compare():
    mk = lambda i, calls: {"id": i, "prompt": "p", "calls": calls, "wait_s": 60, "answer_tail": "hello world", "note": ""}   # noqa: E731
    ok = mk("a", [{"t": 1.0, "method": "POST", "path": "/api/run", "norm": "/api/run", "status": 200, "response": "{}"}])
    bad = mk("b", [{"t": 2.0, "method": "POST", "path": "/api/run", "norm": "/api/run", "status": 200, "response": "{}"},
                   {"t": 3.0, "method": "GET", "path": "/api/step", "norm": "/api/step", "status": 502, "response": "bad gateway"}])
    assert recorder.check(ok) == [] and recorder.check(mk("c", []))[0]["symptom"] == "agent_empty"
    assert recorder.check(bad)[0]["symptom"] == "agent_5xx"
    cmp = recorder.compare(ok, bad)
    assert not cmp["same_sequence"] and cmp["only_in_b"] == ["GET /api/step"] and cmp["b"]["status"][500] == 1


def test_server_flow_and_safety(site):
    """The HTTP API: connect, explore (background job), read the atlas, run tests, read cards; unsafe actions need confirm."""
    import server
    srv = ThreadingHTTPServer(("127.0.0.1", 0), server.H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"

    def call(path, body=None):
        req = urllib.request.Request(base + path, data=json.dumps(body).encode() if body is not None else None,
                                     method="POST" if body is not None else "GET", headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    cid = "pytest-fake-site"
    try:
        st, c = call("/api/connections", {"id": cid, "name": "Pytest fake", "url": site, "email": fake_site.USER, "password": fake_site.PASSWORD})
        assert st == 200 and c["has_password"] and fake_site.PASSWORD not in json.dumps(c)
        assert fake_site.PASSWORD not in (server.CONN_FILE.read_text(encoding="utf-8")), "the password must never be written to disk"
        st, _ = call("/api/discover", {"id": cid})
        assert st == 200
        for _ in range(120):
            st, j = call(f"/api/job?id={cid}")
            if j["state"] != "running":
                break
            time.sleep(1)
        assert j["state"] == "done", j
        assert j["shot"]["n"] >= 2 and any(e["kind"] == "page" for e in j["events"]), "discovery must publish live pages and screenshots"
        with urllib.request.urlopen(f"{base}/api/live.jpg?id={cid}", timeout=20) as img:
            assert img.status == 200 and img.read(3) == b"\xff\xd8\xff", "the live picture must be a JPEG"
        st, a = call(f"/api/atlas?id={cid}")
        assert a["discovered"] and a["summary"]["tabs"] >= 4 and a["login_known"]
        call("/api/tests/run", {"id": cid})
        for _ in range(120):
            st, j = call(f"/api/job?id={cid}")
            if j["state"] != "running":
                break
            time.sleep(1)
        assert j["state"] == "done", j
        tests_ev = [e for e in j["events"] if e["kind"] == "test"]
        assert tests_ev and tests_ev[-1]["i"] == tests_ev[-1]["of"], "every check must appear in the live feed"
        st, _ = call(f"/api/job?id={cid}&since={tests_ev[-1]['n']}")
        st, r = call(f"/api/results?id={cid}")
        fails = [x for x in r["results"] if x["status"] == "failed"]
        assert fails and all(x["explain"]["causes"] for x in fails)
        # safety: a real prompt and deleting need explicit confirmation
        assert call("/api/record", {"id": cid, "prompt": "hi"})[0] == 400
        assert call("/api/connections/delete", {"id": cid})[0] == 400
        assert call("/api/connections/delete", {"id": cid, "confirm": True})[0] == 200
    finally:
        srv.shutdown()
        import shutil
        shutil.rmtree(server.DATA / cid, ignore_errors=True)
        server.save_json(server.CONN_FILE, [x for x in server.conns() if x["id"] != cid])


def test_health_probes_are_not_reported_as_auth_bugs():
    ep = {"method": "GET", "path": "/api/v1/healthz", "key": "GET /api/v1/healthz", "sample_path": None, "shape": None, "params": [], "screens": [], "sources": ["openapi"], "tag": "health", "summary": ""}
    cases = testgen.make_cases([{"name": "API only - health", "features": [{"name": "v1", "endpoints": [ep]}]}])
    assert cases and "AUTH" not in {c["check"] for c in cases} and "OPEN" in {c["check"] for c in cases}
