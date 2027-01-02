"""The read-only guard: what a browser may send while Atlas must not change anything.

Plain code, used by the look inside a page (inside.py), by the scenarios of a project that may not create test records (flowrun.py), by the explorer
agent and by the helper browsers. Everything but GET / HEAD / OPTIONS / QUERY is stopped, on every tab and popup, except the POSTs a page sends by
itself while it is only being opened: that is how such a page loads its data, so the same request passes later too (a filter, a sort)."""
import json
import re

from core import is_site_api

SAFE = ("GET", "HEAD", "OPTIONS", "QUERY")
# a service worker sends requests past every guard, so it is blocked (service_workers="block"); this keeps a page that registers one from
# getting "nothing" back and logging an error that would look like a fault of the site
NO_WORKER = "try { if (navigator.serviceWorker) navigator.serviceWorker.register = () => new Promise(() => {}); } catch (e) {}"
# What a page sends while it is being left (pagehide, unload, a keepalive on beforeunload) goes out past every route, so it is stopped in the page itself.
QUIET_LEAVING = """(() => {
  const w = window;                        // a new tab may keep its window object from the empty page it started on, so the state lives on it
  w.__atlasGone = false;
  const real = () => location.href !== 'about:blank';            // leaving the empty page a new tab starts on saves nothing, and must not silence the page that follows
  addEventListener('beforeunload', () => { w.__atlasGone = real(); setTimeout(() => { w.__atlasGone = false; }, 0); }, true);
  addEventListener('pagehide', () => { w.__atlasGone = real(); }, true);
  addEventListener('pageshow', () => { w.__atlasGone = false; }, true);
  if (w.fetch.__atlas) return;
  const drop = (m, u) => { try { const k = '__atlas_dropped__';          // for the guard to read on the next page: a message from a page that is going away is lost
    sessionStorage.setItem(k, (sessionStorage.getItem(k) || '') + String(m).toUpperCase() + ' ' + new URL(u, location.href).href + '\\n'); } catch (e) {} };
  const writes = m => !w.__atlasMayWrite && !/^(GET|HEAD|OPTIONS|QUERY)?$/i.test(m || '');
  const f = w.fetch, b = navigator.sendBeacon, o = XMLHttpRequest.prototype.open, s = XMLHttpRequest.prototype.send;
  w.fetch = function (i, n) {
    const m = (n && n.method) || (i && i.method);
    if (w.__atlasGone && writes(m)) { drop(m, (i && i.url) || i); return new Promise(() => {}); }
    return f.apply(this, arguments);
  };
  w.fetch.__atlas = true;
  if (b) navigator.sendBeacon = function (u) { if (w.__atlasGone && !w.__atlasMayWrite) { drop('POST', u); return true; } return b.apply(this, arguments); };
  XMLHttpRequest.prototype.open = function (m, u) { this.__atlasMethod = m; this.__atlasUrl = u; return o.apply(this, arguments); };
  XMLHttpRequest.prototype.send = function () { if (w.__atlasGone && writes(this.__atlasMethod)) { drop(this.__atlasMethod, this.__atlasUrl); return undefined; } return s.apply(this, arguments); };
})();"""


# an address that only counts visitors: what is sent there on leaving a page says nothing about the test
TRACKING = re.compile(r"/(?:[\w-]*analytics|telemetry|metrics|insights|collect|track|tracking|beacon|rum|stats)(?:/|$)", re.I)


# an address that ends the session: /logout, /users/sign_out, /Account/LogOff, ?action=logout, #/signout (not "sign-off", which approves something)
SIGN_OUT_ADDRESS = re.compile(r"(?:/(?:(?:do|user|account)[-_]?)?(?:log[-_]?(?:out|off)|sign[-_]?out)(?:[-_]?user)?(?:\.\w{2,5})?/?(?=$|[?#;])"
                              r"|[?&](?:action|do|op|cmd|task|mode)=(?:log[-_]?(?:out|off)|sign[-_]?out)\b|[?&](?:log[-_]?out|sign[-_]?out)(?=$|[=&#]))", re.I)


def sign_out_address(url):
    return bool(SIGN_OUT_ADDRESS.search(re.sub(r"^[a-z]+://[^/?#]*", "", str(url or ""), flags=re.I)))


def call_sign(method, url, body):
    """What a request asks for. Many products send every request to one address, so the name of the operation belongs to it."""
    ops = []
    try:
        d = json.loads(body or "")
        for x in (d if isinstance(d, list) else [d])[:10]:
            if isinstance(x, dict):
                ops.append(tuple(str(x[k])[:3000] for k in ("query", "operationName", "method", "action", "op", "type", "command") if k in x))
    except (ValueError, TypeError):
        pass
    return method, url.split("?")[0], tuple(ops)


def reads(sign, known, opening):
    """May this request pass in look-only mode? A POST that a page sends by itself while it is only being opened is how that page loads its data: that one, and the same one later (a filter, a sort), is let through."""
    method, _, ops = sign
    if method in SAFE:
        return True
    if method != "POST" or any(re.match(r"\s*mutation\b", v) for op in ops for v in op):
        return False
    if opening:
        known.add(sign)
    return sign in known


class Guard:
    """One guard for the whole browser context. `known` holds the POSTs seen while pages were only being opened.

    `with guard:` closes it. While it is open every POST is noted as known (learn=True), which suits a crawl that only opens pages; a run sets
    learn=False once it is signed in, and then learns only from what `opening()` and `followed()` point at, on the test's own tab."""

    def __init__(self, ctx):
        self.ctx, self.on, self.known, self.held = ctx, False, set(), []
        self.dropped = []                                          # saves stopped inside a page that was being left
        self.no_signout, self.outs = False, []                     # a scenario without the sign-out permission: pages that would sign out are not asked for
        self.learn, self.base = True, ""
        self.page, self.from_load, self.link = None, False, ""
        ctx.on("request", self._seen)
        ctx.add_init_script(QUIET_LEAVING)
        ctx._atlas_quiet = True

    def collect(self, page):
        """The saves that pages of this site did not get to send while they were being left (same tab, same origin), taken once."""
        try:
            text = page.evaluate("() => { const v = sessionStorage.getItem('__atlas_dropped__'); sessionStorage.removeItem('__atlas_dropped__'); return v || ''; }")
        except Exception:                                          # noqa: BLE001
            return self.dropped
        for line in text.splitlines():
            method, _, url = line.partition(" ")
            url = url.split("?")[0]
            if url and (not self.base or is_site_api(url, self.base)) and not TRACKING.search(url):
                self.dropped.append(f"{method} {url}")
        return self.dropped

    def _sign(self, q):
        try:
            body = q.post_data
        except Exception:                                          # noqa: BLE001  (a file or other binary content)
            body = None
        return call_sign(q.method, q.url, body)

    def _seen(self, q):
        if self.learn and not self.on and q.method == "POST":
            reads(self._sign(q), self.known, True)

    def _opening(self, q):
        """Is this request part of a page being opened on the test's own tab (a goto, or the page a followed link led to)?"""
        if self.page is None or not (self.from_load or self.link):
            return False
        try:
            if q.frame.page != self.page:
                return False
            return self.from_load or self.page.url.split("#")[0] == self.link
        except Exception:                                          # noqa: BLE001  (a request of no tab)
            return False

    def _route(self, route):
        q = route.request
        if self.no_signout and q.is_navigation_request() and sign_out_address(q.url):
            self.outs.append(f"{q.method} {q.url.split('?')[0]}")
            return route.abort("aborted")                          # the browser stays on the page it is on
        if reads(self._sign(q), self.known, self._opening(q)):
            return route.fallback()
        if q.resource_type != "ping" and (not self.base or is_site_api(q.url, self.base)):          # a tracker's beacon is stopped too, but says nothing about the test
            self.held.append(f"{q.method} {q.url.split('?')[0]}")
        return route.abort()

    def followed(self, loc):
        """Just before a click: a plain link to another address opens a page, so what that page sends to load itself may pass."""
        try:
            href = loc.evaluate("e => { const a = e.closest('a[href]'); return a && !a.getAttribute('onclick') && !/^\\s*(#|javascript:)/i.test(a.getAttribute('href')) ? a.href.split('#')[0] : ''; }")
            self.link = href if self.page is not None and href != self.page.url.split("#")[0] else ""
        except Exception:                                          # noqa: BLE001
            self.link = ""

    def settle(self, page=None):
        """The page that was being opened is there: from now on nothing new is learned."""
        if page is not None and (self.from_load or self.link):
            try:
                page.wait_for_load_state("networkidle", timeout=5000)
            except Exception:                                      # noqa: BLE001
                pass
        self.from_load, self.link = False, ""

    def leave(self, page):
        """Leave the page while the guard is closed: what a page saves on its way out (on blur, on unload, a delayed autosave) is stopped too."""
        try:
            if page.url != "about:blank":
                page.evaluate("() => document.activeElement && document.activeElement.blur && document.activeElement.blur()")          # a save on blur happens now, where it is stopped
                page.goto("about:blank")
                page.wait_for_timeout(300)
        except Exception:                                          # noqa: BLE001
            pass

    def __enter__(self):
        self.on = True
        self.ctx.route("**/*", self._route)
        return self

    def __exit__(self, *exc):
        self.ctx.unroute("**/*", self._route)
        self.on = False
        return False


def guard_of(ctx):
    """The one guard of a browser context, so what one scenario learned by opening a page is known to the next."""
    g = getattr(ctx, "_atlas_guard", None)
    if g is None:
        g = ctx._atlas_guard = Guard(ctx)
    return g


def may_write(page):
    """The tester allows test records after all: a browser that was made read-only no longer holds back what a page saves when it is left."""
    ctx = getattr(page, "context", None)
    if getattr(ctx, "_atlas_quiet", False):
        ctx.add_init_script("window.__atlasMayWrite = true")
        ctx._atlas_quiet = False
        for p in ctx.pages:
            try:
                p.evaluate("window.__atlasMayWrite = true")
            except Exception:                                      # noqa: BLE001
                pass


def new_context(br, may_write, **kw):
    """A browser context for a run. In a project that may not create test records service workers are blocked and the guard is ready."""
    ctx = br.new_context(**kw, **({} if may_write else {"service_workers": "block"}))
    if not may_write:
        ctx.add_init_script(NO_WORKER)
        guard_of(ctx)
    return ctx
