"""Site health checks ported from the old QA Testing dashboard: broken links, broken images, SEO basics, email fields, mobile menu.

Read-only and general: it works on any site. Pages are opened and looked at; links are only fetched with GET, never clicked.
Nothing is submitted. A link that could change state (log out, delete, pay, ...) is never fetched. Findings come back as cards in the
same shape as the page-quality cards, so bugs, reports and developer copy work unchanged.
"""
import re
import urllib.error
import urllib.parse
import urllib.request

from core import go, redact
import driver

MAX_PAGES = 10
MAX_INTERNAL = 40
MAX_EXTERNAL = 15
PHONE = (390, 800)
DESKTOP = (1366, 800)
UNSAFE_LINK = re.compile(r"log-?\s?out|sign-?\s?out|delete|remove|unsubscribe|cancel|logout|revoke|reset|pay|checkout|purchase|buy|download", re.I)
# Sites that refuse robots: a refusal is not a broken link.
LATE_MS = 4000                      # how long a page may take to finish drawing before something counts as missing
REFUSES_ROBOTS = (401, 403, 405, 406, 429, 451, 999)

CAUSES = {
    "s_link": ("product bug", "A link on the site leads to a page that does not exist or fails.", ["The page was moved or deleted", "A typing mistake in the link address"],
               "Frontend", "Medium", "Every internal link opens a working page"),
    "s_ext": ("product bug", "A link to another website does not answer.", ["The other site is down or the address changed", "A typing mistake in the link address"],
              "Frontend", "Low", "Every link to another site answers"),
    "s_img": ("product bug", "A picture on the page failed to load, so the user sees a broken picture.", ["The picture file was moved or deleted", "A wrong picture address"],
              "Frontend", "Medium", "Every picture loads"),
    "s_h1": ("product bug", "The page has no main heading, which hurts search ranking and screen-reader navigation.", ["Missing <h1>"], "Frontend", "Low", "Exactly one main heading (h1) per page"),
    "s_h1x": ("product bug", "The page has more than one main heading.", ["Several <h1> tags on one page"], "Frontend", "Low", "Exactly one main heading (h1) per page"),
    "s_meta": ("product bug", "The page has no description for search results.", ["Missing <meta name=description>"], "Frontend", "Low", "A page description of 50 to 160 characters"),
    "s_view": ("product bug", "The page has no viewport setting, so phones show it as a tiny desktop page.", ["Missing <meta name=viewport>"], "Frontend", "Medium", "A viewport meta tag is set"),
    "s_mail": ("product bug", "An email field accepts any text because it is not an email field.", ["The input type is text, not email", "No browser-side check on the field"],
               "Frontend", "Low", "An email field rejects text that is not an email"),
    "s_menu": ("product bug", "On a phone the menu links are hidden and no button opens them.", ["The menu button is missing on small screens", "The button has no name"],
               "Frontend", "Medium", "On a phone a menu button shows the links"),
}

LOOK_JS = """() => {
  const vis = e => { const r = e.getBoundingClientRect(), s = getComputedStyle(e); return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
  const origin = location.origin;
  const links = [...document.querySelectorAll('a[href]')].map(a => ({href: a.href, text: (a.innerText || a.getAttribute('aria-label') || '').trim().slice(0, 40)}))
    .filter(l => /^https?:/.test(l.href));
  const broken = [...document.images].filter(vis).filter(i => i.complete && i.naturalWidth === 0 && (i.currentSrc || i.src)).map(i => (i.currentSrc || i.src).split('/').pop().slice(0, 50));
  const h1 = document.querySelectorAll('h1').length;
  const desc = (document.querySelector('meta[name=description]') || {}).content || '';
  const view = !!document.querySelector('meta[name=viewport]');
  const mails = [...document.querySelectorAll('input')].filter(vis).filter(i => !['hidden', 'password', 'checkbox', 'radio', 'submit', 'button', 'file', 'number'].includes(i.type))
    .filter(i => i.type !== 'email' && /e-?mail/i.test([i.name, i.id, i.placeholder, i.autocomplete, i.getAttribute('aria-label')].join(' '))).map(i => i.name || i.id || i.placeholder || 'email');
  const navLinks = [...document.querySelectorAll('nav a[href], header a[href]')];
  const navShown = navLinks.filter(vis).length;
  return {origin, links, broken, h1, desc, view, mails, navTotal: navLinks.length, navShown};
}"""

MENU_JS = """() => {
  const vis = e => { const r = e.getBoundingClientRect(), s = getComputedStyle(e); return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
  const btns = [...document.querySelectorAll('button,[role=button]')].filter(vis).filter(b => /menu|nav|hamburger|toggle|open/i.test([b.getAttribute('aria-label'), b.getAttribute('aria-controls'), b.title, b.className, b.id].join(' ')));
  return btns.length;
}"""


def _card(key, path, detail, name=""):
    klass, en, causes, owner, sev, exp = CAUSES[key]
    steps = {"s_link": [f"Open {path}", "Click the link named in the detail", "See that the page does not open"],
             "s_ext": [f"Open {path}", "Click the link named in the detail", "See that the other site does not answer"],
             "s_img": [f"Open {path}", "Scroll to the picture named in the detail", "See the broken picture"],
             "s_menu": [f"Open {path} on a phone-sized window (390 pixels wide)", "Look for the menu links", "No button shows them"]}.get(
        key, [f"Open {path}", "Inspect the page source (developer tools)", "Look for the item named in the detail"])
    where = {"tab": name or path, "feature": "site health", "endpoint": path}
    copy = "\n".join([f"[P2] {en}", f"Class: {klass}   Owner: {owner}   Severity: {sev}", f"Where: page {path}", f"What: {detail}", "Likely causes: " + "; ".join(causes[:2]),
                      "Steps: " + "  ".join(f"{i + 1}. {s}" for i, s in enumerate(steps)), f"Expected: {exp}"])
    return {"key": key, "class": klass, "tester": en + " " + detail, "causes": causes, "owner": owner, "severity": sev, "where": where,
            "developer": {"http": None, "ms": None, "path": path, "detail": detail, "response": "", "method": "OPEN", "body": ""}, "copy": copy, "steps": steps, "expected": exp, "actual": detail}


def safe_link(href, text=""):
    """Only a plain address that cannot change anything is ever fetched."""
    u = urllib.parse.urlparse(href)
    if u.scheme not in ("http", "https") or UNSAFE_LINK.search(u.path + " " + (text or "")) or driver.never_press(text or ""):
        return False
    return True


def fetch_status(href, timeout=8):
    """HTTP status of a plain GET with no cookies, or 0 when nothing answers."""
    req = urllib.request.Request(href, headers={"User-Agent": "QA-Atlas link check"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:        # noqa: S310
            return r.status
    except urllib.error.HTTPError as e:
        return e.code
    except Exception:                                                  # noqa: BLE001
        return 0


def check_page(page, base, path, name, seen_int, seen_ext, first):
    cards, count = [], 0
    page.set_viewport_size({"width": DESKTOP[0], "height": DESKTOP[1]})
    try:
        go(page, base + path, wait_until="load", timeout=30000)
    except Exception as exc:                                           # noqa: BLE001
        raise RuntimeError(f"could not open {path}: {redact(str(exc).splitlines()[0], 120)}")
    page.wait_for_timeout(700)
    look = page.evaluate(LOOK_JS)
    if look["broken"] or look["h1"] != 1 or len(look["desc"].strip()) < 20 or not look["view"] or look["mails"]:       # a page that draws itself late is not a page without a heading
        page.wait_for_timeout(LATE_MS)
        look = page.evaluate(LOOK_JS)
    if look["broken"]:
        cards.append(_card("s_img", path, f"{len(look['broken'])} picture(s) did not load, for example {look['broken'][0]}", name))
    if look["h1"] == 0:
        cards.append(_card("s_h1", path, "no h1 on the page", name))
    elif look["h1"] > 1:
        cards.append(_card("s_h1x", path, f"{look['h1']} h1 tags on the page", name))
    if len(look["desc"].strip()) < 20:
        cards.append(_card("s_meta", path, "the description is missing or very short", name))
    if not look["view"]:
        cards.append(_card("s_view", path, "no viewport meta tag", name))
    if look["mails"]:
        cards.append(_card("s_mail", path, f"field(s) {', '.join(look['mails'][:3])} look like email fields but are not of type email", name))
    origin = look["origin"]
    for l in look["links"]:
        href = l["href"].split("#")[0]
        if not href or not safe_link(href, l["text"]):
            continue
        same = urllib.parse.urlparse(href).netloc == urllib.parse.urlparse(origin).netloc
        seen, cap = (seen_int, MAX_INTERNAL) if same else (seen_ext, MAX_EXTERNAL)
        if href in seen or len(seen) >= cap:
            continue
        seen[href] = path
        count += 1
        if same:
            try:
                code = page.context.request.get(href, timeout=15000, max_redirects=5).status
            except Exception:                                          # noqa: BLE001
                code = 0
            if code >= 400 or code == 0:
                cards.append(_card("s_link", path, f"the link \"{l['text'] or href.split('/')[-1]}\" ({urllib.parse.urlparse(href).path or '/'}) answers {code or 'nothing'}", name))
        else:
            code = fetch_status(href)
            if code == 0 or (code >= 400 and code not in REFUSES_ROBOTS):
                cards.append(_card("s_ext", path, f"the link to {urllib.parse.urlparse(href).netloc} answers {code or 'nothing'}", name))
    if first:
        page.set_viewport_size({"width": PHONE[0], "height": PHONE[1]})
        page.wait_for_timeout(400)
        shown = page.evaluate("() => [...document.querySelectorAll('nav a[href], header a[href]')].filter(e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; }).length")
        total = look["navTotal"]
        if total and shown == 0 and not page.evaluate(MENU_JS):
            cards.append(_card("s_menu", path, f"{total} menu link(s) are hidden on a phone and no menu button was found", name))
        page.set_viewport_size({"width": DESKTOP[0], "height": DESKTOP[1]})
    return cards, count


def run(page, base, screens, progress=lambda m: None, signed_out=lambda: False):
    """Check up to MAX_PAGES pages. Returns (cards, per_page_rows). signed_out() tells whether the site ended the session (and signs in again): what was seen then is not judged, the page is opened again."""
    todo, seen_paths = [], set()
    for s in screens:                       # a menu-driven site shows many screens on one address: open each address once
        key = (s.get("path") or "") + (s.get("route") or "")
        if not s.get("error") and s.get("path") and key not in seen_paths:
            seen_paths.add(key)
            todo.append(s)
    todo = todo[:MAX_PAGES]
    cards, rows, seen_int, seen_ext = [], [], {}, {}
    for i, s in enumerate(todo):
        progress(f"{i + 1}/{len(todo)} {s['path']}")
        try:
            try:
                c, n = check_page(page, base, s["path"] + (s.get("route") or ""), s.get("name", ""), seen_int, seen_ext, i == 0)
                again = bool(c) and signed_out()
            except RuntimeError:
                again = signed_out()
                if not again:
                    raise
            if again:
                c, n = check_page(page, base, s["path"] + (s.get("route") or ""), s.get("name", ""), seen_int, seen_ext, i == 0)
            rows.append({"path": s["path"], "links": n, "findings": len(c)})
            cards += c
        except RuntimeError as exc:
            rows.append({"path": s["path"], "error": str(exc), "findings": 0})
        if hasattr(progress, "emit"):
            progress.emit({"kind": "test", "id": f"SH-{i + 1}", "check": "SITE", "endpoint": s["path"], "status": "passed" if not rows[-1]["findings"] else "failed", "ms": None,
                           "http": None, "detail": f"{rows[-1]['findings']} finding(s)", "i": i + 1, "of": len(todo)})
    return cards, rows
