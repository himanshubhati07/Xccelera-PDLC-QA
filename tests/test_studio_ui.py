"""Tests for the QA Studio dashboard itself (its own server on a spare port, read-only).

Why: the dashboard is a single big HTML+JS file. A bad edit can leave it syntactically valid but broken at runtime
(e.g. a deleted function). These tests load it in a real browser and fail on any page error.
"""
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest
from playwright.sync_api import Page, expect

ROOT = Path(__file__).resolve().parent.parent
REQUIRED_FUNCTIONS = ["initApp", "loadProjects", "setActive", "showView", "projAction", "renderProjBar", "scope",
                      "loadTests", "loadHistory", "loadReports", "loadCoverage", "openReport", "explain", "whyBox",
                      "render", "poll", "updateBanner"]


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def studio_url():
    port = free_port()
    env = {**os.environ, "PORT": str(port), "HOST": "127.0.0.1", "PYTHONIOENCODING": "utf-8",
           "SEED_PROJECTS": "0", "LOW_MEMORY": "0"}
    proc = subprocess.Popen([sys.executable, str(ROOT / "studio" / "server.py")], cwd=ROOT, env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    url = f"http://127.0.0.1:{port}"
    for _ in range(60):
        try:
            urllib.request.urlopen(url + "/api/info", timeout=1)
            break
        except OSError:
            time.sleep(0.5)
    else:
        proc.kill()
        pytest.fail("QA Studio server did not start")
    yield url
    proc.terminate()
    try:
        proc.wait(timeout=10)      # let the port go before the next test module picks one
    except subprocess.TimeoutExpired:
        proc.kill()


@pytest.fixture
def studio(page: Page, studio_url):
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)[:200]))
    page.goto(studio_url)
    expect(page.locator("#pcnt")).to_be_visible()
    expect(page.locator(".pcard").first).to_be_visible()      # the first poll and the project load are done
    yield page, errors
    assert not errors, f"Dashboard JS errors: {errors}"


@pytest.mark.regression
def test_dashboard_loads_without_javascript_errors(studio):
    page, errors = studio
    expect(page.locator("#view-projects h2")).to_contain_text("Select a project")        # start screen
    page.locator(".pcard h3").first.click()                                                # open a project -> its Overview
    expect(page.locator("#view-overview")).to_be_visible()
    expect(page.locator("#projstrip")).to_contain_text("Xccelera AI PDLC Suite")
    page.locator(".nav", has_text="Test runs").click()
    expect(page.get_by_role("button", name="Run tests")).to_be_visible()
    expect(page.locator("#projbar")).to_contain_text("Xccelera AI PDLC Suite")
    assert not errors, f"uncaught JS errors on the page: {errors}"


@pytest.mark.regression
def test_dashboard_defines_every_function_it_needs(studio):
    page, _ = studio
    missing = page.evaluate("(names) => names.filter(n => typeof window[n] !== 'function')", REQUIRED_FUNCTIONS)
    assert not missing, f"Dashboard is missing functions: {missing}"


@pytest.mark.regression
@pytest.mark.parametrize("view,marker", [("Projects", "#view-projects"), ("Bug reports", "#view-reports"),
                                         ("Test runs", "#view-run")])
def test_sidebar_views_switch(studio, view, marker):
    page, _ = studio
    page.locator(".nav", has_text=view).click()
    expect(page.locator(marker)).to_be_visible()


@pytest.mark.regression
def test_project_card_click_opens_the_project(studio):
    page, _ = studio
    page.locator(".nav", has_text="All projects").click()
    page.locator(".pcard h3").first.click()                       # click the card itself, not a button
    expect(page.locator("#view-overview")).to_be_visible()        # a project opens on its Overview
    expect(page.locator("#view-projects")).to_be_hidden()
    expect(page.locator("#projstrip")).to_be_visible()


@pytest.mark.regression
def test_result_tabs_switch(studio):
    page, _ = studio
    page.locator(".nav", has_text="Test runs").click()
    for tab, pane in [("History", "#pane-history"), ("Controls covered", "#pane-coverage"),
                      ("Live console", "#pane-log"), ("Results", "#pane-results")]:
        page.get_by_role("button", name=tab, exact=True).click()
        expect(page.locator(pane)).to_be_visible()


# ---- the plain-language explanations: every known error pattern must be explained, not fall back to "see below"
SAMPLES = [
    ("AssertionError: Fields without an accessible label: ['email:email']", "no label"),
    ("AssertionError: 2 field(s) without a label: ['input:range:?']", "no label"),
    ("AssertionError: 1 control(s) without a name for screen readers: ['button']", "no name for screen readers"),
    ("AssertionError: page has no visible <h1>", "main heading"),
    ("AssertionError: failed requests: ['FAILED .../icons/microsoftteams.svg']", "did not load"),
    ("AssertionError: 3 image(s) without alt: ['a.png']", "no alt text"),
    ("AssertionError: <html> has no lang attribute", "page setting is missing"),
    ("AssertionError: JavaScript errors on /: ['x']", "javascript error"),
    ("AssertionError: Broken links: /x -> 404", "http error"),
    ("AssertionError: Page is 120px wider than a 375px phone screen", "sideways scrolling"),
    ("Locator expected to be visible\nError: element(s) not found", "not found"),
    ("AssertionError: Page title expected to be 'x'", "page title is different"),
    ("Error: strict mode violation: get_by_role(...) resolved to 2 elements", "more than one element"),
    ("AssertionError: A click tried to change data (add that control to the UNSAFE list): ['POST /api/x']", "tried to change data"),
    ("AssertionError: home: found only 2 controls (expected at least 5) - did the page finish loading?", "fewer controls"),
]


@pytest.mark.regression
@pytest.mark.parametrize("error,expected", SAMPLES, ids=[s[1] + str(i) for i, s in enumerate(SAMPLES)])
def test_failure_reasons_are_explained_in_plain_language(studio, error, expected):
    page, _ = studio
    x = page.evaluate("(e) => explain(e)", error)
    assert expected.lower() in (x["why"] + x["simple"]).lower(), x
    assert x["fix"], "every explanation must say what to do"
    assert x["simple"], "every known error needs an 'in simple words' sentence for non-technical readers"
    assert x["impact"], "every known error needs a 'why it matters' sentence"


@pytest.mark.regression
def test_unknown_error_falls_back_gracefully(studio):
    page, _ = studio
    x = page.evaluate("(e) => explain(e)", "SomeNewError: nothing we know about")
    assert x["fix"]
    html = page.evaluate("(e) => whyBox(e)", "SomeNewError: nothing we know about")
    assert "Technical error" in html


@pytest.mark.regression
def test_fail_card_names_the_place_in_the_product(studio):
    page, _ = studio
    pb = page.evaluate("(e) => whyBox(e)", "AssertionError: bugfix: step 'reproduce' uses skill 'reproduce' which does not exist")
    for needle in ("Where in the product", "bugfix", "reproduce", "Missing skill"):
        assert needle in pb, f"playbook failure card lacks {needle!r}"
    api = page.evaluate("(e) => whyBox(e)", "AssertionError: GET /audit?limit=-1 returned HTTP 500 (expected 422): Internal Server Error")
    assert "/audit?limit=-1" in api and "HTTP 500" in api, "API failure card must name the call and the answer"
    assert "broken link" not in api.lower() and "does not exist" not in api, "an API error must not use the broken-link wording"
    assert "crashed" in api, "a 5xx answer must say the server crashed"
    plain = page.evaluate("(e) => whyBox(e)", "AssertionError: the heading is missing")
    assert "Where in the product" not in plain, "no place is shown when none can be read from the error"


@pytest.mark.regression
def test_fail_card_gives_steps_to_reproduce_on_the_real_site(studio):
    page, _ = studio
    site = "https://studio.example.test"
    pb = page.evaluate("(a) => reproSteps(a[0], null, a[1], 'en')", ["AssertionError: bugfix: step 'reproduce' uses skill 'reproduce' which does not exist", site])
    text = " ".join(pb)
    for needle in (site, "Playbooks", "bugfix", "Skills", "reproduce", "Expected"):
        assert needle in text, f"playbook steps lack {needle!r}: {pb}"
    api = page.evaluate("(a) => reproSteps(a[0], null, a[1], 'en')", ["AssertionError: GET /audit?limit=-1 returned HTTP 500 (expected 422): x", site])
    text = " ".join(api)
    assert f"{site}/api/v1/audit?limit=-1" in text and "HTTP 422" in text and "HTTP 500" in text, api
    assert "YOUR_TOKEN" in text and "eyJ" not in text, "the example must use a placeholder, never a real token"
    assert page.evaluate("(a) => reproSteps(a[0], null, a[1], 'en')", ["AssertionError: something vague", site]) == [], "no invented steps"


@pytest.mark.regression
def test_the_bug_report_text_has_the_jira_sections_and_no_secret(studio):
    page, _ = studio
    c = {"id": "TC-STU-PLB-004", "priority": "P1", "type": "Functional", "suite": "Studio API", "title": "Playbook steps use real skills",
         "expected": "Every step uses an existing skill.", "steps": ["Call GET /skills", "Open every playbook"], "file": "suites/studio-demo/test_studio_api.py"}
    f = {"id": "suites/studio-demo/test_studio_api.py::test_x", "code": {"frames": [{"file": "suites/studio-demo/test_studio_api.py", "line": 353, "func": "test_x", "code": "assert not problems"}]}}
    err = "AssertionError: bugfix: step 'reproduce' uses skill 'reproduce' which does not exist"
    text = page.evaluate("(a) => jiraTxt(a[0], a[1], a[2])", [err, f, c])
    for head in ("Summary: ", "Type: Bug", "Priority: High (P1)", "Component: Studio API", "Environment: ", "Labels: ", "Steps to Reproduce",
                 "Expected Result", "Actual Result", "Where in the product", "Evidence", "Technical details"):
        assert head in text, f"bug report lacks {head!r}:\n{text}"
    assert "1. " in text and "Playbooks" in text, "numbered steps are missing"
    assert "eyJ" not in text and "Bearer ey" not in text, "a bug report must never carry a token"
    soft = page.evaluate("(a) => jiraTxt(a[0], null, null)", ["TimeoutError: Locator.click: Timeout 5000ms exceeded."])
    assert "Type: Task (fix the test)" in soft or "Type: Bug" in soft, "every report states its type"


@pytest.mark.regression
def test_every_fail_card_has_a_how_to_reproduce_button(studio):
    page, _ = studio
    errors = ["AssertionError: bugfix: step 'reproduce' uses skill 'reproduce' which does not exist",
              "AssertionError: GET /audit?limit=-1 returned HTTP 500 (expected 422): x",
              "SomeNewError: nothing we know about"]
    for e in errors:
        html = page.evaluate("(e) => whyBox(e)", e)
        assert 'data-repro="' in html, f"no reproduce button on the card for: {e}"
    page.evaluate("(e) => { const d = document.createElement('div'); d.id = 'cardhost'; d.innerHTML = whyBox(e); document.body.appendChild(d) }", errors[0])
    page.evaluate("setReproLang('en')")
    page.locator("#cardhost [data-repro]").click()
    box = page.locator("#rpm")
    expect(box).to_be_visible()
    for needle in ("Steps to Reproduce", "Actual Result", "Where in the product", "Playbooks", "bugfix", "Skills", "Priority", "Environment", "Labels"):
        expect(box).to_contain_text(needle)
    page.keyboard.press("Escape")
    expect(box).to_be_hidden()
    page.evaluate("(e) => { document.querySelector('#cardhost').innerHTML = whyBox(e) }", errors[2])
    page.locator("#cardhost [data-repro]").click()
    expect(box).to_contain_text("No steps could be built")
    expect(box).to_contain_text("Actual Result")
    page.locator("#rpclose").click()
    expect(box).to_be_hidden()
    page.evaluate("setReproLang('hi')")


@pytest.mark.regression
def test_how_to_reproduce_can_be_read_in_hinglish_and_the_copy_stays_english(studio):
    page, _ = studio
    err = "AssertionError: bugfix: step 'reproduce' uses skill 'reproduce' which does not exist"
    hi = " ".join(page.evaluate("(e) => reproSteps(e, null, 'https://studio.example.test', 'hi')", err))
    for needle in ("kholo", "karo", "Playbooks", "Skills", "bugfix", "reproduce", "Expected", "Found"):
        assert needle in hi, f"Hinglish steps lack {needle!r}: {hi}"
    en = " ".join(page.evaluate("(e) => reproSteps(e, null, 'https://studio.example.test', 'en')", err))
    assert "kholo" not in en and "Open https://studio.example.test" in en
    page.evaluate("setReproLang('hi')")
    page.evaluate("(e) => { const d = document.createElement('div'); d.id = 'hihost'; d.innerHTML = whyBox(e); document.body.appendChild(d) }", err)
    page.locator("#hihost [data-repro]").click()
    box = page.locator("#rpm")
    expect(box).to_contain_text("kaise dohraye")
    copy = box.locator("[data-copyfail]").get_attribute("data-copyfail")
    assert "Steps to Reproduce" in copy and "kholo" not in copy and "karo" not in copy, "the copied report must stay in English"
    page.locator("[data-rlang='en']").click()
    expect(box).not_to_contain_text("kaise dohraye")
    page.locator("#rpclose").click()
    page.evaluate("setReproLang('hi')")


def _post(url, path, headers=None):
    req = urllib.request.Request(url + path, data=b"{}", method="POST", headers=headers or {})
    try:
        return urllib.request.urlopen(req, timeout=10).status
    except urllib.error.HTTPError as e:
        return e.code


def test_a_post_from_another_website_is_blocked(studio_url):
    """The dashboard has no login. A page open in the same browser must not be able to start runs or delete data."""
    status = _post(studio_url, "/api/manual-cases/result", {"Origin": "http://evil.example"})
    assert status == 403, f"A cross-site POST was not blocked (HTTP {status})"


def test_a_post_with_a_foreign_host_name_is_blocked(studio_url):
    """DNS rebinding: the server is on 127.0.0.1, so any other Host name is not the dashboard."""
    status = _post(studio_url, "/api/manual-cases/result", {"Host": "evil.example"})
    assert status == 403, f"A POST with a foreign Host header was not blocked (HTTP {status})"


def test_the_dashboard_can_still_post_to_itself(studio_url):
    """Same-origin and script calls (no Origin header) still work; bad input is a clean 4xx, never a 403 or 500."""
    for headers in ({}, {"Origin": studio_url}):
        status = _post(studio_url, "/api/manual-cases/result", headers)
        assert 400 <= status < 500 and status != 403, f"Expected a clean validation error, got HTTP {status} with {headers}"


@pytest.mark.regression
def test_the_how_to_reproduce_popup_text_is_hinglish_end_to_end(studio):
    page, _ = studio
    fn = "test_each_phase_is_approved_by_the_role_named_in_the_pdf"
    err = "AssertionError: PDF says Impact analysis is approved by architect + tech lead; platform has product_owner"
    hi = page.evaluate("""async ([fn, err]) => {
        const c = await (await fetch('/api/test-case?project=studio-demo&fn=' + fn)).json();
        const h = bugReport(err, null, c, 'hi'), e = bugReport(err, null, c, 'en');
        return {chi: !!c.hi, hTitle: h.title, hActual: h.actual, hExpected: h.expected, hOwn: h.own, eTitle: e.title, eExpected: e.expected, eOwn: e.own};
    }""", [fn, err])
    assert hi["chi"], "the server must send the Hinglish text of the test case"
    assert "jaisa nahi" in hi["hTitle"] and "jaisa nahi" in hi["hActual"], hi
    assert "karna hoga" in hi["hExpected"] and hi["hOwn"] and "dhundo" in " ".join(hi["hOwn"]), hi
    assert "is not the same" in hi["eTitle"] or "does not match" in hi["eTitle"] or "PDF" in hi["eTitle"]
    assert "jaisa nahi" not in hi["eTitle"] and "karna hoga" not in hi["eExpected"], "English must stay English"
    assert "Same roles" in hi["eExpected"] and "dhundo" not in " ".join(hi["eOwn"])

