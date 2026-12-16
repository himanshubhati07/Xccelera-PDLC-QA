"""ELV Tender AI - roles and permissions (read-only). Source: documentation section 9. Needs the Admin and the Sales login in .env."""
import pytest
from playwright.sync_api import Page

from tender_helpers import BASE, session_for, sign_in


def listing(body):
    if isinstance(body, list):
        return body
    if isinstance(body, dict):
        for v in body.values():
            if isinstance(v, list):
                return v
    return []


@pytest.mark.p1
@pytest.mark.security
@pytest.mark.parametrize("path", ["/admin/team", "/admin/company", "/admin/models", "/admin/usage"])
def test_a_sales_user_cannot_use_the_admin_pages(page: Page, path):
    sign_in(page, "sales")
    page.goto(BASE + path, wait_until="domcontentloaded", timeout=60000)
    page.wait_for_load_state("networkidle", timeout=30000)
    body = page.locator("body").inner_text().lower()
    sent_away = "/admin" not in page.url
    refused = any(w in body for w in ("not allowed", "no permission", "forbidden", "not authorised", "not authorized", "access denied", "do not have"))
    assert sent_away or refused, f"a Sales user could open {path}"
    assert "add member" not in body, "admin controls must not be shown to a Sales user"


@pytest.mark.p1
@pytest.mark.security
def test_the_sales_sidebar_has_no_admin_section(page: Page):
    sign_in(page, "sales")
    page.goto(BASE + "/dashboard", wait_until="domcontentloaded", timeout=60000)
    page.wait_for_load_state("networkidle", timeout=30000)
    links = [t.strip().lower() for t in page.locator("nav a, aside a").all_inner_texts()]
    for admin_only in ("team", "company", "model configuration", "ai usage"):
        assert admin_only not in links, f"the Sales sidebar shows {admin_only!r}"


@pytest.mark.p1
@pytest.mark.security
def test_a_sales_user_sees_no_more_tenders_than_the_admin():
    admin = session_for("admin").call("GET", "/api/projects?include_archived=true")
    sales = session_for("sales").call("GET", "/api/projects?include_archived=true")
    assert admin[0] == sales[0] == 200, (admin[0], sales[0])
    assert len(listing(sales[1])) <= len(listing(admin[1])), "Sales sees more projects than the Admin"


@pytest.mark.p1
@pytest.mark.regression
def test_the_logged_in_user_is_described_by_auth_me():
    status, body = session_for("admin").call("GET", "/api/auth/me")
    assert status == 200 and isinstance(body, dict), (status, str(body)[:150])
    assert "admin" in str(body).lower(), "the admin's own profile should list the Admin role"
