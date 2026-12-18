"""The API testing agent finds the planted problems in the fake site's create call and stays polite everywhere else."""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
import apiagent, discover, fake_site   # noqa: E402,E401
from core import Http   # noqa: E402


def _endpoint(base):
    spec = Http(base).call("GET", "/openapi.json")["json"]
    ep = next(e for e in discover.from_openapi(spec) if e["method"] == "POST" and e["path"] == "/api/projects")
    return {**ep, "key": "POST /api/projects", "tab": "Projects", "feature": "projects"}


def test_create_call_is_tested_with_good_and_bad_input():
    srv, base = fake_site.start()
    try:
        ep = _endpoint(base)
        assert apiagent.testable(ep) == ""
        cases = apiagent.make_cases([ep])
        checks = [c["check"] for c in cases]
        assert {"VALID", "MISSING:name", "TYPE", "EMPTY", "LONG", "INJECT", "NOAUTH"} <= set(checks)
        made = []
        res = apiagent.run(base, {"path": "/api/auth/login", "email_key": "email", "password_key": "password", "extra": {}}, fake_site.USER, fake_site.PASSWORD, cases,
                           record=lambda e, b, r: made.append((e, b)))
        by = {r["check"]: r for r in res}
        assert by["VALID"]["status"] == "passed" and made and made[0][1]["name"].startswith("ATLAS-TEST")
        assert by["MISSING:name"]["status"] == "failed" and by["MISSING:name"]["symptom"] == "w_missing_ok"     # accepted without a name
        assert by["TYPE"]["status"] == "failed" and by["TYPE"]["symptom"] == "w_crash"                            # 500 on a wrong type
        assert by["INJECT"]["status"] == "failed" and by["INJECT"]["symptom"] == "w_reflect"          # the fake site echoes the name back unescaped
        assert by["EMPTY"]["status"] == "passed" and by["NOAUTH"]["status"] == "passed" and by["LONG"]["status"] == "passed"
        card = apiagent.card(by["TYPE"], base)
        assert card["owner"] == "Backend" and "POST" in card["copy"] and "name" in card["developer"]["body"]
    finally:
        srv.shutdown()


def test_unsafe_or_unknown_calls_are_skipped_not_sent():
    ep = {"method": "PUT", "path": "/api/items/{id}", "key": "PUT /api/items/{id}", "tab": "t", "feature": "f", "body": {"types": ["application/json"], "fields": [{"name": "a", "type": "string"}]}}
    assert "id" in apiagent.testable(ep)
    assert apiagent.testable({**ep, "path": "/api/x", "body": {"types": ["multipart/form-data"], "fields": [{"name": "f"}]}}).startswith("does not take a JSON body")
    assert apiagent.testable({**ep, "method": "DELETE", "path": "/api/x"}) == "not a create/update call"
    rows = apiagent.make_cases([ep])
    assert len(rows) == 1 and rows[0]["skip"]


def test_studio_runs_the_api_agent_and_files_bugs(tmp_path):
    import json
    import types
    import studio
    srv, base = fake_site.start()
    try:
        spec = Http(base).call("GET", "/openapi.json")["json"]
        d = {"at": 1, "login": {"path": "/api/auth/login", "email_key": "email", "password_key": "password", "extra": {}}, "endpoints": discover.from_openapi(spec), "screens": []}
        (tmp_path / "discovery.json").write_text(json.dumps(d), encoding="utf-8")
        cid = tmp_path.name
        studio.API = types.SimpleNamespace(cdir=lambda c: tmp_path, conn=lambda c: {"id": c, "name": "P", "url": base})
        item = {"id": "APIW-x", "type": "apiwrite", "title": "API create/update tests", "area": "x", "endpoints": ["POST /api/projects"], "writes": True}
        ctx = {"c": {"url": base}, "d": d, "email": fake_site.USER, "pw": fake_site.PASSWORD, "run": "r1"}
        res = studio._exec_apiwrite(cid, item, ctx, lambda m: None)
        assert res["status"] == "failed" and len(res["cards"]) == 3 and "ATLAS-TEST" in res["summary"]
        assert studio.verified(item, dict(res, status="passed"))["status"] == "passed"
        bugs = studio.record_api_bugs(cid, item, res["cards"], "r1", base)
        assert len(bugs) == 3 and any("POST" in " ".join(b["steps"]) for b, _ in bugs)
        assert any(c["kind"] == "API record" for c in studio.td_of(cid)["created"]), "the record the agent created is on the clean-up list"
    finally:
        srv.shutdown()
