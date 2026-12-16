"""Xccelera Studio - browser checks (read-only): login, redirects, home page, navigation, sign-up pages from the demo PDF."""
import re

import pytest
from playwright.sync_api import Page, expect

from studio_helpers import BASE, EMAIL, LOGIN_BUTTON, LOGIN_URL, PASSWORD, need_credentials


def sign_in(page: Page, email=EMAIL, password=PASSWORD):
    page.goto(LOGIN_URL, wait_until="networkidle")
    page.locator('input[type="email"]').fill(email)
    page.locator('input[type="password"]').fill(password)
    page.get_by_role("button", name=LOGIN_BUTTON).click()


def open_new_work(page: Page):
    """After login the home page is the Organisation page; the requirement box now lives on the "New work" page."""
    page.get_by_role("link", name="New work").first.click()
    expect(page).to_have_url(re.compile(r"/new$"), timeout=20000)


@pytest.mark.smoke
@pytest.mark.p1
@pytest.mark.ui
@pytest.mark.tc("TC-STU-UI-001")
def test_login_page_shows_email_password_and_sign_in(page: Page):
    page.goto(LOGIN_URL, wait_until="networkidle")
    expect(page).to_have_url(re.compile(r"/login"))
    expect(page.locator('input[type="email"]')).to_be_visible()
    expect(page.locator('input[type="password"]')).to_be_visible()
    expect(page.get_by_role("button", name=LOGIN_BUTTON)).to_be_enabled()
    expect(page.locator("body")).to_contain_text(re.compile(r"log in|sign in", re.I))


@pytest.mark.p1
@pytest.mark.security
@pytest.mark.tc("TC-STU-UI-002")
@pytest.mark.parametrize("path", ["/", "/inbox", "/playbooks", "/agents"], ids=["home", "inbox", "playbooks", "agents"])
def test_pages_redirect_to_login_when_not_signed_in(page: Page, path):
    page.goto(BASE + path, wait_until="networkidle")
    # The home page ("/") now opens the sign-up page; every inner page still goes to /login. Either way a visitor is kept out of the app.
    expect(page).to_have_url(re.compile(r"/(login|signup)" if path == "/" else r"/login"))
    expect(page.locator('input[type="password"]').first).to_be_visible()


@pytest.mark.p1
@pytest.mark.validation
@pytest.mark.tc("TC-STU-UI-003")
def test_wrong_password_shows_an_error_and_stays_on_login(page: Page):
    need_credentials()
    sign_in(page, password="Wrong-Password-1!")
    expect(page).to_have_url(re.compile(r"/login"))
    expect(page.locator("body")).to_contain_text(re.compile(r"wrong|invalid|incorrect|failed", re.I))
    assert page.evaluate("() => JSON.stringify(localStorage) + JSON.stringify(sessionStorage)").lower().count("access") == 0, "a token was stored after a failed login"


@pytest.mark.smoke
@pytest.mark.p1
@pytest.mark.functional
@pytest.mark.tc("TC-STU-UI-004")
def test_valid_login_opens_the_home_page_with_a_requirement_box(page: Page):
    need_credentials()
    sign_in(page)
    page.wait_for_url(lambda u: "/login" not in u, timeout=20000)
    expect(page.get_by_role("heading", name="Projects")).to_be_visible(timeout=20000)  # the Organisation home page
    expect(page.locator('input[type="password"]')).to_have_count(0)
    open_new_work(page)
    box = page.get_by_placeholder(re.compile(r"Describe the work", re.I))
    expect(box).to_be_visible()
    expect(page.get_by_text(re.compile(r"Enter to send", re.I))).to_be_visible()  # the send arrow has no text, so the hint proves the box is ready


@pytest.mark.p2
@pytest.mark.functional
@pytest.mark.tc("TC-STU-UI-005")
def test_home_page_requirement_box_is_for_the_active_project(page: Page):
    need_credentials()
    sign_in(page)
    page.wait_for_url(lambda u: "/login" not in u, timeout=20000)
    open_new_work(page)
    box = page.get_by_placeholder(re.compile(r"Describe the work for ", re.I))
    expect(box).to_be_visible(timeout=20000)
    box.fill("QA check: typing only, nothing is sent")
    expect(box).to_have_value("QA check: typing only, nothing is sent")
    box.fill("")


@pytest.mark.p2
@pytest.mark.navigation
@pytest.mark.tc("TC-STU-UI-006")
@pytest.mark.parametrize("label", ["Inbox", "Work", "Team & access", "Steering document", "Playbooks", "Skills", "Agents"])
def test_main_pages_open_without_errors(page: Page, label):
    need_credentials()
    errors = []
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    page.on("pageerror", lambda e: errors.append(str(e)))
    sign_in(page)
    page.wait_for_url(lambda u: "/login" not in u, timeout=20000)
    link = page.get_by_role("link", name=re.compile("^" + re.escape(label))).first
    expect(link).to_be_visible(timeout=15000)
    link.click()
    page.wait_for_load_state("networkidle")
    assert "/login" not in page.url
    assert len(page.inner_text("body").strip()) > 30, f"{label} page is empty"
    assert not errors, f"console errors on {label}: {errors[:3]}"


@pytest.mark.p2
@pytest.mark.navigation
@pytest.mark.tc("TC-STU-UI-007")
@pytest.mark.xfail(reason="Known: the demo PDF calls the second workflow 'Feature enhancement', the platform shows it as 'Enhancement'. Passes once the names match.", strict=False)
def test_playbooks_page_lists_both_demo_workflows(page: Page):
    need_credentials()
    sign_in(page)
    page.wait_for_url(lambda u: "/login" not in u, timeout=20000)
    page.get_by_role("link", name=re.compile("^Playbooks")).first.click()
    # The list is drawn after the page loads, so wait for the first playbook name before judging the page.
    expect(page.locator("body")).to_contain_text("New product build", timeout=20000)
    body = page.inner_text("body")
    assert "Feature enhancement" in body, "the 'Feature enhancement' workflow is not listed (the platform calls it 'Enhancement')"


@pytest.mark.p1
@pytest.mark.functional
@pytest.mark.tc("TC-STU-UI-008")
@pytest.mark.parametrize("path", ["/onboarding", "/signup"], ids=["onboarding", "signup"])
def test_onboarding_and_invite_pages_from_the_demo_exist(page: Page, path):
    page.goto(BASE + path, wait_until="networkidle")
    body = page.inner_text("body")
    assert "not found" not in body.lower(), f"{path} shows 'Not Found': the page the demo PDF needs does not exist yet"
    assert page.locator("input").count() > 0, f"{path} has no form fields"


@pytest.mark.p2
@pytest.mark.responsive
@pytest.mark.tc("TC-STU-UI-009")
def test_login_page_fits_a_phone_screen(page: Page):
    page.set_viewport_size({"width": 375, "height": 740})
    page.goto(LOGIN_URL, wait_until="networkidle")
    expect(page.locator('input[type="email"]')).to_be_visible()
    expect(page.get_by_role("button", name=LOGIN_BUTTON)).to_be_visible()
    width = page.evaluate("() => document.documentElement.scrollWidth")
    assert width <= 380, f"the login page scrolls sideways on a phone ({width}px wide)"
