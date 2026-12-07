"""Site ke Cost & savings page se 'Model spend' aur 'calls' padhta hai (read-only).
Output: {"spend": 61.94, "calls": 5}  ya  {"error": "..."}"""
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from playwright.sync_api import sync_playwright  # noqa: E402

from utils import config  # noqa: E402


def read_spend() -> dict:
    with sync_playwright() as p:
        b = p.chromium.launch(args=["--disable-dev-shm-usage"])
        try:
            page = b.new_page(viewport={"width": 1440, "height": 900})
            page.goto(config.BASE_URL + "#/costs")
            page.get_by_role("heading", name="Cost & savings", exact=True).wait_for(timeout=20000)
            page.get_by_text("Model spend").first.wait_for(timeout=10000)
            text = page.locator("main").inner_text()
            m = re.search(r"Model spend\s*₹\s*([\d,]+(?:\.\d+)?)\s*(\d+)\s*calls", text)
            if not m:
                return {"error": "Model spend text not found"}
            return {"spend": float(m.group(1).replace(",", "")), "calls": int(m.group(2))}
        finally:
            b.close()


if __name__ == "__main__":
    try:
        print(json.dumps(read_spend()))
    except Exception as e:  # noqa: BLE001
        print(json.dumps({"error": str(e)[:200]}))
