"""Auto test generator: kisi bhi site ko READ-ONLY crawl karke Playwright (pytest) test file banata hai.

    python studio/autogen.py <project_id> <url> <name>

Safety: crawler sirf GET bhejta hai (baaki sab abort), sirf same-site pages, kuch click/submit nahi karta.
Output: generated/<id>/test_01_*.py ... test_09_*.py + common.py + site_map.json + _status.json (progress, UI isse padhta hai).

Generated tests PDLC suite ki tarah har cheez dekhte hain: har page, har internal link, har bahari link, har menu,
har safe button, har form (khaali / galat email, bina bheje), SEO, toote images, accessibility, mobile.
"""
import ast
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
SOURCES = {"internal": {}}      # internal link target -> pages that link to it (filled by the crawl)
MAX_PAGES = int(os.getenv("AUTOGEN_MAX_PAGES", "300"))      # pages crawled in depth (every one gets the full per-page tests)
MAX_DEPTH = 12
TIME_CAP = int(os.getenv("AUTOGEN_TIME_CAP", "1800"))
MAX_LINKS = 600                                            # every internal link TARGET still gets its own test
SKIP_EXT = (".pdf", ".zip", ".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".ico", ".mp4", ".css", ".js", ".xml", ".txt")

PAGE_JS = r"""() => {
  const vis = e => !!(e.offsetWidth || e.offsetHeight || e.getClientRects().length);
  const txt = e => (e.getAttribute('aria-label') || e.innerText || e.value || e.title || '').trim().replace(/\s+/g, ' ').slice(0, 60);
  const zone = e => e.closest('header,nav') ? 'nav' : e.closest('footer') ? 'footer' : 'body';
  const fields = f => [...f.querySelectorAll('input,textarea,select')]
      .filter(i => !['hidden','submit','button','image','reset'].includes(i.type))
      .map(i => ({type: i.type || i.tagName.toLowerCase(), required: !!i.required}));
  const inputs = [...document.querySelectorAll('input,textarea,select')].filter(vis)
      .filter(e => !['hidden','submit','button','image','reset'].includes(e.type));
  return {
    title: document.title,
    lang: document.documentElement.lang || '',
    viewport: !!document.querySelector('meta[name=viewport]'),
    has_desc: !!document.querySelector('meta[name=description]'),
    has_canon: !!document.querySelector('link[rel=canonical]'),
    has_og: !!document.querySelector('meta[property="og:title"]'),
    h1_count: [...document.querySelectorAll('h1')].filter(vis).length,
    headings: [...document.querySelectorAll('h1,h2')].filter(vis).map(txt).filter(Boolean).slice(0, 2),
    links: [...document.querySelectorAll('a[href]')].map(a => ({text: txt(a), href: a.href, target: a.target, rel: a.rel, zone: zone(a)})),
    buttons: [...document.querySelectorAll('button,[role=button]')].filter(vis).map(b => ({text: txt(b), zone: zone(b),
        expanded: b.getAttribute('aria-expanded'), popup: b.getAttribute('aria-haspopup')})),
    forms: [...document.querySelectorAll('form')].map(f => ({fields: fields(f)})),
    images: document.images.length,
    inputs: inputs.length,
    password: !!document.querySelector('input[type=password]'),
    submit: (document.querySelector('form button[type=submit], form input[type=submit], form button:not([type])') || {}).innerText || ''
  };
}"""


# A project folder such as "elv-tender-ai" is not a valid Python package name (the hyphen), so pytest cannot treat it as a
# package and "from .common import *" fails with "attempted relative import with no known parent package": no test is
# collected. The fallback imports common.py straight from the folder, which works for every project name.
IMPORT_COMMON = (
    "try:\n"
    "    from .common import *  # noqa: F401,F403\n"
    "except ImportError:  # folder name is not a valid package name (for example it has a hyphen)\n"
    "    import pathlib\n"
    "    import sys\n"
    "    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))\n"
    "    from common import *  # noqa: F401,F403\n"
)


def log_status(out: Path, **kw):
    (out / "_status.json").write_text(json.dumps({**kw, "ts": time.time()}), encoding="utf-8")


def norm(url: str, origin: str):
    """Absolute URL -> path (+query, +hash route) if same site, else None. '#/x' hash routes count as pages."""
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
    internal, external, nav_links, nav_menus = {}, {}, [], []
    SOURCES["internal"].clear()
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
                page.wait_for_timeout(700)
                info = page.evaluate(PAGE_JS)
            except Exception as e:             # noqa: BLE001
                log_status(out, state="crawling", pages=len(pages), msg=f"skip {path}: {str(e)[:80]}")
                continue
            base_for_links = origin + path.split("#")[0]
            found = []
            for l in info["links"]:
                href = l["href"]
                if not href or href.startswith(("mailto:", "tel:", "javascript:")):
                    continue
                k = norm(urljoin(base_for_links, href) if not href.startswith("#/") else base_for_links + href, origin)
                if k:
                    if k != path and k not in found:
                        found.append(k)
                    if k != path and len(internal) < MAX_LINKS:
                        internal.setdefault(k, l["text"])
                    if k != path:
                        srcs = SOURCES["internal"].setdefault(k, [])
                        if path not in srcs and len(srcs) < 5:
                            srcs.append(path)
                    if l["zone"] == "nav" and l["text"] and not any(n["path"] == k and n["text"] == l["text"] for n in nav_links) \
                            and len(nav_links) < 25 and k != path:
                        nav_links.append({"text": l["text"], "path": k})
                elif urlparse(href).scheme in ("http", "https"):
                    e = external.setdefault(href.split("#")[0], {"href": href.split("#")[0], "text": l["text"],
                                                                  "target": l["target"], "rel": l["rel"], "found_on": []})
                    if path not in e["found_on"] and len(e["found_on"]) < 5:
                        e["found_on"].append(path)
            if not nav_menus:
                nav_menus = sorted({b["text"] for b in info["buttons"] if b["zone"] == "nav" and b["text"]
                                    and (b["expanded"] is not None or b["popup"])})[:8]
            forms = [{"fields": len(f["fields"]), "required": sum(1 for x in f["fields"] if x["required"]),
                      "has_email": any(x["type"] == "email" for x in f["fields"])} for f in info["forms"]]
            pages.append({"path": path, "status": resp.status if resp else None, "title": info["title"], "lang": info["lang"],
                          "viewport": info["viewport"], "has_desc": info["has_desc"], "has_canon": info["has_canon"],
                          "has_og": info["has_og"], "h1_count": info["h1_count"], "headings": info["headings"],
                          "buttons": len(info["buttons"]), "images": info["images"], "inputs": info["inputs"],
                          "password": info["password"], "submit": info["submit"].strip(), "forms": forms,
                          "links": found[:40], "js_errors": list(errs[:3])})
            if depth < MAX_DEPTH:
                for k in found:
                    if k not in seen:
                        seen.add(k)
                        queue.append((k, depth + 1))
        browser.close()
    return origin, pages, sorted(internal), list(external.values()), nav_links, nav_menus


TEMPLATE = r'''"""AUTO-GENERATED by QA Studio on __DATE__ for "__NAME__" (__URL__).

Source: read-only crawl of __N__ page(s), __NL__ internal link target(s), __NE__ external link(s).
Safe to edit. The site data lives in site_data.json ("Check for changes" updates only that file).

Read-only by design: every POST/PUT/PATCH/DELETE is ABORTED (the page cannot save or send anything), buttons that
submit/subscribe/buy/delete are never clicked, and forms are only submitted EMPTY or with an invalid e-mail to
prove they refuse to send.
"""
import json
import os
import re
import socket
import types
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

import pytest
from playwright.sync_api import Page, expect

BASE = __ORIGIN__
HOST = urlparse(BASE).netloc
PROJECT = Path(__file__).resolve().parent.name
COVERAGE = Path(__file__).resolve().parents[2] / "reports" / "projects" / PROJECT / "control_coverage.json"

# What the crawler saw (path, title, headings, SEO flags, buttons, forms, ...)
_DATA = json.loads((Path(__file__).resolve().parent / "site_data.json").read_text(encoding="utf-8"))   # "Check for changes" updates THIS file, not the tests
PAGES = _DATA["pages"]                          # what the crawler saw (path, title, headings, SEO flags, buttons, forms, ...)
INTERNAL_LINKS = _DATA["internal_links"]        # every internal link target found on the crawled pages
EXTERNAL_LINKS = _DATA["external_links"]        # every link that leaves the site (+ the pages it was found on)
INTERNAL_SOURCES = _DATA["internal_sources"]    # internal link target -> pages that contain a link to it
NAV_LINKS = _DATA["nav_links"]                  # links of the main navigation (header)
NAV_MENUS = _DATA["nav_menus"]                  # navigation buttons that open a dropdown

THIRD_PARTY = re.compile(r"google|doubleclick|googletagmanager|gstatic|clarity|bing|facebook|fbcdn|hotjar|segment|"
                         r"mixpanel|sentry|linkedin|twitter|youtube|vimeo|cloudflare|hubspot|intercom|drift", re.I)
BOT_BLOCKING = re.compile(r"linkedin|instagram|facebook|twitter|x\.com|t\.co|youtube|tiktok|medium\.com", re.I)
UNSAFE_BUTTON = re.compile(r"subscribe|submit|send|sign ?up|sign ?in|log ?in|register|buy|pay|checkout|delete|remove", re.I)
LOGIN_PAGES = [p for p in PAGES if p["password"]]
FORMS = [(p, i, f) for p in PAGES for i, f in enumerate(p["forms"]) if f["fields"]]
FORMS_REQUIRED = [(p, i, f) for p, i, f in FORMS if f["required"]]
FORMS_EMAIL = [(p, i, f) for p, i, f in FORMS if f["has_email"]]


def form_id(t):
    return f'{t[0]["path"] if t[0]["path"] != "/" else "home"}#form{t[1]}'


# ------------------------------------------------------------------ helpers
@pytest.fixture
def watch(page: Page):
    """Records JS errors, first-party console errors and failed responses; aborts (and records) every write."""
    w = types.SimpleNamespace(js_errors=[], console=[], failed=[], writes=[])

    def on_console(m):
        if m.type != "error":
            return
        url = (m.location or {}).get("url", "")
        if THIRD_PARTY.search(url) or THIRD_PARTY.search(m.text) or "net::ERR_" in m.text:
            return
        w.console.append(m.text[:160])

    def on_response(r):
        u = urlparse(r.url)
        if u.netloc == HOST and r.status >= 400 and "favicon" not in u.path:
            w.failed.append(f"{r.status} {u.path[:60]}")

    def handler(route):
        req = route.request
        if req.method not in ("GET", "HEAD", "OPTIONS"):
            if urlparse(req.url).netloc == HOST:          # analytics beacons to other sites are not "writes"
                w.writes.append(f"{req.method} {urlparse(req.url).path[:60]}")
            return route.abort()
        route.continue_()

    page.on("pageerror", lambda e: w.js_errors.append(str(e)[:160]))
    page.on("console", on_console)
    page.on("response", on_response)
    page.route("**/*", handler)
    return w


def go(page: Page, path: str):
    resp = page.goto(BASE + path, wait_until="domcontentloaded")
    try:
        page.wait_for_load_state("networkidle", timeout=8000)
    except Exception:
        pass
    return resp


def save_coverage(path: str, clicked, skipped, stuck):
    data = {}
    try:
        data = json.loads(COVERAGE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    data[path] = {"clicked": len(clicked), "skipped": len(skipped) + len(stuck), "stuck": len(stuck),
                  "skipped_names": sorted(set(skipped + stuck))[:40]}
    COVERAGE.parent.mkdir(parents=True, exist_ok=True)
    COVERAGE.write_text(json.dumps(data, indent=1), encoding="utf-8")


# ------------------------------------------------------------------ 1. every crawled page
# Pages that share a URL pattern (e.g. /blogs/<article>) are one TEMPLATE. The first 3 of a big template get the FULL
# set (buttons, mobile, headings, ...); the rest get the LIGHT but strict set (opens, errors, SEO/accessibility, images).
FULL = [p for p in PAGES if not p.get("light")]
LIGHT = [p for p in PAGES if p.get("light")]
pid = lambda p: p["path"] if p["path"] != "/" else "home"
ALL_IDS, FULL_IDS = [pid(p) for p in PAGES], [pid(p) for p in FULL]
WITH_HEADINGS = [p for p in FULL if p["headings"]]
WITH_IMAGES = [p for p in PAGES if p["images"]]
WITH_BUTTONS = [p for p in FULL if p["buttons"]]


@pytest.mark.smoke
@pytest.mark.parametrize("pg", FULL, ids=FULL_IDS)
def test_page_loads_with_expected_title(page: Page, pg):
    """Page opens (HTTP < 400) and the title is the same as when the test was generated."""
    resp = go(page, pg["path"])
    if resp is not None:
        assert resp.status < 400, f"{pg['path']} returned HTTP {resp.status}"
    if pg["title"]:
        expect(page).to_have_title(re.compile(re.escape(pg["title"])))


@pytest.mark.smoke
@pytest.mark.parametrize("pg", WITH_HEADINGS, ids=[pid(p) for p in WITH_HEADINGS])
def test_page_shows_main_heading(page: Page, pg):
    """The main heading seen at generation time is still visible."""
    go(page, pg["path"])
    expect(page.get_by_role("heading").filter(has_text=pg["headings"][0]).first).to_be_visible()


def health_issues(page: Page, watch, pg, resp):
    page.wait_for_timeout(400)
    issues = []
    if resp is not None and resp.status >= 400:
        issues.append(f"{pg['path']} returned HTTP {resp.status}")
    if not page.title().strip():
        issues.append("the page has no <title>")
    if watch.js_errors:
        issues.append(f"JavaScript errors: {watch.js_errors[:3]}")
    if watch.console:
        issues.append(f"console errors: {watch.console[:3]}")
    if watch.failed:
        issues.append(f"failed requests: {watch.failed[:5]}")
    return issues


def quality_issues(page: Page):
    """One look at the page, many checks: single <h1>, language, mobile viewport, SEO tags, safe new-tab links,
    form labels and image alt text."""
    r = page.evaluate("""() => {
      const vis = e => !!(e.offsetWidth || e.offsetHeight || e.getClientRects().length);
      const fields = [...document.querySelectorAll('input,textarea,select')].filter(vis)
        .filter(e => !['hidden','submit','button','image','reset'].includes(e.type))
        .filter(e => !(e.labels && e.labels.length) && !e.getAttribute('aria-label') && !e.getAttribute('aria-labelledby') && !e.title)
        .map(e => e.type + ':' + (e.name || e.id || e.placeholder || '?'));
      return {
        h1: [...document.querySelectorAll('h1')].filter(vis).length,
        lang: !!document.documentElement.lang,
        viewport: !!document.querySelector('meta[name=viewport]'),
        desc: !!document.querySelector('meta[name=description]'),
        canon: !!document.querySelector('link[rel=canonical]'),
        og: !!document.querySelector('meta[property="og:title"]'),
        unsafe: [...document.querySelectorAll('a[target=_blank]')].filter(a => !/noopener|noreferrer/.test(a.rel)).map(a => a.href.slice(0, 70)),
        fields: fields,
        noalt: [...document.images].filter(i => i.getAttribute('alt') === null && i.getAttribute('role') !== 'presentation'
                 && i.getAttribute('aria-hidden') !== 'true').map(i => (i.currentSrc || i.src).slice(-60))
      };
    }""")
    issues = []
    if r["h1"] == 0:
        issues.append("page has no visible <h1>")
    elif r["h1"] > 1:
        issues.append(f"page has {r['h1']} visible <h1> (expected exactly 1)")
    if not r["lang"]:
        issues.append("<html> has no lang attribute")
    if not r["viewport"]:
        issues.append("no <meta name=viewport> (bad on mobile)")
    miss = [n for n, ok in (("meta description", r["desc"]), ("canonical link", r["canon"]), ("og:title", r["og"])) if not ok]
    if miss:
        issues.append(f"missing: {', '.join(miss)}")
    if r["unsafe"]:
        issues.append(f"{len(r['unsafe'])} link(s) open a new tab without rel=noopener: {r['unsafe'][:3]}")
    if r["fields"]:
        issues.append(f"Fields without an accessible label: {r['fields'][:5]}")
    if r["noalt"]:
        issues.append(f"{len(r['noalt'])} image(s) without alt: {r['noalt'][:3]}")
    return issues


@pytest.mark.regression
@pytest.mark.parametrize("pg", FULL, ids=FULL_IDS)
def test_page_is_healthy(page: Page, watch, pg):
    """HTTP < 400, a title, no uncaught JavaScript error, no first-party console error, no failed first-party request."""
    resp = go(page, pg["path"])
    issues = health_issues(page, watch, pg, resp)
    assert not issues, "\n".join("- " + i for i in issues)


@pytest.mark.regression
@pytest.mark.parametrize("pg", FULL, ids=FULL_IDS)
def test_page_quality(page: Page, pg):
    """Accessibility / SEO / mobile basics of the page. Every problem is listed on its own line."""
    go(page, pg["path"])
    issues = quality_issues(page)
    assert not issues, f"{pg['path']}:\n" + "\n".join("- " + i for i in issues)


IMG_CHECK = """async () => {
  const imgs = [...document.images].filter(i => i.offsetParent !== null);
  const bad = [];
  for (const i of imgs) {
    i.scrollIntoView({block: 'center'});                       // lazy images only load when they come into view
    await new Promise(r => setTimeout(r, 120));
    if (!(i.complete && i.naturalWidth > 0)) await new Promise(r => setTimeout(r, 900));
    if (!(i.complete && i.naturalWidth > 0)) bad.push((i.currentSrc || i.src).slice(-70));
  }
  return bad;
}"""


@pytest.mark.regression
@pytest.mark.parametrize("pg", [p for p in FULL if p["images"]], ids=[pid(p) for p in FULL if p["images"]])
def test_no_broken_images(page: Page, pg):
    """Every visible image really loads (images are scrolled into view first, so lazy images are not false alarms)."""
    go(page, pg["path"])
    bad = page.evaluate(IMG_CHECK)
    assert not bad, f"{len(bad)} image(s) did not load on {pg['path']}: {bad[:3]}"


@pytest.mark.regression
@pytest.mark.parametrize("pg", LIGHT, ids=[pid(p) for p in LIGHT])
def test_template_page_is_sound(page: Page, watch, pg):
    """Pages of a big template (e.g. every blog article): ONE visit checks that it opens, has no errors, passes the
    accessibility/SEO checks and that every image loads. Each problem is listed on its own line."""
    resp = go(page, pg["path"])
    issues = health_issues(page, watch, pg, resp) + quality_issues(page)
    if pg["images"]:
        bad = page.evaluate(IMG_CHECK)
        if bad:
            issues.append(f"{len(bad)} image(s) did not load: {bad[:3]}")
    assert not issues, f"{pg['path']}:\n" + "\n".join("- " + i for i in issues)


@pytest.mark.regression
@pytest.mark.parametrize("pg", FULL, ids=FULL_IDS)
def test_no_horizontal_scroll_on_mobile(page: Page, pg):
    """At phone width (375px) the page does not need sideways scrolling."""
    page.set_viewport_size({"width": 375, "height": 800})
    go(page, pg["path"])
    overflow = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
    assert overflow <= 2, f"Page is {overflow}px wider than a 375px phone screen"


# ------------------------------------------------------------------ 2. every button
@pytest.mark.regression
@pytest.mark.parametrize("pg", WITH_BUTTONS, ids=[pid(p) for p in WITH_BUTTONS])
def test_every_safe_button_works(page: Page, watch, pg):
    """Clicks every visible button once (submit / subscribe / buy / delete are skipped). Nothing may crash or write."""
    go(page, pg["path"])
    sel = "button:visible, [role=button]:visible"
    total = min(page.locator(sel).count(), 150)
    clicked, skipped, stuck = [], [], []
    for i in range(total):
        el = page.locator(sel).nth(i)
        try:
            name = (el.get_attribute("aria-label") or el.inner_text() or "").strip().replace("\n", " ")[:50] or f"#{i}"
            in_form_submit = el.evaluate("e => !!e.closest('form') && (e.type === 'submit' || !e.getAttribute('type'))")
        except Exception:
            continue
        if UNSAFE_BUTTON.search(name) or in_form_submit:
            skipped.append(name)
            continue
        before_url, before_n = page.url, page.locator(sel).count()
        try:
            el.click(timeout=4000)
        except Exception:
            stuck.append(name)                       # covered by a banner / animating: noted, not a failure
            continue
        clicked.append(name)
        page.wait_for_timeout(200)
        if page.url != before_url or page.locator(sel).count() != before_n:
            go(page, pg["path"])                     # fresh start after a menu opened or the page changed
    save_coverage(pg["path"], clicked, skipped, stuck)
    assert not watch.js_errors, f"JavaScript errors after clicking buttons on {pg['path']}: {watch.js_errors[:3]}"
    assert not watch.writes, f"a click tried to change data (add it to UNSAFE_BUTTON): {watch.writes[:3]}"


# ------------------------------------------------------------------ 3. every link
INTERNAL_TO_CHECK = [p for p in INTERNAL_LINKS if p not in {q["path"] for q in PAGES}]


@pytest.mark.regression
@pytest.mark.parametrize("path", INTERNAL_TO_CHECK, ids=[p or "/" for p in INTERNAL_TO_CHECK])
def test_internal_link_opens_a_real_page(page: Page, watch, path):
    """Every internal link that was not crawled in depth still opens a real page (HTTP < 400, a title, a heading, no JavaScript error).
    Pages that WERE crawled get all their tests above."""
    resp = go(page, path)
    if resp is not None:
        assert resp.status < 400, f"{path} returned HTTP {resp.status}"
    assert page.title().strip(), f"{path} has no <title>"
    expect(page.locator("h1:visible, [role=heading]:visible").first).to_be_visible()
    assert not watch.js_errors, f"JavaScript errors on {path}: {watch.js_errors[:3]}"


@pytest.mark.regression
@pytest.mark.parametrize("link", EXTERNAL_LINKS, ids=[l["href"][:70] for l in EXTERNAL_LINKS])
def test_external_link_responds(page: Page, link):
    """Every link that leaves the site is alive. Only a REAL dead link fails (404/410, a server error, or a domain that
    does not exist). Sites that refuse robots (HTTP 403/429/999, connection reset) are skipped: we cannot tell."""
    host = urlparse(link["href"]).hostname or ""
    try:
        socket.getaddrinfo(host, 443)                       # the system resolver (the same one a browser uses)
    except OSError:
        pytest.fail(f"the domain does not exist: {host}")
    status = None
    try:
        r = page.request.get(link["href"], fail_on_status_code=False, max_redirects=5, timeout=30000,
                             headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120 Safari/537.36"})
        status = r.status
    except Exception:                                       # noqa: BLE001  (connection reset / blocked by the other site)
        try:
            req = urllib.request.Request(link["href"], headers={"User-Agent": "Mozilla/5.0 Chrome/120 Safari/537.36"})
            status = urllib.request.urlopen(req, timeout=25).status
        except urllib.error.HTTPError as e:
            status = e.code
        except Exception:                                   # noqa: BLE001
            pytest.skip(f"{host} closes the connection to automated checks; cannot verify this link")
    if status in (400, 401, 403, 405, 429, 451, 999):
        pytest.skip(f"{host} refuses automated checks (HTTP {status}); not a broken link")
    assert status < 400, f"broken link: {link['href']} answered HTTP {status}"


# ------------------------------------------------------------------ 4. navigation + menus
def reveal_nav_link(page: Page, text: str):
    """Return the VISIBLE nav link, opening whichever dropdown holds it (menus close when the mouse moves away,
    so the caller must click the link right after this returns). The same text can exist twice (one hidden)."""
    nav = page.locator("header, nav")
    find = lambda: nav.get_by_role("link", name=text, exact=True).locator("visible=true").first
    if find().count():
        return find()
    for name in NAV_MENUS:
        try:
            nav.get_by_role("button", name=name, exact=True).first.click(timeout=2000)
        except Exception:
            continue
        if find().count():
            return find()
        page.keyboard.press("Escape")
    return None


@pytest.mark.regression
@pytest.mark.parametrize("menu", NAV_MENUS, ids=NAV_MENUS)
def test_nav_menu_opens_and_closes(page: Page, watch, menu):
    """Each navigation dropdown opens (aria-expanded or new links appear) and closes with Escape."""
    go(page, "/")
    btn = page.locator("header, nav").get_by_role("button", name=menu, exact=True).first
    links_before = page.locator("header a:visible, nav a:visible").count()
    btn.click()
    page.wait_for_timeout(300)
    opened = btn.get_attribute("aria-expanded") == "true" or page.locator("header a:visible, nav a:visible").count() > links_before
    assert opened, f"clicking '{menu}' showed nothing new"
    page.keyboard.press("Escape")
    assert not watch.js_errors and not watch.writes


@pytest.mark.regression
@pytest.mark.parametrize("link", NAV_LINKS, ids=[f'{l["text"][:24]}->{l["path"]}'[:60] for l in NAV_LINKS])
def test_nav_link_leads_to_its_page(page: Page, watch, link):
    """Clicking a main-navigation link (after opening its dropdown) lands on the page it promises."""
    go(page, "/")
    target = reveal_nav_link(page, link["text"])
    if target is None:
        pytest.skip(f"'{link['text']}' is not reachable in the desktop navigation (hidden or mobile-only link)")
    target.click(no_wait_after=True)             # a slow page never fires 'load'; the URL check below is what matters
    expect(page).to_have_url(re.compile(re.escape(link["path"].split("#")[0].rstrip("/") or "/")), timeout=20000)
    expect(page.locator("h1:visible, [role=heading]:visible").first).to_be_visible()
    assert not watch.js_errors


@pytest.mark.regression
def test_mobile_menu_opens_and_shows_links(page: Page, watch):
    """At phone width the navigation hides behind a menu button; it opens and shows links."""
    page.set_viewport_size({"width": 375, "height": 800})
    go(page, "/")
    cands = page.locator("header button:visible, nav button:visible")
    btn = None
    for i in range(cands.count()):
        b = cands.nth(i)
        label = ((b.get_attribute("aria-label") or "") + " " + (b.inner_text() or "")).lower()
        if re.search(r"menu|navigation|toggle|open|hamburger", label) or not label.strip():
            btn = b
            break
    if btn is None:
        pytest.skip("no mobile menu button found")
    before = page.locator("a:visible").count()
    btn.click()
    page.wait_for_timeout(400)
    assert btn.get_attribute("aria-expanded") == "true" or page.locator("a:visible").count() > before, "mobile menu showed no links"
    assert not watch.js_errors and not watch.writes


# ------------------------------------------------------------------ 4b. completeness: nothing may be left untested
KNOWN_PATHS = {p["path"] for p in PAGES}
NOT_DEEP_TESTED = [p for p in INTERNAL_LINKS if p not in KNOWN_PATHS]       # found but never crawled (crawl limit hit)


@pytest.mark.regression
def test_every_discovered_page_has_the_full_set_of_tests():
    """Every internal page the crawler found is also crawled in depth (its buttons, links, forms, SEO...).
    Fails if the crawl was cut short (page limit / time limit) - Regenerate with a bigger limit."""
    assert not NOT_DEEP_TESTED, (f"{len(NOT_DEEP_TESTED)} page(s) were found but not tested in depth: "
                                 f"{NOT_DEEP_TESTED[:6]}")


@pytest.mark.regression
@pytest.mark.parametrize("pg", FULL, ids=FULL_IDS)
def test_page_links_only_to_pages_the_tests_know(page: Page, pg):
    """The page has no internal link to a page that these tests have never seen (a new page = untested page).
    If this fails, press Regenerate so the new page gets its tests too."""
    go(page, pg["path"])
    hrefs = page.evaluate("""() => [...new Set([...document.querySelectorAll('a[href]')].map(a => a.href))]""")
    skip_ext = (".pdf", ".zip", ".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".ico", ".mp4", ".css", ".js", ".xml", ".txt")
    known = KNOWN_PATHS | set(INTERNAL_LINKS)
    unknown = []
    for h in hrefs:
        u = urlparse(h)
        if u.netloc != HOST or u.path.lower().endswith(skip_ext):
            continue
        path = (u.path or "/") + ("?" + u.query if u.query else "")
        if path not in known and path != pg["path"]:
            unknown.append(path)
    assert not unknown, f"{pg['path']} links to {len(unknown)} page(s) the tests have never seen: {sorted(set(unknown))[:5]}"


# ------------------------------------------------------------------ 6. performance (read-only: only measures)
# Budgets follow the "poor" thresholds of Google Core Web Vitals; override them with environment variables if needed.
PERF_TTFB_MS = int(os.environ.get("PERF_TTFB_MS", "3000"))          # time until the server starts answering
PERF_LOAD_MS = int(os.environ.get("PERF_LOAD_MS", "12000"))         # page 'load' event
PERF_LCP_MS = int(os.environ.get("PERF_LCP_MS", "4000"))            # largest contentful paint (when the main content is shown)
PERF_MAX_REQUESTS = int(os.environ.get("PERF_MAX_REQUESTS", "250"))
PERF_MAX_BYTES = int(os.environ.get("PERF_MAX_BYTES", str(8_000_000)))
PERF_JS = """() => new Promise(resolve => {
  const nav = performance.getEntriesByType('navigation')[0] || {};
  const res = performance.getEntriesByType('resource');
  let lcp = 0;
  try { new PerformanceObserver(l => { for (const e of l.getEntries()) lcp = e.startTime; })
          .observe({type: 'largest-contentful-paint', buffered: true}); } catch (e) {}
  setTimeout(() => resolve({ttfb: Math.round(nav.responseStart || 0), load: Math.round(nav.loadEventEnd || 0),
      lcp: Math.round(lcp), requests: res.length, bytes: res.reduce((a, r) => a + (r.transferSize || 0), 0)}), 600);
})"""


@pytest.mark.regression
@pytest.mark.parametrize("pg", FULL, ids=FULL_IDS)
def test_page_meets_performance_budget(page: Page, pg):
    """Server answer time, load time, main-content time (LCP), number of requests and page weight stay within budget."""
    go(page, pg["path"])
    m = page.evaluate(PERF_JS)
    issues = []
    if m["ttfb"] > PERF_TTFB_MS:
        issues.append(f"the server is slow to answer: first byte after {m['ttfb']} ms (budget {PERF_TTFB_MS} ms)")
    if m["load"] > PERF_LOAD_MS:
        issues.append(f"the page takes {m['load']} ms to finish loading (budget {PERF_LOAD_MS} ms)")
    if m["lcp"] > PERF_LCP_MS:
        issues.append(f"the main content appears after {m['lcp']} ms (budget {PERF_LCP_MS} ms)")
    if m["requests"] > PERF_MAX_REQUESTS:
        issues.append(f"the page makes {m['requests']} requests (budget {PERF_MAX_REQUESTS})")
    if m["bytes"] > PERF_MAX_BYTES:
        issues.append(f"the page downloads {m['bytes'] // 1000} KB (budget {PERF_MAX_BYTES // 1000} KB)")
    assert not issues, f"{pg['path']}:\n" + "\n".join("- " + i for i in issues)


# ------------------------------------------------------------------ 7. security basics (read-only: plain GET requests)
@pytest.mark.regression
def test_site_uses_https_and_redirects_http(page: Page):
    """The site is served over https and the plain http address sends visitors to https."""
    u = urlparse(BASE)
    assert u.scheme == "https", f"the site address {BASE} is not https"
    try:
        r = page.request.get("http://" + u.netloc + "/", fail_on_status_code=False, max_redirects=5, timeout=30000)
    except Exception:                                                  # noqa: BLE001
        pytest.skip("port 80 (plain http) is closed, so nobody can reach the site without https")
    assert r.url.startswith("https://"), f"http://{u.netloc}/ does not redirect to https (it ends at {r.url})"


@pytest.mark.regression
def test_security_headers_are_present(page: Page):
    """The home page sends the standard browser-protection headers."""
    h = {k.lower(): v for k, v in page.request.get(BASE + "/", fail_on_status_code=False).headers.items()}
    csp = h.get("content-security-policy", "")
    need = [("strict-transport-security", "Strict-Transport-Security (forces https)"),
            ("x-content-type-options", "X-Content-Type-Options: nosniff (stops file-type guessing)"),
            ("referrer-policy", "Referrer-Policy (controls what other sites learn about visitors)")]
    issues = [f"missing header: {label}" for key, label in need if key not in h]
    if "x-frame-options" not in h and "frame-ancestors" not in csp:
        issues.append("missing protection against being shown inside another site's frame (X-Frame-Options or CSP frame-ancestors)")
    if "content-security-policy" not in h:
        issues.append("missing header: Content-Security-Policy (limits which scripts may run)")
    assert not issues, "Security headers of " + BASE + ":\n" + "\n".join("- " + i for i in issues)


@pytest.mark.regression
@pytest.mark.parametrize("pg", FULL, ids=FULL_IDS)
def test_no_insecure_resources_on_page(page: Page, pg):
    """An https page does not load anything over plain http (mixed content)."""
    seen = []
    page.on("request", lambda r: seen.append(r.url) if r.url.startswith("http://") else None)
    go(page, pg["path"])
    assert not seen, f"{pg['path']}:\n" + "\n".join("- loaded over plain http: " + u[:120] for u in seen[:5])


@pytest.mark.regression
def test_cookies_are_secure(page: Page):
    """Cookies the site itself sets are marked Secure (sent only over https)."""
    go(page, "/")
    analytics = re.compile(r"^(_ga|_gid|_gat|_gcl|_clck|_clsk|_fbp|_hj|ajs_)")       # set by analytics scripts, not by the site itself
    bad = [c["name"] for c in page.context.cookies()
           if HOST.split(":")[0].endswith(c["domain"].lstrip(".")) and not c["secure"] and not analytics.match(c["name"])]
    assert not bad, "Cookies without the Secure flag: " + ", ".join(bad[:8])


# ------------------------------------------------------------------ 8. site files and error pages (read-only)
@pytest.mark.regression
def test_robots_txt_exists(page: Page):
    """robots.txt exists and is a real text file (it tells search engines what they may read)."""
    r = page.request.get(BASE + "/robots.txt", fail_on_status_code=False)
    body = r.text()
    assert r.status < 400, f"/robots.txt answered HTTP {r.status}"
    assert "user-agent" in body.lower() and "<html" not in body[:300].lower(), "/robots.txt is not a valid robots file"


@pytest.mark.regression
def test_sitemap_lists_only_pages_that_are_tested(page: Page):
    """sitemap.xml exists and every page it lists is also covered by these tests (a page missing here = an untested page)."""
    robots = page.request.get(BASE + "/robots.txt", fail_on_status_code=False).text()
    m = re.search(r"(?im)^sitemap:\s*(\S+)", robots)
    url = m.group(1) if m else BASE + "/sitemap.xml"
    r = page.request.get(url, fail_on_status_code=False)
    assert r.status < 400, f"the sitemap {url} answered HTTP {r.status}"
    text = r.text()
    assert "<urlset" in text or "<sitemapindex" in text, f"{url} is not a valid sitemap"
    locs = re.findall(r"<loc>\s*(.*?)\s*</loc>", text)
    if "<sitemapindex" in text:                                        # a sitemap of sitemaps: read up to 10 children
        children, locs = locs[:10], []
        for c in children:
            locs += re.findall(r"<loc>\s*(.*?)\s*</loc>", page.request.get(c, fail_on_status_code=False).text())
    known = KNOWN_PATHS | set(INTERNAL_LINKS)
    missing = []
    for loc in locs:
        u = urlparse(loc)
        if u.netloc.replace("www.", "") == HOST.replace("www.", ""):
            path = (u.path or "/") + ("?" + u.query if u.query else "")
            if path not in known and path.rstrip("/") not in known and path + "/" not in known:
                missing.append(path)
    assert not missing, f"{len(missing)} page(s) are in the sitemap but have no tests (press Regenerate): {missing[:6]}"


@pytest.mark.regression
def test_unknown_address_shows_a_proper_404(page: Page):
    """A made-up address answers HTTP 404 (not a fake 'OK' page) and still shows the visitor a way back."""
    r = page.request.get(BASE + "/qa-check-this-page-does-not-exist-84213", fail_on_status_code=False)
    assert r.status == 404, f"an address that does not exist answered HTTP {r.status} instead of 404"
    page.goto(BASE + "/qa-check-this-page-does-not-exist-84213", wait_until="domcontentloaded")
    assert page.locator("a[href]:visible").count() > 0, "the 404 page has no link to go anywhere else"


@pytest.mark.regression
def test_www_and_non_www_end_on_one_address(page: Page):
    """With and without 'www.' the visitor ends on the same address (no duplicate site)."""
    host = HOST.split(":")[0]
    other = host[4:] if host.startswith("www.") else "www." + host
    try:
        a = page.request.get("https://" + host + "/", fail_on_status_code=False, max_redirects=5, timeout=30000)
        b = page.request.get("https://" + other + "/", fail_on_status_code=False, max_redirects=5, timeout=30000)
    except Exception:                                                  # noqa: BLE001
        pytest.skip(f"{other} does not exist, so there is no second address to compare")
    assert urlparse(a.url).netloc == urlparse(b.url).netloc, f"{host} ends at {urlparse(a.url).netloc} but {other} ends at {urlparse(b.url).netloc}"


@pytest.mark.regression
def test_favicon_is_available(page: Page):
    """The small site icon shown in the browser tab exists."""
    go(page, "/")
    href = page.evaluate("() => { const l = document.querySelector('link[rel~=icon]'); return l ? l.href : '' }") or BASE + "/favicon.ico"
    r = page.request.get(href, fail_on_status_code=False)
    assert r.status < 400, f"the site icon {href} answered HTTP {r.status}"


# ------------------------------------------------------------------ 9. keyboard accessibility
KEY_JS = """() => { const e = document.activeElement; if (!e || e === document.body) return null; const cs = getComputedStyle(e);
  return {tag: e.tagName, name: (e.getAttribute('aria-label') || e.innerText || e.getAttribute('href') || '').trim().slice(0, 40),
          ring: (cs.outlineStyle !== 'none' && parseFloat(cs.outlineWidth) > 0) || cs.boxShadow !== 'none'} }"""


@pytest.mark.regression
@pytest.mark.parametrize("pg", FULL, ids=FULL_IDS)
def test_keyboard_tab_reaches_controls(page: Page, pg):
    """Without a mouse: Tab moves through the page's controls, never gets stuck, and the focused control is visibly marked."""
    go(page, pg["path"])
    total = page.locator("a[href]:visible, button:visible, input:visible, select:visible, textarea:visible").count()
    if total == 0:
        pytest.skip("the page has no controls to tab through")
    focused = []
    for _ in range(10):
        page.keyboard.press("Tab")
        focused.append(page.evaluate(KEY_JS))
    reached = [f for f in focused if f]
    issues = []
    if len({(f["tag"], f["name"]) for f in reached}) < min(3, total):
        issues.append("the Tab key reaches fewer than 3 different controls (keyboard users cannot use the page)")
    if len(reached) >= 4 and len({(f["tag"], f["name"]) for f in reached[-4:]}) == 1:
        issues.append("keyboard focus is stuck on one control (a keyboard trap)")
    if reached and not any(f["ring"] for f in reached):
        issues.append("the focused control has no visible outline, so keyboard users cannot see where they are")
    assert not issues, f"{pg['path']}:\n" + "\n".join("- " + i for i in issues)


# ------------------------------------------------------------------ 10. tablet screen
@pytest.mark.regression
@pytest.mark.parametrize("pg", FULL, ids=FULL_IDS)
def test_no_horizontal_scroll_on_tablet(page: Page, pg):
    """At tablet width (768px) the page does not need sideways scrolling."""
    page.set_viewport_size({"width": 768, "height": 1024})
    go(page, pg["path"])
    overflow = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
    assert overflow <= 2, f"Page is {overflow}px wider than a 768px tablet screen"


# ------------------------------------------------------------------ 5. every form (nothing is ever sent)
@pytest.mark.regression
@pytest.mark.parametrize("pg,idx,form", FORMS_REQUIRED, ids=[form_id(t) for t in FORMS_REQUIRED])
def test_form_refuses_to_send_when_empty(page: Page, watch, pg, idx, form):
    """Pressing Send on an EMPTY form with required fields must not send anything (the browser/page validates first)."""
    go(page, pg["path"])
    f = page.locator("form").nth(idx)
    submit = f.locator("button[type=submit], input[type=submit], button:not([type])").first
    if submit.count() == 0:
        pytest.skip("form has no submit button")
    start = page.url
    submit.click(timeout=5000)
    page.wait_for_timeout(600)
    assert not watch.writes, f"empty form tried to send data: {watch.writes[:2]}"
    assert page.url == start, "empty form navigated away"


@pytest.mark.regression
@pytest.mark.parametrize("pg,idx,form", FORMS_EMAIL, ids=[form_id(t) for t in FORMS_EMAIL])
def test_form_rejects_an_invalid_email(page: Page, watch, pg, idx, form):
    """A made-up address ('not-an-email') is refused by validation and nothing is sent."""
    go(page, pg["path"])
    f = page.locator("form").nth(idx)
    box = f.locator("input[type=email]").first
    box.fill("not-an-email")
    submit = f.locator("button[type=submit], input[type=submit], button:not([type])").first
    if submit.count() == 0:
        pytest.skip("form has no submit button")
    submit.click(timeout=5000)
    page.wait_for_timeout(600)
    assert box.evaluate("e => e.validity.valid") is False, "the page accepts 'not-an-email' as an e-mail address"
    assert not watch.writes, f"invalid e-mail was sent: {watch.writes[:2]}"


@pytest.mark.regression
@pytest.mark.skipif(not LOGIN_PAGES, reason="no login form found on the crawled pages")
def test_login_form_does_not_submit_when_empty(page: Page, watch):
    """Empty login form: user stays on the page and nothing is sent."""
    pg = LOGIN_PAGES[0]
    go(page, pg["path"])
    page.locator("form button[type=submit], form input[type=submit], form button:not([type])").first.click()
    expect(page.locator("input[type=password]").first).to_be_visible()
    assert not watch.writes, f"Empty form tried to submit: {watch.writes[:2]}"
'''


def mark_templates(pages):
    """Group pages by URL pattern (/blogs/<slug> -> /blogs/*). In a group of more than 5 pages the first 3 stay FULL,
    the rest are LIGHT (still opened and checked, but without the click-everything and mobile tests)."""
    groups = {}
    for pg in pages:
        key = re.sub(r"/[^/]+$", "/*", pg["path"].split("?")[0]) if pg["path"].count("/") >= 2 else None
        groups.setdefault(key, []).append(pg)
    for key, members in groups.items():
        for i, pg in enumerate(members):
            pg["light"] = bool(key and len(members) > 5 and i >= 3)
    return pages


def dedupe_external(links):
    """Share links differ only by their ?query (twitter intent, linkedin share): test one per host + path."""
    seen, out = {}, []
    for l in links:
        u = urlparse(l["href"])
        key = (u.netloc, u.path if "share" in u.path or "intent" in u.path else u.path + "?" + u.query)
        if key not in seen:
            seen[key] = l
            out.append(l)
        else:                                   # same link on another page: remember that page too
            for p in l.get("found_on", []):
                if p not in seen[key]["found_on"] and len(seen[key]["found_on"]) < 5:
                    seen[key]["found_on"].append(p)
    return out


# ---------------------------------------------------------------- one big file -> modules the user can run separately
# (file stem, what the module checks, test functions in it). The stem is what the dashboard shows as the module name.
# ---------------------------------------------------------------- test case catalogue (how QA teams document tests)
# id, priority (P1 critical / P2 high / P3 medium), type, suite, title, objective, steps, expected result
CASES = {
    "test_page_loads_with_expected_title": ("TC-PAGE-001", "P1", "Functional", "smoke", "Page opens with the right title",
        "A visitor can open every page.", ["Open the page address.", "Read the browser tab title."],
        "HTTP status is below 400 and the title is the same as when the tests were generated."),
    "test_page_shows_main_heading": ("TC-PAGE-002", "P2", "UI", "smoke", "Page shows its main heading",
        "Every page shows the heading it had when the tests were generated.", ["Open the page.", "Look for the main heading."],
        "The heading text is visible."),
    "test_page_is_healthy": ("TC-PAGE-003", "P1", "Functional", "regression", "Page has no technical errors",
        "A page must not break behind the scenes.", ["Open the page.", "Watch the JavaScript console and network."],
        "No uncaught JavaScript error, no failing first-party request, HTTP below 400."),
    "test_template_page_is_sound": ("TC-PAGE-004", "P2", "Functional", "regression", "Template page (light check) is sound",
        "Pages that share a layout (e.g. blog articles) open and are free of basic problems.", ["Open the page.", "Run the quick health, SEO and image checks."],
        "No technical, accessibility, SEO or image problem."),
    "test_page_quality": ("TC-QUAL-001", "P2", "Accessibility / SEO", "regression", "Accessibility and SEO basics",
        "Every page is usable with a screen reader and readable by search engines.",
        ["Open the page.", "Check labels, alt text, language, viewport, headings, title, description, canonical link."],
        "Every form field has a label, every image has alt text, exactly one main heading, SEO tags present."),
    "test_no_broken_images": ("TC-QUAL-002", "P2", "UI", "regression", "No broken images",
        "Pictures that the page asks for really load.", ["Open the page and scroll to the bottom.", "Check every image."],
        "No image is empty or failed to load."),
    "test_every_safe_button_works": ("TC-BTN-001", "P2", "Functional", "regression", "Every safe button can be clicked",
        "Buttons on the page respond and do not break it. Buttons that send, save or delete are never clicked.",
        ["Open the page.", "Click each button that cannot change data.", "Close any dialog that opened."],
        "No JavaScript error and no write request is attempted."),
    "test_nav_menu_opens_and_closes": ("TC-NAV-001", "P2", "Functional", "regression", "Header menu opens and closes",
        "Drop-down menus in the header work.", ["Open the home page.", "Click the menu button.", "Press Escape."],
        "The menu shows its links, then closes."),
    "test_nav_link_leads_to_its_page": ("TC-NAV-002", "P1", "Functional", "regression", "Menu link leads to its page",
        "Every header link goes where it should.", ["Open the home page.", "Open the menu if needed.", "Click the link."],
        "The browser lands on the linked page without an error."),
    "test_internal_link_opens_a_real_page": ("TC-LINK-001", "P1", "Functional", "regression", "Internal link opens a real page",
        "No internal link leads to a dead end.", ["Open the linked address."], "HTTP below 400, a title and a heading."),
    "test_external_link_responds": ("TC-LINK-002", "P3", "Links", "regression", "External link is alive",
        "Links that leave the site are not dead.", ["Request the linked address."],
        "The other site answers below 400. Sites that block automated checks are skipped, not failed."),
    "test_form_refuses_to_send_when_empty": ("TC-FORM-001", "P1", "Validation", "regression", "Empty form is refused",
        "A form cannot be sent with required fields empty. Nothing is ever sent.", ["Open the page.", "Press the form's send button with nothing filled in."],
        "The page stays where it is and no data is sent."),
    "test_form_rejects_an_invalid_email": ("TC-FORM-002", "P1", "Validation", "regression", "Invalid e-mail is refused",
        "An e-mail box accepts only a real e-mail address.", ["Type 'not-an-email' in the e-mail box."],
        "The browser marks the value as invalid and nothing is sent."),
    "test_login_form_does_not_submit_when_empty": ("TC-FORM-003", "P1", "Security", "regression", "Login does not submit when empty",
        "A login form cannot be submitted without credentials.", ["Open the login page.", "Press Sign in with empty fields."],
        "No request is sent."),
    "test_no_horizontal_scroll_on_mobile": ("TC-MOB-001", "P2", "Responsive", "regression", "No sideways scrolling on a phone",
        "Pages fit a 375 px wide phone screen.", ["Open the page at 375 px width."], "The page is not wider than the screen."),
    "test_mobile_menu_opens_and_shows_links": ("TC-MOB-002", "P2", "Responsive", "regression", "Mobile menu works",
        "The phone menu opens and shows links.", ["Open the home page at phone width.", "Tap the menu button."], "The menu opens and shows links."),
    "test_every_discovered_page_has_the_full_set_of_tests": ("TC-CMP-001", "P1", "Completeness", "regression", "Every page found is tested",
        "No page is left without tests.", ["Compare the pages found with the pages tested."], "Every page found is covered in depth."),
    "test_page_links_only_to_pages_the_tests_know": ("TC-CMP-002", "P2", "Completeness", "regression", "No unknown page is linked",
        "A new page on the site is noticed.", ["Open the page.", "List its internal links."], "Every internal link is a page the tests know. If not, Regenerate."),
    "test_page_meets_performance_budget": ("TC-PERF-001", "P2", "Performance", "regression", "Page meets its performance budget",
        "Pages answer and show their content fast enough.", ["Open the page.", "Measure server answer time, load time, main-content time, requests and weight."],
        "Every measurement is inside the budget (server 3 s, load 12 s, main content 4 s, 250 requests, 8 MB)."),
    "test_site_uses_https_and_redirects_http": ("TC-SEC-001", "P1", "Security", "regression", "Site is https-only",
        "Visitors always end up on the secure address.", ["Open the plain http address."], "It redirects to https."),
    "test_security_headers_are_present": ("TC-SEC-002", "P2", "Security", "regression", "Security headers are present",
        "The server asks browsers to protect visitors.", ["Request the home page.", "Read the response headers."],
        "HSTS, nosniff, Referrer-Policy, frame protection and Content-Security-Policy are present."),
    "test_no_insecure_resources_on_page": ("TC-SEC-003", "P2", "Security", "regression", "No insecure (http) content on a page",
        "A secure page does not load anything over plain http.", ["Open the page.", "Watch every request."], "No request uses http://."),
    "test_cookies_are_secure": ("TC-SEC-004", "P3", "Security", "regression", "Cookies are marked Secure",
        "Cookies are only sent over https.", ["Open the home page.", "Read the cookies the site sets."], "Every cookie has the Secure flag."),
    "test_robots_txt_exists": ("TC-SITE-001", "P3", "SEO", "regression", "robots.txt exists",
        "Search engines can read the site's rules.", ["Open /robots.txt."], "A valid robots file is returned."),
    "test_sitemap_lists_only_pages_that_are_tested": ("TC-SITE-002", "P2", "SEO", "regression", "sitemap.xml is valid and fully tested",
        "The sitemap works and no page in it is left untested.", ["Open the sitemap.", "Compare its pages with the pages under test."],
        "The sitemap is valid XML and every page in it has tests."),
    "test_unknown_address_shows_a_proper_404": ("TC-SITE-003", "P2", "Functional", "regression", "Unknown address shows a proper 404",
        "A mistyped address gives a clear 'not found' page.", ["Open an address that does not exist."], "HTTP 404 and a link to go somewhere else."),
    "test_www_and_non_www_end_on_one_address": ("TC-SITE-004", "P3", "SEO", "regression", "www and non-www are the same site",
        "There is one official address.", ["Open the address with and without www."], "Both end on the same address."),
    "test_favicon_is_available": ("TC-SITE-005", "P3", "UI", "regression", "Site icon (favicon) exists",
        "The browser tab shows the site icon.", ["Find the icon address.", "Request it."], "It is returned without an error."),
    "test_keyboard_tab_reaches_controls": ("TC-A11Y-001", "P2", "Accessibility", "regression", "Page works with the keyboard only",
        "People who cannot use a mouse can move through the page.", ["Open the page.", "Press Tab ten times."],
        "Focus moves through different controls, never gets stuck, and is visibly marked."),
    "test_no_horizontal_scroll_on_tablet": ("TC-MOB-003", "P2", "Responsive", "regression", "No sideways scrolling on a tablet",
        "Pages fit a 768 px wide tablet screen.", ["Open the page at 768 px width."], "The page is not wider than the screen."),
}
PRIORITY_MARK = {"P1": "p1", "P2": "p2", "P3": "p3"}


def case_catalogue_md(out: Path, name: str, url: str, counts: dict, modules: dict):
    """TEST_CASES.md: one row per test case (ID, priority, type, suite, steps, expected) like a QA team's test case document."""
    L = [f"# Test case catalogue - {name}", "", f"Site: {url}", "",
         "Priority: **P1** critical (must pass), **P2** high, **P3** medium. Suite: **smoke** (quick sanity) or **regression** (full).",
         "Every case runs for every page / link / form it applies to; the number of runs is in the last column.", "",
         "| ID | Module | Priority | Type | Suite | Title | Runs |", "|---|---|---|---|---|---|---|"]
    for fn, (cid, pr, typ, suite, title, *_r) in sorted(CASES.items(), key=lambda kv: kv[1][0]):
        if fn in modules:
            L.append(f"| {cid} | {modules[fn]} | {pr} | {typ} | {suite} | {title} | {counts.get(fn, 'n/a')} |")
    L.append("")
    for fn, (cid, pr, typ, suite, title, objective, steps, expected) in sorted(CASES.items(), key=lambda kv: kv[1][0]):
        if fn not in modules:
            continue
        L += [f"## {cid} - {title}", "", f"- **Priority:** {pr}   **Type:** {typ}   **Suite:** {suite}",
              f"- **Module:** {modules[fn]}", f"- **Objective:** {objective}", "- **Steps:**"]
        L += [f"  {i}. {st}" for i, st in enumerate(steps, 1)]
        L += [f"- **Expected result:** {expected}", f"- **Automated as:** `{fn}`", ""]
    (out / "TEST_CASES.md").write_text("\n".join(L), encoding="utf-8")


MODULES = [
    ("test_01_pages_and_health", "Every page opens, has its title and main heading, no JavaScript/console/network errors.",
     ["test_page_loads_with_expected_title", "test_page_shows_main_heading", "test_page_is_healthy", "test_template_page_is_sound"]),
    ("test_02_quality_seo_accessibility", "Accessibility, SEO and image checks of every page.",
     ["test_page_quality", "test_no_broken_images"]),
    ("test_03_buttons", "Every safe button on every page is clicked (nothing is ever sent or saved).",
     ["test_every_safe_button_works"]),
    ("test_04_navigation_menus", "Header menus open/close and every menu link leads to its page.",
     ["test_nav_menu_opens_and_closes", "test_nav_link_leads_to_its_page"]),
    ("test_05_internal_links", "Internal links that were not crawled in depth still open a real page.",
     ["test_internal_link_opens_a_real_page"]),
    ("test_06_external_links", "Every link that leaves the site is alive.",
     ["test_external_link_responds"]),
    ("test_07_forms", "Forms refuse to send when empty / with a bad e-mail (nothing is submitted).",
     ["test_form_refuses_to_send_when_empty", "test_form_rejects_an_invalid_email", "test_login_form_does_not_submit_when_empty"]),
    ("test_08_mobile", "Phone and tablet screens: no sideways scrolling, mobile menu works.",
     ["test_no_horizontal_scroll_on_mobile", "test_no_horizontal_scroll_on_tablet", "test_mobile_menu_opens_and_shows_links"]),
    ("test_10_performance", "Speed: server answer time, load time, main-content time, requests and page weight.",
     ["test_page_meets_performance_budget"]),
    ("test_11_security", "Security basics: https, protection headers, no insecure content, secure cookies (read-only).",
     ["test_site_uses_https_and_redirects_http", "test_security_headers_are_present", "test_no_insecure_resources_on_page", "test_cookies_are_secure"]),
    ("test_12_site_files_and_errors", "robots.txt, sitemap.xml, 404 page, www redirect, favicon.",
     ["test_robots_txt_exists", "test_sitemap_lists_only_pages_that_are_tested", "test_unknown_address_shows_a_proper_404",
      "test_www_and_non_www_end_on_one_address", "test_favicon_is_available"]),
    ("test_13_keyboard_accessibility", "Keyboard-only use: Tab order, no keyboard trap, visible focus.",
     ["test_keyboard_tab_reaches_controls"]),
    ("test_09_completeness", "Nothing is left untested: every page found was crawled, no unknown page is linked.",
     ["test_every_discovered_page_has_the_full_set_of_tests", "test_page_links_only_to_pages_the_tests_know"]),
]


def split_into_modules(code: str, out: Path, name: str, url: str, data: dict):
    """Writes common.py (data + helpers + fixtures) and one test_NN_*.py per module. Raises if any test function would be lost.
    A test whose data set is empty (e.g. no forms on the site) is left out instead of showing up as a 'skipped' row."""
    import ast
    tree = ast.parse(code)
    lines = code.split("\n")
    where, tests = {}, {}
    for stem, _doc, names in MODULES:
        for n in names:
            where[n] = stem
    blank = set()
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name.startswith("test_"):
            first = min([d.lineno for d in node.decorator_list] + [node.lineno])
            tests[node.name] = (first, node.end_lineno)
            blank.update(range(first - 1, node.end_lineno))
    unknown = [n for n in tests if n not in where]
    if unknown:                                   # a new test function nobody put in a module must still run
        MODULES.append(("test_10_other", "Other checks.", unknown))
        for n in unknown:
            where[n] = "test_10_other"
    needs = {"test_template_page_is_sound": data["light"], "test_every_safe_button_works": data["buttons"],
             "test_form_refuses_to_send_when_empty": data["forms_required"], "test_form_rejects_an_invalid_email": data["forms_email"],
             "test_login_form_does_not_submit_when_empty": data["login"], "test_internal_link_opens_a_real_page": data["internal_extra"],
             "test_external_link_responds": data["external"], "test_nav_menu_opens_and_closes": data["menus"],
             "test_nav_link_leads_to_its_page": data["nav_links"]}
    common_lines = [l if i not in blank else "" for i, l in enumerate(lines)]
    import re as _re
    common = _re.sub(r"\n{4,}", "\n\n\n", "\n".join(common_lines))
    top = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)) and not node.name.startswith("test_"):
            top.append(node.name)
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            top += [n.id for t in targets for n in ast.walk(t) if isinstance(n, ast.Name)]     # also  A, B = ...
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            top += [a.asname or a.name.split(".")[0] for a in node.names]
    common = common.rstrip() + "\n\n\n__all__ = " + repr(sorted(set(top))) + "\n"
    (out / "common.py").write_text(common, encoding="utf-8")
    for old in out.glob("test_*.py"):
        old.unlink()
    written, kept = [], set()
    for stem, doc, names in MODULES:
        body = []
        for n in names:
            if n in tests and (n not in needs or needs[n]):
                a, b = tests[n]
                src = "\n".join(lines[a - 1:b])
                if n in CASES:
                    cid, pr, typ, suite, title, *_r = CASES[n]
                    tag = re.sub(r"[^a-z0-9]+", "_", typ.lower()).strip("_")
                    src = (f"# {cid} | {pr} | {typ} | {suite} | {title}\n@pytest.mark.tc({cid!r})\n@pytest.mark.{PRIORITY_MARK[pr]}\n"
                           f"@pytest.mark.{tag}\n" + src)
                body.append(src)
                kept.add(n)
        if not body:
            continue
        head = (f'"""{doc}\n\nAUTO-GENERATED by QA Studio for "{name}" ({url}). Shared data and helpers: common.py.\n'
                f'Run just this module from the dashboard (Test explorer) or: pytest generated/{out.name}/{stem}.py\n"""\n'
                + IMPORT_COMMON)
        (out / f"{stem}.py").write_text(head + "\n\n" + "\n\n\n".join(body) + "\n", encoding="utf-8")
        written.append(f"{stem}.py")
    dropped = [n for n in tests if n not in kept]
    case_catalogue_md(out, name, url, data.get("counts", {}), {n: st for st, _d, ns in MODULES for n in ns if n in kept})
    lost = [n for n in dropped if n in needs and needs[n]]
    if lost:
        raise RuntimeError(f"internal error: tests lost while splitting: {lost}")
    return written, dropped


def generate(origin, pages, internal, external, nav_links, nav_menus, name, url, out: Path):
    if os.getenv("AUTOGEN_LIGHT_TEMPLATES") == "1":      # demo hosting: big templates (e.g. blog articles) get a lighter set
        pages = mark_templates(pages)
    else:                                                # default: EVERY page gets the full set of tests
        for pg in pages:
            pg["light"] = False
    external = dedupe_external(external)
    fmt = lambda obj: pprint.pformat(obj, width=110, sort_dicts=False)
    code = (TEMPLATE.replace("__DATE__", datetime.now().strftime("%Y-%m-%d %H:%M")).replace("__NAME__", name.replace('"', "'"))
            .replace("__URL__", url).replace("__NL__", str(len(internal))).replace("__NE__", str(len(external)))
            .replace("__N__", str(len(pages))).replace("__ORIGIN__", repr(origin)).replace("__PAGES__", fmt(pages))
            .replace("__SOURCES__", fmt(SOURCES["internal"])).replace("__INTERNAL__", fmt(internal)).replace("__EXTERNAL__", fmt(external))
            .replace("__NAV__", fmt(nav_links)).replace("__MENUS__", fmt(nav_menus)))
    for old in (out / "test_auto.py",):
        if old.exists():
            old.unlink()
    internal_set = {p["path"] for p in pages}
    files, dropped = split_into_modules(code, out, name, url, {
        "light": any(p.get("light") for p in pages), "buttons": any(p["buttons"] for p in pages if not p.get("light")),
        "forms_required": any(f["required"] for p in pages for f in p["forms"] if f["fields"]),
        "forms_email": any(f["has_email"] for p in pages for f in p["forms"] if f["fields"]),
        "login": any(p["password"] for p in pages), "internal_extra": any(i not in internal_set for i in internal),
        "external": bool(external), "menus": bool(nav_menus), "nav_links": bool(nav_links)})
    (out / "site_data.json").write_text(json.dumps({"pages": pages, "internal_links": internal, "external_links": external,
                                                    "internal_sources": SOURCES["internal"], "nav_links": nav_links, "nav_menus": nav_menus},
                                                   indent=1, ensure_ascii=False), encoding="utf-8")
    (out / "_modules.json").write_text(json.dumps({"files": files, "left_out_no_data": dropped,
                                                   "map": {n: st for st, _d, ns in MODULES for n in ns if n not in dropped}}, indent=1), encoding="utf-8")
    (out / "site_map.json").write_text(json.dumps({"origin": origin, "pages": pages, "internal_links": internal,
                                                   "external_links": external, "nav_links": nav_links, "nav_menus": nav_menus},
                                                  indent=1, ensure_ascii=False), encoding="utf-8")


# ----------------------------------------------------------------------------- Smart Update (check for changes -> review -> apply)
DATA_NAMES = ["PAGES", "INTERNAL_LINKS", "EXTERNAL_LINKS", "INTERNAL_SOURCES", "NAV_LINKS", "NAV_MENUS"]
DATA_KEYS = {"PAGES": "pages", "INTERNAL_LINKS": "internal_links", "EXTERNAL_LINKS": "external_links",
             "INTERNAL_SOURCES": "internal_sources", "NAV_LINKS": "nav_links", "NAV_MENUS": "nav_menus"}
WATCHED = [("title", "Page title"), ("headings", "Headings"), ("status", "HTTP status"), ("h1_count", "Number of main headings (h1)")]


def migrate_to_data_file(out: Path) -> bool:
    """One-time migration of an older generated project: the crawl data moves from common.py into site_data.json.
    Test code, manual edits and test case IDs are left untouched."""
    data_file, common = out / "site_data.json", out / "common.py"
    if data_file.exists() or not common.exists():
        return False
    code = common.read_text(encoding="utf-8")
    tree = ast.parse(code)
    data, spans = {}, []
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name) and node.targets[0].id in DATA_KEYS:
            data[DATA_KEYS[node.targets[0].id]] = ast.literal_eval(node.value)
            spans.append((node.lineno, node.end_lineno))
    if len(data) != len(DATA_KEYS):
        return False
    data_file.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    lines = code.split("\n")
    first = spans[0][0] - 1
    drop = set()
    for a, b in spans:
        drop.update(range(a - 1, b))
    loader = [l for l in TEMPLATE.split("\n") if l.startswith(("_DATA = ", "PAGES = _", "INTERNAL_LINKS = _", "EXTERNAL_LINKS = _", "INTERNAL_SOURCES = _", "NAV_LINKS = _", "NAV_MENUS = _"))]
    out_lines = []
    for i, l in enumerate(lines):
        if i == first:
            out_lines += loader
        if i not in drop:
            out_lines.append(l)
    common.write_text("\n".join(out_lines), encoding="utf-8")
    return True


def _load_data(out: Path) -> dict:
    return json.loads((out / "site_data.json").read_text(encoding="utf-8"))


def diff_site(old: dict, new: dict):
    """What changed between the saved site data and a fresh crawl. Returns a list of review items."""
    items = []
    op, np_ = {p["path"]: p for p in old["pages"]}, {p["path"]: p for p in new["pages"]}
    for path, pg in np_.items():
        if path not in op:
            items.append({"id": "page:" + path, "kind": "Page", "change": "added", "label": path, "detail": pg.get("title") or "(no title)",
                          "note": "New page. Adding it creates the full set of tests for it.", "default": "apply"})
    for path, pg in op.items():
        if path not in np_:
            items.append({"id": "page:" + path, "kind": "Page", "change": "removed", "label": path, "detail": pg.get("title") or "",
                          "note": "Not found in this crawl. Kept until you confirm - the site may just have been down. Removing it deletes its tests.",
                          "default": "ignore"})
        else:
            for key, nice in WATCHED:
                if pg.get(key) != np_[path].get(key):
                    items.append({"id": f"change:{path}:{key}", "kind": "Page", "change": "changed", "label": path, "field": nice,
                                  "old": pg.get(key), "new": np_[path].get(key), "key": key,
                                  "note": f"{nice} changed. This could be a bug on the site. Accept only if the change is intended - it becomes the new expected value.",
                                  "default": "ignore"})
    oi, ni = set(old["internal_links"]), set(new["internal_links"])
    for l in sorted(ni - oi - set(np_)):
        items.append({"id": "ilink:" + l, "kind": "Internal link", "change": "added", "label": l, "detail": "", "note": "New link target found.", "default": "apply"})
    for l in sorted(oi - ni - set(op)):
        items.append({"id": "ilink:" + l, "kind": "Internal link", "change": "removed", "label": l, "detail": "", "note": "Link target no longer found.", "default": "ignore"})
    oe, ne = {l["href"]: l for l in old["external_links"]}, {l["href"]: l for l in new["external_links"]}
    for h in sorted(set(ne) - set(oe)):
        items.append({"id": "elink:" + h, "kind": "External link", "change": "added", "label": h, "detail": "", "note": "New outgoing link.", "default": "apply"})
    for h in sorted(set(oe) - set(ne)):
        items.append({"id": "elink:" + h, "kind": "External link", "change": "removed", "label": h, "detail": "", "note": "Outgoing link no longer found.", "default": "ignore"})
    return items


def run_update(pid: str, url: str, name: str):
    out = ROOT / "generated" / pid
    old_status = {}
    try:
        old_status = json.loads((out / "_status.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    try:
        migrate_to_data_file(out)
        if not (out / "site_data.json").exists():
            raise RuntimeError("This project is in the old format. Use Regenerate once.")
        log_status(out, state="crawling", pages=0, msg="Checking the site for changes (your tests are not touched)")
        origin, pages, internal, external, nav_links, nav_menus = crawl(url, out)
        if not pages:
            raise RuntimeError("Could not open any page. Nothing was changed.")
        for pg in pages:
            pg["light"] = False
        fresh = {"pages": pages, "internal_links": internal, "external_links": dedupe_external(external),
                 "internal_sources": SOURCES["internal"], "nav_links": nav_links, "nav_menus": nav_menus}
        items = diff_site(_load_data(out), fresh)
        (out / "_update_data.json").write_text(json.dumps(fresh, ensure_ascii=False), encoding="utf-8")
        summary = {k: sum(1 for i in items if i["change"] == k) for k in ("added", "removed", "changed")}
        (out / "_update.json").write_text(json.dumps({"state": "ready", "ts": time.time(), "summary": summary, "items": items}, ensure_ascii=False, indent=1), encoding="utf-8")
        log_status(out, **{**{k: v for k, v in old_status.items() if k not in ("ts", "state", "msg")}, "state": "ready", "msg": "Check finished", "update": summary})
    except Exception as e:  # noqa: BLE001
        (out / "_update.json").write_text(json.dumps({"state": "failed", "error": str(e)[:300], "ts": time.time()}), encoding="utf-8")
        log_status(out, **{**{k: v for k, v in old_status.items() if k not in ("ts", "state", "msg")}, "state": "ready", "msg": "Check failed: " + str(e)[:120]})
        sys.exit(1)


def refresh_counts(out: Path, pid: str, name: str, url: str, origin: str):
    res = subprocess.run([sys.executable, "-m", "pytest", str(out), "--collect-only", "-q", "-p", "no:logging", "--base-url", origin, "-o", "addopts="],
                         capture_output=True, text=True, cwd=ROOT, env={**os.environ, "TARGET_PROJECT": pid})
    m = re.search(r"(\d+)(?:/\d+)? tests? collected", res.stdout)
    counts = {}
    for ln in res.stdout.splitlines():
        mm = re.search(r"::(test_\w+)", ln)
        if mm:
            counts[mm.group(1)] = counts.get(mm.group(1), 0) + 1
    try:
        mp = json.loads((out / "_modules.json").read_text(encoding="utf-8")).get("map", {})
        case_catalogue_md(out, name, url, counts, mp)
    except (OSError, ValueError):
        pass
    return int(m.group(1)) if m else None


def run_apply(pid: str, url: str, name: str):
    """Applies ONLY the changes the user approved (_update_decisions.json = list of item ids)."""
    out = ROOT / "generated" / pid
    approved = set(json.loads((out / "_update_decisions.json").read_text(encoding="utf-8")))
    update = json.loads((out / "_update.json").read_text(encoding="utf-8"))
    fresh = json.loads((out / "_update_data.json").read_text(encoding="utf-8"))
    data = _load_data(out)
    log_status(out, state="generating", msg="Applying the approved changes")
    pages = {p["path"]: p for p in data["pages"]}
    fp = {p["path"]: p for p in fresh["pages"]}
    applied = []
    for it in update["items"]:
        if it["id"] not in approved:
            continue
        kind, ch = it["kind"], it["change"]
        if kind == "Page" and ch == "added" and it["label"] in fp:
            pages[it["label"]] = fp[it["label"]]
        elif kind == "Page" and ch == "removed":
            pages.pop(it["label"], None)
        elif kind == "Page" and ch == "changed" and it["label"] in pages and it["label"] in fp:
            pages[it["label"]][it["key"]] = fp[it["label"]].get(it["key"])
        elif kind == "Internal link":
            s = set(data["internal_links"])
            (s.add if ch == "added" else s.discard)(it["label"])
            data["internal_links"] = sorted(s)
            if ch == "added":
                data["internal_sources"][it["label"]] = fresh["internal_sources"].get(it["label"], [])
        elif kind == "External link":
            cur = {l["href"]: l for l in data["external_links"]}
            if ch == "added":
                cur[it["label"]] = next((l for l in fresh["external_links"] if l["href"] == it["label"]), {"href": it["label"], "found_on": []})
            else:
                cur.pop(it["label"], None)
            data["external_links"] = list(cur.values())
        else:
            continue
        applied.append(it)
    data["pages"] = list(pages.values())
    (out / "site_data.json").write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    try:
        sm = json.loads((out / "site_map.json").read_text(encoding="utf-8"))
        sm.update({"pages": data["pages"], "internal_links": data["internal_links"], "external_links": data["external_links"]})
        (out / "site_map.json").write_text(json.dumps(sm, indent=1, ensure_ascii=False), encoding="utf-8")
    except (OSError, ValueError):
        pass
    log_path = out / "update_log.json"
    try:
        log = json.loads(log_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        log = []
    log.append({"when": datetime.now().strftime("%Y-%m-%d %H:%M"), "applied": [{k: i.get(k) for k in ("kind", "change", "label", "field", "old", "new")} for i in applied],
                "ignored": len(update["items"]) - len(applied)})
    log_path.write_text(json.dumps(log, indent=1, ensure_ascii=False), encoding="utf-8")
    for f in ("_update.json", "_update_data.json", "_update_decisions.json"):
        (out / f).unlink(missing_ok=True)
    origin = json.loads((out / "site_map.json").read_text(encoding="utf-8")).get("origin", url)
    tests = refresh_counts(out, pid, name, url, origin)
    log_status(out, state="ready", pages=len(data["pages"]), links=len(data["internal_links"]), external=len(data["external_links"]), tests=tests,
               files=sorted(p.name for p in out.glob("test_*.py")) + ["common.py", "TEST_CASES.md", "site_data.json"],
               msg=f"Applied {len(applied)} change(s)")


def main():
    if sys.argv[1] in ("update", "apply"):
        (run_update if sys.argv[1] == "update" else run_apply)(sys.argv[2], sys.argv[3], sys.argv[4])
        return
    pid, url, name = sys.argv[1], sys.argv[2], sys.argv[3]
    out = ROOT / "generated" / pid
    out.mkdir(parents=True, exist_ok=True)
    (out / "__init__.py").write_text("", encoding="utf-8")
    try:
        log_status(out, state="crawling", pages=0, msg="Starting browser")
        origin, pages, internal, external, nav_links, nav_menus = crawl(url, out)
        if not pages:
            raise RuntimeError("Could not open any page. Check the URL / network.")
        log_status(out, state="generating", pages=len(pages), msg="Writing Playwright test files")
        generate(origin, pages, internal, external, nav_links, nav_menus, name, url, out)
        res = subprocess.run([sys.executable, "-m", "pytest", str(out), "--collect-only", "-q", "-p", "no:logging",
                              "--base-url", origin, "-o", "addopts="], capture_output=True, text=True, cwd=ROOT,
                             env={**os.environ, "TARGET_PROJECT": pid})
        m = re.search(r"(\d+)(?:/\d+)? tests? collected", res.stdout)
        counts = {}
        for ln in res.stdout.splitlines():                       # how many times each test case runs -> TEST_CASES.md
            mm = re.search(r"::(test_\w+)", ln)
            if mm:
                counts[mm.group(1)] = counts.get(mm.group(1), 0) + 1
        try:
            mp = json.loads((out / "_modules.json").read_text(encoding="utf-8")).get("map", {})
            case_catalogue_md(out, name, url, counts, mp)
        except (OSError, ValueError):
            pass
        log_status(out, state="ready", pages=len(pages), links=len(internal), external=len(external),
                   tests=int(m.group(1)) if m else None, files=sorted(p.name for p in out.glob("test_*.py")) + ["common.py", "TEST_CASES.md", "site_map.json"], msg="Done")
    except Exception as e:  # noqa: BLE001
        log_status(out, state="failed", error=str(e)[:300])
        sys.exit(1)


if __name__ == "__main__":
    main()
