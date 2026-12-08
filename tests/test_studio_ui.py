"""Tests for the QA Studio dashboard itself (its own server on a spare port, read-only).

Why: the dashboard is a single big HTML+JS file. A bad edit can leave it syntactically valid but broken at runtime
(e.g. a deleted function). These tests load it in a real browser and fail on any page error.
"""
import os
import re
import socket
import subprocess
import sys
import time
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


@pytest.fixture
def studio(page: Page, studio_url):
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)[:200]))
    page.goto(studio_url)
    expect(page.locator("#pcnt")).to_be_visible()
    page.wait_for_timeout(1500)          # first poll + project load
    yield page, errors
    assert not errors, f"Dashboard JS errors: {errors}"


@pytest.mark.regression
def test_dashboard_loads_without_javascript_errors(studio):
    page, errors = studio
    expect(page.get_by_role("button", name="Run tests")).to_be_visible()
    expect(page.locator("#projbar")).to_contain_text("Xccelera AI PDLC Suite")
    assert not errors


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
    page.locator(".nav", has_text="Projects").click()
    page.locator(".pcard h3").first.click()                       # click the card itself, not a button
    expect(page.locator("#view-run")).to_be_visible()
    expect(page.locator("#view-projects")).to_be_hidden()
    expect(page.locator("#projbar")).to_be_visible()


@pytest.mark.regression
def test_result_tabs_switch(studio):
    page, _ = studio
    for tab, pane in [("History", "#pane-history"), ("Controls covered", "#pane-coverage"),
                      ("Live console", "#pane-log"), ("Results", "#pane-results")]:
        page.get_by_role("button", name=tab, exact=True).click()
        expect(page.locator(pane)).to_be_visible()


# ---- the plain-language explanations: every known error pattern must be explained, not fall back to "see below"
SAMPLES = [
    ("AssertionError: Fields without an accessible label: ['email:email']", "Form field"),
    ("AssertionError: 2 field(s) without a label: ['input:range:?']", "Form field"),
    ("AssertionError: 1 control(s) without a name for screen readers: ['button']", "naam nahi"),
    ("AssertionError: page has no visible <h1>", "heading"),
    ("AssertionError: failed requests: ['FAILED .../icons/microsoftteams.svg']", "load nahi hui"),
    ("AssertionError: 3 image(s) without alt: ['a.png']", "alt text"),
    ("AssertionError: <html> has no lang attribute", "basic setting"),
    ("AssertionError: JavaScript errors on /: ['x']", "atak gaya"),
    ("AssertionError: Broken links: /x -> 404", "link"),
    ("AssertionError: Page is 120px wider than a 375px phone screen", "Phone"),
    ("Locator expected to be visible\nError: element(s) not found", "mili hi nahi"),
    ("AssertionError: Page title expected to be 'x'", "title"),
    ("Error: strict mode violation: get_by_role(...) resolved to 2 elements", "confuse"),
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
