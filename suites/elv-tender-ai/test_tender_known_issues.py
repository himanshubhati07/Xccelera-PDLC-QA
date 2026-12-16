"""ELV Tender AI - the observations of documentation section 13, written as checks that are expected to FAIL today.

Each one is marked as a known issue (xfail): it shows as "known issue" now and as an unexpected pass when the team fixes it.
Needs the Admin login in .env. Every test has a case ID in catalog.py.
"""
import re

import pytest
from playwright.sync_api import Page

from tender_helpers import BASE, TENDER_ID, sign_in


@pytest.fixture
def admin(page: Page):
    sign_in(page, "admin")
    return page


def text_at(page: Page, path: str, click: str = "") -> str:
    page.goto(BASE + path, wait_until="domcontentloaded", timeout=60000)
    page.wait_for_load_state("networkidle", timeout=30000)
    if click:
        page.get_by_role("tab", name=re.compile(click, re.I)).or_(page.get_by_role("button", name=re.compile(click, re.I))).first.click()
        page.wait_for_load_state("networkidle", timeout=30000)
        page.wait_for_timeout(1000)
    return page.locator("body").inner_text()


@pytest.mark.p1
@pytest.mark.regression
@pytest.mark.xfail(reason="Documentation 13: many tenders are overdue and blocked at Gate 1 by unknown symbols (for example Jaroudi 1 has 1,066).", strict=False)
def test_no_tender_is_overdue_and_blocked_at_gate_1(admin: Page):
    text = text_at(admin, "/tenders")
    assert not re.search(r"overdue", text, re.I), "overdue tenders are listed"


@pytest.mark.p1
@pytest.mark.regression
@pytest.mark.xfail(reason="Documentation 13: tender #15's quotation shows $0.00 for six CCTV product lines (No price in the price book), so the sell price understates the total.", strict=False)
def test_every_quotation_line_has_a_price_in_the_price_book(admin: Page):
    text = text_at(admin, f"/tenders/{TENDER_ID}", "Quotation")
    assert "no price in the price book" not in text.lower(), "unpriced products are in the quotation"


@pytest.mark.p2
@pytest.mark.regression
@pytest.mark.xfail(reason="Documentation 13: access control and fire alarm are not yet sized or quoted in some tenders.", strict=False)
def test_access_control_and_fire_alarm_are_sized_in_the_quotation(admin: Page):
    text = text_at(admin, f"/tenders/{TENDER_ID}", "Quotation").lower()
    assert "not sized in this release" not in text and "has no chosen design" not in text, "a system is not sized"


@pytest.mark.p3
@pytest.mark.regression
@pytest.mark.xfail(reason="Documentation 13: test and demo tenders (Test, test, abc) are mixed with real ones; they should be archived.", strict=False)
def test_no_test_or_demo_tender_is_mixed_with_real_ones(admin: Page):
    text = text_at(admin, "/tenders")
    rows = [ln.strip().lower() for ln in text.splitlines()]
    assert not any(r in ("test", "abc") for r in rows), "tenders named Test or abc are in the list"


@pytest.mark.p2
@pytest.mark.regression
@pytest.mark.xfail(reason="Documentation 13: only one AI provider and model is configured and no fallback is set.", strict=False)
def test_a_fallback_ai_model_is_configured(admin: Page):
    text = text_at(admin, "/admin/models").lower()
    assert "fallback" in text and "no fallback" not in text, "no fallback model is set"


@pytest.mark.p3
@pytest.mark.regression
@pytest.mark.xfail(reason="Documentation 13: installation ($85 per device) and commissioning ($3,800 per system) are fixed engine constants, not editable price-book entries.", strict=False)
def test_service_rates_come_from_the_price_book(admin: Page):
    text = text_at(admin, f"/tenders/{TENDER_ID}", "Quotation").lower()
    assert not re.search(r"fixed engine rate|not from a price book", text), "services still use fixed engine rates"
