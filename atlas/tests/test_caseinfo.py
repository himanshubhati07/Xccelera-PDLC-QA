"""Better test cases: the same call for many records is tested through samples, specific expected results, priority from risk, the feature each case tests,
whole-site checks split into one row per part, the review list, and the missing positive / negative / edge scenarios written per feature."""
import json
import sys
import types
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import brain   # noqa: E402
import caseinfo   # noqa: E402
import studio   # noqa: E402
import testgen   # noqa: E402


def _project(tmp_path, suite=None, discovery=None):
    cid = tmp_path.name
    saved = {"id": cid, "name": "Shop", "url": "https://shop.example.com", "email": "a@b.c", "cred_prefix": ""}
    studio.API = types.SimpleNamespace(cdir=lambda c: tmp_path, conn=lambda c: dict(saved), save_conn=lambda c, pw="": saved.update(c), creds=lambda c: ("a@b.c", "pw"))
    studio.ST.pop(cid, None)
    if discovery is not None:
        (tmp_path / "discovery.json").write_text(json.dumps(discovery), encoding="utf-8")
    studio.state(cid)["suite"] = suite if suite is not None else []
    return cid


def _ep(path, keys=("name", "stars"), status=200):
    return {"method": "GET", "path": path, "key": f"GET {path}", "sample_path": "", "statuses": [status], "shape": {"type": "object", "keys": list(keys)}}


# ------------------------------------------------------------------ 1. the same call for many records
def test_the_same_call_for_many_records_is_one_family_tested_through_three_samples():
    eps = [_ep(f"/repos/{n}/stats") for n in ("alpha", "beta", "gamma", "delta", "omega")]
    fam = testgen.families(eps)
    assert set(fam) == {e["path"] for e in eps}
    info = fam["/repos/alpha/stats"]
    assert info["template"] == "/repos/*/stats" and info["size"] == 5 and len(info["samples"]) == testgen.FAMILY_SAMPLES


def test_different_things_are_never_grouped():
    eps = [_ep(f"/repos/{n}/stats", keys=(n, "x")) for n in ("alpha", "beta", "gamma", "delta")]          # a different reply each time
    assert testgen.families(eps) == {}
    assert testgen.families([_ep(f"/repos/{n}/stats") for n in ("alpha", "beta", "gamma")]) == {}          # fewer than FAMILY_MIN
    assert testgen.families([_ep(f"/api/{n}") for n in ("products", "orders", "invoices", "users")]) == {}    # the last part names the thing itself
    assert testgen.families([_ep(f"/api/{n}/list", keys=("data",)) for n in ("products", "orders", "invoices", "users")]) == {}   # a wrapper says nothing
    assert len(testgen.families([_ep(f"/r/{n}/tree", keys=("entries",)) for n in ("a", "b", "c", "d")])) == 4                    # one real field is enough


def test_only_the_samples_get_test_cases_and_their_title_says_what_they_stand_for():
    eps = [_ep(f"/repos/{n}/stats") for n in ("alpha", "beta", "gamma", "delta", "omega")] + [_ep("/api/me", keys=("email",))]
    tabs = [{"name": "Repos", "features": [{"name": "Stats", "endpoints": eps}]}]
    cases = testgen.make_cases(tabs)
    paths = {c["endpoint"].split(" ", 1)[1] for c in cases}
    assert len(paths & {e["path"] for e in eps[:5]}) == testgen.FAMILY_SAMPLES and "/api/me" in paths
    fam_titles = [c["title"] for c in cases if c.get("family")]
    assert fam_titles and all("a sample for 5 addresses" in t for t in fam_titles)


def test_a_suite_built_before_families_is_made_shorter_without_touching_other_checks(tmp_path, monkeypatch):
    eps = [_ep(f"/repos/{n}/stats") for n in ("alpha", "beta", "gamma", "delta", "omega")] + [_ep("/api/me", keys=("email",))]
    tabs = [{"name": "Repos", "features": [{"name": "Stats", "endpoints": eps}]}]
    book = {f"OPEN GET {e['path']}": f"TC-REP-{i + 1:03d}" for i, e in enumerate(eps)}
    (tmp_path / "case_ids.json").write_text(json.dumps({"read": book}), encoding="utf-8")
    item = {"id": "API-repos", "type": "api", "title": "API checks: Repos", "area": "Repos", "cases": list(book.values()) + ["TC-REP-099"], "n": 7}
    cid = _project(tmp_path, [item], {"screens": [], "endpoints": eps})
    monkeypatch.setattr(studio, "tabs_of", lambda c, d: tabs)
    samples = set(testgen.families(eps)["/repos/alpha/stats"]["samples"])
    assert studio.refresh_api_items(cid) == 2
    kept = studio.state(cid)["suite"][0]
    assert kept["n"] == len(kept["cases"]) == 5 and "TC-REP-099" in kept["cases"] and book["OPEN GET /api/me"] in kept["cases"]
    assert {book[f"OPEN GET {p}"] for p in samples} <= set(kept["cases"])
    assert studio.refresh_api_items(cid) == 0                                    # nothing more to do the second time


# ------------------------------------------------------------------ 3. a specific expected result
def test_the_expected_result_names_the_address_and_the_fields():
    e = _ep("/api/activity", keys=("items", "next_before"))
    got = testgen._expected("OPEN", e, "/api/activity?limit=40", "general")
    assert "GET /api/activity?limit=40" in got and "items" in got and "next_before" in got
    assert "401 or 403" in testgen._expected("AUTH", e, "/api/activity", "general")
    assert testgen._expected("SOMETHING-NEW", e, "/x", "general") == "general"


# ------------------------------------------------------------------ 4. priority from risk, with a reason
def test_priority_follows_risk_and_says_why():
    p = caseinfo.risk_priority
    lvl, why = p({"priority": "P2", "test_data": "/api/auth/session", "module": "Account"}, "Security")
    assert lvl == "P0" and "stop the release" in why
    assert p({"priority": "P1", "test_data": "/api/author/list"}, "Security")[0] == "P1"                   # "author" is not "auth"
    assert p({"priority": "P2", "risky": True}, "Functional")[0] == "P1"
    assert p({"priority": "P1", "risky": True}, "Functional")[0] == "P1"                                   # never raised to P0 by a risk alone
    lvl, why = p({"priority": "P2", "test_data": "/api/sidebar"}, "Functional")
    assert lvl == "P3" and "small" in why
    assert p({"priority": "P2"}, "Functional") == ("P2", "P2: the priority given when this test was written.")


# ------------------------------------------------------------------ 5. the feature each case tests
def test_a_case_is_linked_to_the_feature_whose_address_it_calls(tmp_path):
    u = {"profile": {"features": [{"name": "Tender list", "what": "all tenders", "ev": [1]}, {"name": "Team management", "what": "members", "ev": [2]}],
                     "risks": [{"risk": "team members see each other's data", "ev": [2]}]},
         "evidence": [{"n": 1, "text": "page /tenders calls /api/tenders"}, {"n": 2, "text": "page /team calls /api/team/members"}]}
    (tmp_path / "understanding.json").write_text(json.dumps(u), encoding="utf-8")
    rows = [{"id": "TC-1", "item": "API-team", "module": "Team", "scenario": "GET /api/team/members answers", "test_data": "/api/team/members", "steps": []},
            {"id": "TC-2", "item": "SITE-health", "module": "Whole site", "scenario": "Site health", "test_data": "none", "steps": []}]
    caseinfo.link("x-" + tmp_path.name, tmp_path, rows, {})
    team = next(f for f in caseinfo.features("x-" + tmp_path.name, tmp_path) if f["name"] == "Team management")
    assert rows[0]["feature_id"] == team["id"] and rows[0]["risky"] and rows[0]["auto_req"] == [f"{team['id']}: Team management"]
    assert "feature_id" not in rows[1]                                           # a whole-site check is not one feature's test
    item = {"feature_id": team["id"]}
    r = {"id": "VAR-1", "item": "VAR-1", "module": "Somewhere", "scenario": "Unrelated words", "test_data": "none", "steps": []}
    caseinfo.link("x-" + tmp_path.name, tmp_path, [r], {"VAR-1": item})
    assert r["feature_id"] == team["id"]                                         # a scenario written for a feature keeps it


# ------------------------------------------------------------------ 6. a whole-site check, one row per part
def test_every_finding_code_of_every_whole_site_check_belongs_to_one_part():
    import re
    for kind in caseinfo.SUBCHECKS:
        src = (HERE.parent / f"{kind}.py").read_text(encoding="utf-8")
        real = set(re.findall(r'"([a-z]_[a-z0-9_]+)"\s*:', src))
        mine = [c for part in caseinfo.SUBCHECKS[kind] for c in part[1]]
        assert len(mine) == len(set(mine)), f"{kind}: a code is in two parts"
        assert set(mine) == real, f"{kind}: parts and findings differ: {sorted(set(mine) ^ real)}"


def test_the_finding_code_is_read_from_any_bug_key():
    assert caseinfo.code_of("page:s_meta") == "s_meta" and caseinfo.code_of("page:s_ext:the link to t.me answers") == "s_ext"
    assert caseinfo.code_of("api:open_4xx:GET /x") == "" and caseinfo.code_of("") == ""


def test_whole_site_parts_get_their_own_result_bug_and_category(tmp_path):
    item = {"id": "SITE-health", "type": "sitecheck", "title": "Site health: links, pictures, headings", "area": "Whole site"}
    cid = _project(tmp_path, [item])
    studio._save_run(cid, {"id": "r1", "no": 1, "kind": "full", "name": "Run 1", "state": "done", "started": 1000, "ended": 1100,
                           "results": [{"item": "SITE-health", "title": item["title"], "status": "passed", "summary": "1 finding",
                                        "checked": {"codes": {c: {"/": "ok"} for part in caseinfo.SUBCHECKS["sitecheck"] for c in part[1]}}}], "scope": "all"})
    studio.store.save_bugs(tmp_path, [{"id": "BUG-001", "item": "SITE-health", "affected": ["SITE-health"], "status": "open", "key": "page:s_meta", "runs": ["r1"], "title": "No description"},
                                      {"id": "BUG-002", "item": "SITE-health", "affected": ["SITE-health"], "status": "open", "key": "page:s_img", "runs": ["r0"], "title": "Old picture bug"}])
    rows = {r[0]: r for r in studio.case_table(cid)}
    assert len(rows) == len(caseinfo.SUBCHECKS["sitecheck"]) and "SITE-health" not in rows
    meta = next(r for r in rows.values() if "description" in r[2])
    assert meta[11] == "Failed" and meta[14] == "BUG-001" and "No description" in meta[10]
    pics = next(r for r in rows.values() if "Pictures" in r[2])
    assert pics[11] == "Passed" and pics[14] == ""                               # its bug is from an older run: the latest run found nothing for this part
    assert next(r for r in rows.values() if "Security headers" in r[2])[4] == "Security"
    view = {c["id"]: c for c in __import__("bugtrack").manual_view(cid, with_api=True)["cases"]}
    assert view[meta[0]]["auto"]["status"] == "failed" and view[pics[0]]["auto"]["status"] == "passed"


def test_a_failed_check_with_no_named_part_fails_every_part_and_a_skipped_one_skips_them():
    row = caseinfo.expand({"id": "AUTH-security", "item": "AUTH-security", "scenario": "Login security: wrong passwords", "steps": [], "expected": ""}, "authcheck")[0]
    assert row["id"] == "AUTH-security-01" and row["ttype"] == "Security" and studio.testing_type(row) == "Security"
    assert caseinfo.sub_status(row, {"status": "failed", "summary": "crashed", "run": "r1"}, [])[:2] == ("Failed", "crashed")
    assert caseinfo.sub_status(row, {"status": "skipped", "summary": "not allowed", "run": "r1"}, [])[0] == "Skipped"
    assert caseinfo.sub_status(row, None, [])[0] == "Not run"
    one = {"id": "X", "item": "X", "scenario": "Cross-browser", "steps": [], "expected": ""}
    assert caseinfo.expand(one, "crossbrowser") == [one]                         # nothing to split


# ------------------------------------------------------------------ 2. the missing positive / negative / edge scenarios
def _flow(i, area, variant, title=None):
    return {"id": f"S{i}", "tc": f"TC-NOT-{i:03d}", "type": "flow", "title": title or f"Notes scenario {i}", "area": area, "variant": variant,
            "steps": [{"do": "goto", "value": f"/notes/{i}"}, {"do": "expect_text", "value": "Notes"}]}


def test_only_the_missing_kinds_are_asked_for_once_and_added(tmp_path, monkeypatch):
    cid = _project(tmp_path, [_flow(1, "Notes", "positive"), _flow(2, "Notes", "negative"), _flow(3, "Tags", "positive")], {"screens": [], "endpoints": []})
    monkeypatch.setattr(studio, "tabs_of", lambda c, d: [])
    gaps = {g["name"]: g["missing"] for g in studio.variant_gaps(cid)}
    assert gaps == {"Notes": ["edge"], "Tags": ["negative", "edge"]}
    asked = []

    def fake(prompt, system):
        asked.append(prompt)
        sc = lambda i, area, kind, title: {"id": f"S{i}", "title": title, "area": area, "kind": kind, "priority": "P2",
                                           "steps": [{"do": "goto", "value": f"/{area.lower()}/{kind}{i}"}, {"do": "expect_text", "value": title}]}
        return json.dumps({"summary": "", "scenarios": [sc(1, "Notes", "edge", "A very long note title"), sc(2, "Tags", "negative", "An empty tag is refused"),
                                                         sc(3, "Tags", "edge", "A tag with emoji"), sc(4, "Tags", "edge", "A second edge tag"),
                                                         sc(5, "Notes", "positive", "Not asked for"), sc(6, "Elsewhere", "negative", "Unknown feature")]})
    monkeypatch.setattr(brain, "IMPL", fake)
    monkeypatch.setattr(studio, "say", lambda *a, **k: None)
    ids = studio.build_variant_items(cid, lambda m: None)
    assert len(asked) == 1 and "Notes: write edge" in asked[0] and "Tags: write negative and edge" in asked[0] and "wrong password" in asked[0]
    suite = {i["id"]: i for i in studio.state(cid)["suite"]}
    assert ids == ["VAR-1", "VAR-2", "VAR-3"]
    assert [(suite[i]["area"], suite[i]["variant"]) for i in ids] == [("Notes", "edge"), ("Tags", "negative"), ("Tags", "edge")]
    assert len({suite[i]["tc"] for i in suite}) == len(suite)                    # no test case number is used twice
    assert studio.variant_gaps(cid) == [] and studio.build_variant_items(cid, lambda m: None) == [] and len(asked) == 1     # never asked twice


def test_a_kind_the_ai_could_not_write_is_not_asked_again_unless_the_tester_asks(tmp_path, monkeypatch):
    cid = _project(tmp_path, [_flow(1, "Notes", "positive")], {"screens": [], "endpoints": []})
    monkeypatch.setattr(studio, "tabs_of", lambda c, d: [])
    monkeypatch.setattr(brain, "IMPL", lambda p, s: '{"summary": "", "scenarios": []}')
    monkeypatch.setattr(studio, "say", lambda *a, **k: None)
    assert studio.build_variant_items(cid, lambda m: None) == []
    assert studio.variant_gaps(cid) == [] and studio.variant_gaps(cid, retry=True)[0]["missing"] == ["negative", "edge"]


# ------------------------------------------------------------------ 7. the review list
def test_the_manual_tab_has_a_review_list_and_needs_a_name_to_approve():
    js = (HERE.parent / "ui" / "manual.js").read_text(encoding="utf-8")
    assert "const toReview" in js and '"P0" || c.priority === "P1"' in js and "To review:" in js
    assert "needName()" in js and "Approve the cases shown" in js and "Why ${esc(c.priority)}" in js


# ------------------------------------------------------------------ the Actual Result of one API case is what the site answered to it
def test_an_api_case_shows_its_own_result_and_what_the_site_answered(tmp_path, monkeypatch):
    item = {"id": "API-shop", "type": "api", "title": "API checks: Shop", "area": "Shop", "cases": ["TC-SHO-001", "TC-SHO-002", "TC-SHO-003"], "n": 3}
    cid = _project(tmp_path, [item])
    cases = [{"id": "TC-SHO-001", "tab": "Shop", "title": "Answers", "check": "OPEN", "endpoint": "GET /api/items", "path": "/api/items", "steps": [], "expected": "200", "priority": "P1"},
             {"id": "TC-SHO-002", "tab": "Shop", "title": "Bad limit", "check": "BAD", "endpoint": "GET /api/items", "path": "/api/items", "steps": [], "expected": "4xx", "priority": "P2"},
             {"id": "TC-SHO-003", "tab": "Shop", "title": "Old", "check": "FAST", "endpoint": "GET /api/items", "path": "/api/items", "steps": [], "expected": "fast", "priority": "P2"}]
    monkeypatch.setattr(studio, "_api_cases", lambda c, it, memo=None: cases)
    cs = {"TC-SHO-001": {"status": "passed", "endpoint": "GET /api/items", "said": testgen.said({"status": "passed", "http": 200, "ms": 120, "detail": "", "body_keys": ["items"]})},
          "TC-SHO-002": {"status": "failed", "endpoint": "GET /api/items", "said": testgen.said({"status": "failed", "http": 500, "ms": 80, "detail": "HTTP 500 for limit=-1"})},
          "TC-SHO-003": {"status": "passed", "endpoint": "GET /api/items"}}                       # a run from before the answers were kept
    studio._save_run(cid, {"id": "r1", "no": 1, "kind": "full", "name": "Run 1", "state": "done", "started": 1000, "ended": 1100, "scope": "all",
                           "results": [{"item": "API-shop", "title": item["title"], "status": "failed", "summary": "2 passed, 1 failed, 0 skipped", "case_status": cs}]})
    studio.store.save_bugs(tmp_path, [{"id": "BUG-001", "item": "API-shop", "affected": ["API-shop"], "status": "open", "key": "api:bad_5xx:GET /api/items", "runs": ["r1"]}])
    rows = {r[0]: r for r in studio.case_table(cid)}
    assert rows["TC-SHO-001"][11] == "Passed" and rows["TC-SHO-001"][10] == "HTTP 200 in 120 ms; reply fields: items" and rows["TC-SHO-001"][14] == ""
    assert rows["TC-SHO-002"][11] == "Failed" and rows["TC-SHO-002"][10] == "HTTP 500 for limit=-1 (in 80 ms)" and rows["TC-SHO-002"][14] == "BUG-001"
    assert rows["TC-SHO-003"][11] == "Passed" and "next run does" in rows["TC-SHO-003"][10]
    old = {"status": "failed", "summary": "13 passed, 1 failed, 0 skipped", "at": 1000, "cases": {}}
    assert studio.case_result({"id": "TC-SHO-001"}, old, [])[0] == "Not known"            # an old run did not say which check failed: no case is called failed
    assert studio.case_result({"id": "TC-SHO-001"}, {**old, "status": "passed", "summary": "9 passed, 0 failed, 0 skipped"}, [])[0] == "Passed"
    assert "passed, 1 failed" not in " ".join(r[10] for r in rows.values())           # never the group's count
    assert "cases" not in studio.last_status(cid)["API-shop"]                          # the rest of Atlas gets the short form
