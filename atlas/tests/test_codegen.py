import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import codegen  # noqa: E402

FLOW = {"id": "S9", "tc": "TC-LOG-001", "type": "flow", "title": "Create tender", "promise": "a tender can be made", "writes": True,
        "steps": [{"do": "goto", "value": "/portfolio"}, {"do": "click", "target": "New tender"},
                  {"do": "fill", "target": "Name", "value": "ATLAS-TEST {{suffix}}"}, {"do": "fill", "target": "Password", "value": "{{secret:Admin password}}"},
                  {"do": "upload", "target": "Drawing", "file": "dxf"}, {"do": "press", "value": "Enter"}, {"do": "wait", "value": "2"},
                  {"do": "expect_text", "value": "ATLAS-TEST"}, {"do": "expect_url", "value": "/tender/"}, {"do": "expect_visible", "target": "Stages"}]}


def _compiles(code):
    compile(codegen.helpers("https://x.example", {"suffix": "1"}) + "\n\n" + code, "generated.py", "exec")


def test_every_step_kind_becomes_valid_python():
    code, note = codegen.item_code(FLOW)
    _compiles(code)
    assert "TEST_DATA.get('suffix'" in code and "secret('Admin password')" in code
    assert "set_input_files" in code and "to_have_url" in code and "wait_for_timeout(2000)" in code
    assert "Admin@" not in code


def test_api_cases_use_the_right_client_and_expectation():
    rows = [{"id": "TC-DAS-001", "scenario": "Refuses a visitor who is not signed in: GET /api/dashboards", "preconditions": "Not signed in", "expected": "refused", "steps": []},
            {"id": "TC-DAS-002", "scenario": "Lists dashboards: GET /api/dashboards", "preconditions": "Signed in", "expected": "ok", "steps": []},
            {"id": "TC-DAS-003", "scenario": "Creates one: POST /api/dashboards", "preconditions": "Signed in", "expected": "created", "steps": []}]
    code, _ = codegen.item_code({"type": "api", "id": "API-d"}, rows)
    _compiles(code)
    assert "anon.get('/api/dashboards')" in code and "(401, 403)" in code and "api.get(" in code and "TODO" in code


def test_page_checks_and_ai_checks_compile_and_ai_is_honest():
    for t in ("pagecheck", "sitecheck", "crossbrowser", "visual", "agent", "workflow"):
        code, note = codegen.item_code({"type": t, "id": "X-1", "title": "T", "promise": "p"}, None, ["/", "/a"])
        _compiles(code)
    assert "no fixed script" in code and "AI-driven" in note


def test_cases_are_tagged_positive_negative_or_edge():
    import studio
    assert studio.variant_of("Refuses a visitor who is not signed in") == "negative"
    assert studio.variant_of("Name with 300 characters and special chars") == "edge"
    assert studio.variant_of("Home opens") == "positive"
    assert studio.variant_of("anything", "Negative") == "negative"


def test_a_problem_card_says_in_plain_words_what_happened_and_what_should_have():
    import explain
    out = "\n".join(explain.plain_lines(explain.explain({"check": "AUTH", "http": 200, "path": "/api/dashboards", "tab": "Dashboard"})))
    for label in ("What I did:", "What happened:", "What should happen:", "What it means:", "Who looks at it:"):
        assert label in out
    assert "WITHOUT signing in" in out and "security" in out


def test_login_page_calls_are_not_reported_as_bugs():
    import testgen
    ep = lambda path, st: {"method": "GET", "path": path, "key": "GET " + path, "sample_path": path, "statuses": st, "params": [], "shape": None}
    tabs = [{"name": "Home", "features": [{"name": "Login", "endpoints": [ep("/api/auth/demo-users", [404]), ep("/api/auth/me", [401]), ep("/api/auth/sso/config", [200]), ep("/api/items", [200])]}]}]
    cases = testgen.make_cases(tabs)
    by = {}
    for c in cases:
        by.setdefault(c["endpoint"], []).append(c)
    assert all(c.get("skip") for c in by["GET /api/auth/demo-users"]) and all(c.get("skip") for c in by["GET /api/auth/me"])
    assert "AUTH" not in [c["check"] for c in by["GET /api/auth/sso/config"]]
    assert "AUTH" in [c["check"] for c in by["GET /api/items"]]


def test_an_open_api_report_never_says_sign_in_and_a_doubtful_failure_is_no_bug(monkeypatch):
    import brain
    import explain
    import studio
    c = explain.explain({"check": "AUTH", "http": 200, "path": "/api/x", "snippet": '{"names":["Ann"]}'})
    assert "do not sign in" in c["copy"] and "severity" not in c
    assert explain.explain({"check": "AUTH", "http": 200, "path": "/api/n", "snippet": '{"count": 3}'})["severity"] == "Medium"
    res = {"steps": [{"n": 1, "do": "expect_text", "value": "Sale", "status": "failed", "detail": "did not appear"}], "api_errors": []}
    monkeypatch.setattr(brain, "available", lambda: True)
    for second, want in (({"certain_bug": True}, "product_bug"), ({"certain_bug": "false"}, "unclear"), ({}, "unclear")):
        answers = iter([{"verdict": "product_bug", "plain": "Broken."}, second])
        monkeypatch.setattr(brain, "ask_json", lambda *a, **k: next(answers))
        assert studio._diagnose("x", {"title": "T"}, res)["verdict"] == want
    res["steps"][0]["detail"] = "Locator.click: Timeout 6000ms exceeded."
    monkeypatch.setattr(brain, "ask_json", lambda *a, **k: {"verdict": "product_bug", "plain": "Broken.", "certain_bug": True})
    assert studio._diagnose("x", {"title": "T"}, res)["verdict"] == "unclear", "our own time-out is no proof"
