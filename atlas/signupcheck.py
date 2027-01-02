"""Sign-up: does creating an account work, and does it refuse what it must refuse?

This CREATES ACCOUNTS on the site, so it runs only with the tester's permission (asked in the chat).
  * Refusals, each with a made-up address at example.com (no real person gets mail): a weak password, two different
    passwords in the two password boxes, an address that is not an address.
  * The real sign-up, only when a test inbox is saved: a fresh plus-address of that inbox (name+atlas123@domain), a
    strong password, then the verification e-mail is read from the inbox (a link is opened, a code is typed), and the
    new account must be able to sign in.
Nothing is deleted; the new test accounts stay on the site (their addresses all start with the inbox name and +atlas).
"""
import random
import re
import string
import time

import checked
import discover
import inbox
from core import redact
from sitecheck import _card

SIGNUP_LINK = re.compile(r"^\W*(sign ?up|register|create (an |your )?account|join( now| free)?|get started|new here\??|open an account)\W*$", re.I)
SIGNUP_BTN = re.compile(r"sign ?up|register|create (an |my |your )?account|join|get started|continue|next|submit", re.I)
SUCCESS = re.compile(r"check your (e-?mail|inbox)|verify your (e-?mail|account)|confirmation (e-?mail|link)|we (have )?sent|account (was |has been )?created|welcome|thanks for signing up|registration (was )?successful", re.I)
REFUSED = re.compile(r"password|too short|at least|weak|must (contain|include|be)|match|valid (e-?mail|address)|invalid|required|already", re.I)
ALERTS = "[role=alert]:visible, [class*=error i]:visible, [class*=invalid i]:visible, [class*=alert i]:visible, [aria-invalid=true]:visible, [class*=toast i]:visible"

CAUSES = {
    "u_weak": ("security", "The sign-up accepted a very weak password (“123”), so accounts can be taken over easily.", ["No password rules on the server", "Rules only in the page, not on the server"],
               "Backend", "Medium", "A weak password is refused with a clear rule (length, mix of characters)"),
    "u_mismatch": ("product bug", "The sign-up accepted two different passwords in the “password” and “confirm password” boxes.", ["The two boxes are not compared"],
                   "Frontend", "Medium", "Two different passwords are refused with a clear message"),
    "u_bademail": ("product bug", "The sign-up accepted something that is not an e-mail address.", ["The address is not checked"], "Frontend / Backend", "Low", "An address that is not an e-mail is refused"),
    "u_crash": ("product bug", "The sign-up crashed (a server error).", ["The sign-up path does not handle this input"], "Backend", "High", "A clear message, never a server error"),
    "u_broken": ("product bug", "Creating an account does not work: a correct sign-up was refused or nothing happened.", ["The sign-up form or its server call is broken", "A rule the page does not explain"],
                 "Frontend / Backend", "High", "A correct sign-up creates the account (or says that a confirmation e-mail was sent)"),
    "u_nomail": ("product bug", "No confirmation e-mail arrived after signing up (waited 2 minutes).", ["The e-mail is not sent", "It goes to spam", "The mail service is down"],
                 "Backend", "Medium", "A confirmation e-mail arrives within a minute or two"),
    "u_nologin": ("product bug", "The new account could not sign in after its e-mail was confirmed.", ["The confirmation did not activate the account", "The account waits for an approval the page does not mention"],
                  "Backend", "Medium", "After confirming the e-mail, the new account can sign in"),
}


def _card_for(key, path, detail):
    return _card(key, path, detail, name="Sign-up", table=CAUSES, feature="sign-up")


def strong_password():
    pick = random.SystemRandom().choice
    return "At-" + "".join(pick(string.ascii_letters + string.digits) for _ in range(12)) + "!9"


def _fake_email():
    return "atlas.signup." + "".join(random.choice(string.ascii_lowercase) for _ in range(8)) + "@example.com"


def _is_form(page):
    try:
        return page.locator('input[type="password"]:visible').count() >= 1 and page.locator('input[type="email"]:visible, input[name*="mail" i]:visible, input[autocomplete="email"]:visible').count() >= 1
    except Exception:                                                              # noqa: BLE001
        return False


def _looks_signup(page):
    """A sign-up form, not a sign-in form that a single-page site shows for every address: two password boxes, or a heading/button that says sign up."""
    try:
        if page.locator('input[type="password"]:visible').count() >= 2:
            return True
        words = " ".join(page.locator("h1:visible, h2:visible, h3:visible, button:visible, [role=button]:visible, input[type=submit]:visible").all_inner_texts())
        words += " " + " ".join(page.locator("input[type=submit]:visible").evaluate_all("els => els.map(e => e.value)"))
        return bool(re.search(r"sign ?up|register|create (an |your |my )?account|join", words, re.I))
    except Exception:                                                              # noqa: BLE001
        return False


def open_signup(page, base):
    """Opens the sign-up form (an address box and a password box). Returns its path, or "" when the site has none."""
    root = base.rstrip("/")
    for p in ("/signup", "/sign-up", "/register", "/join", "/create-account", "/auth/register", "/auth/signup", "/login", "/signin", ""):
        try:
            page.goto(root + p, wait_until="domcontentloaded", timeout=20000)
        except Exception:                                                          # noqa: BLE001
            continue
        page.wait_for_timeout(900)
        discover.close_consent(page)
        if p in ("/signup", "/sign-up", "/register", "/join", "/create-account", "/auth/register", "/auth/signup") and _is_form(page) and _looks_signup(page):
            return discover.place_of(page.url) or p
        link = page.get_by_role("link", name=SIGNUP_LINK).or_(page.get_by_role("button", name=SIGNUP_LINK)).first
        try:
            if link.count():
                link.click(timeout=4000)
                page.wait_for_timeout(1500)
                if _is_form(page) and _looks_signup(page):
                    return discover.place_of(page.url) or "/signup"
        except Exception:                                                          # noqa: BLE001
            continue
    return ""


FILL_JS = """(v) => {
  const vis = e => { const r = e.getBoundingClientRect(), s = getComputedStyle(e); return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
  const pw = [...document.querySelectorAll('input[type=password]')].filter(vis);
  const form = (pw[0] && (pw[0].closest('form') || pw[0].closest('[role=dialog]') || pw[0].parentElement.closest('div'))) || document.body;
  const set = (e, val) => { const p = Object.getPrototypeOf(e); const d = Object.getOwnPropertyDescriptor(p, 'value'); d.set.call(e, val);
                            e.dispatchEvent(new Event('input', {bubbles: true})); e.dispatchEvent(new Event('change', {bubbles: true})); };
  const filled = [];
  pw.forEach((e, i) => { set(e, i === 0 ? v.pw : v.pw2); filled.push(i === 0 ? 'password' : 'confirm password'); });
  for (const e of [...form.querySelectorAll('input, select, textarea')].filter(vis)) {
    const t = (e.type || '').toLowerCase(), hint = [e.name, e.id, e.placeholder, e.getAttribute('aria-label'), e.getAttribute('autocomplete'), (e.labels && e.labels[0] && e.labels[0].innerText) || ''].join(' ').toLowerCase();
    if (t === 'password' || t === 'hidden' || t === 'submit' || t === 'button' || e.disabled) continue;
    if (t === 'checkbox') { if (/terms|agree|accept|privacy|policy|consent/.test(hint) && !e.checked) { e.click(); filled.push('accept the terms'); } continue; }
    if (t === 'radio' || t === 'file') continue;
    if (e.tagName === 'SELECT') { const o = [...e.options].find(o => o.value && !o.disabled); if (o && !e.value) { e.value = o.value; e.dispatchEvent(new Event('change', {bubbles: true})); filled.push('a choice in a list'); } continue; }
    if (e.value) continue;
    if (t === 'email' || /mail/.test(hint)) { set(e, v.email); filled.push('e-mail'); }
    else if (/first|given|fname/.test(hint)) { set(e, 'Atlas'); filled.push('first name'); }
    else if (/last|family|surname|lname/.test(hint)) { set(e, 'Test'); filled.push('last name'); }
    else if (/user ?name|login|handle/.test(hint)) { set(e, v.user); filled.push('user name'); }
    else if (/name/.test(hint)) { set(e, 'Atlas Test'); filled.push('name'); }
    else if (t === 'tel' || /phone|mobile/.test(hint)) { continue; }
    else if (e.required) { set(e, 'Atlas test'); filled.push(hint.trim().slice(0, 30).replace(/[\\uD800-\\uDBFF]$/, '') || 'a required box'); }
  }
  return filled;
}"""


def _submit_and_read(page, email, pw, pw2=None):
    """Fill the form, send it, and read what happened: (outcome, message). outcome: refused | accepted | crashed | silent."""
    seen = []
    on = lambda r: seen.append(r.status) if r.request.method in ("POST", "PUT") else None            # noqa: E731
    page.on("response", on)
    try:
        user = re.sub(r"[^a-z0-9]", "", email.split("@")[0].lower())[:20] or "atlastest"
        page.evaluate(FILL_JS, {"email": email, "pw": pw, "pw2": pw if pw2 is None else pw2, "user": user})
        start = page.url
        btn = page.get_by_role("button", name=SIGNUP_BTN).last
        try:
            btn.click(timeout=4000)
        except Exception:                                                          # noqa: BLE001
            page.locator('input[type="password"]:visible').first.press("Enter")
        for _ in range(30):
            page.wait_for_timeout(300)
            if seen or page.url != start or _alerts(page):
                break
        page.wait_for_timeout(1200)
        msg = _alerts(page)
        body = ""
        try:
            body = page.inner_text("body")[:3000]
        except Exception:                                                          # noqa: BLE001
            pass
        invalid = 0
        try:
            invalid = page.evaluate("() => [...document.querySelectorAll('input')].filter(e => e.willValidate && !e.checkValidity()).length")
        except Exception:                                                          # noqa: BLE001
            pass
        if any(x >= 500 for x in seen):
            return "crashed", f"the server answered {max(seen)}"
        if SUCCESS.search(body) and not (msg and REFUSED.search(msg)):
            return "accepted", SUCCESS.search(body).group(0)
        if invalid or (msg and REFUSED.search(msg)) or any(400 <= x < 500 for x in seen):
            return "refused", msg or ("the browser refused the form" if invalid else f"the server answered {next(x for x in seen if 400 <= x < 500)}")
        if page.url != start and not _is_form(page):
            return "accepted", "the form went away and a new page opened"
        return "silent", msg
    finally:
        page.remove_listener("response", on)


def _alerts(page):
    try:
        return " ".join(t.strip() for t in page.locator(ALERTS).all_inner_texts() if t.strip())[:300]
    except Exception:                                                              # noqa: BLE001
        return ""


def refusal_checks(br, base, progress=lambda m: None):
    """(cards, proof, notes): the sign-up must refuse a weak password, two different passwords and a non-address. Made-up example.com addresses only."""
    cards, proof, notes = [], [], []
    cases = [("u_weak", "a weak password (“123”)", lambda: (_fake_email(), "123", None)),
             ("u_bademail", "an address that is not an e-mail (“not-an-email”)", lambda: ("not-an-email", strong_password(), None))]
    first = br.new_context(viewport={"width": 1366, "height": 800}).new_page()
    try:
        path = open_signup(first, base)
        if not path:
            checked.skip(tuple(CAUSES))
            return cards, proof, ["no sign-up page was found, so the sign-up checks were skipped"]
        two = first.locator('input[type="password"]:visible').count() >= 2
    finally:
        first.context.close()
    if two:
        cases.append(("u_mismatch", "two different passwords", lambda: (_fake_email(), strong_password(), strong_password())))
    else:
        checked.na("u_mismatch")
    for key, what, make in cases:
        pg = br.new_context(viewport={"width": 1366, "height": 800}).new_page()
        try:
            progress(f"Sign-up with {what}")
            if not open_signup(pg, base):
                checked.skip((key, "u_crash"))
                notes.append(f"the sign-up page did not open again for “{what}”")
                continue
            email, pw, pw2 = make()
            out, msg = _submit_and_read(pg, email, pw, pw2)
            if out == "crashed":
                checked.skip(key)
                cards.append(_card_for("u_crash", path, f"with {what}: {msg}"))
            elif out == "accepted":
                checked.ok("u_crash")
                cards.append(_card_for(key, path, f"with {what} the sign-up said: “{redact(msg, 120)}”"))
            elif out == "refused":
                checked.ok((key, "u_crash"))
                proof.append(f"sign-up refuses {what}" + (f": “{redact(msg, 90)}”" if msg else ""))
            else:
                checked.skip((key, "u_crash"))
                notes.append(f"with {what} the page showed no clear answer")
        except Exception as exc:                                                   # noqa: BLE001
            checked.skip((key, "u_crash"))
            notes.append(f"the check with {what} stopped: {redact(str(exc).splitlines()[0], 100)}")
        finally:
            pg.context.close()
    return cards, proof, notes


def real_signup(br, base, box, progress=lambda m: None, reader=None, wait=120):
    """(cards, proof, notes): a real account with a plus-address of the test inbox; the confirmation e-mail is read; the new account signs in."""
    cards, proof, notes = [], [], []
    address, password, host = box
    email = inbox.plus(address, "atlas" + time.strftime("%m%d%H%M%S"))
    pw = strong_password()
    pg = br.new_context(viewport={"width": 1366, "height": 800}).new_page()
    try:
        path = open_signup(pg, base)
        if not path:
            checked.skip(("u_broken", "u_nomail", "u_nologin"))
            return cards, proof, ["no sign-up page was found"]
        progress(f"Creating a test account ({email})")
        since = time.time()
        out, msg = _submit_and_read(pg, email, pw)
        if out == "crashed":
            checked.skip(("u_broken", "u_nomail", "u_nologin"))
            return [_card_for("u_crash", path, f"a correct sign-up: {msg}")], proof, notes
        if out in ("refused", "silent"):
            checked.skip(("u_nomail", "u_nologin"))
            return [_card_for("u_broken", path, f"a correct sign-up ({email}, a strong password) " + (f"was refused: “{redact(msg, 120)}”" if out == "refused" else "got no answer"))], proof, notes
        proof.append(f"a correct sign-up is accepted ({email})")
        checked.ok(("u_broken", "u_crash"))
        progress("Waiting for the confirmation e-mail in the test inbox")
        m = inbox.wait_for(address, password, since, "link", to=email, host=host, timeout=wait, reader=reader) or \
            inbox.wait_for(address, password, since, "code", to=email, host=host, timeout=5, reader=reader)
        if not m:
            checked.skip("u_nologin")
            cards.append(_card_for("u_nomail", path, f"nothing arrived for {email} within {wait // 60} minutes"))
            return cards, proof, notes
        checked.ok("u_nomail")
        proof.append(f"the confirmation e-mail arrived (“{redact(m['subject'], 70)}”)")
        if m.get("link"):
            pg.goto(m["link"], wait_until="domcontentloaded", timeout=30000)
            pg.wait_for_timeout(1500)
            proof.append("the confirmation link was opened")
        elif m.get("code") and pg.evaluate(discover.OTP_JS):
            discover.fill_code_step(pg, m["code"])
            pg.wait_for_timeout(1500)
            proof.append("the confirmation code was typed")
        login = br.new_context(viewport={"width": 1366, "height": 800}).new_page()
        try:
            if discover.ui_login(login, base, email, pw):
                checked.ok("u_nologin")
                proof.append("the new account signs in")
            else:
                cards.append(_card_for("u_nologin", path, f"{email} could not sign in after the confirmation"))
        finally:
            login.context.close()
        notes.append(f"the test account {email} stays on the site (all test accounts start with “{address.split('@')[0]}+atlas”)")
    finally:
        pg.context.close()
    return cards, proof, notes


def create_account(br, base, box=None, progress=lambda m: None, reader=None, wait=120):
    """A new ordinary account that Atlas makes itself through the sign-up, for the role comparison.
    With a test inbox: a fresh plus-address of it, and the confirmation e-mail is read. Without one: a made-up example.com address,
    which works only on sites that let a new account in without confirming the e-mail.
    Returns (email, password, note); email is None when no usable account came out (the note says why)."""
    email = inbox.plus(box[0], "atlas" + time.strftime("%m%d%H%M%S")) if box else _fake_email()
    pw = strong_password()
    pg = br.new_context(viewport={"width": 1366, "height": 800}).new_page()
    try:
        if not open_signup(pg, base):
            return None, None, "no sign-up page was found, so Atlas cannot make an account itself"
        progress(f"Creating a new account for the role comparison ({email})")
        since = time.time()
        out, msg = _submit_and_read(pg, email, pw)
        if out != "accepted":
            return None, None, f"the sign-up did not accept a new account ({redact(msg or out, 120)})"
        if box:
            progress("Waiting for the confirmation e-mail in the test inbox")
            m = inbox.wait_for(box[0], box[1], since, "link", to=email, host=box[2], timeout=wait, reader=reader) or \
                inbox.wait_for(box[0], box[1], since, "code", to=email, host=box[2], timeout=5, reader=reader)
            if m and m.get("link"):
                pg.goto(m["link"], wait_until="domcontentloaded", timeout=30000)
                pg.wait_for_timeout(1500)
            elif m and m.get("code") and pg.evaluate(discover.OTP_JS):
                discover.fill_code_step(pg, m["code"])
                pg.wait_for_timeout(1500)
    finally:
        pg.context.close()
    login = br.new_context(viewport={"width": 1366, "height": 800}).new_page()
    try:
        if not discover.ui_login(login, base, email, pw):
            return None, None, ("the new account could not sign in" + ("" if box else ": the site probably wants the e-mail confirmed. Save a test inbox in the Credentials tab and Atlas reads the e-mail itself"))
    finally:
        login.context.close()
    return email, pw, f"the account {email} was made through the sign-up and stays on the site"


def run(br, base, box=None, progress=lambda m: None, reader=None):
    cards, proof, notes = refusal_checks(br, base, progress)
    if notes and notes[0].startswith("no sign-up page"):
        return cards, proof, notes
    if box:
        c, p, n = real_signup(br, base, box, progress, reader)
        cards, proof, notes = cards + c, proof + p, notes + n
    else:
        checked.skip(("u_broken", "u_nomail", "u_nologin"))
        notes.append("the real sign-up (account, confirmation e-mail, first sign-in) needs a test inbox: add one in the Credentials tab (kind: test inbox)")
    return cards, proof, notes
