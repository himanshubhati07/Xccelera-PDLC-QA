"""Site health checks ported from the old QA Testing dashboard: broken links, broken images, SEO basics, email fields, mobile menu.

Read-only and general: it works on any site. Pages are opened and looked at; links are only fetched with GET, never clicked.
Nothing is submitted. A link that could change state (log out, delete, pay, ...) is never fetched. Findings come back as cards in the
same shape as the page-quality cards, so bugs, reports and developer copy work unchanged.
"""
import re
import ssl
import urllib.error
import urllib.parse
import urllib.request

from core import go, redact, snap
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
    "s_https": ("security", "The site is opened over plain http, so everything a visitor types and reads can be seen by others on the same network.", ["The site has no HTTPS certificate", "http is not forwarded to https"],
                "DevOps", "High", "The site opens over https"),
    "s_hsts": ("security", "The site does not tell browsers to always use https (no Strict-Transport-Security header).", ["The header is not set on the server"], "DevOps", "Low",
               "Strict-Transport-Security is sent"),
    "s_csp": ("security", "The site has no Content-Security-Policy, so a script injected by an attacker is not held back by the browser.", ["The header is not set on the server"], "DevOps", "Low",
              "Content-Security-Policy is sent"),
    "s_frame": ("security", "Other websites may show this site inside their own page (clickjacking): no X-Frame-Options and no frame-ancestors rule.", ["The header is not set on the server"],
                "DevOps", "Medium", "X-Frame-Options or frame-ancestors is sent"),
    "s_sniff": ("security", "The browser may guess a file's type instead of trusting the server (no X-Content-Type-Options: nosniff).", ["The header is not set on the server"], "DevOps", "Low",
                "X-Content-Type-Options: nosniff is sent"),
    "s_cookie": ("security", "A cookie is set without the protections that keep it away from scripts and other sites.", ["Cookie set without Secure / HttpOnly / SameSite"], "Backend", "Medium",
                 "Cookies are Secure, HttpOnly and SameSite"),
    "s_mixed": ("security", "A secure (https) page loads something over plain http, which weakens the whole page.", ["A script, picture or style is linked with an http:// address"], "Frontend", "Medium",
                "A secure page loads only secure files"),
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


def _card(key, path, detail, name="", table=None, feature="site health"):
    klass, en, causes, owner, sev, exp = (table or CAUSES)[key]
    steps = {"s_link": [f"Open {path}", "Click the link named in the detail", "See that the page does not open"],
             "s_ext": [f"Open {path}", "Click the link named in the detail", "See that the other site does not answer"],
             "s_img": [f"Open {path}", "Scroll to the picture named in the detail", "See the broken picture"],
             "s_menu": [f"Open {path} on a phone-sized window (390 pixels wide)", "Look for the menu links", "No button shows them"]}.get(
        key, [f"Open {path}", "Inspect the page source (developer tools)", "Look for the item named in the detail"])
    where = {"tab": name or path, "feature": feature, "endpoint": path}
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


BROWSER_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36 QA-Atlas-link-check"


def _get(href, timeout, ctx=None):
    req = urllib.request.Request(href, headers={"User-Agent": BROWSER_UA, "Accept": "text/html,*/*"})
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:   # noqa: S310
            return r.status, ""
    except urllib.error.HTTPError as e:
        return e.code, ""
    except Exception as exc:                                           # noqa: BLE001
        return 0, str(getattr(exc, "reason", exc))


def fetch_status(href, timeout=8):
    """HTTP status of a plain GET with no cookies, or 0 when nothing answers.

    Only a real “no answer” counts as 0. A certificate this computer cannot check (a company network or antivirus that
    inspects https, or a missing middle certificate that browsers fetch by themselves) is not the site's fault: the link
    is tried again without that check, because a visitor's browser opens it. A slow site gets one more, longer try."""
    code, why = _get(href, timeout)
    if code == 0 and re.search(r"CERTIFICATE_VERIFY_FAILED|certificate verify failed|SSL", why, re.I):
        code, why = _get(href, max(timeout, 15), ssl._create_unverified_context())     # noqa: S323  read-only status check, nothing is sent
    if code == 0 and re.search(r"timed out|timeout|reset|aborted|refused", why, re.I):
        code, why = _get(href, 20, ssl._create_unverified_context())                   # noqa: S323
    return code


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
            code = 0
            for attempt in range(2):                                   # a moment's hiccup is not a broken link: a failure is tried once more before it is reported
                try:
                    code = page.context.request.get(href, timeout=15000, max_redirects=5).status
                except Exception:                                      # noqa: BLE001
                    code = 0
                if 0 < code < 500 or attempt:
                    break
                page.wait_for_timeout(2000)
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


SESSION_COOKIE = re.compile(r"sess|token|auth|jwt|sid|login|csrf|xsrf", re.I)


def security_checks(page, base, path="/"):
    """Read-only browser-side security look at the front page: https, the browser-protection headers, cookies and mixed content. Nothing is sent but the same GETs a browser makes."""
    cards = []
    url = base.rstrip("/") + (path if path.startswith("/") else "/" + path)
    https = url.startswith("https://")
    local = bool(re.match(r"https?://(localhost|127\.|0\.0\.0\.0|\[::1\])", url))                  # a computer testing itself has no certificate: not a finding
    if not https and not local:
        cards.append(_card("s_https", path, f"{base} is opened over plain http"))
    try:
        hdr = {k.lower(): v for k, v in page.context.request.get(url, timeout=15000, max_redirects=5).headers.items()}
    except Exception:                                                              # noqa: BLE001
        hdr = None
    if hdr is not None:
        if https and "strict-transport-security" not in hdr:
            cards.append(_card("s_hsts", path, "the header Strict-Transport-Security is missing"))
        csp = hdr.get("content-security-policy", "")
        if not csp:
            cards.append(_card("s_csp", path, "the header Content-Security-Policy is missing"))
        if "x-frame-options" not in hdr and "frame-ancestors" not in csp:
            cards.append(_card("s_frame", path, "neither X-Frame-Options nor frame-ancestors is sent"))
        if hdr.get("x-content-type-options", "").lower() != "nosniff":
            cards.append(_card("s_sniff", path, "the header X-Content-Type-Options: nosniff is missing"))
    weak = []
    try:
        for c in page.context.cookies():
            if not SESSION_COOKIE.search(c.get("name", "")):
                continue
            miss = [n for n, ok in (("Secure", c.get("secure") or not https), ("HttpOnly", c.get("httpOnly")), ("SameSite", (c.get("sameSite") or "None") != "None")) if not ok]
            if miss:
                weak.append(f"{c['name']} lacks {', '.join(miss)}")
    except Exception:                                                              # noqa: BLE001
        pass
    if weak:
        cards.append(_card("s_cookie", path, "; ".join(weak[:4])))
    if https:
        try:
            page.goto(url, wait_until="load", timeout=20000)
            bad = page.evaluate("() => [...new Set(performance.getEntriesByType('resource').map(r => r.name).filter(n => n.startsWith('http://')))].slice(0, 4)")
        except Exception:                                                          # noqa: BLE001
            bad = []
        if bad:
            cards.append(_card("s_mixed", path, "loaded over http: " + ", ".join(redact(b, 80) for b in bad)))
    return cards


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
            snap(progress, page, f"Site health: {s['path']}")
            cards += c
        except RuntimeError as exc:
            rows.append({"path": s["path"], "error": str(exc), "findings": 0})
        if hasattr(progress, "emit"):
            progress.emit({"kind": "test", "id": f"SH-{i + 1}", "check": "SITE", "endpoint": s["path"], "status": "passed" if not rows[-1]["findings"] else "failed", "ms": None,
                           "http": None, "detail": f"{rows[-1]['findings']} finding(s)", "i": i + 1, "of": len(todo)})
    try:
        cards += security_checks(page, base, (todo[0]["path"] if todo else "/") or "/")
    except Exception:                                                              # noqa: BLE001
        pass
    return cards, rows
