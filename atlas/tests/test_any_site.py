"""Sites without a login, and logins that ask for the name first. Neither may lead to a false bug or to an unwanted sign-up."""
import json
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE)]
import atlas as atlas_mod, core, discover, fake_public, server, studio, testgen   # noqa: E402,E401
from core import NO_LOGIN, Http   # noqa: E402


@pytest.fixture
def public(tmp_path, monkeypatch):
    for m in (core, server, studio, studio.vault):
        if hasattr(m, "DATA"):
            monkeypatch.setattr(m, "DATA", tmp_path)
    monkeypatch.setattr(server, "CONN_FILE", tmp_path / "connections.json")
    monkeypatch.setattr(studio, "API", server._studio_api(), raising=False)
    monkeypatch.setattr(studio.brain, "available", lambda: False)
    srv, base = fake_public.start()
    cid = studio.start_project("Public shop")
    yield srv, base, cid
    srv.shutdown()


class Quiet:
    def __call__(self, m):
        pass

    def emit(self, e):
        pass

    def shot(self, *a):
        pass


def test_a_public_site_is_explored_built_and_tested_without_a_login(public):
    srv, base, cid = public
    studio.submit_access(cid, {"url": base, "public": True})
    assert not studio.API.conn(cid).get("url")                                       # permission was not confirmed: nothing is saved
    studio.submit_access(cid, {"url": base, "public": True, "allowed": True})
    studio.build_suite(cid, Quiet())
    d = json.loads((server.cdir(cid) / "discovery.json").read_text(encoding="utf-8"))
    assert {s["path"] for s in d["screens"]} >= {"/", "/products", "/contact"} and d["public"]
    assert {e["path"] for e in d["endpoints"]} == {"/api/products", "/api/offers"}
    s = studio.state(cid)["suite"]
    rows = studio.structured(cid)
    assert any(i["type"] == "api" for i in s) and any(i["type"] == "sitecheck" for i in s) and not any(i["type"] == "rbac" for i in s)
    assert not [r for r in rows if "not signed in" in r["scenario"].lower() or "Sign in." in r["steps"] or r["preconditions"] == "Signed in"]
    tabs = atlas_mod.build(d["endpoints"], d["screens"], {})
    shapes = {e["key"]: e.get("shape") for t in tabs for f in t["features"] for e in f["endpoints"]}          # what exploring saw, given as the app gives it: without it the field check has nothing to compare
    res = testgen.run_cases(base, d["login"], NO_LOGIN, NO_LOGIN, testgen.make_cases(tabs, public=True), shapes)
    assert res and {r["status"] for r in res} == {"passed"}, [r for r in res if r["status"] != "passed"]      # an open API of an open site is not a bug
    assert not fake_public.posts(srv)                                                # nobody was subscribed to the newsletter
    assert any("consent=needed" in x[3] for x in srv.log) and not any("consent=all" in x[3] for x in srv.log)


def test_a_login_that_asks_for_the_name_first(public):
    from playwright.sync_api import sync_playwright
    srv, base = fake_public.start(login=True)
    try:
        with sync_playwright() as pw:
            br = pw.chromium.launch()
            page = br.new_context().new_page()
            assert discover.ui_login(page, base, "tester", "pw-1") and page.url.endswith("/products")
            assert not discover.ui_login(br.new_context().new_page(), base, "tester", "wrong")
            br.close()
        h = Http(base)
        h.headers.update(discover.browser_session(base, "tester", "pw-1"))
        assert h.call("GET", "/api/products")["status"] == 200
        assert not fake_public.posts(srv)                                            # the newsletter box on the 404 pages was left alone
    finally:
        srv.shutdown()


def test_a_site_that_wants_a_login_is_not_taken_for_a_public_one(public):
    srv, base = fake_public.start(login=True)
    try:
        assert Http(base).login(None, NO_LOGIN, NO_LOGIN)[0]
        assert not Http(base).login(None, "a", "b")[0]
        c = {"id": "x", "url": base, "auth": "none"}
        assert server.creds(c) == (NO_LOGIN, NO_LOGIN)
    finally:
        srv.shutdown()


def test_only_a_www_or_https_forward_changes_the_address(public, monkeypatch):
    import urllib.request
    to = {}

    class R:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

        def geturl(self):
            return to["url"]
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: R())
    for was, now, want in (("https://shop.example", "https://www.shop.example/en", "https://www.shop.example"), ("http://shop.example", "https://shop.example/", "https://shop.example"),
                           ("https://shop.example", "https://login.other.example/", "https://shop.example"), ("https://shop.example", "http://shop.example/", "https://shop.example")):
        to["url"], c = now, {"id": "x", "name": "x", "url": was}
        server.move_to_real_address(c)
        assert c["url"] == want


def test_a_cut_off_build_goes_on_without_exploring_again(public, monkeypatch):
    srv, base, cid = public
    studio.submit_access(cid, {"url": base, "public": True, "allowed": True})
    explored, real_explore, real_hosts = [], studio._explore, studio.ask_other_hosts
    monkeypatch.setattr(studio, "_explore", lambda *a: explored.append(1) or real_explore(*a))
    calls = {"n": 0}

    def cut_once(*a, **k):
        calls["n"] += 1
        if calls["n"] == 1:
            raise core.JobStopped("Stopped by you")                                 # the server stops right after exploring
        return real_hosts(*a, **k)
    monkeypatch.setattr(studio, "ask_other_hosts", cut_once)
    with pytest.raises(core.JobStopped):
        studio.build_suite(cid, Quiet())
    assert studio.build_checkpoint(cid)["stage"] == "explored" and explored == [1]
    studio.build_suite(cid, Quiet(), resume=True)
    assert explored == [1], "the site is not explored again"
    assert studio.state(cid)["suite"] and studio.build_checkpoint(cid) is None, "the suite is built and nothing is left to go on with"
