import json
from pathlib import Path

import pytest
from playwright.sync_api import expect

DATA = json.loads((Path(__file__).parent.parent / "test_data" / "navigation.json").read_text())


@pytest.mark.smoke
def test_home_loads_with_correct_title(home, page):
    expect(page).to_have_title(DATA["expected_title"])
    expect(home.heading).to_be_visible()


@pytest.mark.smoke
def test_no_login_gate_on_staging(home, page):
    """Staging par login form nahi hai: password field nahi hona chahiye."""
    expect(page.locator("input[type=password]")).to_have_count(0)
