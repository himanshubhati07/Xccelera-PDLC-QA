"""Access taken away: when a user's role is removed or the user is turned off, their access must really stop, also for a login that is already open.

How it runs (Atlas never changes users itself; the tester does that one step in the site's own admin screen):
  1. before()   a test user signs in in a separate window; Atlas notes which screens and data calls that login opens, and keeps a copy of the login
  2. the tester takes access away (turns the user off, or removes one role) and presses Done in the chat
  3. after()    the old login (the copy, and the window that is still open) and a fresh sign-in of the same user are tried again:
                  turned off  -> the old login must be refused and a new sign-in must not get in
                  role removed -> the old login may not open more than a fresh sign-in now opens (no right outlives its removal)
  4. the tester is reminded to give the access back
Only GET is sent; nothing is created, changed or deleted. Findings come back as cards like the other whole-site checks, so they become bugs.
"""
import contextlib

import checked
import rolecheck
from core import redact
from seccheck import LOGIN_PAGE, _endpoint_paths, http, login_headers
from sitecheck import _card as _site_card

MAX_SCREENS = 12
MAX_CALLS = 6

CAUSES = {
    "v_session": ("security", "A user who was turned off can still use the site with the login they already had open.",
                  ["Logins (sessions or tokens) are not ended when a user is turned off", "The server checks the user only at sign-in, not on every request"],
                  "Backend / Security", "High", "Turning a user off ends every login they have at once"),
    "v_login": ("security", "A user who was turned off can still sign in.",
                ["Turning the user off did not reach the sign-in", "The sign-in does not look at whether the user is still active"],
                "Backend / Security", "Critical", "A turned-off user cannot sign in"),
    "v_stale": ("security", "After a role was taken away, the login that was already open can still use what that role allowed.",
                ["Rights are kept in the login (token or session) and only read again at the next sign-in", "The server trusts the rights saved in the login instead of checking them"],
                "Backend / Security", "High", "When a role is taken away, the user loses its rights at once, also in the login they already have open"),
}
STEPS = {
    "v_session": lambda p: ["Sign in as the test user and keep the window open", "As an admin, turn that user off", f"In the test user's window, open {p} again"],
    "v_login": lambda p: ["As an admin, turn the test user off", "Sign in as that user"],
    "v_stale": lambda p: ["Sign in as the test user and keep the window open", "As an admin, take one role away from that user", f"In the test user's window, open {p} again",
                          "Compare with a fresh sign-in of the same user"],
}


def card(key, path, detail):
    return _site_card(key, path, detail, table=CAUSES, feature="security", steps=STEPS[key](path))


class Before:
    """What the test user could open before the access was taken away, with their login kept open."""
    def __init__(self, ctx, page, copy, screens, calls):
        self.ctx, self.page, self.copy, self.screens, self.calls = ctx, page, copy, screens, calls

    def close(self):
        with contextlib.suppress(Exception):
            self.ctx.close()


def _open_screens(page, base, screens):
    return {rolecheck.key_of(s) for s in screens if rolecheck.probe_screen(page, base, s)[0] == "open"}


class Calls(list):
    """The calls this login may use. unknown: those that gave no clear answer (nothing, or a redirect that is not the sign-in page)."""
    def __init__(self):
        super().__init__()
        self.unknown = []


def _calls_ok(base, paths, headers):
    got = Calls()
    for p in paths:
        code = http(base.rstrip("/") + p, headers, limit=LOGIN_PAGE, same=True)[0]
        if not code:
            got.unknown.append(p)
        elif code < 300:
            got.append(p)
    return got


def before(br, base, email, password, screens, endpoints, ui_login, progress=lambda m: None):
    """(Before, note). Signs the test user in, in a separate window, and notes what that login opens. Before is None when it could not."""
    progress("Signing in as the test user and noting what it can open")
    ctx = br.new_context(viewport={"width": 1366, "height": 800})
    auth = {}
    try:
        pg = ctx.new_page()
        pg.on("request", lambda r: auth.setdefault("h", r.headers.get("authorization")) if r.headers.get("authorization") else None)
        if not ui_login(pg, base, email, password):
            ctx.close()
            return None, "the test user could not sign in (wrong password, or a second step is needed)"
        pg.wait_for_timeout(1500)
        scr = rolecheck.distinct(screens)[:MAX_SCREENS]
        opened = _open_screens(pg, base, scr)
        copy = login_headers(ctx.cookies(), base, auth.get("h"))
        calls = _calls_ok(base, _endpoint_paths(endpoints, MAX_CALLS), copy)
        if not opened and not calls:
            ctx.close()
            return None, "the test user could open no screen and no data call, so there is nothing to take away"
        return Before(ctx, pg, copy, [s for s in scr if rolecheck.key_of(s) in opened], calls), ""
    except Exception as exc:                                                           # noqa: BLE001
        with contextlib.suppress(Exception):
            ctx.close()
        return None, f"the test user could not be signed in ({redact(str(exc).splitlines()[0] if str(exc) else type(exc).__name__, 100)})"


def _fresh(br, base, email, password, screens, endpoints, ui_login):
    """(signed in?, screens a new sign-in opens, calls it may use)."""
    ctx = br.new_context(viewport={"width": 1366, "height": 800})
    auth = {}
    try:
        pg = ctx.new_page()
        pg.on("request", lambda r: auth.setdefault("h", r.headers.get("authorization")) if r.headers.get("authorization") else None)
        if not ui_login(pg, base, email, password):
            return False, set(), []
        pg.wait_for_timeout(1500)
        return True, _open_screens(pg, base, screens), _calls_ok(base, endpoints, login_headers(ctx.cookies(), base, auth.get("h")))
    finally:
        with contextlib.suppress(Exception):
            ctx.close()


def after(b, br, base, email, password, mode, ui_login, progress=lambda m: None):
    """(cards, proof, notes). mode "off" = the user was turned off, "role" = one role or right was taken away."""
    cards, proof, notes = [], [], []
    try:
        progress("Trying the old login again")
        old_screens = _open_screens(b.page, base, b.screens)
        old_calls = _calls_ok(base, b.calls, b.copy)
        progress("Signing in again as the same user")
        got_in, new_screens, new_calls = _fresh(br, base, email, password, b.screens, b.calls, ui_login)
        unknown = set(getattr(old_calls, "unknown", [])) | (set(getattr(new_calls, "unknown", [])) if mode != "off" else set())
        if unknown:
            notes.append(f"{', '.join(sorted(unknown)[:4])} gave no clear yes or no, so it is not known if that access stopped")
        if mode == "off":
            checked.ok(("v_session", "v_login"))
            checked.skip("v_stale")
            still = sorted(old_calls) + sorted(old_screens)
            if still:
                cards.append(card("v_session", still[0], f"after the user was turned off, the login that was already open still opened {', '.join(still[:4])}"))
            else:
                proof.append(f"after the user was turned off, the open login was refused on {len(b.calls) - len(unknown)} data call(s) and {len(b.screens)} screen(s)")
                if unknown:
                    checked.skip("v_session")
            if got_in and (new_screens or new_calls):
                where = sorted(new_screens | set(new_calls))
                cards.append(card("v_login", "the sign-in", f"the turned-off user signed in again and opened {', '.join(where[:4])}"))
            else:
                proof.append("the turned-off user could not sign in again" if not got_in else "the turned-off user got in but could open nothing")
        else:
            checked.skip(("v_session", "v_login"))
            if not got_in:
                checked.skip("v_stale")
                notes.append("the user could not sign in again after the role was taken away, so the old and the new login could not be compared")
            else:
                stale = sorted((old_screens - new_screens) | (set(old_calls) - set(new_calls) - unknown))
                lost = sorted(({rolecheck.key_of(s) for s in b.screens} - new_screens) | (set(b.calls) - set(new_calls) - unknown))
                (checked.ok if stale or (lost and not unknown) else checked.skip)("v_stale")
                if stale:
                    cards.append(card("v_stale", stale[0], f"a fresh sign-in no longer opens {', '.join(stale[:4])}, but the login that was already open still does"))
                elif lost:
                    proof.append(f"the role was taken away: {', '.join(lost[:4])} closed for the new sign-in and for the login that was already open")
                else:
                    notes.append("the new sign-in opens the same screens and data calls as before, so the right that was taken away is not one Atlas could see on these pages")
    except Exception as exc:                                                           # noqa: BLE001
        checked.skip(tuple(CAUSES))
        notes.append(f"the access could not be tried again ({redact(str(exc).splitlines()[0] if str(exc) else type(exc).__name__, 100)})")
    finally:
        b.close()
    return cards, proof, notes
