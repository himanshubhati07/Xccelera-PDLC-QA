"""What a test case is for, and how much it matters, from what Atlas understood about the site (understanding.json) when there are no documents to say it.

  features(cid)        the site's features as requirements: FEAT-xxxx with a name, the pages and addresses they live on, and whether a risk touches them
  link(cid, rows)      each test case row gets the feature it tests (by its page or address, then by shared words); a tester's own link is never replaced
  risk_priority(row)   the priority after risk: a case of a feature a risk names goes up one step, a sign-in / payment / admin security case is P0,
                       a cosmetic part of the page (a sidebar count, a badge) goes down one step. A reviewer's own priority is applied after this and wins.
"""
import hashlib
import re

import checked
from core import load_json, norm_path

PATH = re.compile(r"(?<![\w.])/[A-Za-z0-9_\-./{}]*")
SENSITIVE = re.compile(r"(?<![a-z])(auth(?!or)|log-?in|sign-?in|session|token|password|passwd|account|payment|billing|invoice|checkout|admin|roles?\b|permission|approv)", re.I)
COSMETIC = re.compile(r"sidebar|tab_counts|[-_/]count\b|badge|avatar|icon|emoji|theme|banner|footer|sponsor|citation|readme|code_of_conduct|issue_template|overview-files|/about\b", re.I)
RAISE_TYPES = {"Functional", "Negative", "Security", "Boundary", "Edge case", "Validation"}
LEVELS = ["P0", "P1", "P2", "P3"]
STOP = set("the a an and or of to in on for with by is are be it its this that from as at page pages site user users can".split())
GENERIC = set("home main open opens show shows list lists view views field fields button buttons click clicks link links form forms new name".split())
_CACHE = {}


def _place(p):
    p = str(p or "").split("?")[0].rstrip(".,;:)")
    return (norm_path(p).rstrip("/") or "/") if p.startswith("/") and "..." not in p else ""


def _words(t):
    return {w for w in re.findall(r"[a-z]{3,}", str(t or "").lower()) if w not in STOP}


def features(cid, cdir):
    """[{id, name, what, paths, words, risky}] from understanding.json; [] when Atlas has not worked the site out. Kept until the file changes."""
    f = cdir / "understanding.json"
    try:
        stamp = f.stat().st_mtime_ns
    except OSError:
        return []
    if _CACHE.get(cid, (None,))[0] == stamp:
        return _CACHE[cid][1]
    u = load_json(f, {}) or {}
    prof, ev = u.get("profile") or {}, {e.get("n"): e.get("text", "") for e in u.get("evidence") or []}
    risk_ev = {n for r in prof.get("risks") or [] for n in r.get("ev") or []}
    risk_words = set().union(*[_words(r.get("risk")) for r in prof.get("risks") or []]) if prof.get("risks") else set()
    out = []
    for x in prof.get("features") or []:
        name = str(x.get("name") or "").strip()
        if not name:
            continue
        texts = [ev.get(n, "") for n in x.get("ev") or []] + [str(x.get("where") or "")]
        paths = {p for t in texts for p in (_place(m) for m in PATH.findall(t)) if p}
        words = _words(name) | _words(x.get("what"))
        risky = bool(set(x.get("ev") or []) & risk_ev) or len(_words(name) & risk_words) >= 2
        out.append({"id": "FEAT-" + hashlib.md5(name.encode()).hexdigest()[:4].upper(), "name": name, "what": str(x.get("what") or ""), "paths": paths,
                    "words": words, "risky": risky})
    _CACHE[cid] = (stamp, out)
    return out


def _sing(w):
    return w[:-1] if len(w) > 4 and w.endswith("s") and not w.endswith("ss") else w


def _row_places(row, item, screen_paths):
    """(addresses, pages): the API address a case calls, and the pages its steps open or its module is named after."""
    td = str(row.get("test_data") or "")
    addrs = {_place(td)} if td.startswith("/") else set()
    pages = {_place(st.get("value")) for st in (item or {}).get("steps") or [] if isinstance(st, dict) and st.get("do") == "goto"}
    for name in (row.get("module"), (item or {}).get("area")):
        if name in screen_paths:
            pages.add(_place(screen_paths[name]))
    return {a for a in addrs if a}, {p for p in pages if p}


def best_feature(row, item, feats, screen_paths):
    """(feature, score) for one test case, or (None, 0). In this order: the case's own API address is a path of the feature; a part of the address is a word of the
    feature's name (/commits/ -> "Commits and pull requests"); the page it opens belongs to the feature; at least two shared words. A path that several features
    share proves less than one only this feature has. Nothing is linked when nothing is clear: no link is better than a wrong one."""
    if row.get("module") == "Whole site":
        return None, 0.0                                                # a check of the whole site belongs to no one feature
    addrs, pages = _row_places(row, item, screen_paths)
    pages.discard("/")                                                  # the home page holds many features: it proves nothing alone
    is_api = bool(addrs)
    name_count = {}
    for f in feats:
        for w in {_sing(x) for x in _words(f["name"])}:
            name_count[w] = name_count.get(w, 0) + 1
    seg_words = {_sing(w) for a in addrs for w in re.findall(r"[a-z]{3,}", a.lower()) if w not in STOP}
    if not is_api:                                                      # a browser scenario names what it tests: "Commit page shows changed files"
        seg_words |= {_sing(w) for w in _words(row.get("scenario")) if len(w) >= 4 and w not in GENERIC}
    owners = {}
    for f in feats:
        for p in f["paths"]:
            owners[p] = owners.get(p, 0) + 1
    text = _words(f"{row.get('scenario', '')} {row.get('module', '')}")
    best, score = None, 0.0
    for f in feats:
        name_w = {w for w in (_sing(x) for x in _words(f["name"])) if name_count[w] == 1}       # only words no other feature's name has ("github" is in many)
        s = 0.0
        if addrs & f["paths"]:
            s = 4.0 if all(owners[p] == 1 for p in addrs & f["paths"]) else 3.5
        elif seg_words & name_w:
            s = 3.0
        elif pages & f["paths"] and {_sing(x) for x in text - GENERIC} & {_sing(x) for x in _words(f["name"])}:    # the page AND a word of the feature's name: a page holds several features
            mine = all(owners[p] == 1 for p in pages & f["paths"])
            s = (2.5 if mine else 2.0) if not is_api else (1.5 if mine else 0.0)        # an API called on a page often belongs to another feature of that page
        else:
            w = 2 * len({_sing(x) for x in text} & name_w) + len(text & f["words"])
            s = 1.0 if w >= 3 else 0.0
        if s > score:
            best, score = f, s
    return (best, score) if score >= 1.5 or (best and score >= 1.0) else (None, 0.0)


def screens(cid, cdir):
    """{page name: its path} from discovery.json, kept until the file changes (it can be large)."""
    f = cdir / "discovery.json"
    try:
        stamp = f.stat().st_mtime_ns
    except OSError:
        return {}
    key = ("screens", cid)
    if _CACHE.get(key, (None,))[0] != stamp:
        d = load_json(f, {}) or {}
        _CACHE[key] = (stamp, {s.get("name"): s.get("path") for s in d.get("screens") or [] if s.get("name") and s.get("path")})
    return _CACHE[key][1]


def link(cid, cdir, rows, items):
    """Find the feature each row tests: row["feature_id"], row["risky"] (a risk names that feature) and row["auto_req"] = ["FEAT-xxxx: name"],
    which the Requirement column shows only when the tester linked nothing by hand."""
    feats = features(cid, cdir)
    if not feats:
        return rows
    screen_paths = screens(cid, cdir)
    by_id = {f["id"]: f for f in feats}
    for r in rows:
        item = items.get(r.get("item") or "-") or {}
        f = by_id.get(item.get("feature_id")) or best_feature(r, item, feats, screen_paths)[0]          # a scenario written for a feature keeps it
        if f:
            r["feature_id"], r["risky"], r["auto_req"] = f["id"], f["risky"], [f"{f['id']}: {f['name']}"]
    return rows


def risk_priority(row, testing_type):
    """(priority, why) after risk (see the module text). Never more than one step from what the check itself says, except a sensitive security case, which is P0.
    The why is one plain sentence for the reviewer."""
    p = row.get("priority") if row.get("priority") in LEVELS else "P2"
    where = f"{row.get('test_data', '')} {row.get('module', '')}"                # the address and the page, never the check's own words ("no secrets")
    m = SENSITIVE.search(where)
    if testing_type == "Security" and m:
        return "P0", f"P0: a security test of sign-in, payment, admin or account data (it touches “{m.group(1)}”). A failure here should stop the release."
    i = LEVELS.index(p)
    if row.get("risky") and testing_type in RAISE_TYPES:
        if i > 1:
            return LEVELS[i - 1], f"{LEVELS[i - 1]} (one step up from {p}): what Atlas understood about the site names a risk for this feature."
        return p, f"{p}: the priority given when this test was written; a risk is named for this feature too."
    if testing_type != "Security" and COSMETIC.search(str(row.get("test_data") or "") + " " + str(row.get("module") or "")) and i < 3:
        return LEVELS[i + 1], f"{LEVELS[i + 1]} (one step down from {p}): it only checks something small that shows on the screen, like a count, an icon or a footer."
    return p, f"{p}: the priority given when this test was written."


# ------------------------------------------------------------------ a whole-site check, one row per thing it checks
# type of check -> [(what is checked, the finding codes that mean it failed, testing type, steps, expected)]. The codes are the keys of each check's CAUSES table:
# a finding is saved as a bug whose key holds its code ("page:s_meta"), so each row's result comes from the bugs of the latest run.
SUBCHECKS = {
    "sitecheck": [
        ("Every link on the site opens a page", ("s_link",), "Functional", ["Open each page", "Follow every plain link (never log-out, delete or pay links)"], "No link leads to a missing or failing page"),
        ("Links to other websites answer", ("s_ext",), "Functional", ["Open each page", "Check every link to another website"], "Every outside link answers"),
        ("Pictures load", ("s_img",), "Functional", ["Open each page", "Check every picture"], "No broken picture"),
        ("Each page has one main heading", ("s_h1", "s_h1x"), "Usability and accessibility", ["Open each page", "Count the main headings (h1)"], "Exactly one main heading per page"),
        ("Each page has a description for search results", ("s_meta",), "Usability and accessibility", ["Open each page", "Read the page description (meta description)"], "Every page has a description"),
        ("Pages are set up for phones and the phone menu works", ("s_view", "s_menu"), "Compatibility", ["Open each page at phone width (390 pixels)", "Check the viewport setting and open the menu"], "Pages scale for phones and the menu links can be opened"),
        ("E-mail fields are real e-mail fields", ("s_mail",), "Validation", ["Open each form", "Check the type of every e-mail field"], "E-mail fields are of type email"),
        ("The site uses a secure connection", ("s_https", "s_mixed"), "Security", ["Open the site", "Check that it uses https and loads nothing over plain http"], "https everywhere, no mixed content"),
        ("Security headers are set", ("s_hsts", "s_csp", "s_frame", "s_sniff"), "Security", ["Open the site", "Read the response headers"], "Strict-Transport-Security, Content-Security-Policy, framing protection and nosniff are set"),
        ("Cookies are protected", ("s_cookie",), "Security", ["Sign in", "Read the cookies the site sets"], "Login cookies are Secure, HttpOnly and SameSite"),
    ],
    "controls": [
        ("Every link opens the page it points to", ("k_wrongpage",), "Functional", ["Open each page", "Press every link to a page of the site"], "Each link opens its page without an error"),
        ("No button or link does nothing", ("k_dead",), "Functional", ["Open each page", "Press every button and link that may be pressed"], "Each one opens, changes, loads or goes somewhere"),
        ("Pressing a control never ends in an error", ("k_broken",), "Functional", ["Open each page", "Press every control and watch for errors"], "No server error and no crash in the page"),
        ("Back, forward and up go where they should", ("k_back", "k_forward", "k_up"), "Functional", ["Open a page, then another", "Press back, then forward, then up"], "Back returns, forward goes there again, up goes one level up"),
        ("A switcher shows the item that is chosen", ("k_switch",), "Functional", ["Open the switcher (for example the project picker)", "Choose another item", "Switch back"], "The page shows the chosen item"),
        ("Tabs show their own content", ("k_tab",), "Functional", ["Open each page", "Press every tab"], "Each tab shows its own content"),
    ],
    "pagecheck": [
        ("Pages fit desktop, tablet and phone widths", ("p_overflow", "p_clipped", "p_crooked"), "Compatibility", ["Open each page at desktop, tablet (768) and phone (390) width"], "No sideways scrolling, no cut-off text, buttons in a row line up"),
        ("Pictures have a text alternative", ("p_alt",), "Usability and accessibility", ["Open each page", "Check every image for alternative text"], "Every image can be described by a screen reader"),
        ("Fields and buttons have names", ("p_label", "p_name"), "Usability and accessibility", ["Open each page", "Check every field label and button name"], "A screen reader can read every field and button"),
        ("Each page has a title, a language and a heading", ("p_title", "p_lang", "p_noheading"), "Usability and accessibility", ["Open each page", "Read its title, language and headings"], "Title, language and a heading on every page"),
        ("Accessibility rules (WCAG) are kept", ("p_axe_critical", "p_axe_serious"), "Usability and accessibility", ["Open each page", "Run the accessibility rules (axe)"], "No serious or critical accessibility rule is broken"),
        ("Pages load fast and do not jump", ("p_slow", "p_lcp", "p_cls"), "Performance", ["Open each page", "Measure the load time, when the main content appears, and how much it moves"], "Load under 4 s, main content early, nothing jumps around"),
        ("Text and tap targets are big enough", ("p_tiny", "p_smalltext"), "Usability and accessibility", ["Open each page", "Measure buttons, fields and text size"], "Buttons and fields are easy to tap, text is at least 11 px"),
        ("No errors in the browser console", ("p_console",), "Functional", ["Open each page", "Read the browser console"], "No console errors while pages load"),
    ],
    "seccheck": [
        ("No secret keys in what the browser downloads", ("x_secret", "x_map"), "Security", ["Open each page", "Search the page and its scripts for keys, passwords and source maps"], "No secret is readable and the source code is not public"),
        ("Errors show no server internals", ("x_internal", "x_trace"), "Security", ["Cause a harmless error", "Read the error page and the scripts"], "No stack trace, file path, database message or internal address"),
        ("Other websites cannot read data with the login", ("x_cors",), "Security", ["Ask a data call from another website's address", "Read the CORS headers"], "Another website is not trusted with the visitor's login"),
        ("Signing out really ends the login", ("x_session",), "Security", ["Sign in and copy the login", "Sign out", "Use the copied login again"], "The old login no longer works"),
        ("Upload boxes refuse program files", ("x_upload", "x_upload_any"), "Security", ["Open each upload box", "Try a harmless .exe test file"], "Program files are refused and the box says which types it takes"),
        ("Too many requests are slowed down", ("x_rate",), "Security", ["Ask one data call many times very fast"], "The site slows down or blocks the flood"),
    ],
    "compliance": [
        ("Tracking starts only after the visitor says yes", ("c_before", "c_nobanner", "c_noreject", "c_after_no"), "Compliance", ["Open the site as a new visitor", "Read the cookies before and after answering the cookie question, also after saying no"], "No tracking cookie before a yes or after a no, and saying no is possible"),
        ("A privacy policy and terms can be reached", ("c_privacy", "c_terms"), "Compliance", ["Open the public pages", "Look for links to the privacy policy and the terms"], "Both can be reached"),
        ("No full card, Aadhaar, PAN or social-security number is shown", ("c_card", "c_aadhaar", "c_pan", "c_ssn"), "Compliance", ["Open each page", "Look for full personal numbers"], "Such numbers are hidden or masked"),
        ("A user can download their data and delete their account", ("c_export", "c_delete"), "Compliance", ["Sign in", "Look for a way to download your data and to delete your account"], "Both are offered"),
        ("The AI chat says it is an AI and can be wrong", ("c_ai_label", "c_ai_note"), "Compliance", ["Open the AI chat"], "It says the answers come from an AI and can be wrong"),
    ],
    "authcheck": [
        ("A wrong password is refused with a message, without a crash", ("a_open", "a_crash", "a_noreject"), "Security", ["Open the sign-in", "Give a wrong password"], "Refused with a clear message, no server error"),
        ("The sign-in and forgot-password do not reveal who has an account", ("a_enum", "r_enum"), "Security", ["Give a wrong password for a made-up address and for the real one", "Ask forgot-password for a made-up address"], "The same message either way"),
        ("Many wrong passwords are slowed down or blocked", ("a_nolimit",), "Security", ["Give wrong passwords for a made-up address several times in a row"], "Guessing is slowed down or blocked"),
        ("Forgot-password does not crash", ("r_crash",), "Security", ["Ask forgot-password for an address that has no account"], "No server error"),
        ("Wrong second-step codes are refused and limited", ("o_open", "o_crash", "o_nolimit"), "Security", ["Give up to 3 different wrong six-digit codes"], "Every wrong code is refused, nothing crashes, guessing is limited"),
    ],
    "signupcheck": [
        ("A weak password is refused", ("u_weak",), "Negative", ["Open the sign-up", "Sign up with the password “123”"], "Refused"),
        ("Two different passwords are refused", ("u_mismatch",), "Negative", ["Open the sign-up", "Type two different passwords"], "Refused"),
        ("Something that is not an e-mail address is refused", ("u_bademail",), "Negative", ["Open the sign-up", "Use an address without @"], "Refused"),
        ("A correct sign-up works without a crash", ("u_crash", "u_broken"), "Functional", ["Sign up with a new test-inbox address and a strong password"], "The account is created, no server error"),
        ("The confirmation e-mail arrives", ("u_nomail",), "Functional", ["Wait for the confirmation e-mail"], "It arrives within 2 minutes"),
        ("The new account can sign in", ("u_nologin",), "Functional", ["Confirm the e-mail", "Sign in with the new account"], "Signed in"),
    ],
    "revokecheck": [
        ("A turned-off user's open login stops working", ("v_session",), "Security", ["Sign in as the test user and keep the window open", "The tester turns the user off", "Use the open login again"],
         "The open login is refused on every screen and data call"),
        ("A turned-off user cannot sign in again", ("v_login",), "Security", ["The tester turns the user off", "Sign in as that user"], "The sign-in is refused"),
        ("A removed role stops at once, also in an open login", ("v_stale",), "Security", ["Sign in as the test user and keep the window open", "The tester takes one role away",
                                                                                         "Compare the open login with a new sign-in"], "The open login cannot do more than a new sign-in"),
    ],
    "loadcheck": [
        ("The site stays fast with many people at once", ("l_slow",), "Load", ["Open the site's pages and read-only calls with 1 person, then half, then all of them at the same time"], "95 of 100 requests answer within 3 seconds, at most 3 times slower than with one person"),
        ("Few requests fail with many people at once", ("l_errors",), "Load", ["The same, counting failed requests"], "Fewer than 2 of 100 requests fail"),
    ],
}
CODE = re.compile(r"[a-z]_[a-z0-9_]+")


def expand(row, kind):
    """One row per thing a whole-site check checks (the same item runs them all). Each row keeps the item, gets its own id (SITE-health-01 ...), its codes and its testing type."""
    out = []
    for n, (what, codes, ttype, steps, expected) in enumerate(SUBCHECKS.get(kind) or [], 1):
        out.append({**row, "id": f"{row['id']}-{n:02d}", "scenario": f"{row['scenario'].split(':')[0]}: {what}", "steps": list(steps), "expected": expected,
                    "codes": list(codes), "ttype": ttype})
    return out or [row]


KIND_WORDS = {"link": "Link", "back": "Back button", "forward": "Forward button", "up": "Up button", "tab": "Tab", "menu": "Menu", "switcher": "Switcher",
              "form": "Form button", "button": "Button"}


def expand_controls(row, controls):
    """One row per button, link or menu found in the latest run of the buttons-and-links check (its id stays the same from run to run)."""
    out = []
    for c in controls:
        what = KIND_WORDS.get(c.get("kind"), "Control")
        out.append({**row, "id": c["id"], "scenario": f"{what} “{c['name']}” on {c['page']}: it {c['expected'] or 'works'}",
                    "steps": [f"Open {c['page']}", f"Press “{c['name']}”", f"Check that it {c['expected'] or 'works'}"], "expected": f"It {c['expected'] or 'works'}",
                    "ttype": "Functional", "check": "CTL", "test_data": "none"})
    return out or [row]


def code_of(bug_key):
    """The finding code in a bug's key ("page:s_meta" -> "s_meta", "page:s_ext:the link to x answers" -> "s_ext"), or ""."""
    return next((part for part in str(bug_key or "").split(":") if CODE.fullmatch(part)), "")


def sub_status(row, auto, bugs):
    """(status, actual result, defect ids) of one row of a whole-site check, from the item's latest result and the bugs that run found.
    The item passing does not mean every part passed (findings are logged as bugs and the run goes on), so each part looks at its own findings."""
    if not auto:
        return "Not run", "", []
    mine = [b for b in bugs if row.get("item") in (b.get("affected") or []) and code_of(b.get("key")) in row["codes"] and auto.get("run") in (b.get("runs") or [])]
    if mine:
        return "Failed", "; ".join(str(b.get("title") or "")[:120] for b in mine[:3]), [b["id"] for b in mine]
    if auto["status"] in ("passed", "unproven"):            # which says only that the check ran: each part needs its own proof
        if auto.get("checked") is None:
            return "Not known", "this result is from an older run that did not record what it checked: run it again", []
        states = [checked.state([auto["checked"]], c) for c in row["codes"]]
        if "found" in states:
            return "Failed", "the check found a problem here that is not in the bug list", []
        if None in states or "not" in states:
            return "Skipped", "not checked, or only partly. " + str(auto.get("summary") or "")[:200], []
        if "ok" not in states:
            return "Skipped", "there is nothing of this kind on the site to check", []
        return "Passed", "nothing wrong found for this part", []
    if auto["status"] == "failed":
        return "Failed", auto.get("summary", ""), []                # the check failed and no finding names a part: it is not known which part, so none is called passed
    return checked.label(auto["status"]).capitalize(), auto.get("summary", ""), []
