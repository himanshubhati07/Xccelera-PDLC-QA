"""Auto test generator: kisi bhi site ko READ-ONLY crawl karke Playwright (pytest) test file banata hai.

    python studio/autogen.py <project_id> <url> <name>

Safety: sirf GET requests (baaki sab abort), sirf same-site pages, max 15 pages / depth 2 / 120s.
Output: generated/<id>/test_auto.py + site_map.json + _status.json (progress, UI isse padhta hai).
"""
import json
import os
import pprint
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urldefrag, urljoin, urlparse

ROOT = Path(__file__).resolve().parent.parent
MAX_PAGES, MAX_DEPTH, TIME_CAP = 15, 2, int(os.getenv("AUTOGEN_TIME_CAP", "120"))
SKIP_EXT = (".pdf", ".zip", ".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".ico", ".mp4", ".css", ".js", ".xml")

PAGE_JS = """() => {
  const vis = e => !!(e.offsetWidth || e.offsetHeight || e.getClientRects().length);
  const txt = e => (e.getAttribute('aria-label') || e.innerText || e.value || '').trim().replace(/\\s+/g, ' ').slice(0, 60);
  const inputs = [...document.querySelectorAll('input,textarea,select')].filter(vis)
      .filter(e => !['hidden','submit','button','image','reset'].includes(e.type));
  return {
    title: document.title,
    lang: document.documentElement.lang || '',
    viewport: !!document.querySelector('meta[name=viewport]'),
    headings: [...document.querySelectorAll('h1,h2')].filter(vis).map(txt).filter(Boolean).slice(0, 2),
    links: [...document.querySelectorAll('a[href]')].map(a => a.getAttribute('href')),
    buttons: [...document.querySelectorAll('button,[role=button]')].filter(vis).map(txt).filter(Boolean).slice(0, 12),
    images: document.images.length,
    inputs: inputs.length,
    password: !!document.querySelector('input[type=password]'),
    submit: (document.querySelector('form button[type=submit], form input[type=submit], form button:not([type])') || {}).innerText || ''
  };
}"""


def log_status(out: Path, **kw):
    (out / "_status.json").write_text(json.dumps({**kw, "ts": time.time()}), encoding="utf-8")


def norm(url: str, origin: str):
    """Absolute URL -> (key, fetchable) same-site ho to; warna None. Hash routes (#/...) alag page maane jaate hain."""
    u, frag = urldefrag(url)
    p = urlparse(u)
    if f"{p.scheme}://{p.netloc}" != origin or p.path.lower().endswith(SKIP_EXT):
        return None
    path = p.path or "/"
    if p.query:
        path += "?" + p.query
    if frag.startswith("/") or frag.startswith("!/"):
        path += "#" + frag
    return path


def crawl(start_url: str, out: Path):
    from playwright.sync_api import sync_playwright

    p0 = urlparse(start_url)
    origin = f"{p0.scheme}://{p0.netloc}"
    start = norm(start_url, origin) or "/"
    queue, seen, pages = [(start, 0)], {start}, []
    t0 = time.time()
    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--disable-dev-shm-usage"])
        ctx = browser.new_context(viewport={"width": 1440, "height": 900})
        ctx.route("**/*", lambda r: r.abort() if r.request.method not in ("GET", "HEAD", "OPTIONS") else r.continue_())
        page = ctx.new_page()
        errs = []
        page.on("pageerror", lambda e: errs.append(str(e)[:150]))
        while queue and len(pages) < MAX_PAGES and time.time() - t0 < TIME_CAP:
            path, depth = queue.pop(0)
            log_status(out, state="crawling", pages=len(pages), msg=f"Reading {path}")
            errs.clear()
            try:
                resp = page.goto(origin + path, wait_until="domcontentloaded", timeout=25000)
                try:
                    page.wait_for_load_state("networkidle", timeout=6000)
                except Exception:
                    pass
                page.wait_for_timeout(700)     # SPA ko render hone ka mauka
                info = page.evaluate(PAGE_JS)
            except Exception as e:             # noqa: BLE001
                log_status(out, state="crawling", pages=len(pages), msg=f"skip {path}: {str(e)[:80]}")
                continue
            status = resp.status if resp else None
            internal = []
            for href in info["links"]:
                if not href or href.startswith(("mailto:", "tel:", "javascript:")):
                    continue
                k = norm(urljoin(origin + path.split("#")[0], href) if not href.startswith("#/") else origin + path.split("#")[0] + href, origin)
                if k and k != path and k not in internal:
                    internal.append(k)
            pages.append({"path": path, "status": status, "title": info["title"], "lang": info["lang"],
                          "viewport": info["viewport"], "headings": info["headings"], "buttons": info["buttons"],
                          "images": info["images"], "inputs": info["inputs"], "password": info["password"],
                          "submit": info["submit"].strip(), "links": internal[:40], "js_errors": list(errs[:3])})
            if depth < MAX_DEPTH:
                for k in internal:
                    if k not in seen:
                        seen.add(k)
                        queue.append((k, depth + 1))
        browser.close()
    return origin, pages


def slug(path: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", path.lower()).strip("_") or "home"


TEMPLATE = '''"""AUTO-GENERATED by QA Studio on {date} for "{name}" ({url}).

Source: read-only crawl of {n} page(s). Safe to edit; "Regenerate" overwrites this file.
These tests only open pages (GET) - nothing is submitted, saved or deleted.
"""
import re

import pytest
from playwright.sync_api import Page, expect

BASE = {origin!r}

# What the crawler saw on each page (path, title, headings, ...)
PAGES = {pages}

IDS = [p["path"] if p["path"] != "/" else "home" for p in PAGES]
ALL_LINKS = sorted({{l.split("#")[0] for p in PAGES for l in p["links"]}})
LOGIN_PAGES = [p for p in PAGES if p["password"]]


def open_page(page: Page, path: str):
    return page.goto(BASE + path, wait_until="domcontentloaded")


@pytest.mark.smoke
@pytest.mark.parametrize("pg", PAGES, ids=IDS)
def test_page_loads_with_expected_title(page: Page, pg):
    """Page opens (HTTP < 400) and the title is the same as when the test was generated."""
    resp = open_page(page, pg["path"])
    if resp is not None:
        assert resp.status < 400, f"{{pg['path']}} returned HTTP {{resp.status}}"
    if pg["title"]:
        expect(page).to_have_title(re.compile(re.escape(pg["title"])))


@pytest.mark.smoke
@pytest.mark.parametrize("pg", [p for p in PAGES if p["headings"]], ids=[i for p, i in zip(PAGES, IDS) if p["headings"]])
def test_page_shows_main_heading(page: Page, pg):
    """The main heading seen at generation time is still visible."""
    open_page(page, pg["path"])
    expect(page.get_by_role("heading", name=re.compile(re.escape(pg["headings"][0]), re.I)).first).to_be_visible()


@pytest.mark.regression
@pytest.mark.parametrize("pg", PAGES, ids=IDS)
def test_page_has_no_javascript_errors(page: Page, pg):
    """No uncaught JavaScript exception while the page loads."""
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)[:200]))
    open_page(page, pg["path"])
    page.wait_for_load_state("load")
    assert not errors, f"JavaScript errors on {{pg['path']}}: {{errors}}"


@pytest.mark.regression
@pytest.mark.parametrize("pg", PAGES, ids=IDS)
def test_page_has_language_and_viewport(page: Page, pg):
    """Accessibility/SEO basics: <html lang> and <meta name=viewport> exist."""
    open_page(page, pg["path"])
    assert page.evaluate("document.documentElement.lang"), "<html> has no lang attribute"
    assert page.evaluate("!!document.querySelector('meta[name=viewport]')"), "no <meta name=viewport> (bad on mobile)"


@pytest.mark.regression
@pytest.mark.parametrize("pg", [p for p in PAGES if p["images"]], ids=[i for p, i in zip(PAGES, IDS) if p["images"]])
def test_images_have_alt_text(page: Page, pg):
    """Every visible image has an alt attribute (screen readers need it)."""
    open_page(page, pg["path"])
    missing = page.evaluate("""() => [...document.images]
        .filter(i => i.getAttribute('alt') === null && i.getAttribute('role') !== 'presentation' && i.getAttribute('aria-hidden') !== 'true')
        .map(i => (i.currentSrc || i.src).slice(-60))""")
    assert not missing, f"{{len(missing)}} image(s) without alt: {{missing[:3]}}"


@pytest.mark.regression
@pytest.mark.parametrize("pg", [p for p in PAGES if p["inputs"]], ids=[i for p, i in zip(PAGES, IDS) if p["inputs"]])
def test_form_fields_have_labels(page: Page, pg):
    """Every visible form field has a label / aria-label / placeholder-free accessible name."""
    open_page(page, pg["path"])
    unlabeled = page.evaluate("""() => [...document.querySelectorAll('input,textarea,select')]
        .filter(e => (e.offsetWidth || e.offsetHeight) && !['hidden','submit','button','image','reset'].includes(e.type))
        .filter(e => !(e.labels && e.labels.length) && !e.getAttribute('aria-label') && !e.getAttribute('aria-labelledby') && !e.title)
        .map(e => e.type + ':' + (e.name || e.id || e.placeholder || '?'))""")
    assert not unlabeled, f"Fields without an accessible label: {{unlabeled[:5]}}"


@pytest.mark.regression
@pytest.mark.parametrize("pg", PAGES, ids=IDS)
def test_no_horizontal_scroll_on_mobile(page: Page, pg):
    """At phone width (375px) the page does not need sideways scrolling."""
    page.set_viewport_size({{"width": 375, "height": 800}})
    open_page(page, pg["path"])
    page.wait_for_load_state("load")
    overflow = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
    assert overflow <= 2, f"Page is {{overflow}}px wider than a 375px phone screen"


@pytest.mark.regression
def test_internal_links_respond(page: Page):
    """Every internal link found by the crawler answers with HTTP < 400 (GET only)."""
    broken = []
    for path in ALL_LINKS[:60]:
        r = page.request.get(BASE + path, fail_on_status_code=False, max_redirects=5)
        if r.status >= 400:
            broken.append(f"{{path}} -> {{r.status}}")
    assert not broken, "Broken links: " + "; ".join(broken[:8])


@pytest.mark.regression
@pytest.mark.skipif(not LOGIN_PAGES, reason="no login form found on the crawled pages")
def test_login_form_does_not_submit_when_empty(page: Page):
    """Empty login form: user stays on the page (no request is sent - POST is blocked in this test)."""
    pg = LOGIN_PAGES[0]
    sent = []
    page.route("**/*", lambda r: (sent.append(r.request.url), r.abort()) if r.request.method not in ("GET", "HEAD", "OPTIONS") else r.continue_())
    open_page(page, pg["path"])
    submit = page.locator("form button[type=submit], form input[type=submit], form button:not([type])").first
    submit.click()
    expect(page.locator("input[type=password]").first).to_be_visible()
    assert not sent, f"Empty form tried to submit to {{sent[:2]}} (no client-side validation?)"
'''


def generate(origin: str, pages: list, name: str, url: str, out: Path):
    code = TEMPLATE.format(date=datetime.now().strftime("%Y-%m-%d %H:%M"), name=name.replace('"', "'"), url=url,
                           n=len(pages), origin=origin, pages=pprint.pformat(pages, width=110, sort_dicts=False))
    (out / "test_auto.py").write_text(code, encoding="utf-8")
    (out / "site_map.json").write_text(json.dumps({"origin": origin, "pages": pages}, indent=1, ensure_ascii=False),
                                       encoding="utf-8")


def main():
    pid, url, name = sys.argv[1], sys.argv[2], sys.argv[3]
    out = ROOT / "generated" / pid
    out.mkdir(parents=True, exist_ok=True)
    (out / "__init__.py").write_text("", encoding="utf-8")
    try:
        log_status(out, state="crawling", pages=0, msg="Starting browser")
        origin, pages = crawl(url, out)
        if not pages:
            raise RuntimeError("Could not open any page. Check the URL / network.")
        log_status(out, state="generating", pages=len(pages), msg="Writing Playwright test files")
        generate(origin, pages, name, url, out)
        res = subprocess.run([sys.executable, "-m", "pytest", str(out), "--collect-only", "-q", "-p", "no:logging",
                              "--base-url", origin, "-o", "addopts="], capture_output=True, text=True, cwd=ROOT,
                             env={**os.environ, "TARGET_PROJECT": pid})
        m = re.search(r"(\d+)(?:/\d+)? tests? collected", res.stdout)
        log_status(out, state="ready", pages=len(pages), tests=int(m.group(1)) if m else None,
                   files=["test_auto.py", "site_map.json"], msg="Done")
    except Exception as e:  # noqa: BLE001
        log_status(out, state="failed", error=str(e)[:300])
        sys.exit(1)


if __name__ == "__main__":
    main()
