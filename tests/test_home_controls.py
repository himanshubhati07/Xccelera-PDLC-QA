import pytest
from playwright.sync_api import expect


@pytest.mark.regression
def test_empty_work_input_keeps_send_disabled(home):
    """Validation: with an empty work box the Send button stays disabled."""
    expect(home.work_input).to_have_value("")
    expect(home.send_button).to_be_disabled()


@pytest.mark.regression
def test_typing_enables_send_and_clearing_disables(home):
    home.work_input.fill("QA automation check - not sent")
    expect(home.send_button).to_be_enabled()
    home.work_input.fill("")
    expect(home.send_button).to_be_disabled()  # Send kabhi click nahi karte (data na bane)


@pytest.mark.regression
def test_user_switcher_changes_viewer(home):
    before = home.user_switcher.locator("option:checked").inner_text()
    home.user_switcher.select_option(index=1)
    expect(home.user_switcher.locator("option:checked")).not_to_have_text(before)


@pytest.mark.regression
def test_project_switcher_lists_projects(home):
    expect(home.project_switcher.locator("option")).not_to_have_count(0)
    expect(home.project_switcher).to_contain_text("Banking Loan Management System")
