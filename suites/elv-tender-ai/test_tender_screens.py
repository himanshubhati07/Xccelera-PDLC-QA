"""ELV Tender AI - every screen of the sidebar after a login (read-only).

Written from the documentation (section 3, 5, 8, 9, 10). Needs TENDER_ADMIN_EMAIL / TENDER_ADMIN_PASSWORD (and the Sales login for
the role checks) in .env. Every test has a case ID in catalog.py (objective, steps, expected result).
"""
import re

import pytest
from playwright.sync_api import Page, expect

from tender_helpers import BASE, SCREENS, sign_in


@pytest.fixture
def admin(page: Page):
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    sign_in(page, "admin")
    page.errors = errors
    return page


def open_screen(page: Page, path: str):
    page.goto(BASE + path, wait_until="domcontentloaded", timeout=60000)
    page.wait_for_load_state("networkidle", timeout=30000)
    assert "/login" not in page.url, f"{path} sent a signed-in admin back to the login page"


def text_of(page: Page) -> str:
    return page.locator("body").inner_text()


@pytest.mark.smoke
@pytest.mark.p1
@pytest.mark.ui
@pytest.mark.parametrize("name,path,who", SCREENS, ids=[s[0] for s in SCREENS])
def test_every_screen_opens_without_errors(admin: Page, name, path, who):
    open_screen(admin, path)
    assert page_has_content(admin), f"{name} opened an empty page"
    assert not admin.errors, admin.errors


def page_has_content(page: Page) -> bool:
    return len(text_of(page).strip()) > 40


@pytest.mark.p1
@pytest.mark.ui
def test_sidebar_has_the_work_knowledge_and_admin_sections(admin: Page):
    open_screen(admin, "/dashboard")
    side = admin.locator("aside, nav").first.inner_text()
    for section, pattern in (("Work", r"\bwork\b"), ("Knowledge", r"\bknowledge\b"), ("Admin (called Organization in the app)", r"\b(organi[sz]ation|admin(istration)?)\b")):
        assert re.search(pattern, side, re.I), f"sidebar section {section} is missing: {side[:160]!r}"


@pytest.mark.p2
@pytest.mark.ui
def test_top_bar_has_search_inbox_theme_and_account_menu(admin: Page):
    open_screen(admin, "/dashboard")
    expect(admin.get_by_role("button", name=re.compile(r"^search", re.I)).first).to_be_visible()
    expect(admin.get_by_role("button", name=re.compile(r"inbox", re.I)).first).to_be_visible()
    expect(admin.get_by_role("button", name=re.compile(r"switch to the (dark|light) theme", re.I)).first).to_be_visible()
    menu = admin.get_by_role("button", name=re.compile(r"account menu", re.I)).first
    expect(menu).to_be_visible()
    menu.click()
    expect(admin.get_by_text(re.compile(r"sign out", re.I)).first).to_be_visible()


@pytest.mark.p1
@pytest.mark.ui
def test_tenders_list_shows_the_status_chips_filters_and_new_tender(admin: Page):
    open_screen(admin, "/tenders")
    body = text_of(admin)
    for chip in (r"waiting for inputs", r"at gate 1", r"at gate 2", r"due (within|in) 7 days"):
        assert re.search(chip, body, re.I), f"KPI chip {chip!r} is missing"
    expect(admin.get_by_role("button", name=re.compile("new tender", re.I)).or_(admin.get_by_role("link", name=re.compile("new tender", re.I))).first).to_be_visible()


@pytest.mark.p2
@pytest.mark.ui
def test_activity_page_offers_the_documented_filters(admin: Page):
    open_screen(admin, "/history")
    body = text_of(admin).lower()
    for f in (r"gates (&|and) approvals", r"status changes"):
        assert re.search(f, body), f"activity filter {f!r} is missing"


@pytest.mark.p2
@pytest.mark.ui
def test_learning_loop_has_its_three_tabs(admin: Page):
    open_screen(admin, "/learning")
    body = text_of(admin).lower()
    for t in ("lessons and rules", "engineer reviews", "change history"):
        assert t in body, f"tab {t!r} is missing"


@pytest.mark.p2
@pytest.mark.ui
def test_review_queue_has_its_six_tabs(admin: Page):
    open_screen(admin, "/knowledge/review")
    body = text_of(admin).lower()
    for t in ("conflicts", "rules and limits", "new vendors and systems", "calculators", "new attributes", "unmatched prices"):
        assert t in body, f"review queue tab {t!r} is missing"


@pytest.mark.p2
@pytest.mark.ui
def test_rules_and_standards_has_its_four_tabs(admin: Page):
    open_screen(admin, "/knowledge/rules")
    body = text_of(admin).lower()
    for t in ("engineering rules", "standards by country", "symbol library", "boq memory"):
        assert t in body, f"tab {t!r} is missing"


@pytest.mark.p1
@pytest.mark.regression
def test_engineering_rules_list_all_ten_rules_as_active(admin: Page):
    open_screen(admin, "/knowledge/rules")
    body = text_of(admin)
    for rid in ("R-GEN-01", "R-CCTV-01", "R-CCTV-02", "R-CCTV-03", "R-CCTV-04", "R-CCTV-05", "R-CCTV-06", "R-FA-01", "R-FA-02", "R-FA-03"):
        assert rid in body, f"rule {rid} is missing"
    assert len(re.findall(r"\bActive\b", body)) >= 10, "every rule should be Active"


@pytest.mark.p1
@pytest.mark.regression
def test_engineering_rule_values_match_the_documentation(admin: Page):
    open_screen(admin, "/knowledge/rules")
    body = text_of(admin)
    for needle in ("spare_pct", "loop_reserve_pct", "max_devices_per_isolation", "alarm_min", "standby_h", "safety_factor"):
        assert needle in body, f"rule setting {needle} is not shown"
    for pair in (("spare_pct", "20"), ("loop_reserve_pct", "20"), ("max_devices_per_isolation", "32"), ("alarm_min", "30"), ("standby_h", "24"), ("safety_factor", "1.25")):
        assert re.search(rf"{pair[0]}\W{{0,6}}{re.escape(pair[1])}\b", body), f"{pair[0]} should be {pair[1]} (documentation, section 5)"


@pytest.mark.p2
@pytest.mark.regression
def test_eleven_countries_and_nine_standards_are_listed(admin: Page):
    open_screen(admin, "/knowledge/rules")
    admin.get_by_role("tab", name=re.compile("standards by country", re.I)).or_(admin.get_by_role("button", name=re.compile("standards by country", re.I))).first.click()
    admin.wait_for_timeout(800)
    body = text_of(admin)
    for s in ("EN 62676-4", "IEEE 802.3bt", "BS 5839-1", "EN 54-14", "EN 54-4", "IS 2189", "NFPA 72", "SBC 801", "UAE FLSC"):
        assert s in body, f"standard {s} is missing"
    for c in ("Bahrain", "France", "Germany", "India", "Kuwait", "Oman", "Qatar", "Saudi Arabia", r"UAE|United Arab Emirates", "United Kingdom", "United States"):
        assert re.search(c, body), f"country {c} is missing"


@pytest.mark.p2
@pytest.mark.ui
def test_team_page_has_people_roles_and_permissions(admin: Page):
    open_screen(admin, "/admin/team")
    body = text_of(admin).lower()
    for t in ("people", "roles", "permissions"):
        assert t in body, f"team tab {t!r} is missing"


@pytest.mark.p2
@pytest.mark.ui
def test_ai_usage_offers_7_30_and_90_day_periods(admin: Page):
    open_screen(admin, "/admin/usage")
    body = text_of(admin)
    for d in ("7", "30", "90"):
        assert re.search(rf"\b{d}\s*(days|d)\b", body, re.I), f"period {d} days is missing"


@pytest.mark.p1
@pytest.mark.regression
def test_model_page_states_that_quote_numbers_never_depend_on_the_ai(admin: Page):
    open_screen(admin, "/admin/models")
    assert re.search(r"never depend on the (ai )?model", text_of(admin).lower()), "the sentence that quote numbers never depend on the model is missing"


@pytest.mark.p1
@pytest.mark.regression
def test_exactly_one_ai_provider_is_used_for_generation(admin: Page):
    open_screen(admin, "/admin/models")
    n = len(re.findall(r"in use now", text_of(admin), re.I))
    assert n == 1, f"{n} providers are marked 'In use now' (exactly one expected)"


@pytest.mark.p1
@pytest.mark.security
def test_ai_keys_are_never_shown_in_clear(admin: Page):
    open_screen(admin, "/admin/models")
    body = text_of(admin)
    assert not re.search(r"sk-[A-Za-z0-9_-]{16,}|sk-ant-[A-Za-z0-9_-]{10,}|eyJ[A-Za-z0-9_-]{20,}", body), "an API key or token is visible in clear text"


@pytest.mark.p2
@pytest.mark.ui
def test_account_page_states_the_password_rule(admin: Page):
    open_screen(admin, "/account")
    body = text_of(admin).lower()
    assert "password" in body and re.search(r"10 char", body), "the account page should state the 10 character rule"


@pytest.mark.p1
@pytest.mark.regression
def test_chat_page_names_the_model_and_says_it_cannot_approve_a_gate(admin: Page):
    open_screen(admin, "/knowledge/chat")
    body = text_of(admin).lower()
    assert "claude" in body or "gpt" in body or "model" in body, "the chat page should show which model answers"
    assert re.search(r"(cannot|can't|never).{0,40}approv", body), "the chat page should say the assistant can never approve a gate"
