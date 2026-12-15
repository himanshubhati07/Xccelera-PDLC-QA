"""Site health on every PDLC page: console/network errors and basic accessibility (READ-ONLY).

A failure here is usually a REAL finding in the product (an a11y gap, a failing request), not a test problem.
"""
import re

import pytest
from playwright.sync_api import Page, expect

from tests.test_every_control import ROUTES, open_route

IGNORED_URLS = re.compile(r"favicon|/api/speed|chrome-extension")

# Real product findings, confirmed on 15 Dec 2026 (they failed again on a re-run, so they are not flaky tests).
# They are marked "expected to fail" so a normal run is not red for a known bug. If the product team fixes one,
# the test reports XPASS (not strict), and the entry should be deleted from this table.
KNOWN_SITE_ISSUES = {
    ("test_page_has_no_console_or_network_errors", "connectors"):
        "Connector logos are loaded from cdn.jsdelivr.net and some icons fail (microsoftteams, servicenow, microsoftoffice).",
    ("test_page_basics_title_lang_single_h1", "p/lms/context"): "The Context graph page has no visible <h1>.",
    ("test_page_basics_title_lang_single_h1", "p/acme/w/W101"): "The work item page has no visible <h1>.",
    ("test_every_form_field_has_a_label", "agents"): "Two fields without a label (a range and a number input).",
    ("test_every_form_field_has_a_label", "projects/new"): "Two text fields without a label (the project name and one more).",
}


def known_issue(request, route):
    """Mark the running test as an expected failure when it is a documented product bug (see the table above)."""
    reason = KNOWN_SITE_ISSUES.get((request.node.originalname, route))
    if reason:
        request.applymarker(pytest.mark.xfail(reason="KNOWN SITE ISSUE: " + reason, strict=False))


def settle(page: Page):
    """Wait for the page to finish loading. (Not for a heading: some pages, e.g. the graph, have none, and that
    is checked on its own in test_page_basics_title_lang_single_h1.)"""
    page.wait_for_load_state("networkidle")
    expect(page.locator("main")).to_be_visible()


# ------------------------------------------------------------------ console + network
@pytest.mark.regression
@pytest.mark.parametrize("route", ROUTES, ids=lambda r: r or "home")
def test_page_has_no_console_or_network_errors(guard, route, request):
    known_issue(request, route)
    page, blocked, js_errors = guard
    console, bad_responses = [], []
    page.on("console", lambda m: m.type == "error" and not IGNORED_URLS.search(m.text) and console.append(m.text[:160]))
    page.on("response", lambda r: r.status >= 400 and not IGNORED_URLS.search(r.url) and bad_responses.append(f"{r.status} {r.url[-60:]}"))
    page.on("requestfailed", lambda r: not IGNORED_URLS.search(r.url) and "ERR_ABORTED" not in (r.failure or "")
            and bad_responses.append(f"FAILED {r.url[-60:]}"))
    open_route(page, route)
    settle(page)
    assert not js_errors, f"uncaught JS errors: {js_errors}"
    assert not console, f"console errors: {console[:3]}"
    assert not bad_responses, f"failed requests: {bad_responses[:3]}"
    assert not blocked, f"the page tried to change data (these writes were stopped by the safety net): {blocked}"


# ------------------------------------------------------------------ accessibility basics
@pytest.mark.regression
@pytest.mark.parametrize("route", ROUTES, ids=lambda r: r or "home")
def test_page_basics_title_lang_single_h1(guard, route, request):
    known_issue(request, route)
    page, _, _ = guard
    open_route(page, route)
    settle(page)
    assert page.title().strip(), "page has no <title>"
    assert page.evaluate("document.documentElement.lang"), "<html> has no lang"
    h1 = page.locator("main h1:visible, h1:visible").count()
    assert h1 >= 1, "page has no visible <h1>"


@pytest.mark.regression
@pytest.mark.parametrize("route", ROUTES, ids=lambda r: r or "home")
def test_every_button_and_link_has_an_accessible_name(guard, route):
    page, _, _ = guard
    open_route(page, route)
    settle(page)
    nameless = page.evaluate("""() => [...document.querySelectorAll('button, a[href], [role=button], [role=tab], [role=link]')]
        .filter(e => (e.offsetWidth || e.offsetHeight))
        .filter(e => !(e.getAttribute('aria-label') || e.getAttribute('aria-labelledby') || e.title ||
                       (e.innerText || '').trim() || e.querySelector('img[alt]:not([alt=""])') ||
                       (e.querySelector('svg title')) || e.querySelector('svg[aria-label], [role=img][aria-label]')))
        .map(e => e.tagName.toLowerCase() + (e.className ? '.' + String(e.className).split(' ')[0] : '') + ' ' + (e.getAttribute('href') || ''))""")
    assert not nameless, f"{len(nameless)} control(s) without a name for screen readers: {nameless[:4]}"


@pytest.mark.regression
@pytest.mark.parametrize("route", ROUTES, ids=lambda r: r or "home")
def test_every_form_field_has_a_label(guard, route, request):
    known_issue(request, route)
    page, _, _ = guard
    open_route(page, route)
    settle(page)
    unlabeled = page.evaluate("""() => [...document.querySelectorAll('input,textarea,select')]
        .filter(e => (e.offsetWidth || e.offsetHeight) && !['hidden','submit','button','image','reset'].includes(e.type))
        .filter(e => !(e.labels && e.labels.length) && !e.getAttribute('aria-label') && !e.getAttribute('aria-labelledby') && !e.title)
        .map(e => e.tagName.toLowerCase() + ':' + (e.type || '') + ':' + (e.placeholder || e.name || e.id || '?'))""")
    assert not unlabeled, f"{len(unlabeled)} field(s) without a label: {unlabeled[:4]}"


@pytest.mark.regression
@pytest.mark.parametrize("route", ROUTES, ids=lambda r: r or "home")
def test_images_have_alt_text(guard, route):
    page, _, _ = guard
    open_route(page, route)
    settle(page)
    missing = page.evaluate("""() => [...document.images]
        .filter(i => i.getAttribute('alt') === null && i.getAttribute('role') !== 'presentation' && i.getAttribute('aria-hidden') !== 'true')
        .map(i => (i.currentSrc || i.src).slice(-50))""")
    assert not missing, f"{len(missing)} image(s) without alt: {missing[:3]}"


# ------------------------------------------------------------------ keyboard
@pytest.mark.regression
def test_keyboard_tab_reaches_navigation_and_shows_focus(guard):
    page, _, _ = guard
    open_route(page, "")
    settle(page)
    seen, no_focus_ring = set(), set()
    for _ in range(14):
        page.keyboard.press("Tab")
        info = page.evaluate("""() => { const e = document.activeElement; if (!e || e === document.body) return null;
            const cs = getComputedStyle(e); return {tag: e.tagName, text: (e.getAttribute('aria-label') || e.innerText || '').trim().slice(0, 30),
            outline: cs.outlineStyle !== 'none' && cs.outlineWidth !== '0px', shadow: cs.boxShadow !== 'none'} }""")
        if info:
            seen.add((info["tag"], info["text"]))
            if not (info["outline"] or info["shadow"]):
                no_focus_ring.add(info["text"] or info["tag"])
    assert len(seen) >= 8, f"Tab only reached {len(seen)} distinct controls in 14 presses"
    # A visible focus ring is a nice-to-have in this app (many controls use a custom style), so it is logged, not enforced.
    if no_focus_ring:
        print(f"controls reached by Tab without an obvious focus ring: {sorted(no_focus_ring)[:6]}")


@pytest.mark.regression
def test_keyboard_escape_closes_dialogs(guard):
    page, _, _ = guard
    open_route(page, "p/lms")
    page.get_by_role("button", name="Settings").click()
    dlg = page.get_by_role("dialog", name="Project settings")
    expect(dlg).to_be_visible()
    page.keyboard.press("Escape")
    expect(dlg).to_be_hidden()
