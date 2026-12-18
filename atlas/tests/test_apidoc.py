"""API calls named in the technical document are found, tested, and a documented call the site does not have is reported."""
import sys
import types
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
import apiagent   # noqa: E402
import apidoc   # noqa: E402
import fake_site   # noqa: E402

LOGIN = {"path": "/api/auth/login", "email_key": "email", "password_key": "password", "extra": {}}
DOC = [{"name": "Technical guide", "text": ("The backend exposes:\nGET /api/usage returns token totals.\nGET /api/reports lists reports.\nGET /api/tenders/:id returns one tender.\n"
                                            "POST /api/projects creates a project.\nDELETE /api/projects/{id} removes it.\nSee https://example.com/docs/index.html and GET /api/stats.\n")}]


def test_calls_are_found_in_the_text_and_known_ones_are_left_out():
    found = apidoc.extract(DOC)
    assert set(found) == {"GET /api/usage", "GET /api/reports", "GET /api/tenders/{id}", "POST /api/projects", "GET /api/stats"}, "DELETE and files are ignored; :id becomes {id}"
    new, known = apidoc.collect(DOC, {"GET /api/stats"})
    assert "GET /api/stats" not in new and known == 1 and len(new) == 4
    ai = types.SimpleNamespace(ask_json=lambda p, s: {"endpoints": [{"method": "POST", "path": "/api/projects", "purpose": "create", "fields": [{"name": "name", "type": "string", "required": True}, {"name": "budget", "type": "integer"}]},
                                                                  {"method": "DELETE", "path": "/api/x"}, {"method": "GET", "path": "no-slash"}]})
    new, _ = apidoc.collect(DOC, set(), ai)
    assert [f["name"] for f in new["POST /api/projects"]["body"]["fields"]] == ["name", "budget"] and "DELETE /api/x" not in new


def test_documented_calls_are_checked_against_the_real_site():
    srv, base = fake_site.start()
    try:
        new, _ = apidoc.collect(DOC, set(), types.SimpleNamespace(ask_json=lambda p, s: {"endpoints": [{"method": "POST", "path": "/api/projects", "fields": [{"name": "name", "type": "string", "required": True}, {"name": "budget", "type": "integer"}]}]}))
        reads = [e for e in new.values() if e["method"] == "GET"]
        res = apidoc.run_reads(base, LOGIN, fake_site.USER, fake_site.PASSWORD, reads)
        by = {(r["endpoint"], r["check"]): r for r in res}
        assert by[("GET /api/usage", "EXISTS")]["status"] == "passed" and by[("GET /api/usage", "AUTH")]["status"] == "passed"
        miss = by[("GET /api/reports", "EXISTS")]
        assert miss["status"] == "failed" and miss["symptom"] == "d_missing" and "Technical guide" in miss["detail"]
        assert by[("GET /api/tenders/{id}", "EXISTS")]["status"] == "skipped"
        card = apiagent.card(miss, base)
        assert card["owner"] == "Backend / Documentation" and "GET" in card["copy"]
        writes = apiagent.make_cases([apidoc.as_write_endpoint(new["POST /api/projects"])])
        wres = apiagent.run(base, LOGIN, fake_site.USER, fake_site.PASSWORD, writes)
        assert any(r["check"] == "MISSING:name" and r["status"] == "failed" for r in wres), "the planted problem of POST /api/projects is found from the document alone"
    finally:
        srv.shutdown()


def test_studio_adds_documented_api_items_and_runs_them(tmp_path, monkeypatch):
    import json
    import studio
    srv, base = fake_site.start()
    try:
        cid = tmp_path.name
        d = {"at": 1, "login": LOGIN, "endpoints": [{"method": "GET", "path": "/api/stats", "screens": [], "tag": ""}], "screens": []}
        (tmp_path / "discovery.json").write_text(json.dumps(d), encoding="utf-8")
        (tmp_path / "docs.json").write_text(json.dumps([{"name": "Technical guide", "kind": "technical", "text": DOC[0]["text"]}]), encoding="utf-8")
        studio.API = types.SimpleNamespace(cdir=lambda c: tmp_path, conn=lambda c: {"id": c, "name": "P", "url": base})
        monkeypatch.setattr(studio.brain, "available", lambda: False)
        said = []
        monkeypatch.setattr(studio, "say", lambda cid_, text="", kind="text", **k: said.append(text))
        items = studio.build_doc_api_items(cid)
        assert [i["id"] for i in items] == ["APIDOC-read", "APIW-documented"] and "already known" in said[-1] and "do not say which fields" in said[-1]
        rd = next(i for i in items if i["type"] == "apidoc")
        assert {e["key"] for e in rd["eps"]} == {"GET /api/usage", "GET /api/reports", "GET /api/tenders/{id}"}
        ctx = {"c": {"url": base}, "d": d, "email": fake_site.USER, "pw": fake_site.PASSWORD, "run": "r1"}
        res = studio._exec_apidoc(cid, rd, ctx, lambda m: None)
        assert res["status"] == "failed" and len(res["cards"]) == 1 and res["cards"][0]["key"] == "d_missing"
        bugs = studio.record_api_bugs(cid, rd, res["cards"], "r1", base)
        assert "not found" in bugs[0][0]["title"] or "document" in bugs[0][0]["title"]
        rows = studio.structured(cid)
        assert any(r["kind"] == "Documented API" for r in rows)
    finally:
        srv.shutdown()
