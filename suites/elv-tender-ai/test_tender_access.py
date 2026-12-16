"""ELV Tender AI - access checks that need NO login: sign-in page, sign-up and forgot-password forms, redirects, 401 on every API read.

Every test has a case ID in catalog.py (objective, steps, expected result). Source: "ELV Tender AI Documentation", sections 3, 9 and 11.2.
"""
import re

import pytest
from playwright.sync_api import Page, expect

from tender_helpers import ADMIN_EMAIL, BASE, READ_APIS, SCREENS, SIGN_IN, Session, anonymous


def open_login(page: Page):
    page.goto(BASE + "/login", wait_until="domcontentloaded", timeout=60000)
    expect(page.locator('input[type="password"]')).to_be_visible(timeout=30000)


@pytest.mark.smoke
@pytest.mark.p1
@pytest.mark.ui
def test_login_page_has_email_password_and_sign_in_button(page: Page):
    open_login(page)
    expect(page.get_by_role("heading", name="Sign in")).to_be_visible()
    expect(page.locator('input[type="email"]')).to_be_visible()
    expect(page.locator('input[type="password"]')).to_be_visible()
    expect(page.get_by_role("button", name=SIGN_IN)).to_be_visible()


@pytest.mark.p1
@pytest.mark.ui
def test_wrong_password_shows_an_error_and_stays_on_login(page: Page):
    open_login(page)
    page.locator('input[type="email"]').fill("qa.invalid.user@example.invalid")
    page.locator('input[type="password"]').fill("Wrong-Password-123")
    page.get_by_role("button", name=SIGN_IN).click()
    expect(page.get_by_text("Email or password is not correct.")).to_be_visible(timeout=15000)
    assert "/login" in page.url
    assert not [c for c in page.context.cookies() if "session" in c["name"].lower() or "token" in c["name"].lower()], "no session may start"


@pytest.mark.p2
@pytest.mark.regression
def test_login_error_does_not_reveal_whether_the_email_exists():
    if not ADMIN_EMAIL:
        pytest.skip("TENDER_ADMIN_EMAIL is not set in .env: a real e-mail is needed to compare with an unknown one")
    real = Session(ADMIN_EMAIL, "Wrong-Password-123").login
    unknown = Session("qa.invalid.user@example.invalid", "Wrong-Password-123").login
    assert real[0] == unknown[0] == 401, (real, unknown)
    assert real[1] == unknown[1], "the error text must be identical for a real and an unknown e-mail"


@pytest.mark.p1
@pytest.mark.security
@pytest.mark.parametrize("name,path,who", SCREENS, ids=[s[1] for s in SCREENS])
def test_every_screen_sends_a_visitor_to_the_login_page(page: Page, name, path, who):
    page.goto(BASE + path, wait_until="domcontentloaded", timeout=60000)
    page.wait_for_url(re.compile(r"/login"), timeout=20000)
    expect(page.locator('input[type="password"]')).to_be_visible()


@pytest.mark.p1
@pytest.mark.security
@pytest.mark.parametrize("path", READ_APIS, ids=[re.sub(r"\W+", "_", p.split("?")[0]).strip("_") for p in READ_APIS])
def test_every_api_read_needs_a_login(path):
    status, body = anonymous(path)
    assert status == 401, f"GET {path} returned HTTP {status} (expected 401) without a login: {str(body)[:120]}"
    assert isinstance(body, dict) and body.get("detail") == "Sign in to continue.", body


@pytest.mark.p2
@pytest.mark.ui
def test_forgot_password_form_asks_only_for_an_email(page: Page):
    open_login(page)
    page.get_by_role("button", name="Forgot password?").click()
    expect(page.get_by_role("heading", name="Forgot your password?")).to_be_visible()
    expect(page.locator('input[type="email"]')).to_be_visible()
    expect(page.get_by_role("button", name="Send reset link")).to_be_visible()
    assert page.locator('input[type="password"]').count() == 0, "a password box must not be asked for here"
    page.get_by_role("button", name="Back to sign in").click()
    expect(page.get_by_role("heading", name="Sign in")).to_be_visible()


@pytest.mark.p1
@pytest.mark.ui
def test_sign_up_form_states_the_password_rule(page: Page):
    open_login(page)
    page.get_by_role("button", name="No account? Sign up").click()
    expect(page.get_by_role("heading", name="Create an account")).to_be_visible()
    expect(page.get_by_text("At least 10 characters, with a letter and a number or symbol")).to_be_visible()
    assert page.locator('input[type="password"]').count() == 2, "password and confirm password"
    expect(page.get_by_role("button", name="Sign up")).to_be_visible()
    page.get_by_role("button", name="Back to sign in").click()
    expect(page.get_by_role("heading", name="Sign in")).to_be_visible()


@pytest.mark.p1
@pytest.mark.security
def test_password_box_hides_what_is_typed(page: Page):
    open_login(page)
    assert page.locator('input[type="password"]').get_attribute("type") == "password"
    assert (page.locator('input[type="password"]').get_attribute("autocomplete") or "") == "current-password"


@pytest.mark.p2
@pytest.mark.regression
def test_login_page_has_title_heading_language_and_viewport(page: Page):
    open_login(page)
    assert "ELV Tender AI" in page.title()
    assert page.locator("h1, h2").count() >= 1
    assert page.locator("html").get_attribute("lang") == "en"
    assert page.locator('meta[name="viewport"]').count() == 1


@pytest.mark.p2
@pytest.mark.regression
def test_login_page_has_no_javascript_errors(page: Page):
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    open_login(page)
    page.wait_for_timeout(1500)
    assert not errors, errors


@pytest.mark.p2
@pytest.mark.ui
def test_login_page_does_not_scroll_sideways_on_a_phone(page: Page):
    page.set_viewport_size({"width": 375, "height": 740})
    open_login(page)
    wide = page.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
    assert wide <= 1, f"the page is {wide}px wider than a 375px phone screen"


@pytest.mark.p3
@pytest.mark.regression
def test_brand_logo_is_served_from_the_brand_folder(page: Page):
    open_login(page)
    srcs = page.eval_on_selector_all("img", "els => els.map(e => e.getAttribute('src') || '')")
    brand = [s for s in srcs if "/brand/" in s]
    assert brand, f"no logo from /brand/ on the login page: {srcs}"
    for s in brand:
        status, _ = Session().call("GET", s if s.startswith("/") else "/" + s.split(BASE)[-1].lstrip("/"))
        assert status == 200, f"{s} answered HTTP {status}"
