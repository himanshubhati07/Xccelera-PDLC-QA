"""Login security: what the sign-in does when the password is wrong over and over, and when the second-step code is wrong.

Only the tester's own site, only with the tester's permission, and with hard limits so a test can never lock the real account:
  * the repeated wrong passwords use a made-up address, never the real account (at most MAX_WRONG tries, and it stops at the first sign of a block);
  * the real address gets ONE wrong password, to compare the message with the made-up address (a different message tells an attacker which addresses have an account);
  * at most MAX_CODES wrong second-step codes are sent, all real six-digit ones (a server need not count a badly formed one), and a wrong code must never let anybody in.
Nothing is created, changed or deleted on the site.
"""
import random
import re
import string

import checked
import discover
from core import is_site_api, redact
from sitecheck import _card

MAX_WRONG = 6
MAX_CODES = 3
THROTTLE = re.compile(r"too many|try again (in|later)|temporarily|locked|blocked|rate.?limit|captcha|slow down|wait a (moment|few)|retry after|verify you are human|not a robot", re.I)
PLAIN = re.compile(r"[^a-z]+")
ALERTS = "[role=alert]:visible, [class*=error i]:visible, [class*=alert i]:visible, [class*=invalid i]:visible, [class*=toast i]:visible, [class*=message i]:visible"

CAUSES = {
    "a_open": ("security", "A wrong password was accepted: the site signed in somebody who did not know the password.", ["The sign-in does not check the password", "A shortcut left in for testing"],
               "Backend", "Critical", "A wrong password is always refused"),
    "a_crash": ("security", "The sign-in crashed (a server error) when it was given a wrong password.", ["The wrong-password path is not handled", "An unknown address is not handled"],
                "Backend", "High", "A wrong password gives a clear message, never a server error"),
    "a_enum": ("security", "The sign-in says different things for an address that has an account and one that has not, so an attacker can find out who is a user.", ["Two different error texts", "A different answer time or a different message"],
               "Backend", "Medium", "The same message for a wrong password and an unknown address"),
    "a_noreject": ("security", "Wrong passwords were not even refused with a message: the page stayed silent.", ["The error is not shown", "The form fails without telling the user"],
                   "Frontend", "Medium", "A wrong password shows a clear message"),
    "a_nolimit": ("security", "Wrong passwords many times in a row were never slowed down or blocked, so a program can keep guessing passwords.", ["No limit on sign-in attempts", "No lock, delay or CAPTCHA"],
                  "Backend", "Medium", "After several wrong passwords the sign-in slows down, blocks or asks for proof of a person"),
    "r_enum": ("security", "The forgot-password page says that an address has no account, so an attacker can find out who is a user.", ["A message such as “no account with this email”"],
               "Backend", "Medium", "The forgot-password page gives the same message for every address (for example “If this address has an account, we sent a link”)"),
    "r_crash": ("security", "The forgot-password page crashed (a server error) for an address that has no account.", ["The unknown-address path is not handled"], "Backend", "High",
                "An unknown address gets a calm, general message"),
    "o_open": ("security", "A wrong second-step code let somebody in: the two-step check can be passed without the real code.", ["The code is not checked", "Any code is accepted"],
               "Backend", "Critical", "A wrong code never signs anybody in"),
    "o_crash": ("security", "The second step crashed (a server error) when it was given a wrong code.", ["The wrong-code path is not handled"], "Backend", "High", "A wrong code gives a clear message"),
    "o_nolimit": ("security", "Wrong second-step codes were never slowed down or blocked.", ["No limit on code attempts", "A six-digit code can be guessed by a program"], "Backend", "Medium",
                  "After a few wrong codes the second step slows down, blocks or asks to sign in again"),
}


def _card_for(key, path, detail):
    return _card(key, path, detail, name="Login", table=CAUSES, feature="login security")


def _fake_email():
    return "atlas.nobody." + "".join(random.choice(string.ascii_lowercase) for _ in range(8)) + "@example.com"


def _open_login(page, base):
    """Opens the sign-in form that asks for an address and a password on one screen. Returns False when there is none (a two-step or social-only sign-in)."""
    host = discover.host_of(base)
    start = discover.SITE.get(host, {}).get("start") or ""
    for p in ([discover.LOGIN_AT[host]] if host in discover.LOGIN_AT else []) + ([start] if start else []) + ["/login", "/signin", "/sign-in", "/auth/login", ""]:
        try:
            page.goto(base.rstrip("/") + p, wait_until="domcontentloaded", timeout=20000)
        except Exception:                                                          # noqa: BLE001
            continue
        page.wait_for_timeout(900)
        discover.close_consent(page)
        try:
            page.locator('input[type="password"]:visible').first.wait_for(timeout=3500 if p else 6000)
        except Exception:                                                          # noqa: BLE001
            continue
        if page.locator('input[type="password"]:visible').count() == 1 and page.locator('input:not([type=password]):not([type=hidden]):not([type=checkbox]):visible').count():
            return True
    return False


def _message(page):
    try:
        return " ".join(t.strip() for t in page.locator(ALERTS).all_inner_texts() if t.strip())[:300]
    except Exception:                                                              # noqa: BLE001
        return ""


def _try(page, email, password):
    """One sign-in attempt. Returns what the tester could see: the message, whether the form is still there, and the server answers to the sign-in call."""
    seen = []
    on = lambda r: seen.append(r.status) if r.request.method in ("POST", "PUT") else None            # noqa: E731
    page.on("response", on)
    try:
        em = page.locator('input[type="email"]:visible, input[name*="mail" i]:visible, input[name*="user" i]:visible, input[type="text"]:visible').first
        em.fill(email)
        pw = page.locator('input[type="password"]:visible').first
        pw.fill(password)
        pw.press("Enter")
        for _ in range(22):
            page.wait_for_timeout(300)
            if _message(page) or not page.locator('input[type="password"]:visible').count():
                break
        page.wait_for_timeout(500)
        body = ""
        try:
            body = page.inner_text("body")[:4000]
        except Exception:                                                          # noqa: BLE001
            pass
        msg = _message(page)
        return {"message": msg, "still_login": bool(page.locator('input[type="password"]:visible').count()), "statuses": list(seen),
                "throttled": bool(THROTTLE.search(msg + " " + body) or 429 in seen), "crashed": any(x >= 500 for x in seen), "otp": bool(page.evaluate(discover.OTP_JS))}
    finally:
        page.remove_listener("response", on)


def _same(a, b):
    return PLAIN.sub("", (a or "").lower()) == PLAIN.sub("", (b or "").lower())


def password_checks(page, base, real_email, progress=lambda m: None):
    """(cards, proof lines, notes). Wrong passwords: refused? same message for unknown and known address? slowed down after several? never a server error."""
    cards, proof, notes = [], [], []
    if not _open_login(page, base):
        checked.skip(("a_open", "a_crash", "a_noreject", "a_enum", "a_nolimit"))
        return cards, proof, ["no sign-in form with an address and a password on one screen was found, so the wrong-password checks were skipped"]
    path = discover.place_of(page.url) or "/login"
    fake, bad = _fake_email(), "Atlas-wrong-1!"
    progress("A wrong password for an address that has no account")
    first = _try(page, fake, bad)
    if first["crashed"]:
        cards.append(_card_for("a_crash", path, f"the server answered {max(first['statuses'])} to a wrong password"))
        checked.skip(("a_open", "a_noreject"))
    elif not first["still_login"] and not first["otp"]:
        cards.append(_card_for("a_open", path, f"{fake} with a wrong password was let in (the sign-in form is gone)"))
        checked.skip(("a_crash", "a_noreject", "a_enum", "a_nolimit"))
        return cards, proof, notes
    elif not first["message"] and not first["throttled"]:
        checked.ok(("a_open", "a_crash"))
        cards.append(_card_for("a_noreject", path, "no message appeared after a wrong password"))
    else:
        checked.ok(("a_open", "a_crash", "a_noreject"))
        proof.append(f"a wrong password for an unknown address is refused: “{first['message'][:90]}”")
    known = None
    if real_email and real_email != discover.NO_LOGIN and _open_login(page, base):
        progress("One wrong password for the real address (to compare the message)")
        known = _try(page, real_email, bad)
        if known["message"] and first["message"] and not _same(known["message"], first["message"]) and not known["throttled"]:
            cards.append(_card_for("a_enum", path, f"unknown address: “{first['message'][:70]}” / real address: “{known['message'][:70]}”"))
        elif known["message"]:
            proof.append("the message is the same for a real and an unknown address")
    compared = bool(known and known["message"] and first["message"] and not known["throttled"])
    (checked.ok if compared else checked.skip)("a_enum")
    blocked_at, all_tried = 0, bool(first["statuses"] or first["message"]) and first["still_login"]
    tried = int(all_tried)
    for n in range(2, MAX_WRONG + 1):
        if not _open_login(page, base):
            all_tried = False
            break
        progress(f"Wrong password number {n} of {MAX_WRONG} (made-up address)")
        r = _try(page, fake, f"Atlas-wrong-{n}!")
        if r["crashed"]:
            cards.append(_card_for("a_crash", path, f"the server answered {max(r['statuses'])} at wrong password number {n}"))
            all_tried = False
            break
        if r["throttled"]:
            blocked_at = n
            break
        if not r["still_login"] or not (r["statuses"] or r["message"]):        # the form is gone (a block page?) or nothing shows the password was sent: not a try that was refused
            all_tried = False
            break
        tried = n
    if not all_tried and not blocked_at:
        checked.skip("a_crash")
    (checked.ok if blocked_at or first["throttled"] or all_tried else checked.skip)("a_nolimit")
    if blocked_at or first["throttled"]:
        proof.append(f"after {blocked_at or 1} wrong passwords the sign-in slowed down or blocked: it asks for proof or waits")
    elif not all_tried:
        notes.append(f"the limit on wrong passwords was not tested: only {tried} of {MAX_WRONG} tries could be made and seen to be refused")
    else:
        cards.append(_card_for("a_nolimit", path, f"{MAX_WRONG} wrong passwords in a row (made-up address) were refused one by one, but nothing slowed them down or blocked them"))
    return cards, proof, notes


FORGOT = re.compile(r"forgot|reset (your )?password|can.?t sign in|trouble signing in|lost (your )?password", re.I)
NO_ACCOUNT = re.compile(r"no (user|account)|not registered|isn.?t registered|not found|does ?n.?t exist|does not exist|unknown (e-?mail|address|user)|no such (user|account|e-?mail)|we could ?n.?t find", re.I)


def forgot_checks(page, base, progress=lambda m: None):
    """(cards, proof lines, notes). Forgot password with a MADE-UP address only (no real person gets an e-mail): a calm general message, no crash, no hint whether the address exists."""
    cards, proof, notes = [], [], []
    codes = ("r_enum", "r_crash")
    if not _open_login(page, base):
        checked.skip(codes)
        return cards, proof, ["no sign-in form was found, so the forgot-password check was skipped"]
    link = page.get_by_role("link", name=FORGOT).or_(page.get_by_role("button", name=FORGOT)).first
    try:
        link.click(timeout=4000)
    except Exception:                                                              # noqa: BLE001
        checked.skip(codes)
        return cards, proof, ["no “forgot password” link was found on the sign-in page"]
    page.wait_for_timeout(1200)
    box = page.locator('input[type="email"]:visible, input[name*="mail" i]:visible, input[type="text"]:visible').first
    if not box.count():
        checked.skip(codes)
        return cards, proof, ["the forgot-password page has no address box"]
    path = discover.place_of(page.url) or "/forgot-password"
    fake = _fake_email()
    progress("Forgot password with a made-up address")
    seen = []
    on = lambda r: seen.append(r.status) if r.request.method in ("POST", "PUT") else None            # noqa: E731
    page.on("response", on)
    try:
        box.fill(fake)
        box.press("Enter")
        for _ in range(20):
            page.wait_for_timeout(300)
            if _message(page) or seen:
                break
        page.wait_for_timeout(800)
        said = (_message(page) + " " + page.inner_text("body")[:2000])
    finally:
        page.remove_listener("response", on)
    if any(x >= 500 for x in seen):
        cards.append(_card_for("r_crash", path, f"the server answered {max(seen)} for an address that has no account"))
        checked.skip("r_enum")
    elif NO_ACCOUNT.search(said):
        checked.ok("r_crash")
        cards.append(_card_for("r_enum", path, "for a made-up address it said: “" + NO_ACCOUNT.search(said).group(0) + "”"))
    else:
        (checked.ok if seen or _message(page) else checked.skip)(codes)          # no call and no message: nothing shows the form was sent
        proof.append("forgot password with a made-up address gives a general message (no hint whether the address exists)")
    return cards, proof, notes


def _tried(code):
    return f"wrong code {code}"


def shown_by(text):
    """What has to be in a later check's record before a wrong-code bug described by `text` may count as fixed: the same code was tried again.
    "" = an empty, short or letters code (no longer sent), or not known."""
    m = re.search(r"the wrong code (\d{6}) signed in", str(text or ""))
    return _tried(m.group(1)) if m else ""


def code_checks(page, base, email, password, progress=lambda m: None):
    """(cards, proof lines, notes). Signs in with the REAL password, reaches the second step, and tries up to MAX_CODES different wrong six-digit codes."""
    cards, proof, notes = [], [], []
    codes = ("o_open", "o_crash", "o_nolimit")
    if not _open_login(page, base):
        checked.skip(codes)
        return cards, proof, ["no sign-in form was found, so the second-step checks were skipped"]
    path = discover.place_of(page.url) or "/login"
    first = _try(page, email, password)
    if not first["otp"]:
        (checked.skip if first["still_login"] or first["crashed"] else checked.na)(codes)          # "no second step" only after a sign-in that worked
        return cards, proof, ["this sign-in has no second step (no code box appeared after the correct password), so there is nothing to test"]
    where = discover.place_of(page.url) or path
    crashes = []

    def entered(code):
        sent, answers = [], []

        def on_request(r):                                                         # did this code go to the server?
            if is_site_api(r.url, base) and r.resource_type != "ping" and (r.method not in ("GET", "HEAD", "OPTIONS") or (code and code in r.url)):
                sent.append(r.url)

        def on_response(r):
            if r.request.method in ("POST", "PUT") and is_site_api(r.url, base):
                answers.append(r.status)
        page.on("request", on_request)
        page.on("response", on_response)
        try:
            discover.fill_code_step(page, code)
            page.wait_for_timeout(1500)
        finally:
            page.remove_listener("request", on_request)
            page.remove_listener("response", on_response)
        crashes.extend(a for a in answers if a >= 500)
        return {"sent": bool(sent), "limited": 429 in answers, "gone": not page.locator('input[type="password"]:visible').count() and not page.evaluate(discover.OTP_JS) and not discover.is_login_page(page),
                "msg": _message(page), "body": (page.inner_text("body")[:3000] if page.locator("body").count() else "")}
    tried, sent, throttled = [], 0, False
    for code in ("000000", "123123", "111111", "654321", "222222")[:MAX_CODES]:          # the promise made to the tester: at most this many wrong codes reach the server; always the same, so a retest tries them again
        if not page.evaluate(discover.OTP_JS):
            break
        progress(f"Second step: a wrong code ({len(tried) + 1} of at most {MAX_CODES})")
        r = entered(code)
        tried.append(code)
        if r["sent"]:
            sent += 1
            checked.link(_tried(code), True)
        if r["gone"]:
            cards.append(_card_for("o_open", where, f"the wrong code {code} signed in"))
            checked.skip(("o_crash", "o_nolimit"))
            return cards, proof, notes
        if r["limited"] or THROTTLE.search(r["msg"] + " " + r["body"]):
            throttled = True
            break
    (checked.ok if sent else checked.skip)(("o_open", "o_crash"))
    (checked.ok if throttled or sent >= MAX_CODES else checked.skip)("o_nolimit")          # only codes seen going to the server count as guesses
    if crashes:
        cards.append(_card_for("o_crash", where, f"the server answered {max(crashes)} to a wrong code"))
    if sent:
        proof.append(f"{sent} wrong code(s) were refused; none let anybody in")
    notes.append(f"an empty, a short and a letters code were not tried: only {MAX_CODES} wrong codes may be sent for the real account, and real six-digit ones show more")
    if throttled:
        proof.append("after wrong codes the second step slowed down or blocked: good")
    elif sent >= MAX_CODES:
        cards.append(_card_for("o_nolimit", where, f"{sent} wrong codes in a row were refused one by one, but nothing slowed them down (a real attacker has a million tries)"))
    return cards, proof, notes


def run(br, base, email, password, progress=lambda m: None):
    """Opens its own signed-out window. Returns (cards, proof lines, notes)."""
    cards, proof, notes = [], [], []
    for fn, args in ((password_checks, (base, email)), (forgot_checks, (base,)), (code_checks, (base, email, password))):
        pg = br.new_context(viewport={"width": 1366, "height": 800}).new_page()
        try:
            c, p, n = fn(pg, *args, progress)
            cards += c
            proof += p
            notes += n
        except Exception as exc:                                                   # noqa: BLE001
            checked.skip({password_checks: ("a_open", "a_crash", "a_noreject", "a_enum", "a_nolimit"), forgot_checks: ("r_enum", "r_crash"),
                          code_checks: ("o_open", "o_crash", "o_nolimit")}.get(fn, ()))
            notes.append(f"a check stopped: {redact(str(exc).splitlines()[0], 120)}")
        finally:
            try:
                pg.context.close()
            except Exception:                                                      # noqa: BLE001
                pass
    return cards, proof, notes
