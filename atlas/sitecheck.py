"""Site health checks ported from the old QA Testing dashboard: broken links, broken images, SEO basics, email fields, mobile menu.

Read-only and general: it works on any site. Pages are opened and looked at; links are only fetched with GET, never clicked.
Nothing is submitted. A link that could change state (log out, delete, pay, ...) is never fetched. Findings come back as cards in the
same shape as the page-quality cards, so bugs, reports and developer copy work unchanged.
"""
import contextlib
import re
import ssl
import urllib.error
import urllib.parse
import urllib.request

import checked
from core import go, pages_to_open, redact, snap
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
  const links = [...document.querySelectorAll('a[href]')].map(a => ({href: a.href, text: (a.innerText || a.getAttribute('aria-label') || '').trim().slice(0, 40).replace(/[\\uD800-\\uDBFF]$/, '')}))
    .filter(l => /^https?:/.test(l.href));
  const broken = [...document.images].filter(vis).filter(i => i.complete && i.naturalWidth === 0 && (i.currentSrc || i.src)).map(i => (i.currentSrc || i.src).split('/').pop().slice(0, 50).replace(/[\\uD800-\\uDBFF]$/, ''));
  const heads = [...document.querySelectorAll('h1')];
  const h1 = heads.length, h1Shown = heads.filter(vis).length;          // a second heading kept for another screen size is not shown
  const desc = (document.querySelector('meta[name=description]') || {}).content || '';
  const view = !!document.querySelector('meta[name=viewport]');
  const mails = [...document.querySelectorAll('input')].filter(vis).filter(i => !['hidden', 'password', 'checkbox', 'radio', 'submit', 'button', 'file', 'number'].includes(i.type))
    .filter(i => i.type !== 'email' && /e-?mail/i.test([i.name, i.id, i.placeholder, i.autocomplete, i.getAttribute('aria-label')].join(' ')))
    // "Email or username", "email or phone": such a field must take other things than an address
    .filter(i => !/user[\\s_-]*(name|id)|benutzername|usuario|utilisateur|phone|mobile|\\b(or|oder|ou)\\b|[_-]or[_-]/i.test([i.name, i.id, i.placeholder, i.getAttribute('aria-label'), ...[...(i.labels || [])].map(l => l.innerText)].join(' ')))
    .map(i => i.name || i.id || i.placeholder || 'email');
  const navLinks = [...document.querySelectorAll('nav a[href], header a[href]')];
  const navShown = navLinks.filter(vis).length;
  return {origin, links, broken, h1, h1Shown, desc, view, mails, navTotal: navLinks.length, navShown};
}"""

# "named": a control that says it opens the menu (by its attributes or its words; a fold-out <summary> in the header). "other": a control in the header that might.
MENU_JS = """() => {
  const vis = e => { const r = e.getBoundingClientRect(), s = getComputedStyle(e); return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
  const word = /menu|men\u00fc|men\u00fa|\u2630|\u2261|\u043c\u0435\u043d\u044e|\u30e1\u30cb\u30e5\u30fc|\u83dc\u5355|\u9078\u55ae|\uba54\ub274/i;
  const all = [...document.querySelectorAll('button,[role=button],summary,label[for],a[href="#"],[onclick]')].filter(vis);
  const inHead = e => !!e.closest('header,nav,[role=banner]');
  const named = all.filter(b => /menu|nav|hamburger|toggle|open/i.test([b.getAttribute('aria-label'), b.getAttribute('aria-controls'), b.title, b.getAttribute('class'), b.id].join(' '))
    || word.test(b.innerText || '') || (b.tagName === 'SUMMARY' && inHead(b)));
  return {named: named.length, other: all.filter(inHead).length};
}"""


def _card(key, path, detail, name="", table=None, feature="site health", steps=None):
    klass, en, causes, owner, sev, exp = (table or CAUSES)[key]
    steps = steps or {"s_link": [f"Open {path}", "Click the link named in the detail", "See that the page does not open"],
             "s_ext": [f"Open {path}", "Click the link named in the detail", "See that the other site does not answer"],
             "s_img": [f"Open {path}", "Scroll to the picture named in the detail", "See the broken picture"],
             "s_menu": [f"Open {path} on a phone-sized window (390 pixels wide)", "Look for the menu links", "No button shows them"]}.get(
        key, [f"Open {path}", "Inspect the page source (developer tools)", "Look for the item named in the detail"])
    where = {"tab": name or path, "feature": feature, "endpoint": path}
    copy = "\n".join([f"[P2] {en}", f"Class: {klass}   Owner: {owner}   Severity: {sev}", f"Where: page {path}", f"What: {detail}", "Likely causes: " + "; ".join(causes[:2]),
                      "Steps: " + "  ".join(f"{i + 1}. {s}" for i, s in enumerate(steps)), f"Expected: {exp}"])
    return {"key": key, "class": klass, "tester": en + " " + detail, "causes": causes, "owner": owner, "severity": sev, "where": where,
            "developer": {"http": None, "ms": None, "path": path, "detail": detail, "response": "", "method": "OPEN", "body": ""}, "copy": copy, "steps": steps, "expected": exp, "actual": detail}


PAGE_CODES = ("s_link", "s_ext", "s_img", "s_h1", "s_h1x", "s_meta", "s_view", "s_mail")          # what one opened page is checked for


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


def _short_text(text):
    """Too short for a page description. A Chinese, Japanese or Korean sign says about as much as two letters."""
    t = str(text or "").strip()
    return len(t) + len(re.findall(r"[\u3040-\u9fff\uac00-\ud7af]", t)) < 20


def check_page(page, base, path, name, seen_int, seen_ext, first):
    cards, count = [], 0
    page.set_viewport_size({"width": DESKTOP[0], "height": DESKTOP[1]})
    try:
        go(page, base + path, wait_until="load", timeout=30000)
    except Exception as exc:                                           # noqa: BLE001
        raise RuntimeError(f"could not open {path}: {redact(str(exc).splitlines()[0], 120)}")
    page.wait_for_timeout(700)
    look = page.evaluate(LOOK_JS)
    if look["broken"] or look["h1"] != 1 or _short_text(look["desc"]) or not look["view"] or look["mails"]:       # a page that draws itself late is not a page without a heading
        page.wait_for_timeout(LATE_MS)
        look = page.evaluate(LOOK_JS)
    if look["broken"]:
        cards.append(_card("s_img", path, f"{len(look['broken'])} picture(s) did not load, for example {look['broken'][0]}", name))
    if look["h1"] == 0:
        cards.append(_card("s_h1", path, "no h1 on the page", name))
    elif look["h1Shown"] > 1:
        cards.append(_card("s_h1x", path, f"{look['h1Shown']} h1 tags on the page", name))
    if _short_text(look["desc"]):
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
        ident = (urllib.parse.urlparse(href).path or "/") if same else urllib.parse.urlparse(href).netloc          # as the finding names it
        if href not in seen and len(seen) >= cap:                  # left out: nothing is known about this link
            checked.link(ident, False)
        if checked.link_missed(ident):
            checked.skip("s_link" if same else "s_ext", path)
        if href in seen or len(seen) >= cap:
            continue
        seen[href] = path
        count += 1
        if same:
            code, wait = 0, ""
            for attempt in range(2):                                   # a moment's hiccup is not a broken link: a failure is tried once more before it is reported
                try:
                    reply = page.context.request.get(href, timeout=15000, max_redirects=5)
                    code, wait = reply.status, reply.headers.get("retry-after", "")
                except Exception:                                      # noqa: BLE001
                    code, wait = 0, ""
                if 0 < code < 500 or attempt:
                    break
                page.wait_for_timeout(2000)
            checked.link(ident, 0 < code < 400)
            if code in (401, 403, 429) or (code == 503 and wait):          # it needs a login or another role, or the site says "not so fast": the page may well exist
                checked.link(ident, False)
                checked.skip("s_link", path)
            elif code >= 400 or code == 0:
                cards.append(_card("s_link", path, f"the link \"{l['text'] or href.split('/')[-1]}\" ({urllib.parse.urlparse(href).path or '/'}) answers {code or 'nothing'}", name))
        else:
            code = fetch_status(href)
            checked.link(ident, 0 < code < 400)
            if code in REFUSES_ROBOTS:                             # refused to a program: whether it opens for a person was not seen
                checked.skip("s_ext", path)
            if code == 0 or (code >= 400 and code not in REFUSES_ROBOTS):
                cards.append(_card("s_ext", path, f"the link to {urllib.parse.urlparse(href).netloc} answers {code or 'nothing'}", name))
    if first:
        page.set_viewport_size({"width": PHONE[0], "height": PHONE[1]})
        page.wait_for_timeout(400)
        shown = page.evaluate("() => [...document.querySelectorAll('nav a[href], header a[href]')].filter(e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; }).length")
        total = look["navTotal"]
        menu = page.evaluate(MENU_JS) if total and shown == 0 else None
        if menu and not menu["named"] and not menu["other"]:
            cards.append(_card("s_menu", path, f"{total} menu link(s) are hidden on a phone and no menu button was found", name))
        page.set_viewport_size({"width": DESKTOP[0], "height": DESKTOP[1]})
        (checked.skip if menu and not menu["named"] and menu["other"] else checked.ok)("s_menu", path)          # a button that may or may not open it: not judged
    checked.ok(PAGE_CODES, path)                                   # a link left out above keeps its stronger "not checked" mark
    return cards, count


META_CSP = re.compile(r"<meta\b[^>]*\bhttp-equiv\s*=\s*[\"']?content-security-policy[\"'\s>]", re.I)
SESSION_COOKIE = re.compile(r"sess|token|auth|jwt|sid|login|csrf|xsrf", re.I)


def security_checks(page, base, path="/"):
    """Read-only browser-side security look at the front page: https, the browser-protection headers, cookies and mixed content. Nothing is sent but the same GETs a browser makes."""
    cards = []
    url = base.rstrip("/") + (path if path.startswith("/") else "/" + path)
    https = url.startswith("https://")
    local = bool(re.match(r"https?://(localhost|127\.|0\.0\.0\.0|\[::1\])", url))                  # a computer testing itself has no certificate: not a finding
    (checked.na if local and not https else checked.ok)("s_https", path)
    if not https:
        checked.na(("s_hsts", "s_mixed"), path)
    if not https and not local:
        cards.append(_card("s_https", path, f"{base} is opened over plain http"))
    meta_csp = False
    try:
        reply = page.context.request.get(url, timeout=15000, max_redirects=5)
        hdr = {k.lower(): v for k, v in reply.headers.items()}
        with contextlib.suppress(Exception):          # the rule may also stand in the page itself (but not frame-ancestors: browsers ignore that one there)
            meta_csp = bool(META_CSP.search(re.sub(r"<!--.*?-->", "", reply.text(), flags=re.S)))
    except Exception:                                                              # noqa: BLE001
        hdr = None
    if hdr is None:
        checked.skip(("s_csp", "s_frame", "s_sniff") + (("s_hsts",) if https else ()), path)
    else:
        checked.ok(("s_csp", "s_frame", "s_sniff") + (("s_hsts",) if https else ()), path)
    if hdr is not None:
        if https and "strict-transport-security" not in hdr:
            cards.append(_card("s_hsts", path, "the header Strict-Transport-Security is missing"))
        csp = hdr.get("content-security-policy", "")
        if not csp and not meta_csp:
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
            readable = re.search(r"xsrf|csrf", c["name"], re.I)          # the page's script must read this one to send it back: that is its job
            miss = [n for n, ok in (("Secure", c.get("secure") or not https), ("HttpOnly", c.get("httpOnly") or readable), ("SameSite", (c.get("sameSite") or "None") != "None")) if not ok]
            if miss:
                weak.append(f"{c['name']} lacks {', '.join(miss)}")
        checked.ok("s_cookie", path)
    except Exception:                                                              # noqa: BLE001
        checked.skip("s_cookie", path)
    if weak:
        cards.append(_card("s_cookie", path, "; ".join(weak[:4])))
    if https:
        try:
            page.goto(url, wait_until="load", timeout=20000)
            bad = page.evaluate("() => [...new Set(performance.getEntriesByType('resource').map(r => r.name).filter(n => n.startsWith('http://')))].slice(0, 4)")
            checked.ok("s_mixed", path)
        except Exception:                                                          # noqa: BLE001
            bad = []
            checked.skip("s_mixed", path)
        if bad:
            cards.append(_card("s_mixed", path, "loaded over http: " + ", ".join(redact(b, 80) for b in bad)))
    return cards


def run(page, base, screens, progress=lambda m: None, signed_out=lambda: False):
    """Check up to MAX_PAGES pages. Returns (cards, per_page_rows). signed_out() tells whether the site ended the session (and signs in again): what was seen then is not judged, the page is opened again."""
    todo = pages_to_open(screens, MAX_PAGES)
    cards, rows, seen_int, seen_ext = [], [], {}, {}
    for i, s in enumerate(todo):
        progress(f"{i + 1}/{len(todo)} {s['path']}")
        was = (dict(seen_int), dict(seen_ext))
        try:
            try:
                c, n = check_page(page, base, s["path"] + (s.get("route") or ""), s.get("name", ""), seen_int, seen_ext, i == 0)
                again = bool(c) and signed_out()
            except RuntimeError:
                again = signed_out()
                if not again:
                    raise
            if again:
                checked.forget(s["path"] + (s.get("route") or ""))
                seen_int, seen_ext = was                            # what was fetched while signed out is fetched again
                c, n = check_page(page, base, s["path"] + (s.get("route") or ""), s.get("name", ""), seen_int, seen_ext, i == 0)
            rows.append({"path": s["path"], "links": n, "findings": len(c)})
            snap(progress, page, f"Site health: {s['path']}")
            cards += c
        except RuntimeError as exc:
            checked.skip(PAGE_CODES + (("s_menu",) if i == 0 else ()), s["path"] + (s.get("route") or ""))
            rows.append({"path": s["path"], "error": str(exc), "findings": 0})
        if hasattr(progress, "emit"):
            error = rows[-1].get("error")                                  # not opened: nothing was looked at, so neither passed nor failed
            progress.emit({"kind": "test", "id": f"SH-{i + 1}", "check": "SITE", "endpoint": s["path"], "status": "blocked" if error else "passed" if not rows[-1]["findings"] else "failed", "ms": None,
                           "http": None, "detail": f"did not open, so it was not checked: {error[:120]}" if error else f"{rows[-1]['findings']} finding(s)", "i": i + 1, "of": len(todo)})
    try:
        cards += security_checks(page, base, (todo[0]["path"] if todo else "/") or "/")
    except Exception:                                                              # noqa: BLE001
        pass
    return cards, rows
