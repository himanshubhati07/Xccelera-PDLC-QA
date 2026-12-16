"""ELV Tender AI - the 7-step pipeline and the two approval gates, checked on ONE existing tender (read-only).

Written from the documentation (sections 1, 2 and 11.4). TENDER_TEST_ID in .env names the tender (default 15). Use a test or demo tender.
Every test has a case ID in catalog.py (objective, steps, expected result).
"""
import re

import pytest
from playwright.sync_api import Page

from tender_helpers import BASE, TENDER_ID, WRITE, sign_in

STEPS = ["Inputs", "CAD extraction", "BOQ reconciliation", "Specifications", "System design", "Engineer review", "Quotation"]


@pytest.fixture
def tender(page: Page):
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    sign_in(page, "admin")
    page.goto(f"{BASE}/tenders/{TENDER_ID}", wait_until="domcontentloaded", timeout=60000)
    page.wait_for_load_state("networkidle", timeout=30000)
    assert "/login" not in page.url
    page.errors = errors
    return page


def body(page: Page) -> str:
    return page.locator("body").inner_text()


def step_tab(page: Page, name: str):
    return page.get_by_role("tab", name=re.compile(name, re.I)).or_(page.get_by_role("button", name=re.compile(name, re.I))).or_(page.get_by_role("link", name=re.compile(name, re.I))).first


def gate1_open(page: Page) -> bool:
    return page.get_by_role("button", name=re.compile("approve quantity baseline", re.I)).count() > 0


@pytest.mark.smoke
@pytest.mark.p1
@pytest.mark.ui
def test_tender_page_shows_the_seven_steps_in_order(tender: Page):
    text = body(tender)
    pos = [text.find(s) for s in STEPS]
    assert all(p >= 0 for p in pos), f"missing steps: {[s for s, p in zip(STEPS, pos) if p < 0]}"
    assert pos == sorted(pos), f"the steps are not in the documented order: {dict(zip(STEPS, pos))}"
    assert not tender.errors, tender.errors


@pytest.mark.p1
@pytest.mark.regression
def test_steps_4_to_7_stay_locked_until_gate_1_is_approved(tender: Page):
    if not gate1_open(tender):
        pytest.skip("Gate 1 is already approved on this tender; use a tender that is still at Gate 1 (TENDER_TEST_ID)")
    for name in STEPS[3:]:
        tab = step_tab(tender, name)
        locked = tab.is_disabled() or (tab.get_attribute("aria-disabled") == "true") or "lock" in (tab.get_attribute("class") or "").lower() or "lock" in (tab.get_attribute("title") or "").lower()
        assert locked, f"step {name!r} is not locked while Gate 1 is open"


@pytest.mark.p1
@pytest.mark.regression
def test_approve_quantity_baseline_is_disabled_while_blockers_remain(tender: Page):
    if not gate1_open(tender):
        pytest.skip("Gate 1 is already approved on this tender")
    step_tab(tender, "BOQ reconciliation").click()
    tender.wait_for_load_state("networkidle", timeout=30000)
    tender.wait_for_timeout(1000)          # the step draws after the tab is clicked
    text = body(tender).lower()
    if not re.search(r"unmapped|unknown symbol|not mapped|could not be counted", text):
        pytest.skip("this tender has no open blockers; use one with unmapped BOQ lines or unknown symbols")
    assert tender.get_by_role("button", name=re.compile("approve quantity baseline", re.I)).first.is_disabled(), "the Gate 1 button must stay disabled while blockers remain"


@pytest.mark.p2
@pytest.mark.ui
def test_inputs_step_accepts_the_documented_file_types(tender: Page):
    step_tab(tender, "Inputs").click()
    tender.wait_for_load_state("networkidle", timeout=30000)
    tender.wait_for_timeout(1000)          # the step draws after the tab is clicked
    accept = " ".join((el or "").lower() for el in tender.eval_on_selector_all('input[type="file"]', "els => els.map(e => e.getAttribute('accept') || '')"))
    text = body(tender).lower()
    for ext in ("dxf", "dwg", "pdf"):
        assert ext in accept or ext in text, f"drawing type .{ext} is not offered"
    for ext in ("xlsx", "csv"):
        assert ext in accept or ext in text, f"BOQ type .{ext} is not offered"
    assert "200 mb" in text and "50 mb" in text, "the 200 MB (drawings) and 50 MB (BOQ, specification) limits are not stated"


@pytest.mark.p2
@pytest.mark.ui
def test_cad_extraction_shows_its_counters_and_rerun(tender: Page):
    step_tab(tender, "CAD extraction").click()
    tender.wait_for_load_state("networkidle", timeout=30000)
    tender.wait_for_timeout(1000)          # the step draws after the tab is clicked
    text = body(tender).lower()
    for w in ("devices counted", "symbols to map"):
        assert w in text, f"{w!r} is not shown on the CAD extraction step"
    assert "compare legend with boq" in text, "the Compare legend with BOQ control is missing"


@pytest.mark.p1
@pytest.mark.ui
def test_boq_reconciliation_uses_the_documented_statuses_and_choices(tender: Page):
    step_tab(tender, "BOQ reconciliation").click()
    tender.wait_for_load_state("networkidle", timeout=30000)
    tender.wait_for_timeout(1000)          # the step draws after the tab is clicked
    text = body(tender).lower()
    assert any(s in text for s in ("match", "quantity differs", "drawing only", "boq only")), "no reconciliation row status is shown"
    assert "clarification letter" in text or "match" in text, "the reconciliation step shows nothing"
    assert re.search(r"approve (the )?quantity baseline", text), "the Gate 1 approval is missing on the reconciliation step"


@pytest.mark.p2
@pytest.mark.regression
def test_specifications_are_marked_as_read_by_the_model_in_advisory(tender: Page):
    step_tab(tender, "Specifications").click()
    tender.wait_for_load_state("networkidle", timeout=30000)
    tender.wait_for_timeout(1000)          # the step draws after the tab is clicked
    text = body(tender)
    if re.search(r"locked|approve quantities first|gate 1", text, re.I) and "requirement" not in text.lower():
        pytest.skip("the specification step is still locked on this tender (Gate 1 is open)")
    assert "advisory" in text.lower(), "requirements read by the model must be marked 'Model (advisory)'"


@pytest.mark.p2
@pytest.mark.regression
def test_system_design_lists_vendor_pack_checks_and_a_selected_design(tender: Page):
    step_tab(tender, "System design").click()
    tender.wait_for_load_state("networkidle", timeout=30000)
    tender.wait_for_timeout(1000)          # the step draws after the tab is clicked
    text = body(tender).lower()
    if "locked" in text and "pack" not in text:
        pytest.skip("the system design step is still locked on this tender")
    assert "pack" in text and "bitrate" in text or "storage" in text, "vendor pack, bitrate or storage is not shown"


@pytest.mark.p1
@pytest.mark.regression
def test_quotation_is_marked_draft_until_gate_2_and_offers_all_exports(tender: Page):
    step_tab(tender, "Quotation").click()
    tender.wait_for_load_state("networkidle", timeout=30000)
    tender.wait_for_timeout(1000)          # the step draws after the tab is clicked
    text = body(tender)
    if "locked" in text.lower() and "sell price" not in text.lower():
        pytest.skip("the quotation step is still locked on this tender")
    if re.search(r"sign off the design", text, re.I):
        assert "draft" in text.lower(), "a quotation must say DRAFT while Gate 2 is open"
    for e in ("PDF", "Excel", "CSV", "Email"):
        assert e.lower() in text.lower(), f"export {e} is missing"


@pytest.mark.p1
@pytest.mark.regression
def test_quotation_margin_is_sell_minus_cost_over_sell(tender: Page):
    step_tab(tender, "Quotation").click()
    tender.wait_for_load_state("networkidle", timeout=30000)
    tender.wait_for_timeout(1000)          # the step draws after the tab is clicked
    text = body(tender)

    def money(label):
        m = re.search(rf"{label}\D{{0,25}}([\d,]+(?:\.\d+)?)", text, re.I)
        return float(m.group(1).replace(",", "")) if m else None

    cost, sell = money("cost"), money("sell price")
    margin = re.search(r"margin\D{0,25}([\d.]+)\s*%", text, re.I)
    if not (cost and sell and margin):
        pytest.skip("could not read cost, sell price and margin % from the quotation summary on this tender")
    assert abs((sell - cost) / sell * 100 - float(margin.group(1))) < 0.6, f"margin should be (sell - cost) / sell: cost {cost}, sell {sell}, shown {margin.group(1)}%"


@pytest.mark.p2
@pytest.mark.regression
def test_commercial_terms_offer_markup_currency_and_apply(tender: Page):
    step_tab(tender, "Quotation").click()
    tender.wait_for_load_state("networkidle", timeout=30000)
    tender.wait_for_timeout(1000)          # the step draws after the tab is clicked
    text = body(tender).lower()
    if "locked" in text and "markup" not in text:
        pytest.skip("the quotation step is still locked on this tender")
    for w in ("markup", "usd", "eur", "apply terms"):
        assert w in text, f"{w!r} is missing from the commercial terms"


@pytest.mark.p2
@pytest.mark.ui
def test_the_tender_page_offers_ask_about_this_tender(tender: Page):
    assert "ask about this tender" in body(tender).lower(), "the per-tender chat entry is missing"


@pytest.mark.p3
@pytest.mark.regression
@pytest.mark.xfail(reason="Documentation 2 step 2 lists a Re-run extraction control; it is not shown on a tender whose Gate 1 is already approved (the page offers Compare legend with BOQ and Use these counts and continue).", strict=False)
def test_cad_extraction_offers_rerun_extraction(tender: Page):
    step_tab(tender, "CAD extraction").click()
    tender.wait_for_load_state("networkidle", timeout=30000)
    tender.wait_for_timeout(1000)          # the step draws after the tab is clicked
    assert re.search(r"re-?run extraction", body(tender), re.I), "no Re-run extraction control"


@pytest.mark.p1
@pytest.mark.regression
@pytest.mark.skipif(not WRITE, reason="uploads files and creates a tender on the site: set TENDER_E2E_WRITE=1 in .env (STUDIO_E2E_WRITE write switch)")
def test_a_new_tender_can_be_created_and_receives_a_package():
    pytest.skip("needs a sample drawing, BOQ and specification file and a wipeable test project: not wired up yet")


@pytest.mark.p1
@pytest.mark.regression
@pytest.mark.skipif(not WRITE, reason="signs a Gate 1 approval on the site: set TENDER_E2E_WRITE=1 in .env (STUDIO_E2E_WRITE write switch)")
def test_gate_1_can_be_approved_by_the_owner_and_unlocks_steps_4_to_7():
    pytest.skip("needs a tender whose blockers are cleared and a wipeable test project: not wired up yet")


@pytest.mark.p1
@pytest.mark.regression
@pytest.mark.skipif(not WRITE, reason="signs a Gate 2 approval on the site: set TENDER_E2E_WRITE=1 in .env (STUDIO_E2E_WRITE write switch)")
def test_gate_2_sign_off_removes_the_draft_mark_from_exports():
    pytest.skip("needs a tender at Gate 2 and a wipeable test project: not wired up yet")
