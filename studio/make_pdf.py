"""html file -> pdf file with headless Chromium (Playwright is already installed for the tests).  usage: make_pdf.py in.html out.pdf"""
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

src, dst = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
with sync_playwright() as p:
    b = p.chromium.launch(args=["--disable-dev-shm-usage"])
    pg = b.new_page()
    pg.goto(src.as_uri())
    pg.pdf(path=str(dst), format="A4", print_background=True, margin={"top": "14mm", "bottom": "14mm", "left": "12mm", "right": "12mm"})
    b.close()
