"""Buttons, links and menus: every control on the explored pages is pressed, and what it should do is checked.

Per control the check knows what it ought to do, and looks whether that happened:
  link                 the page it points to opens, and opens without an error
  back / forward / up  back returns to the page before, forward goes there again, up goes one level up
  menu or dropdown     something opens (a menu, a list, a window)
  switcher             choosing another item changes what the page shows (and Atlas switches back)
  tab                  its own content is shown
  any other button     it does something: opens, changes, loads or goes somewhere; it never does nothing, and never ends in an error
A button that saves, sends or changes data is pressed with every change stopped by the browser (nothing reaches the site): it is listed as
"changes data", with the journey test that covers it, or none. Never pressed: delete, pay, send, approve, sign-out and the like, download and
print, greyed-out controls, and links to other websites (the link check covers those).
A finding is a card like the other whole-site checks, with one picture: the page before (the control marked in red) and what happened after.
"""
import base64
import contextlib
import hashlib
import re
import time
import urllib.parse

from core import go, host_of, pages_to_open, redact
from driver import never_press
from inside import SKIP, Guard
from sitecheck import _card

MAX_PAGES, MAX_PER_PAGE, MAX_SECONDS = 8, 20, 480
WAIT_MS = 1300
OUR_STOP = re.compile(r"failed to fetch|networkerror|network error|load failed|err_failed|aborted|network request failed", re.I)      # what a page says when Atlas stopped its save
BACK = re.compile(r"^(back|go back|previous page|navigate back|←|‹|<)$", re.I)
FORWARD = re.compile(r"^(forward|go forward|navigate forward|→|›|>)$", re.I)
UP = re.compile(r"^(up|go up|up one level|parent( page)?|go to parent|↑)$", re.I)

CAUSES = {
    "k_dead": ("product bug", "A button or link does nothing when it is pressed.", ["The click handler is missing or broken", "The button waits for something that never comes"],
               "Frontend", "Medium", "Pressing it does what its name says: it opens, changes, loads or goes somewhere"),
    "k_broken": ("product bug", "Pressing it ends in an error (a server error or a crash in the page).", ["An unhandled error in the page's code", "The call it makes fails on the server"],
                 "Frontend", "High", "Pressing it works without an error"),
    "k_wrongpage": ("product bug", "A link opens a different page than the one it points to, or the page it opens fails.", ["A wrong address in the link or the router", "The page behind it is broken"],
                    "Frontend", "Medium", "The link opens the page it points to, without an error"),
    "k_back": ("product bug", "The back button does not go back to the page before.", ["The button is not wired to the browser history", "It always goes to one fixed page"],
               "Frontend", "Medium", "Back returns to the page that was open before"),
    "k_forward": ("product bug", "The forward button does not go forward again after going back.", ["The button is not wired to the browser history"],
                  "Frontend", "Low", "After going back, forward returns to the page that was left"),
    "k_up": ("product bug", "The up button does not go to the page one level up.", ["A wrong address for the level above", "The button is not wired"],
             "Frontend", "Low", "Up opens the page one level higher (for example from /orders/7 to /orders)"),
    "k_switch": ("product bug", "Choosing another item in the switcher does not change what is shown.", ["The choice is not saved or not applied", "The page does not reload its data"],
                 "Frontend", "High", "After choosing another item the page shows that item"),
    "k_tab": ("product bug", "A tab does not show its own content.", ["The tab is not connected to its panel"], "Frontend", "Medium", "Pressing a tab shows that tab's content"),
}
STEPS = {
    "k_back": lambda p, n: [f"Open another page, then open {p}", f"Press “{n}”", "See that it does not return to the page before"],
    "k_forward": lambda p, n: [f"Open {p}, press back", f"Press “{n}”", "See that it does not return to the page that was left"],
    "k_up": lambda p, n: [f"Open {p}", f"Press “{n}”", "See that it does not open the page one level up"],
    "k_switch": lambda p, n: [f"Open {p}", f"Open “{n}” and choose another item", "See that the page still shows the first item"],
}

LIST_JS = r"""() => {
  const vis = e => { const r = e.getBoundingClientRect(), s = getComputedStyle(e); return r.width > 2 && r.height > 2 && s.visibility !== 'hidden' && s.display !== 'none' && !e.closest('[aria-hidden=true],[inert]'); };
  const q = 'a[href], button, [role=button], [role=tab], [role=link], [role=menuitem], [role=switch], summary, [aria-haspopup]:not(input)';
  document.querySelectorAll('[data-atlas-c]').forEach(e => e.removeAttribute('data-atlas-c'));
  const name = e => (e.getAttribute('aria-label') || e.innerText || e.title || e.getAttribute('value') || (e.querySelector('img[alt]') || {}).alt || (e.querySelector('svg title') || {}).textContent || '').trim().replace(/\s+/g, ' ').slice(0, 60);
  return [...document.querySelectorAll(q)].filter(vis).filter(e => !(e.parentElement && e.parentElement.closest(q))).map((e, i) => (e.setAttribute('data-atlas-c', i), {i,
    name: name(e), tag: e.tagName.toLowerCase(), role: e.getAttribute('role') || '', href: e.tagName === 'A' ? e.href : '',
    here: e.tagName === 'A' && e.href.includes('#') && e.href.split('#')[0] === location.href.split('#')[0], selected: e.getAttribute('aria-selected') === 'true', blank: e.target === '_blank', download: e.hasAttribute('download'),
    area: e.closest('nav,[role=navigation],header,aside,[role=banner]') ? 'menu' : 'main', popup: e.getAttribute('aria-haspopup') || (e.hasAttribute('aria-expanded') ? 'expand' : ''),
    off: !!e.disabled || e.getAttribute('aria-disabled') === 'true', submit: !!e.form && (e.type === 'submit' || (e.tagName === 'BUTTON' && !e.getAttribute('type')))}));
}"""
STATE_JS = r"""(i) => {
  const vis = e => e.checkVisibility ? e.checkVisibility({visibilityProperty: true}) : e.offsetParent !== null;
  const t = document.body ? document.body.innerText : '';
  let h = 5381; for (let k = 0; k < Math.min(t.length, 40000); k++) h = ((h << 5) + h + t.charCodeAt(k)) | 0;
  const c = i === null ? null : document.querySelector(`[data-atlas-c="${i}"]`);
  const pop = [...document.querySelectorAll('[role=dialog],[role=menu],[role=listbox],dialog[open],[aria-modal=true],[role=tooltip]')].filter(vis).length;
  return {url: location.href, text: h, n: document.querySelectorAll('body *').length, pop, open: document.querySelectorAll('[aria-expanded=true]').length,
          me: c ? [c.getAttribute('aria-pressed'), c.getAttribute('aria-checked'), c.getAttribute('aria-selected'), c.getAttribute('aria-expanded'), c.className, c.innerText].join('|') : '',
          h1: ((document.querySelector('h1') || {}).innerText || '').trim().slice(0, 80), invalid: !!(c && c.form && !c.form.checkValidity())};
}"""
MENU_ITEMS_JS = r"""() => {
  const vis = e => { const r = e.getBoundingClientRect(); return r.width > 2 && r.height > 2 && getComputedStyle(e).visibility !== 'hidden'; };
  const box = [...document.querySelectorAll('[role=menu],[role=listbox],[role=dialog],dialog[open]')].filter(vis).pop();
  if (!box) return [];
  return [...box.querySelectorAll('[role=menuitem],[role=option],[role=menuitemradio],a[href],button')].filter(vis).map((e, k) => (e.setAttribute('data-atlas-m', k), {k,
    name: (e.innerText || e.getAttribute('aria-label') || '').trim().split('\n')[0].slice(0, 60),
    current: e.getAttribute('aria-current') === 'true' || e.getAttribute('aria-current') === 'page' || e.getAttribute('aria-selected') === 'true' || e.getAttribute('aria-checked') === 'true' || /[✓✔]/.test(e.innerText || '') || !!e.querySelector('[data-icon=check],.check,svg[class*=check]')}));
}"""
MARK_JS = """(i) => { const e = document.querySelector(`[data-atlas-c="${i}"]`); if (!e) return false; e.scrollIntoView({block: 'center'});
  e.style.outline = '3px solid #dc2626'; e.style.outlineOffset = '3px'; return true; }"""
UNMARK_JS = """(i) => { const e = document.querySelector(`[data-atlas-c="${i}"]`); if (e) { e.style.outline = ''; e.style.outlineOffset = ''; } }"""


def ctl_id(path, name, href):
    """A stable id for one control: the same button on the same page keeps its id from run to run."""
    return "UI-CTL-" + hashlib.sha1(f"{path}|{name}|{urllib.parse.urlparse(href or '').path}".encode()).hexdigest()[:6].upper()


def kind_of(c):
    n = c["name"]
    if BACK.match(n):
        return "back"
    if FORWARD.match(n):
        return "forward"
    if UP.match(n):
        return "up"
    if c["href"] and not c["href"].lower().startswith("javascript:") and not c.get("here"):                 # a link to a spot on the same page acts like a button
        return "link"
    if c["role"] == "tab":
        return "tab"
    if c["popup"]:
        return "menu"
    if c["submit"]:
        return "form"
    return "button"


EXPECT = {"link": "opens the page it points to, without an error", "back": "returns to the page that was open before", "forward": "goes forward again to the page that was left",
          "up": "opens the page one level up", "tab": "shows its own content", "menu": "opens its menu or list", "switcher": "shows the item that is chosen",
          "form": "sends its form, or first asks for the required fields", "button": "does what its name says (opens, changes, loads or goes somewhere)"}


def why_not(c, base):
    """Why a control is not pressed, or ''."""
    if c["off"]:
        return "greyed out"
    if never_press(c["name"]):
        return "it deletes, sends, pays, approves or signs out: never pressed by Atlas"
    if re.search(r"log-?_?out|sign-?_?out|/logoff", c["href"] or "", re.I):
        return "it signs out: never pressed by Atlas"
    if SKIP.search(c["name"]) or c["download"]:
        return "it changes the account, prints, copies or hands out a file"
    h = c["href"].lower()
    if h.startswith(("mailto:", "tel:", "sms:")):
        return "it starts an e-mail or a call"
    if h and host_of(h) and host_of(h) != host_of(base):
        return "it goes to another website (the link check covers it)"
    return ""


def _path(url):
    p = urllib.parse.urlparse(url or "").path or "/"
    return p.rstrip("/") or "/"


def _parent(path):
    parts = [x for x in path.split("/") if x]
    return "/" + "/".join(parts[:-1]) if len(parts) > 1 else None


class Watch:
    """What happened in the page while one control was pressed: errors, server errors, data asked for, a new tab, a file picker, a confirm box."""

    def __init__(self, page, base):
        self.page, self.base, self.errors, self.bad, self.reads, self.popups, self.picker, self.asked, self.nav = page, base, [], [], 0, [], False, "", None

    def _err(self, e):
        self.errors.append(redact(str(e).splitlines()[0] if str(e) else "an error", 140))

    def _resp(self, r):
        try:
            if host_of(r.url) != host_of(self.base):
                return
            if r.status >= 500:
                self.bad.append(f"HTTP {r.status} from {_path(r.url)}")
            if r.request.is_navigation_request() and r.frame == self.page.main_frame:
                self.nav = r.status
            elif r.request.resource_type in ("fetch", "xhr") and r.request.method == "GET" and r.status < 400:
                self.reads += 1
        except Exception:                                                              # noqa: BLE001
            pass

    def _dialog(self, d):
        self.asked = d.message[:100]
        with contextlib.suppress(Exception):
            d.dismiss()

    def _chooser(self, _f):
        self.picker = True

    def _popup(self, p):
        self.popups.append(p)

    def __enter__(self):
        for ev, fn in (("pageerror", self._err), ("response", self._resp), ("dialog", self._dialog), ("filechooser", self._chooser), ("popup", self._popup)):
            self.page.on(ev, fn)
        return self

    def __exit__(self, *exc):
        for ev, fn in (("pageerror", self._err), ("response", self._resp), ("dialog", self._dialog), ("filechooser", self._chooser), ("popup", self._popup)):
            with contextlib.suppress(Exception):
                self.page.remove_listener(ev, fn)
        for p in self.popups:
            with contextlib.suppress(Exception):
                p.close()
        return False


def _state(page, i=None):
    for _ in range(3):
        try:
            return page.evaluate(STATE_JS, i)
        except Exception:                                                              # noqa: BLE001  (the page was still changing)
            page.wait_for_timeout(500)
    return {"url": page.url, "text": 0, "n": 0, "pop": 0, "open": 0, "me": "", "h1": "", "invalid": False}


def _shot(page):
    with contextlib.suppress(Exception):
        return page.screenshot(type="jpeg", quality=70)
    return b""


def picture(page, before, after, caption):
    """One JPEG: before (the control marked in red) and after, side by side, with what happened written under it."""
    if not before and not after:
        return b""
    b64 = lambda x: "data:image/jpeg;base64," + base64.b64encode(x).decode() if x else ""                    # noqa: E731
    cell = lambda t, x: (f'<figure><figcaption>{t}</figcaption>' + (f'<img src="{b64(x)}">' if x else '<div class="none">no picture</div>') + "</figure>")   # noqa: E731
    html = ("<html><body style='margin:0;font:15px system-ui,sans-serif;background:#fff;color:#191919'><div style='display:flex;gap:12px;padding:12px'>"
            + cell("Before: Atlas pressed the control marked in red", before) + cell("After: what happened", after)
            + f"</div><p style='margin:0 12px 12px'>{redact(caption, 300).replace('<', '&lt;')}</p>"
            "<style>figure{margin:0;flex:1}figcaption{font-weight:600;margin-bottom:6px}img{width:100%;border:1px solid #cbd5e1;border-radius:6px}.none{padding:40px;border:1px dashed #cbd5e1}</style></body></html>")
    pg = None
    try:
        pg = page.context.new_page()
        pg.set_viewport_size({"width": 1400, "height": 520})
        pg.set_content(html, wait_until="load")
        return pg.screenshot(type="jpeg", quality=72, full_page=True)
    except Exception:                                                                  # noqa: BLE001
        return after or before
    finally:
        if pg:
            with contextlib.suppress(Exception):
                pg.close()


def _find(page, want):
    """The control on the freshly opened page: same name, link, role and place, the n-th of its kind."""
    same = [c for c in page.evaluate(LIST_JS) if (c["name"], _path(c["href"]) if c["href"] else "", c["role"], c["area"]) == want["key"]]
    return same[want["nth"]] if len(same) > want["nth"] else None


def _press(page, base, c, guard):
    """Press one control. Returns (what happened as a dict, before picture, after picture)."""
    page.evaluate(MARK_JS, c["i"])
    before_pic = _shot(page)
    page.evaluate(UNMARK_JS, c["i"])
    before, held = _state(page, c["i"]), len(guard.held)
    with Watch(page, base) as w:
        page.locator(f'[data-atlas-c="{c["i"]}"]').first.click(timeout=4000)
        page.wait_for_timeout(WAIT_MS)
        with contextlib.suppress(Exception):
            page.wait_for_load_state("domcontentloaded", timeout=4000)
        after = _state(page, c["i"])
        after_pic = _shot(page)
        popup = w.popups[0].url if w.popups else ""
        seen = {"errors": list(w.errors), "bad": list(w.bad), "reads": w.reads, "popup": popup, "picker": w.picker, "asked": w.asked, "nav": w.nav,
                "wrote": guard.held[held:], "before": before, "after": after}
    return seen, before_pic, after_pic


def judge(kind, c, seen, path, expect_path=None):
    """(status, what happened in plain words, finding code or None). status: passed / failed / skipped."""
    b, a = seen["before"], seen["after"]
    moved = _path(a["url"]) != _path(b["url"]) or urllib.parse.urlparse(a["url"]).query != urllib.parse.urlparse(b["url"]).query
    if seen["wrote"]:                                                                  # the page's own complaint that its save was stopped is Atlas's doing, not a bug
        seen = {**seen, "errors": [e for e in seen["errors"] if not OUR_STOP.search(e)]}
    if seen["errors"] or seen["bad"]:
        return "failed", "it ended in an error: " + "; ".join((seen["errors"] + seen["bad"])[:2]), "k_broken"
    if kind in ("back", "forward", "up"):
        want = expect_path if isinstance(expect_path, (list, tuple, set)) else [expect_path]
        if _path(a["url"]) in [_path(x) for x in want if x]:
            return "passed", f"it opened {_path(a['url'])}, as it should", None
        code = {"back": "k_back", "forward": "k_forward", "up": "k_up"}[kind]
        return "failed", (f"it opened {_path(a['url'])} instead of {' or '.join(_path(x) for x in want if x)}" if moved else "nothing happened: the page stayed where it was"), code
    if kind == "link":
        if seen["popup"]:
            return "passed", f"it opened {_path(seen['popup'])} in a new tab", None
        target = _path(c["href"])
        if _path(a["url"]) == target and (seen["nav"] is None or seen["nav"] < 400):
            return "passed", f"it opened {target}" + (f" (the title is “{a['h1']}”)" if a["h1"] else ""), None
        if seen["nav"] in (401, 403):                               # "not for you" is the product refusing on purpose, never a broken link
            return "skipped", f"it leads to {target}, which this login may not open (HTTP {seen['nav']}). That is a refusal, not a broken link; the role and access checks cover who may open it", None
        if _path(a["url"]) == target:
            return "failed", f"it opened {target}, but the page answered HTTP {seen['nav']}", "k_wrongpage"
        if moved and re.search(r"/(log-?in|sign-?in|unauthori[sz]ed|forbidden|access-denied|403)\b", _path(a["url"]), re.I) and not re.search(r"log-?in|sign-?in", target, re.I):
            return "skipped", f"it points to {target} and the site sent this login to {_path(a['url'])} instead: it may not be allowed to open it, so this is not reported as a bug", None
        if moved:
            return "failed", f"it points to {target} but opened {_path(a['url'])}", "k_wrongpage"
        return "failed", f"it points to {target}, but nothing happened when it was pressed", "k_dead"
    if seen["wrote"]:
        return "skipped", f"it saves or sends something ({re.sub(r'https?://[^/]+', '', seen['wrote'][0])}); Atlas stopped it, so nothing was changed. A journey test has to check what it saves", None
    if kind == "form" and b.get("invalid"):
        return "passed", "the form first asks for its required fields", None
    if moved:
        return "passed", f"it opened {_path(a['url'])}", None
    if seen["popup"]:
        return "passed", f"it opened {_path(seen['popup'])} in a new tab", None
    if seen["picker"]:
        return "passed", "it opened the file picker", None
    if seen["asked"]:
        return "passed", f"it asked for confirmation (“{seen['asked']}”); Atlas said no", None
    if a["pop"] > b["pop"] or a["open"] > b["open"]:
        return "passed", "it opened a menu, a list or a window", None
    if kind == "tab":
        if a["text"] != b["text"] or a["me"] != b["me"]:
            return "passed", "it showed its own content", None
        if c.get("selected"):
            return "passed", "it is the tab that is already shown, so its content stays", None
        return "failed", "the page showed the same content after the tab was pressed", "k_tab"
    if a["text"] != b["text"] or abs(a["n"] - b["n"]) >= 3:
        return "passed", "it changed what the page shows", None
    if a["me"] != b["me"]:
        return "passed", "it switched on or off", None
    if seen["reads"]:
        return "passed", f"it asked the site for data again ({seen['reads']} call(s))", None
    return "failed", "nothing happened when it was pressed: the page, the address and the data stayed the same", "k_dead"


def _card_for(code, path, name, detail, pic):
    steps = STEPS.get(code, lambda p, n: [f"Open {p}", f"Press “{n}”", "Look at what happens"])(path, name)
    card = _card(code, f"{path} › {name}", f"“{name}” on {path}: {detail}", name=path, table=CAUSES, feature="buttons and links", steps=steps)
    card["shot"] = pic
    return card


def _switch(page, base, c, guard, path, closed):
    """A menu whose list marks one item as the current one, and whose button shows that item: choose another and see the page change, then choose the first again."""
    items = page.evaluate(MENU_ITEMS_JS)
    cur = next((x for x in items if x["current"] and x["name"] and x["name"].lower() in c["name"].lower()), None)
    other = next((x for x in items if not x["current"] and x["name"] and not never_press(x["name"]) and not SKIP.search(x["name"])), None)
    if not cur or not other:
        return None
    before, held = _state(page, c["i"]), len(guard.held)
    with Watch(page, base) as w:
        page.locator(f'[data-atlas-m="{other["k"]}"]').first.click(timeout=4000)
        page.wait_for_timeout(WAIT_MS)
        with contextlib.suppress(Exception):
            page.wait_for_load_state("domcontentloaded", timeout=4000)
        after = _state(page)
        errors = w.errors + w.bad
    pic = _shot(page)
    label = next((x for x in page.evaluate(LIST_JS) if x["popup"] and x["area"] == c["area"]), {}).get("name", "")
    if errors:
        res = ("failed", f"choosing “{other['name']}” ended in an error: {errors[0]}", "k_broken")
    elif guard.held[held:]:
        res = ("skipped", f"choosing “{other['name']}” saves the choice on the site; Atlas stopped it, so the switch could not be seen", None)
    elif other["name"].lower() in label.lower() or after["h1"] != closed["h1"] or _path(after["url"]) != _path(closed["url"]) or after["text"] != closed["text"]:      # closed = before the menu opened
        res = ("passed", f"choosing “{other['name']}” changed the page to that item", None)
    else:
        res = ("failed", f"“{other['name']}” was chosen, but the page still shows “{cur['name']}”", "k_switch")
    with contextlib.suppress(Exception):                                               # back to the item that was chosen before
        go(page, base.rstrip("/") + path, wait_until="domcontentloaded", timeout=20000)
        page.wait_for_timeout(600)
        again = next((x for x in page.evaluate(LIST_JS) if x["popup"] and x["area"] == c["area"]), None)
        if again and cur["name"].lower() not in again["name"].lower():
            page.locator(f'[data-atlas-c="{again["i"]}"]').first.click(timeout=4000)
            page.wait_for_timeout(500)
            back = next((x for x in page.evaluate(MENU_ITEMS_JS) if x["name"] == cur["name"]), None)
            if back:
                page.locator(f'[data-atlas-m="{back["k"]}"]').first.click(timeout=4000)
                page.wait_for_timeout(800)
    return res, pic


def _history(page, base, path, here, controls, other_path, home, progress):
    """Back, forward and up, each with the history it needs. Returns [(control, status, said, code, picture)]."""
    out = []
    back = next((c for c in controls if kind_of(c) == "back"), None)
    up = next((c for c in controls if kind_of(c) == "up"), None)
    if up and not _parent(path) and _path(path) == _path(home):
        up = None                                                                     # the start page is the top already
    if back and other_path:
        progress(f"{path}: back and forward")
        go(page, base.rstrip("/") + other_path, wait_until="domcontentloaded", timeout=20000)
        page.wait_for_timeout(500)
        go(page, base.rstrip("/") + path, wait_until="domcontentloaded", timeout=20000)
        page.wait_for_timeout(700)
        c = _find(page, here[back["i"]])
        if c:
            seen, b, a = _press(page, base, c, _NoGuard())
            st, said, code = judge("back", c, seen, path, other_path)
            out.append((back, st, said, code, picture(page, b, a, f"“{c['name']}” on {path}: {said}") if code else b""))
            if st == "passed":
                fwd = next((x for x in page.evaluate(LIST_JS) if kind_of(x) == "forward"), None)
                if fwd:
                    seen, b, a = _press(page, base, fwd, _NoGuard())
                    st, said, code = judge("forward", fwd, seen, other_path, path)
                    out.append(({**fwd, "page": other_path}, st, said, code, picture(page, b, a, f"“{fwd['name']}” after going back from {path}: {said}") if code else b""))
    if up:
        go(page, base.rstrip("/") + path, wait_until="domcontentloaded", timeout=20000)
        page.wait_for_timeout(600)
        c = _find(page, here[up["i"]])
        if c:
            seen, b, a = _press(page, base, c, _NoGuard())
            want = [_parent(path)] if _parent(path) else ["/", home]                            # a top-level page: up goes to the start page
            st, said, code = judge("up", c, seen, path, want)
            out.append((up, st, said, code, picture(page, b, a, f"“{c['name']}” on {path}: {said}") if code else b""))
    return out


class _NoGuard:
    held = []


def run(page, base, screens, journeys=(), progress=lambda m: None, signed_out=lambda: False):
    """Press the controls of up to MAX_PAGES pages. Returns (cards, rows); a row is one control with its id, page, kind, what it should do and what happened."""
    t0, todo = time.time(), pages_to_open(screens, MAX_PAGES)
    guard = Guard(page.context)
    cards, rows, done = [], [], set()
    words = " ".join(journeys).lower()
    for pi, s in enumerate(todo):
        path = s["path"] + (s.get("route") or "")
        if time.time() - t0 > MAX_SECONDS:
            rows.append({"id": ctl_id(path, "(rest)", ""), "page": path, "name": "(the rest of this page)", "kind": "", "expected": "", "status": "skipped", "said": "not pressed: the time for this check was used up"})
            continue
        progress(f"{pi + 1}/{len(todo)} {path}: pressing its buttons, links and menus")
        try:
            go(page, base.rstrip("/") + path, wait_until="domcontentloaded", timeout=30000)          # opened once without the guard: the page's own loading calls are learnt
            with contextlib.suppress(Exception):
                page.wait_for_load_state("networkidle", timeout=8000)
            page.wait_for_timeout(600)
            found = page.evaluate(LIST_JS)
        except Exception as exc:                                                       # noqa: BLE001
            rows.append({"id": ctl_id(path, "(page)", ""), "page": path, "name": "(the page)", "kind": "", "expected": "", "status": "skipped", "said": f"the page could not be opened ({redact(str(exc).splitlines()[0], 100)})"})
            continue
        keyed, count = {}, {}
        for c in found:
            k = (c["name"], _path(c["href"]) if c["href"] else "", c["role"], c["area"])
            keyed[c["i"]] = {"key": k, "nth": count.get(k, 0)}
            count[k] = count.get(k, 0) + 1
        other = next((x["path"] for x in todo if x["path"] != s["path"]), None)
        top = not _parent(path) and _path(path) == _path(todo[0]["path"])
        hist = [c for c in found if kind_of(c) in ("back", "forward", "up") and not (top and kind_of(c) == "up") and (c["area"] == "main" or ("hist", kind_of(c)) not in done)]
        for c in hist:
            if c["area"] == "menu":
                done.add(("hist", kind_of(c)))                                         # back / forward / up in the header: checked once for the whole site
        for c, st, said, code, pic in _history(page, base, path, keyed, hist, other, todo[0]["path"], progress) if hist else []:
            rows.append({"id": ctl_id(c.get("page") or path, c["name"], c["href"]), "page": c.get("page") or path, "name": c["name"], "kind": kind_of(c), "expected": EXPECT[kind_of(c)], "status": st, "said": said})
            if code:
                cards.append(_card_for(code, c.get("page") or path, c["name"], said, pic))
        pressed = 0
        for c in found:
            kind = kind_of(c)
            if kind in ("back", "forward", "up"):
                continue
            site_wide = c["area"] == "menu"
            mark = (keyed[c["i"]]["key"], keyed[c["i"]]["nth"]) if site_wide else (path, keyed[c["i"]]["key"], keyed[c["i"]]["nth"])
            if mark in done:
                continue                                                               # the same menu button on every page: pressed once per site
            done.add(mark)
            row = {"id": ctl_id("(menu)" if site_wide else path, c["name"], c["href"]), "page": "every page (menu)" if site_wide else path, "name": c["name"] or "(a control without a name)",
                   "kind": kind, "expected": EXPECT[kind]}
            why = why_not(c, base)
            if why or pressed >= MAX_PER_PAGE or time.time() - t0 > MAX_SECONDS:
                rows.append({**row, "status": "skipped", "said": "not pressed: " + (why or "the limit of presses for this check was reached")})
                continue
            pressed += 1
            try:
                go(page, base.rstrip("/") + path, wait_until="domcontentloaded", timeout=30000)
                page.wait_for_timeout(700)
                with guard:
                    now = _find(page, keyed[c["i"]])
                    if not now:
                        rows.append({**row, "status": "skipped", "said": "not pressed: it was not on the page when it was opened again"})
                        continue
                    seen, b, a = _press(page, base, now, guard)
                    st, said, code = judge(kind, now, seen, path)
                    if kind == "menu" and st == "passed":
                        sw = _switch(page, base, now, guard, path, seen["before"])
                        if sw:
                            (st, said, code), a = sw
                            row["kind"], row["expected"] = "switcher", EXPECT["switcher"]
                if signed_out():
                    rows.append({**row, "status": "skipped", "said": "not judged: the site signed Atlas out while it was pressed (Atlas signed in again)"})
                    continue
                if st == "skipped" and seen.get("wrote") and c["name"] and c["name"].lower() in words:
                    said += ". A journey test in the suite presses it"
                rows.append({**row, "status": st, "said": said})
                if code:
                    cards.append(_card_for(code, row["page"], row["name"], said, picture(page, b, a, f"“{row['name']}” on {path}: {said}")))
            except Exception as exc:                                                   # noqa: BLE001
                rows.append({**row, "status": "skipped", "said": f"could not be pressed ({redact(str(exc).splitlines()[0], 100)})"})
    return cards, rows
