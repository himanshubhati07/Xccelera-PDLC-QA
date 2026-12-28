"""Look inside a page: press what only shows something (menus, tabs, buttons that open a form or a panel), then press what that brought up, until nothing new appears.
Two guards, both plain code:
  - a button that decides, deletes, sends, pays or signs out is never pressed;
  - while Atlas presses, the browser stops every request that could change something (all but GET / HEAD / OPTIONS, and the POSTs a page already sends just by being opened),
    on every tab and popup, so a button that acts at once never reaches the site.
What was seen and not looked into is kept, with the reason."""
import json
import os
import re
import time

from core import go, host_of, place_of
from driver import never_press
from explorer import call_sign, reads

MAX_PRESSES, MAX_DEPTH, MAX_SECONDS = (int(os.environ.get(k) or v) for k, v in (("ATLAS_PAGE_PRESSES", 40), ("ATLAS_PRESS_DEPTH", 3), ("ATLAS_PAGE_SECONDS", 120)))          # per page
MAX_FORMS = 12                                                    # first-level forms kept in "deep" (the AI reads those)
STAYS = re.compile(r"^(cancel|close|back|dismiss|no|x|×|previous)\b", re.I)          # closing something shows nothing new
# Never pressed here although never_press() does not know the word: these change what the session is, or work only in this browser.
SKIP = re.compile(r"log.?out|sign.?out|log off|switch (account|user|role|workspace|organi[sz]ation)|impersonat|print|download|export|copy|share", re.I)

OPENERS_JS = """() => {
  const vis = el => { const r = el.getBoundingClientRect(), s = getComputedStyle(el); return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
  const q = 'button, [role=button], [role=tab], [role=menuitem], summary, [aria-haspopup]:not(input), a[href="#"], a:not([href])[onclick]';
  document.querySelectorAll('[data-atlas-o]').forEach(e => e.removeAttribute('data-atlas-o'));
  return [...document.querySelectorAll(q)].filter(vis).map((e, i) => (e.setAttribute('data-atlas-o', i), {i,
    text: (e.innerText || e.getAttribute('aria-label') || e.title || '').trim().replace(/\\s+/g, ' ').slice(0, 60), tab: e.getAttribute('role') === 'tab',
    off: !!e.disabled || e.getAttribute('aria-disabled') === 'true', nav: !!e.closest('nav,aside,header,[role=navigation]'), file: !!e.querySelector('input[type=file]')}));
}"""


class Guard:
    """One guard for the whole browser context. `known` holds the POSTs seen while pages were only being opened: that is how those pages load their data."""

    def __init__(self, ctx):
        self.ctx, self.on, self.known, self.held = ctx, False, set(), []
        ctx.on("request", self._seen)

    def _sign(self, q):
        try:
            body = q.post_data
        except Exception:                                          # noqa: BLE001  (a file or other binary content)
            body = None
        return call_sign(q.method, q.url, body)

    def _seen(self, q):
        if not self.on and q.method == "POST":
            reads(self._sign(q), self.known, True)

    def _route(self, route):
        q = route.request
        if reads(self._sign(q), self.known, False):
            return route.fallback()
        self.held.append(f"{q.method} {q.url.split('?')[0]}")
        return route.abort()

    def __enter__(self):
        self.on = True
        self.ctx.route("**/*", self._route)
        return self

    def __exit__(self, *exc):
        self.ctx.unroute("**/*", self._route)
        self.on = False
        return False


def _key(x):
    return json.dumps(x, sort_keys=True)


def _fresh(before, after):
    out = {}
    for k in ("files", "boxes", "btns", "checks"):
        seen = {_key(x) for x in before.get(k, [])}
        out[k] = [x for x in after.get(k, []) if _key(x) not in seen]
    return out


def _openers(page):
    try:
        return page.evaluate(OPENERS_JS)
    except Exception:                                              # noqa: BLE001
        return []


def _why_not(o):
    if not o["text"]:
        return "it has no name"
    if never_press(o["text"]) and not STAYS.search(o["text"]):
        return "it decides, deletes, sends, pays or signs out"
    if SKIP.search(o["text"]) or o["file"]:
        return "it changes the session or only hands out a file"
    if o["off"]:
        return "greyed out"
    return ""


def _click(page, name, tab):
    o = next((o for o in _openers(page) if o["text"] == name and o["tab"] == tab), None)
    if o is None:
        raise LookupError("it was no longer on the page")
    page.locator(f'[data-atlas-o="{o["i"]}"]').first.click(timeout=3000)
    page.wait_for_timeout(600)


def settle(page, most=12.0):
    """Wait until the page has stopped drawing: the same number of controls and words for a second. A slow page otherwise looks empty, and nothing on it would be read or pressed."""
    end, was, same = time.time() + most, None, 0
    while time.time() < end:
        try:
            now = page.evaluate("() => [document.querySelectorAll('a[href],button,[role=button],input,select,textarea').length, (document.body.innerText || '').length]")
        except Exception:                                          # noqa: BLE001  (the page is changing right now)
            now = None
        same = same + 1 if now and now == was and now[0] else 0
        if same >= 2:
            return
        was = now
        page.wait_for_timeout(500)


def _reset(page, url, trail):
    """The page as it was after pressing `trail`: loaded again and replayed, so one press never depends on what the last one left behind."""
    go(page, url, wait_until="domcontentloaded", timeout=30000)
    try:
        page.wait_for_load_state("networkidle", timeout=4000)
    except Exception:                                              # noqa: BLE001
        pass
    settle(page)
    for name, tab in trail:
        _click(page, name, tab)


def look_inside(page, path, base, snap, inspect, guard=None, nav_done=None, presses=MAX_PRESSES, depth=MAX_DEPTH, seconds=MAX_SECONDS):
    """Returns {'deep': first-level forms, 'inside': everything else that appeared, 'left': [{label, why}], 'found': [other addresses a press led to]}."""
    guard = guard or Guard(page.context)
    url, host = base.rstrip("/") + path, host_of(base)
    deep, inside, left, found, popups = [], [], {}, [], []
    had, thin = len(_openers(page)), ""
    for again in (False, True):                                     # reading the tabs or stages may have left another one selected: load the page afresh
        try:
            _reset(page, url, [])
        except Exception:                                          # noqa: BLE001
            pass
        if len(_openers(page)) >= (had + 1) // 2:
            break
        if again:
            thin = "it did not load fully when Atlas opened it again, so not everything on it was pressed"
    first, start = inspect(page), time.time()
    keys = ("files", "boxes", "btns", "checks")
    seen = {_key(x) for k in keys for x in first.get(k, [])}

    def on_popup(p):
        popups.append(p)

    todo, tried, pressed, groups, moved = [], set(), 0, set(), False

    def look():
        """What the page offers right now: the same answer means a press left nothing behind, so the page is not loaded again."""
        return place_of(page.url), _key(inspect(page)), _key([(o["text"], o["tab"], o["off"]) for o in _openers(page)])

    def queue_from(openers, trail):
        for o in openers:
            name = o["text"]
            if (name, o["tab"]) in tried or STAYS.search(name or "x"):
                continue
            tried.add((name, o["tab"]))
            if o["nav"] and not trail:                              # the menu is the same on every page: a button in it is pressed once per site
                if nav_done is None or name in nav_done:
                    continue
            why = _why_not(o)
            if why:
                if name and why != "greyed out":
                    left[name] = why
                continue
            grp = rows.get(name)
            if grp:                                                 # the same button on every row: one of them shows what all of them do
                if grp in groups:
                    continue
                groups.add(grp)
            todo.append((trail, name, o["tab"], o["nav"]))

    rows = {b["text"]: b["grp"] for b in first.get("btns", []) if b.get("grp")}
    with guard:
        page.context.on("page", on_popup)
        try:
            queue_from(_openers(page), [])
            same = {(): look()}
            while todo:
                trail, name, tab, nav = todo.pop(0)
                if pressed >= presses or time.time() - start > seconds:
                    left.setdefault(name, "the limit for one page was reached")
                    continue
                pressed += 1
                if nav and nav_done is not None:
                    nav_done.add(name)
                try:
                    at = tuple(n for n, _ in trail)
                    if look() != same.get(at):
                        moved = True
                        _reset(page, url, trail)
                        same[at] = look()
                    before, was = inspect(page), {(o["text"], o["tab"]) for o in _openers(page)}
                    _click(page, name, tab)
                    moved = True
                    here = place_of(page.url)
                    if host_of(page.url) != host:
                        continue
                    if here.split("?")[0].rstrip("/") != path.split("?")[0].rstrip("/"):
                        found.append((here, name))                  # a page reached only by a button: the crawl opens it in its own turn
                        continue
                    after = inspect(page)
                    new = _fresh(before, after)
                    new = {k: [x for x in v if _key(x) not in seen] for k, v in new.items()}
                    seen |= {_key(x) for v in new.values() for x in v}
                    rows.update({b["text"]: b["grp"] for b in new["btns"] if b.get("grp")})
                    opened = [o for o in _openers(page) if (o["text"], o["tab"]) not in was]
                    if any(new.values()):
                        rec = {"path": [n for n, _ in trail] + [name], **new}
                        if not trail and not tab and (new["files"] or new["boxes"] or new["checks"]) and len(deep) < MAX_FORMS:
                            deep.append({"via": name, **new})
                        else:
                            inside.append(rec)
                        snap(f"Looked inside '{name}'")
                    if opened:
                        if len(trail) + 1 < depth:
                            queue_from(opened, trail + [(name, tab)])
                        else:
                            for o in opened:
                                if not _why_not(o) and not STAYS.search(o["text"]):
                                    left.setdefault(o["text"], f"more than {depth} presses deep")
                    if look() != same[at]:
                        page.keyboard.press("Escape")                # most menus and dialogs close with this, which saves loading the page again
                        page.wait_for_timeout(250)
                except Exception as exc:                            # noqa: BLE001
                    left.setdefault(name, "it could not be pressed: " + str(exc).split("\n")[0][:80])
            page.wait_for_timeout(300)                              # a late request of the last press is stopped too
        finally:
            page.context.remove_listener("page", on_popup)
            for p in popups:
                try:
                    p.close()
                except Exception:                                   # noqa: BLE001
                    pass
    if moved:
        try:
            _reset(page, url, [])
        except Exception:                                           # noqa: BLE001
            pass
    return {"deep": deep, "inside": inside, "left": [{"label": k, "why": v} for k, v in left.items()], "found": found, **({"thin": thin} if thin else {})}
