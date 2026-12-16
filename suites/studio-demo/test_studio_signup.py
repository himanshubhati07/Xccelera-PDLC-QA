"""Xccelera Studio - sign-up and invite checks (read-only).

Nothing here creates an account or sends an invite: the form is filled but never submitted, and the API is only sent
requests that the platform must refuse. Every test has a case ID in catalog.py (objective, steps, expected result).
Found on the live site (16 Dec): /signup is the sign-up page, /invite?token=... is the invite page (it moves to
/login?token=...), /onboarding needs a login, and /accept-invite is NOT a page (the API route of that name is).
"""
import re

import pytest
from playwright.sync_api import Page, expect

from studio_helpers import BASE, call

GOOD_NAME, GOOD_EMAIL, GOOD_PASSWORD = "QA Check", "qa.check@example.com", "LongEnoughPass12"
FAKE_TOKEN = "abcdefghijk-not-a-real-invitation"


def open_signup(page: Page):
    page.goto(BASE + "/signup", wait_until="networkidle")
    return page.locator("input")


def fill_signup(page: Page, name=GOOD_NAME, email=GOOD_EMAIL, password=GOOD_PASSWORD, repeat=None):
    boxes = open_signup(page)
    for box, value in zip((boxes.nth(0), boxes.nth(1), boxes.nth(2), boxes.nth(3)),
                          (name, email, password, password if repeat is None else repeat)):
        box.fill(value)
    page.wait_for_timeout(400)
    return page.get_by_role("button", name="Sign up")


# ------------------------------------------------------------------------------------------------------- page
@pytest.mark.smoke
@pytest.mark.p1
@pytest.mark.ui
@pytest.mark.tc("TC-STU-SGN-001")
def test_signup_page_shows_the_admin_sign_up_form(page: Page):
    open_signup(page)
    body = page.inner_text("body")
    assert "Create your admin account" in body, "the sign-up heading is missing"
    assert page.locator("input").count() == 4, "the form should have 4 fields: name, e-mail, password, repeat password"
    expect(page.locator('input[type="email"]')).to_be_visible()
    assert page.locator('input[type="password"]').count() == 2, "two password fields are expected (password and repeat)"
    expect(page.get_by_role("button", name="Sign up")).to_be_visible()


@pytest.mark.p1
@pytest.mark.validation
@pytest.mark.tc("TC-STU-SGN-002")
def test_sign_up_button_stays_off_until_the_form_is_filled(page: Page):
    open_signup(page)
    expect(page.get_by_role("button", name="Sign up")).to_be_disabled()


@pytest.mark.p1
@pytest.mark.validation
@pytest.mark.tc("TC-STU-SGN-003")
def test_a_short_password_is_refused_with_a_clear_message(page: Page):
    button = fill_signup(page, password="short1")
    expect(page.locator("body")).to_contain_text("at least 12 characters")
    expect(button).to_be_disabled()


@pytest.mark.p1
@pytest.mark.validation
@pytest.mark.tc("TC-STU-SGN-004")
def test_two_different_passwords_are_refused_with_a_clear_message(page: Page):
    button = fill_signup(page, repeat="DifferentPass1234")
    expect(page.locator("body")).to_contain_text("passwords do not match")
    expect(button).to_be_disabled()


@pytest.mark.p2
@pytest.mark.validation
@pytest.mark.tc("TC-STU-SGN-005")
def test_an_e_mail_without_a_proper_address_is_refused(page: Page):
    button = fill_signup(page, email="not-an-email")
    expect(button).to_be_disabled()


@pytest.mark.p2
@pytest.mark.functional
@pytest.mark.tc("TC-STU-SGN-006")
def test_a_complete_valid_form_turns_the_sign_up_button_on(page: Page):
    """The form is filled but NOT submitted, so no account is created."""
    posted = []
    page.on("request", lambda r: posted.append(r.url) if r.method == "POST" else None)
    button = fill_signup(page)
    expect(button).to_be_enabled()
    assert not [u for u in posted if "signup" in u], f"the form sent a sign-up by itself: {posted}"


@pytest.mark.p2
@pytest.mark.security
@pytest.mark.tc("TC-STU-SGN-007")
def test_the_password_fields_hide_what_is_typed(page: Page):
    fill_signup(page)
    kinds = [page.locator("input").nth(i).get_attribute("type") for i in (2, 3)]
    assert kinds == ["password", "password"], f"the password fields show the text: {kinds}"


# ------------------------------------------------------------------------------------------------ invite page
@pytest.mark.p1
@pytest.mark.functional
@pytest.mark.tc("TC-STU-SGN-008")
def test_the_invite_page_refuses_an_unknown_invitation(page: Page):
    page.goto(BASE + f"/invite?token={FAKE_TOKEN}", wait_until="networkidle")
    # the heading draws first and the invitation is checked a moment later, so wait for the answer
    expect(page.locator("body")).to_contain_text(re.compile(r"invalid|expired", re.I), timeout=15000)
    body = page.inner_text("body")
    assert page.locator('input[type="password"]').count() == 0, "a password box is offered for an invitation that does not exist"


@pytest.mark.p2
@pytest.mark.security
@pytest.mark.tc("TC-STU-SGN-009")
def test_onboarding_needs_a_login(page: Page):
    page.goto(BASE + "/onboarding", wait_until="networkidle")
    expect(page).to_have_url(re.compile(r"/login"))
    assert "onboarding" in page.url, "the page forgot where the visitor wanted to go (no redirect target)"


# --------------------------------------------------------------------------------------------------------- API
@pytest.mark.p1
@pytest.mark.validation
@pytest.mark.tc("TC-STU-SGN-010")
def test_signup_api_refuses_a_short_password():
    status, body, _ = call("POST", "/auth/signup", body={"name": GOOD_NAME, "email": GOOD_EMAIL, "password": "short1"})
    assert status == 422, f"a 6 character password was not refused (HTTP {status}): {str(body)[:150]}"


@pytest.mark.p1
@pytest.mark.validation
@pytest.mark.tc("TC-STU-SGN-011")
@pytest.mark.parametrize("body", [{"name": GOOD_NAME, "email": "not-an-email", "password": GOOD_PASSWORD},
                                  {"name": "", "email": GOOD_EMAIL, "password": GOOD_PASSWORD},
                                  {"email": GOOD_EMAIL, "password": GOOD_PASSWORD}],
                         ids=["bad-email", "empty-name", "no-name"])
def test_signup_api_refuses_bad_details(body):
    status, data, _ = call("POST", "/auth/signup", body=body)
    assert status == 422, f"bad sign-up details were not refused (HTTP {status}): {str(data)[:150]}"


@pytest.mark.p1
@pytest.mark.security
@pytest.mark.tc("TC-STU-SGN-012")
def test_accept_invite_api_refuses_an_unknown_token():
    status, body, _ = call("POST", "/auth/accept-invite", body={"token": FAKE_TOKEN, "password": GOOD_PASSWORD})
    assert 400 <= status < 500, f"an unknown invitation token was not refused (HTTP {status})"
    assert not (isinstance(body, dict) and body.get("access_token")), "a login token was handed out for an unknown invitation"


@pytest.mark.p2
@pytest.mark.security
@pytest.mark.tc("TC-STU-SGN-013")
def test_invite_info_api_refuses_an_unknown_token():
    status, body, _ = call("GET", f"/auth/invite?token={FAKE_TOKEN}")
    assert 400 <= status < 500, f"an unknown invitation token was not refused (HTTP {status})"
    assert not (isinstance(body, dict) and body.get("email")), "the e-mail of an invitation was shown for an unknown token"


@pytest.mark.p1
@pytest.mark.security
@pytest.mark.tc("TC-STU-SGN-014")
def test_sending_an_invite_needs_a_login():
    status, _, _ = call("POST", "/users/invite", body={"email": GOOD_EMAIL, "name": GOOD_NAME})
    assert status in (401, 403), f"an invite was accepted without a login (HTTP {status})"


@pytest.mark.p2
@pytest.mark.validation
@pytest.mark.tc("TC-STU-SGN-015")
def test_accept_invite_api_refuses_a_short_password():
    status, _, _ = call("POST", "/auth/accept-invite", body={"token": FAKE_TOKEN, "password": "short1"})
    assert status == 422, f"a 6 character password was not refused on the invite (HTTP {status})"
