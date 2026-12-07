import json
import re
from pathlib import Path

import pytest
from playwright.sync_api import expect

LINKS = json.loads((Path(__file__).parent.parent / "test_data" / "navigation.json").read_text())["nav_links"]


@pytest.mark.smoke
@pytest.mark.parametrize("link", LINKS, ids=[x["name"] for x in LINKS])
def test_sidebar_navigation(home, page, link):
    home.go_to(link["name"])
    expect(page).to_have_url(re.compile(re.escape(link["route"]) + "$"))
    if "heading" in link:
        expect(page.get_by_role("heading", name=link["heading"], exact=True).first).to_be_visible()
