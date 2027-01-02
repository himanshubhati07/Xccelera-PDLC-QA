"""Bugs in words everyone understands.

A bug is saved with the words the check produced, which are often technical ("in firefox: console errors only in firefox:
[JavaScript Error: Content-Security-Policy ...]", "step 4 failed (expect_text USD)"). `view()` turns one saved bug into what a
person reads: a short title, a few sentences "in simple words", steps that name the real link / browser / text, a plain
actual result, and the original wording kept apart for developers. Nothing is changed on disk, so old bugs read well too.
"""
import re
import urllib.parse

BROWSER = {"chromium": "Chrome", "chrome": "Chrome", "firefox": "Firefox", "webkit": "Safari (WebKit)", "safari": "Safari (WebKit)"}

STATUS = {"nothing": "did not answer at all", "400": "answered with error 400 (bad request)", "401": "asked for a sign-in (error 401)",
          "403": "refused access (error 403)", "404": "answered with error 404 (page not found)", "410": "answered that the page is gone (error 410)",
          "429": "refused because of too many visits (error 429)", "500": "crashed (server error 500)", "502": "is down or overloaded (error 502)",
          "503": "is down or overloaded (error 503)", "504": "took too long and gave up (error 504)"}

# Known technical messages -> what they mean for a person. First match wins.
ERRORS = [
    (r"Content-Security-Policy.*\beval\b|\beval\b.*Content-Security-Policy|unsafe-eval",
     "the page's own security setting (Content-Security-Policy) stopped one of the page's scripts from running"),
    (r"Content-Security-Policy|\bCSP\b", "the page's own security setting (Content-Security-Policy) blocked something the page tried to load"),
    (r"Access-Control-Allow-Origin|\bCORS\b", "the page asked another server for data and that server did not allow it (CORS)"),          # whole words only: not “corsProxy”
    (r"ERR_NAME_NOT_RESOLVED|getaddrinfo|ENOTFOUND", "an address the page uses does not exist"),
    (r"ERR_CONNECTION_REFUSED|ECONNREFUSED", "a server the page calls refused the connection"),
    (r"ERR_CERT|ERR_SSL|SEC_ERROR_|CERTIFICATE_VERIFY|\bSSL\b|(?:invalid|expired|self.?signed|security) certificate|certificate (?:verify failed|has expired|is invalid|is not (?:valid|trusted))",
     "a server the page calls has a broken security certificate"),          # not every word with these letters in it (“classList”, a “certificate” page)
    (r"Mixed Content", "the page loads something over insecure http"),
    (r"status of (\d{3})", None),                                   # handled below, it needs the number
    (r"Failed to load resource", "a file or piece of data the page needs did not load"),
    (r"Uncaught|TypeError|ReferenceError|is not defined|Cannot read propert|undefined is not", "a script on the page crashed"),
    (r"Timeout|timed out|took too long", "something took too long and was given up"),
]


def explain(text):
    """Plain meaning of a technical message, or '' when there is nothing better than the message itself."""
    t = str(text or "")
    for pat, words in ERRORS:
        m = re.search(pat, t, re.I)
        if not m:
            continue
        if words is None:
            code = m.group(1)
            return "a file or piece of data the page needs " + STATUS.get(code, f"answered with error {code}").replace("answered with", "came back with")
        return words
    return ""


def _status(word):
    w = str(word or "").strip().lower()
    if w.isdigit() and int(w) < 400:                  # a normal answer is not an error: what was wrong is in the detail
        return f"answered with status {w}"
    return STATUS.get(w, f"answered with error {w}" if w.isdigit() else w or "did not answer")


def _page_label(b, path):
    name = (b.get("module") or "").strip()
    if name and name != path:
        name = name if len(name) <= 60 else name[:57].rstrip() + "…"
        if len(name) >= 38 and not name.endswith(("…", ".", "?", "!", ")")):      # the saved name was cut short
            name = name.rstrip() + "…"
        return f"“{name}” ({path})"
    return "the home page (/)" if path in ("/", "") else f"the page {path}"


def _short(page_label):
    m = re.match(r"“(.+?)”", page_label)
    return f"“{m.group(1)}”" if m else page_label.replace("the page ", "")


def _detail_and_path(b, headline):
    ev = b.get("evidence") or {}
    first = ev.get("first") or {}
    detail = first.get("detail") or ""
    path = first.get("page") or (ev.get("pages") or [""])[0]
    if not detail:
        t = b.get("title", "")
        detail = t[len(headline):].strip() if headline and t.startswith(headline) else (b.get("actual") or "")
        detail = re.sub(r"^On [^:]+:\s*", "", detail)
    if not path:
        m = re.search(r"Open (/\S*)", " ".join(b.get("steps") or []))
        path = m.group(1) if m else "/"
    return detail.strip(), path


def _also(b):
    pages = (b.get("evidence") or {}).get("pages") or []
    return f" The same kind of problem is on {len(pages)} pages: {', '.join(pages[:6])}{' …' if len(pages) > 6 else ''}." if len(pages) > 1 else ""


def _headline(key):
    try:
        import pagecheck
        import sitecheck
        try:
            import crossbrowser  # noqa: F401  adds its own causes to pagecheck
        except Exception:        # noqa: BLE001
            pass
        if key in sitecheck.CAUSES:
            return sitecheck.CAUSES[key][1]
        if key in pagecheck.CAUSES:
            return pagecheck.CAUSES[key][1]
    except Exception:            # noqa: BLE001
        pass
    return ""


def _xbrowser(detail):
    """(browser, what is different in plain words, [raw technical parts])."""
    m = re.match(r"\s*in (\w+):\s*(.*)", detail, re.S)
    name, rest = (m.group(1), m.group(2)) if m else ("another browser", detail)
    br = BROWSER.get(name.lower(), name)
    plain, raw = [], []
    if re.search(r"did not open in", rest):
        err = rest.split(":", 1)[-1].strip()
        plain.append(f"the page did not open at all in {br}" + (f" ({explain(err)})" if explain(err) else ""))
        raw.append(rest)
        return br, plain, raw
    cons = re.search(r"console errors only in \w+:\s*(.*)$", rest, re.S)
    if cons:
        raw.append(cons.group(1).strip())
        why = explain(cons.group(1))
        plain.append(f"the browser reported errors that Chrome does not: {why}" if why else "the browser reported errors that Chrome does not")
        rest = rest[:cons.start()]
    for a, b_ in re.findall(r"title “([^”]*)” vs “([^”]*)”", rest):
        plain.append(f"the tab title is “{b_}” instead of “{a}”")
    for a, b_ in re.findall(r"main heading “([^”]*)” vs “([^”]*)”", rest):
        plain.append(f"the main heading is “{b_}” instead of “{a}”")
    for a, what, b_ in re.findall(r"(\d+) (buttons|fields|links) vs (\d+)", rest):
        plain.append(f"it shows {b_} {what} where Chrome shows {a}")
    if not plain:
        plain.append(rest.strip() or "it behaves differently")
        raw.append(rest.strip())
    return br, plain, raw


def _page_bug(b, base, kind):
    headline = _headline(kind)
    detail, path = _detail_and_path(b, headline)
    url = base.rstrip("/") + (path if path.startswith("/") else "/" + path) if base else path
    page = _page_label(b, path)
    short = _short(page)
    v = {"technical": f"{headline} {detail}".strip()}
    if kind == "s_ext":
        m = re.search(r"link to (\S+) answers (\S+)", detail)
        host, code = (m.group(1), m.group(2)) if m else ("another website", "nothing")
        v.update(title=f"The link to {host} on {short} does not open",
                 simple=f"{page[0].upper() + page[1:]} has a link to another website, {host}. When Atlas tried that link, {host} {_status(code)}. "
                        f"A visitor who clicks it gets an error or an endless loading page instead of what the link promised. "
                        f"(Some websites block automatic checks, so open the link once yourself to be sure.)",
                 steps=[f"Open {url}", f"Find the link that goes to {host}", "Click it", f"See that {host} does not open"],
                 expected=f"The {host} page opens", actual=f"{host} {_status(code)}")
    elif kind == "s_link" and (m := re.search(r"link \"(.*)\" \((.*)\) answers (\S+)", detail)):          # the name may hold quotes, the address brackets
        text, to, code = m.groups()
        v.update(title=f"The link “{text}” on {short} leads to a broken page",
                 simple=f"On {page}, the link “{text}” goes to {to}, but that page {_status(code)}. A visitor who clicks it gets stuck on an error page.",
                 steps=[f"Open {url}", f"Click the link “{text}”", f"See that the page {to} does not open"],
                 expected=f"The page {to} opens", actual=f"The page {to} {_status(code)}")
    elif kind == "s_link":                             # the detail cannot be taken apart: say it as it was found, never “a link goes to ?”
        v.update(title=f"A link on {short} leads to a broken page", simple=f"On {page}: {detail}.", actual=detail or b.get("actual", ""))
    elif kind == "s_img":
        m = re.search(r"(\d+) picture\(s\) did not load, for example (\S+)", detail)
        n, ex = (m.group(1), m.group(2)) if m else ("Some", "")
        name = urllib.parse.urlparse(ex).path.rsplit("/", 1)[-1] if ex else ""
        v.update(title=f"Broken picture on {short}",
                 simple=f"{n} picture(s) on {page} did not load" + (f", for example “{name}”" if name else "") + ". Visitors see an empty box or a broken-image sign.",
                 steps=[f"Open {url}", "Scroll through the page", "See the empty or broken picture" + (f" ({name})" if name else "")],
                 expected="Every picture loads", actual=f"{n} picture(s) did not load")
    elif kind == "p_xbrowser":
        br, plain, raw = _xbrowser(detail)
        errors = any("errors" in p for p in plain)
        opened = any("did not open" in p for p in plain)
        what = "does not open" if opened else ("shows errors" if errors else "looks different")
        steps = [f"Open {url} in {br}"]
        if errors:
            steps += ["Press F12 (developer tools) and open the Console tab", "See the red error messages", f"Open the same page in Chrome: there are no such errors"]
        else:
            steps += [f"Open the same page in Chrome", "Compare the two: " + "; ".join(plain)]
        v.update(title=f"{short[0].upper() + short[1:]} {what} in {br}",
                 simple=f"In Chrome, {page} works normally. In {br}, " + "; ".join(plain) + ". "
                        + ("Some parts of the page may not work for people who use " + br + "." if errors or opened else "People who use " + br + " see a different page."),
                 steps=steps, expected="The page works and looks the same in Chrome, Firefox and Safari",
                 actual=f"In {br}: " + "; ".join(plain), technical=(f"{headline} in {br}: " + " | ".join(raw)).strip() if raw else f"{headline} {detail}".strip())
    elif kind == "p_console":
        why = explain(detail)
        v.update(title=f"Errors while {short} loads",
                 simple=f"While {page} loaded, the browser reported an error" + (f": {why}" if why else "") + ". A visitor may not see a message, but part of the page may not work.",
                 steps=[f"Open {url}", "Press F12 (developer tools) and open the Console tab", "See the red error messages"],
                 expected="No errors while the page loads", actual=(why[0].upper() + why[1:]) if why else detail)
    elif kind == "p_slow":
        m = re.search(r"(\d+)\s*ms", detail)
        sec = f"{int(m.group(1)) / 1000:.1f} seconds" if m else "a long time"
        v.update(title=f"{short[0].upper() + short[1:]} takes {sec} to load",
                 simple=f"{page[0].upper() + page[1:]} took {sec} to be ready. Most people expect a page in about 3 seconds; slower pages make visitors leave.",
                 steps=[f"Open {url}", "Count how long until the page is ready to use"], expected="The page is ready in about 3 seconds", actual=f"It took {sec}")
    elif kind == "p_visual":
        m = re.search(r"([\d.]+)%", detail)
        pct = f"{m.group(1)}%" if m else "part"
        v.update(title=f"{short[0].upper() + short[1:]} looks different from the saved picture",
                 simple=f"Atlas keeps a saved picture of {page} (the “baseline”). Today {pct} of the page looks different. "
                        "If the change was planned, accept the new picture; if not, something moved or broke.",
                 steps=[f"Open {url}", "Compare it with the saved picture in the Visual tab (red marks the changes)"],
                 expected="The page looks the same as the saved picture, or the change was planned", actual=f"{pct} of the page looks different")
    else:
        head = headline.rstrip(".") or (b.get("title") or "A problem on the page")
        why = explain(detail)
        if any("Inspect the page" in x for x in b.get("steps") or []):
            v["steps"] = [f"Open {url}", f"Look at the page: {head[0].lower() + head[1:]}", f"What Atlas saw: {detail}" if detail else "Find the place Atlas names below"]
        v.update(title=f"{head} ({short})" if short not in head else head,
                 simple=f"On {page}: {headline or head}" + (f" What Atlas saw: {why}." if why else (f" What Atlas saw: {detail}." if detail else "")),
                 actual=(why[0].upper() + why[1:]) if why else (detail or b.get("actual", "")))
    v["simple"] = v["simple"] + _also(b)
    return v


DO_WORDS = {"expect_text": "the text “{t}” did not appear", "expect_visible": "“{t}” was not on the screen", "expect_hidden": "“{t}” was still on the screen",
            "click": "Atlas could not click “{t}”", "fill": "Atlas could not type into “{t}”", "select": "Atlas could not choose “{t}”",
            "goto": "the page {t} did not open", "expect_url": "the address did not become {t}", "expect_refused": "the form was accepted when it should have been refused",
            "expect_valid": "a correct value was refused", "submit_form": "the form could not be sent", "upload": "the file could not be uploaded",
            "expect_no_text": "the text “{t}” should not be there but it is"}


def _flow_bug(b):
    m = re.match(r"^(Needs review: )?(.*): step (\d+) failed \((\w+) ?(.*)\)\s*$", b.get("title", ""), re.S)
    if not m:
        return {}
    unsure, scen, n, do, tgt = bool(m.group(1)), m.group(2).strip(), m.group(3), m.group(4), m.group(5).strip()
    what = DO_WORDS.get(do, "step “" + do.replace("_", " ") + (" " + tgt if tgt else "") + "” did not work").format(t=tgt)
    v = {"title": f"{scen}: {what}", "unsure": unsure, "technical": b.get("title", ""),
         "simple": f"Atlas followed the test “{scen}”. At step {n}, {what}."
                   + (" Atlas is not sure this is a real bug: the test may have looked in the wrong place. Open the page and check it yourself before sending it to a developer." if unsure
                      else " This looks like a real problem in the product.")}
    return v


def _api_bug(b, base):
    m = re.match(r"api:([^:]+):(.*)$", b.get("key", ""))
    if not m:
        return {}
    kind, where = m.group(1), m.group(2).strip()
    call = re.match(r"(GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS) (\S+)", where)
    if not call:                                        # AI answers and other non-call checks keep their wording
        return {"simple": b.get("title", "")}
    meth, path = call.groups()
    act = re.match(r"HTTP (\d{3})\b:?\s*(.*)$", b.get("actual") or "", re.S)
    actual = ""
    if act:
        code, rest = act.groups()
        rest = "" if rest.strip() in ("", f"HTTP {code}") else rest.strip()
        actual = f"The server {_status(code)}" + (f": {rest}" if rest else "")
    verb = {"GET": "read", "POST": "send", "PUT": "save", "PATCH": "change", "DELETE": "delete"}.get(meth, "use")
    return {"simple": f"{b.get('title', '').rstrip('.')}. Atlas found this by talking to the server directly (asking it to {verb} {path}), not by clicking on the screen. "
                      "A developer can repeat it with the steps below.",
            "technical": f"{meth} {base.rstrip('/') + path if base else path}", "actual": actual}


def view(b, base=""):
    """A copy of bug `b` with plain words added: simple, technical, unsure, and clearer title/steps/expected/actual where Atlas knows better."""
    out = dict(b)
    key = b.get("key", "")
    try:
        if key.startswith("page:"):
            v = _page_bug(b, base, key.split(":")[1])
        elif key.startswith("ui:"):
            v = _flow_bug(b)
        elif key.startswith("api:"):
            v = _api_bug(b, base)
        else:
            v = {}
    except Exception:                                   # noqa: BLE001  a bug always shows, even if its words could not be improved
        v = {}
    out["raw_title"] = b.get("title", "")
    title = v.get("title") or b.get("title", "")
    if len(title) > 110:                                # a whole paragraph as a title: keep the first sentence, the rest goes to “in simple words”
        cut = re.split(r"(?<=[.!?])\s+", title, 1)[0]
        v["title"] = cut if len(cut) <= 140 else cut[:137].rstrip() + "…"
        v.setdefault("simple", title)
        if v.get("simple") == b.get("title"):
            v["simple"] = title
    for k, val in v.items():
        if val not in (None, "", []):
            out[k] = val
    out.setdefault("simple", "")
    out.setdefault("technical", "")
    out.setdefault("unsure", b.get("confidence") == "unverified")
    return out
