"""Step 3 - GENERATE and RUN read-only tests from the Atlas.

Only GET endpoints get tests. A GET endpoint with a path parameter is tested only when the browser saw a real example
(the sample path); otherwise it is listed as "not testable: no example id". Per endpoint the checks are:

  AUTH  no login -> must be refused (401/403), never data                      P1 Security
  OPEN  with login -> 2xx                                                       P1 Functional
  JSON  answer is valid JSON with a JSON content type                           P2 Contract
  SHAPE answer still has the fields seen at discovery                           P2 Contract
  FAST  answers inside 3 seconds                                                P3 Performance
  LEAK  answer holds no stack trace, password or token                          P1 Security
  BAD   limit=-1 / page=0 on a list call is rejected with 4xx, never 5xx       P2 Validation

Each result carries the raw facts the explainer needs (status, ms, response snippet).
"""
import itertools
import re
import string
import time

from core import NOT_TAKEN, Http, bare_path, full_url, host_of, keep_ids, norm_path, redact, secretish

LEAK = re.compile(r"(Traceback \(most recent|at [\w.$]+\([\w./-]+:\d+\)|\bNullPointerException\b|psycopg2|sqlalchemy|SQLSTATE|"
                  r"eyJ[\w-]{10,}\.[\w-]{10,}\.[\w-]{5,}|AKIA[0-9A-Z]{16})")
PASSWORD_FIELD = re.compile(r'\"password\"\s*:\s*\"(?P<value>(?:[^\"\\]|\\.)+)\"')
AUTHFLOW = re.compile(r"/(auth|oauth|sso|login|logout|signin|signup|register|session|csrf|demo-users)(/|$)", re.I)     # the login page itself calls these before anyone is signed in
AUTHFLOW_PROTECTED = re.compile(r"/auth/(me|profile|account)/?$", re.I)
PUBLIC = re.compile(r"/(health|healthz|readyz|livez|ready|live|ping|version|openapi\.json)/?$", re.I)     # public by design: not an auth bug
PAGED = {"limit", "page", "page_size", "per_page", "offset", "size"}
SLOW_MS = 3000

LOAD_SLOW_MS, LOAD_CALLS, LOAD_PARALLEL = 6000, 12, 4
CHECKS = {
    "AUTH": ("P1", "Security", "Refuses a visitor who is not signed in",
             "Without logging in, asking for this data must be refused. If it answers 200, anybody on the internet can read it."),
    "OPEN": ("P1", "Functional", "Answers normally for a signed-in user",
             "With a valid login the call must succeed (status 200-299)."),
    "JSON": ("P2", "Contract", "Answers with valid JSON",
             "The reply must be real JSON with a JSON content type, so every screen and integration can read it."),
    "SHAPE": ("P2", "Contract", "Still has the fields it had before",
              "The reply must still contain the fields seen when the site was first explored. A missing field breaks the screen that shows it."),
    "FAST": ("P3", "Performance", "Answers within 3 seconds", "A signed-in call should answer in under 3 seconds."),
    "LEAK": ("P1", "Security", "Shows no internal details or secrets",
             "The reply must not contain a stack trace, database error, password or token."),
    "BAD": ("P2", "Validation", "Rejects a bad paging value cleanly",
            "Asking for limit=-1 must give a clear 4xx error, never a server crash (5xx)."),
    "PAGE": ("P2", "Validation", "Survives extreme paging values",
             "limit=0, a huge limit and a negative page must never crash the server (5xx), and a huge limit must not take more than 9 seconds."),
    "NOTFOUND": ("P2", "Validation", "Answers a clean 'not found' for an id that does not exist",
                 "Asking for an id that does not exist must give a 4xx error: never a crash (5xx), never data, and the error must not show internal details."),
    "LOAD": ("P3", "Performance", "Copes with a small crowd: 12 calls, 4 at the same time",
             f"Twelve read calls, four at a time, must not crash the server (5xx), drop a call, or take more than {LOAD_SLOW_MS // 1000} seconds for the slowest ones (95th percentile). This is a light check, not a full load test."),
    "BADQ": ("P2", "Security", "Ignores junk in the address without breaking or echoing it",
             "Extra odd query values (script tags, a null character) must not crash the server and a page reply must not repeat the script back."),
}
ID_SEG = re.compile(r"(?<=/)(\d{1,12}|[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})(?=/|$|\?)")
JUNK_Q = "atlas_probe=%3Cscript%3Ealert(1)%3C%2Fscript%3E&x=%00"


def unknown_id_path(path):
    """The same address with its id replaced by one that cannot exist (None when the address has no id)."""
    segs = list(ID_SEG.finditer(path.split("?")[0]))
    if not segs:
        return None
    m = segs[-1]
    fake = "00000000-0000-0000-0000-000000000000" if "-" in m.group(0) else "999999999"
    return path[:m.start()] + fake + path[m.end():]


def with_query(path, key, value):
    """The address with one query value set. A value the address already has is replaced, never repeated: with ?limit=10&limit=-1 many servers read only the 10."""
    bare, _, query = path.partition("?")
    keep = [p for p in query.split("&") if p and p.split("=", 1)[0] != key]
    return bare + "?" + "&".join(keep + [f"{key}={value}"])


RESERVED_CODES = {"EDG"}                                 # the edge scenarios are TC-EDG-…


def tab_codes(tabs):
    """{page name: the three letters of its test ids}. The first page keeps the first letters of its name; a page that starts with the same letters gets others, so no two pages share an id."""
    names = [t["name"] for t in tabs if any(e["method"] == "GET" for f in t["features"] for e in f["endpoints"])]
    words = {n: re.findall("[A-Z]+", n.upper()) for n in names}
    first = {n: "".join(words[n])[:3].ljust(3, "X") for n in names}
    wanted, out = set(first.values()) | RESERVED_CODES, {}
    for n in names:
        code = first[n]
        if code in RESERVED_CODES or code in out.values():
            w, a = words[n], first[n]
            near = [a[:2] + x[0] for x in w[1:]] + [a[:2] + x for x in "".join(w)[3:]] + [a[0] + x + y for x, y in itertools.combinations("".join(w)[1:], 2)]
            every = (a[:k] + "".join(x) for k in (2, 1, 0) for x in itertools.product(string.ascii_uppercase, repeat=3 - k))
            code = next(c for c in itertools.chain(near, every) if c not in wanted and c not in out.values())
        out[n] = code
    return out


FAMILY_MIN, FAMILY_SAMPLES = 4, 3


WRAPPERS = {"data", "result", "results", "items", "payload", "meta", "response", "body", "content", "records", "rows", "list", "value", "values", "success", "status", "ok",
            "error", "errors", "message", "code", "page", "total", "count", "next", "links"}


def _reply_sig(e):
    """The fields of the reply seen when exploring, or None when they are not known (then nothing is grouped)."""
    sh = e.get("shape")
    if not isinstance(sh, dict):
        return None
    keys = sh.get("keys") if sh.get("type") == "object" else sh.get("item_keys") if sh.get("type") == "list" else None      # the two shapes discover.shape_of saves
    if not keys or set(keys) <= WRAPPERS:
        return None                                               # only wrapper fields ({"data": ...}) say nothing: every call of many APIs answers like that
    return sh.get("type"), tuple(sorted(keys))


def families(endpoints):
    """GET addresses that are the same call for different records: the same address apart from one or two parts (a repository name, a user name)
    that are followed by a fixed part (/repos/*/stats), and exactly the same fields in the reply (at least two), at least FAMILY_MIN of them. {path: {"template", "size", "samples"}}; only FAMILY_SAMPLES of each family are tested.
    Different resources (/api/tenders/{id} and /api/users/{id}) answer with different fields, so they are never grouped."""
    rows, fam = [], {}
    for e in endpoints:
        if e.get("method") == "GET" and _reply_sig(e):
            rows.append((e, tuple(x for x in norm_path(e["path"]).split("/") if x), _reply_sig(e)))
    for size in (2, 1):
        for n in sorted({len(r[1]) for r in rows}):
            for W in itertools.combinations(range(n), size):
                if max(W) == n - 1:
                    continue                                      # the last part varies: that names the thing itself (/products, /orders), not one record of it
                groups = {}
                for e, segs, sg in rows:
                    if len(segs) != n or e["path"] in fam or any(segs[i] == "{id}" for i in W):
                        continue
                    key = ("/" + "/".join("*" if i in W else x for i, x in enumerate(segs)), sg)
                    groups.setdefault(key, []).append((e, tuple(segs[i] for i in W)))
                for (template, _sg), members in groups.items():
                    if len({v for _e, v in members}) < FAMILY_MIN:
                        continue
                    segs0 = template.strip("/").split("/")
                    for j, i in enumerate(W):                     # a part that is the same in every member stays in the template (/repos/*/stats, not /*/*/stats)
                        same = {v[j] for _e, v in members}
                        if len(same) == 1:
                            segs0[i] = same.pop()
                    template = "/" + "/".join(segs0)
                    ordered = sorted((m[0] for m in members), key=lambda e: (not (e.get("sample_path") or "{id}" not in e["path"]),
                                                                              not any(isinstance(x, int) and 200 <= x < 300 for x in e.get("statuses") or []), e["path"]))
                    info = {"template": template, "size": len(members), "samples": [x["path"] for x in ordered[:FAMILY_SAMPLES]]}
                    for e2, _v in members:
                        fam[e2["path"]] = info
    return fam


def make_cases(tabs, public=False, keep=None):
    """Cases from the atlas. public = a site without a login: nothing has to refuse a visitor, so that check is not made and no step says "Sign in". IDs are stable because order is (tab, feature, path, check)."""
    codes = tab_codes(tabs)
    fam = families([e for t in tabs for f in t["features"] for e in f["endpoints"]])
    cases, counters, extra, crowd = [], {}, [], []                       # the newer checks are numbered after every older one, so an id seen in a bug report never moves
    for t in tabs:
        for f in t["features"]:
            for e in f["endpoints"]:
                if e["method"] != "GET":
                    continue
                if e["path"] in fam and e["path"] not in fam[e["path"]]["samples"]:
                    continue                                 # the same call for another record: its family's samples test it
                needs_id = "{id}" in e["path"]
                path = e["sample_path"] or (None if needs_id else e["path"])
                if path is None:
                    cases.append(_case(t, f, e, "OPEN", counters, codes, None, "not testable: the browser never saw an example id for this call"))
                    continue
                seen = [x for x in e.get("statuses", []) if isinstance(x, int)]
                if seen and all(x >= 400 for x in seen):
                    cases.append(_case(t, f, e, "OPEN", counters, codes, None, f"not testable: when the browser saw this call it already answered {seen[0]}, so there is nothing to compare with (it may be a call of the login page)"))
                    continue
                req = [k for k in e.get("params", []) if k.get("required") and k.get("in") == "query"]
                if req and not e["sample_path"]:
                    cases.append(_case(t, f, e, "OPEN", counters, codes, None, "not testable: needs required query values nobody has seen"))
                    continue
                kinds = ["AUTH", "OPEN", "JSON", "FAST", "LEAK"]
                if e.get("shape"):
                    kinds.insert(3, "SHAPE")
                if {p["name"].lower() for p in e.get("params", [])} & PAGED:
                    kinds.append("BAD")
                    later = ["PAGE"]
                else:
                    later = []
                if unknown_id_path(path):
                    later.append("NOTFOUND")
                if not (PUBLIC.search(bare_path(e["path"])) or AUTHFLOW.search(bare_path(e["path"]))):
                    later.append("BADQ")
                    crowd.append((t, f, e, "LOAD", path))
                if PUBLIC.search(bare_path(e["path"])) or (AUTHFLOW.search(bare_path(e["path"])) and not AUTHFLOW_PROTECTED.search(e["path"])):
                    kinds.remove("AUTH")                     # health probes are meant to answer without a login
                if public and "AUTH" in kinds:
                    kinds.remove("AUTH")
                for k in kinds:
                    cases.append(_case(t, f, e, k, counters, codes, path, _not_for(k, e)))          # a check that cannot be judged keeps its number, so no id ever moves
                extra += [(t, f, e, k, path) for k in later]
    for t, f, e, k, path in extra + crowd:                    # LOAD came last, so it is numbered last
        cases.append(_case(t, f, e, k, counters, codes, path, _not_for(k, e)))
    if public:
        for c in cases:
            c["steps"] = [s for s in c["steps"] if s != "Sign in."]
    for c in cases:
        fm = fam.get(c["endpoint"].split(" ", 1)[1])
        if fm:
            c["family"], c["family_size"] = fm["template"], fm["size"]
            c["title"] += f" (a sample for {fm['size']} addresses that give the same reply: {fm['template']})"
    return keep_ids(cases, keep, "read")


ENDS_SESSION = re.compile(r"log-?_?out|sign-?_?out|/(refresh|revoke)([-_]?token)?/?$|/token/refresh|unsubscribe|/(delete|remove|purge|reset)(/|$)", re.I)      # some APIs do this with a plain GET


def _not_for(kind, e):
    """Why this check would say nothing about this call, or None."""
    if ENDS_SESSION.search(bare_path(e["path"])):
        return "never called by itself: it would end the session or change something, and spoil every check after it"
    if kind == "AUTH" and e.get("visitor") == "open":
        return "public on purpose: the site itself shows this data to every visitor (or its API description says it needs no login)"
    if kind == "AUTH" and e.get("visitor") == "unseen":
        return "not judged: this site has pages for visitors, and nothing shows if this call is meant to be public. Look at the reply without signing in and decide"
    if kind in ("JSON", "SHAPE") and e.get("json") is False:
        return "not JSON by design: it never was JSON when the browser made this call"
    return None


def _case(t, f, e, kind, counters, codes, path, skip):
    prio, typ, title, expected = CHECKS[kind]
    counters[t["name"]] = counters.get(t["name"], 0) + 1
    return {"id": f"TC-{codes[t['name']]}-{counters[t['name']]:03d}", "tab": t["name"], "feature": f["name"], "endpoint": e["key"], "check": kind,
            "path": path, "json_known": bool(e.get("json") or e.get("shape")), "worked": any(isinstance(x, int) and 200 <= x < 300 for x in e.get("statuses") or []), "priority": prio, "type": typ, "title": f"{title}: {e['key']}", "expected": _expected(kind, e, path, expected),
            "steps": _steps(kind, path or e["path"]), "skip": skip}


def _fields(e):
    """The reply's fields seen when exploring, as words for a person ("id, name, status and 4 more"), or ""."""
    sh = e.get("shape") if isinstance(e.get("shape"), dict) else {}
    keys = sh.get("keys") if sh.get("type") == "object" else sh.get("item_keys") if sh.get("type") == "list" else None
    keys = sorted(keys or [])
    if not keys:
        return ""
    shown = ", ".join(keys[:6]) + (f" and {len(keys) - 6} more" if len(keys) > 6 else "")
    return f"a list whose rows have the fields {shown}" if sh.get("type") == "list" else f"the fields {shown}"


def _expected(kind, e, path, general):
    """What this one check expects of this one address, with the fields seen when exploring: what a tester can compare with, not a general rule."""
    p, f = path or e["path"], _fields(e)
    with_f = f" with {f}" if f else ""
    say = {
        "OPEN": f"Signed in, GET {p} answers 200-299{with_f}.",
        "AUTH": f"Not signed in, GET {p} is refused with 401 or 403 and sends none of its data.",
        "JSON": f"GET {p} answers real JSON with a JSON content type" + (f" ({f})." if f else "."),
        "SHAPE": f"GET {p} still answers with what was seen when the site was explored: {f}. A missing field breaks the screen that shows it." if f else general,
        "FAST": f"Signed in, GET {p} answers in under {SLOW_MS // 1000} seconds.",
        "LEAK": f"The reply of GET {p} shows no stack trace, database error, password or token.",
        "BAD": f"GET {p} with limit=-1 gives a clear 4xx error, never a server crash (5xx).",
        "PAGE": f"GET {p} with limit=0, limit=100000 and page=-1 never crashes (5xx), and the huge limit answers within 9 seconds.",
        "NOTFOUND": f"GET {unknown_id_path(p) or p} (an id that does not exist) gives a 4xx error: no crash (5xx), no data, no internal details.",
        "LOAD": f"{LOAD_CALLS} calls to GET {p}, {LOAD_PARALLEL} at the same time: no 5xx, no call dropped, the slowest calls under {LOAD_SLOW_MS // 1000} seconds.",
        "BADQ": f"GET {p} with a script tag and a null character added: no crash (5xx), and the reply does not repeat the script.",
    }
    return say.get(kind, general)


def _steps(kind, path):
    s = {"AUTH": ["Do not log in.", f"Send GET {path}.", "Look at the status code and the reply."],
         "BAD": ["Sign in.", f"Send GET {path} with limit=-1 added.", "Look at the status code."],
         "PAGE": ["Sign in.", f"Send GET {path} with limit=0, then limit=100000, then page=-1.", "Look at the status codes and the time."],
         "NOTFOUND": ["Sign in.", f"Send GET {unknown_id_path(path) or path} (an id that does not exist).", "Look at the status code and the reply."],
         "LOAD": ["Sign in.", f"Send GET {path} twelve times, four at the same moment.", "Look at the status codes and how long the slowest calls took."],
         "BADQ": ["Sign in.", f"Send GET {path} with odd extra values added (a script tag and a null character).", "Look at the status code and whether the reply repeats the script."]}
    return s.get(kind, ["Sign in.", f"Send GET {path}.", "Look at the status code, the time and the reply."])


def leak_in(text):
    """(what was given away or "", a "password" value that is only a plain word or ""). A translation such as "password": "Password" is neither."""
    m = LEAK.search(text or "")
    if m:
        return m.group(0), ""
    unsure = ""
    for m in PASSWORD_FIELD.finditer(text or ""):
        judged = secretish(m.group("value"), "password")
        if judged == "secret":
            return m.group(0), ""
        if judged == "unsure":
            unsure = m.group("value")
    return "", unsure


# ------------------------------------------------------------------ runner
def run_cases(base, login_spec, email, password, cases, shapes=None, progress=lambda m: None, session=None):
    """Run the cases. One API login is reused for the whole run (no login loop, no lockout).
    `session` is a function that signs in through the browser and returns the headers of a signed-in user: it is used when the plain API login
    does not give a working session (a site with a second login step answers the first call but needs the code before any data call works)."""
    anon, auth = Http(base), Http(base)
    ok, lres = auth.login(login_spec, email, password)
    probes, tried, closed, cache = {}, False, {}, {}           # per host: an API on another host can need its own key. The replies are kept, so nothing is asked twice
    for c in cases:
        if not c["skip"] and c["check"] == "OPEN" and c.get("path"):
            probes.setdefault(host_of(full_url(base, c["path"])), []).append(c["path"])
    refused = lambda p: _get(auth, p, cache, ("ok", p))["status"] in (401, 403)                 # noqa: E731
    for host, paths in (probes.items() if session else ()):
        if ok and not any(refused(p) for p in paths):               # one public call that answers proves nothing: every call has to be let in
            continue
        if not tried:
            progress("The plain API login did not give a working session: signing in through the browser")
            h, tried = session(), True
            if h:
                auth.headers.update(h)
        if not any(k in auth.headers for k in ("Cookie", "Authorization", "_hosts")):
            continue
        for p in paths:
            cache.pop(("ok", p), None)
        first = next((r for p in paths if (r := _get(auth, p, cache, ("ok", p)))["status"] and (r["status"] < 400 or r["status"] == 404)), None)
        if first:
            ok = True
        elif host == host_of(base) or len(probes) == 1:
            ok, lres = False, {"status": _get(auth, paths[0], cache, ("ok", paths[0]))["status"], "text": "", "json": None}
        else:
            closed[host] = _get(auth, paths[0], cache, ("ok", paths[0]))["status"]
    results = []
    for i, c in enumerate(cases):
        if c["skip"]:
            results.append({**_slim(c), "status": "skipped", "reason": c["skip"]})
            continue
        if not ok:
            results.append({**_slim(c), "status": "skipped", "reason": f"could not sign in (HTTP {lres['status']}) - check the login in the connection"})
            continue
        shut = closed.get(host_of(full_url(base, c["path"])))
        if shut:
            results.append({**_slim(c), "status": "skipped", "reason": f"not judged: {host_of(full_url(base, c['path']))} did not accept the session (HTTP {shut})"})
            continue
        progress(f"{i + 1}/{len(cases)} {c['id']}")
        moves = anon.moves + auth.moves
        r = _check(c, anon, auth, cache, shapes or {})
        results.append({**_slim(c), **({**r, "status": "skipped", "reason": NOT_TAKEN} if anon.moves + auth.moves > moves else _fair(c, r))})       # also a "passed": another website answered
        if hasattr(progress, "emit"):
            r = results[-1]
            progress.emit({"kind": "test", "id": c["id"], "check": c["check"], "endpoint": c["endpoint"], "status": r["status"],
                           "ms": r.get("ms"), "http": r.get("http"), "detail": r.get("detail") or r.get("reason", ""), "i": i + 1, "of": len(cases)})
        time.sleep(0.05)
    return results


BOT_WALL = re.compile(r"just a moment|attention required|cloudflare|captcha|are you (a )?human|bot detect|rate.?limit|too many requests|request (was )?blocked|access denied", re.I)


def _fair(c, r):
    """A failed check is a product bug only when the test itself was allowed in and asked something the product promised. Otherwise the result is "not judged", with the reason."""
    if r["status"] != "failed":
        return r
    http, why = r.get("http"), ""
    if r.get("limited") or http == 429 or (http in (403, 503) and BOT_WALL.search(r.get("snippet") or "")):
        why = f"HTTP {http}: the site limits or blocks automated requests, which says nothing about the feature"
    elif c["check"] == "JSON" and not c.get("json_known") and "not JSON (content type" in r.get("detail", "") and "json" not in r["detail"].split("content type", 1)[1].lower():
        why = "it answers something else than JSON (a file, a feed or a page), and nothing says that it should be JSON"
    elif c["check"] == "OPEN" and http in (401, 403):
        why = f"HTTP {http}: the test session was refused" + (" although the browser could make this call: it needs something only the page sends" if c.get("worked") else ": this account may not be allowed to use it")
    elif c["check"] == "OPEN" and 400 <= (http or 0) < 500 and not c.get("worked"):
        why = f"HTTP {http}: the API description lists this call, but no page was ever seen using it, so it may need values nobody has seen"
    elif c["check"] == "OPEN" and http in (404, 410) and unknown_id_path(c["path"]):
        why = f"HTTP {http}: this one record is gone since the site was explored (somebody deleted it). Explore again to get a fresh one"
    return {**r, "status": "skipped", "reason": "not judged. " + why} if why else r


def _filled(o):
    """Is there real content in this reply? An empty list, zero, false and null are not content."""
    if isinstance(o, dict):
        return any(_filled(v) for v in o.values())
    if isinstance(o, list):
        return any(_filled(v) for v in o)
    return o not in (None, "", 0, False)


def _alike(a, b):
    """Do two replies hold the same kind of data (same fields)? Used to tell real data from a polite empty answer."""
    if isinstance(a, dict) and isinstance(b, dict):
        return bool(set(a) & set(b)) and len(set(a) & set(b)) >= 0.6 * len(set(b))
    if isinstance(a, list) and isinstance(b, list):
        return not (a and b and isinstance(a[0], dict) and isinstance(b[0], dict)) or _alike(a[0], b[0])
    return type(a) is type(b)


def _slim(c):
    return {k: c[k] for k in ("id", "tab", "feature", "endpoint", "check", "path", "priority", "type", "title")}


def _get(h, path, cache, key):
    if key not in cache:
        cache[key] = h.call("GET", path)
    elif cache[key].get("moved"):
        h.moves += 1                                             # counted again for every check that reads this kept reply
    return cache[key]


def _check(c, anon, auth, cache, shapes):
    kind, path = c["check"], c["path"]
    if kind == "AUTH":
        r = anon.call("GET", path)
        bad = 200 <= r["status"] < 300 and r["text"].strip() not in ("", "{}", "[]")
        if bad:                                                 # is it really the data? A login page, or {"user": null}, is a refusal in other words
            mine = _get(auth, path, cache, ("ok", path))
            if r["json"] is None and mine["json"] is None and "html" in r["ctype"].lower() and "html" in mine["ctype"].lower():
                return {**_res(r, True, ""), "status": "skipped", "reason": "not judged: this call returns a piece of a page, not data"}
            if mine["json"] is not None and (r["json"] is None or not _filled(r["json"])):
                return _res(r, True, "a visitor gets no data")
            if mine["json"] is not None and not _alike(r["json"], mine["json"]):
                return {**_res(r, True, ""), "status": "skipped", "reason": "not judged: a visitor gets a different answer than a signed-in user. Look at it and decide if a visitor may see it"}
        return _res(r, not bad, f"answered {r['status']} to a visitor who is not signed in" if bad else "refused")
    if kind == "BAD":
        sent = with_query(path, "limit", "-1")
        r = auth.call("GET", sent)
        return {**_res(r, 0 < r["status"] < 500, f"HTTP {r['status']} for limit=-1"), "path": sent}          # the address that was really called: the bug report repeats it
    if kind == "PAGE":
        worst, bad, sent = None, [], ""
        for q in ("limit=0", "limit=100000", "page=-1"):
            url = with_query(path, *q.split("="))
            r = auth.call("GET", url)
            worst, sent = worst or r, sent or url
            if r["status"] >= 500 or r["status"] == 0 or (q == "limit=100000" and r["ms"] > 9000 and not r.get("truncated")):
                bad.append(f"{q}: HTTP {r['status']} in {r['ms']} ms")
                worst, sent = r, url
        return {**_res(worst, not bad, "; ".join(bad) if bad else "all three extreme values were handled"), "path": sent}
    if kind == "NOTFOUND":
        fake = unknown_id_path(path)
        r = auth.call("GET", fake)
        data = 200 <= r["status"] < 300 and _filled(r["json"]) and _alike(r["json"], _get(auth, path, cache, ("ok", path))["json"])
        leak = leak_in(r["text"])[0] if r["status"] >= 400 else ""
        ok = 400 <= r["status"] < 500 and not leak
        why = (f"HTTP {r['status']} (a crash) for an id that does not exist" if r["status"] >= 500 else
               "answered 200 with data for an id that does not exist" if data else
               f"the error shows internal details ('{redact(leak, 30)}')" if leak else
               f"HTTP {r['status']} for an id that does not exist" if not ok else f"HTTP {r['status']}: a clean error")
        return {**_res(r, ok or (200 <= r["status"] < 300 and not data), why), "path": fake}
    if kind == "LOAD":
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(LOAD_PARALLEL) as ex:
            rs = list(ex.map(lambda _: auth.call("GET", path), range(LOAD_CALLS)))
        if any(x.get("truncated") for x in rs) and not any(x["status"] >= 500 or x["status"] == 0 for x in rs):
            return {**_res(rs[0], True, ""), "status": "skipped", "reason": "a live feed or a very big reply: its time says nothing"}
        ms = sorted(x["ms"] for x in rs)
        p95 = ms[min(len(ms) - 1, int(len(ms) * 0.95))]
        crashed = [x for x in rs if (x["status"] >= 500 or x["status"] == 0) and not _limited(x)]
        limited = [x for x in rs if _limited(x)]
        if limited and not crashed:
            return {**_res(limited[0], True, ""), "status": "skipped", "reason": f"not judged: the site limits how fast it may be asked ({len(limited)} of {LOAD_CALLS} calls answered HTTP {limited[0]['status']})"}
        worst = max(crashed or rs, key=lambda x: x["ms"])          # the reply shown in the bug is one that failed
        ok = not crashed and p95 <= LOAD_SLOW_MS
        return _res(worst, ok, f"{len(crashed)} of {LOAD_CALLS} calls failed (HTTP {crashed[0]['status']})" if crashed else f"the slowest calls took {p95} ms (limit {LOAD_SLOW_MS} ms)" if not ok else f"all {LOAD_CALLS} calls answered, 95% within {p95} ms")
    if kind == "BADQ":
        sep = "&" if "?" in path else "?"
        r = auth.call("GET", f"{path}{sep}{JUNK_Q}")
        echoed = "<script>alert(1)</script>" in (r["text"] or "") and "html" in r["ctype"].lower()
        crashed = r["status"] >= 500 or r["status"] == 0
        return {**_res(r, not crashed and not echoed, f"HTTP {r['status']} (a crash) with odd extra values" if crashed else "the reply repeats the script tag back" if echoed else f"HTTP {r['status']}: ignored cleanly"), "path": f"{path}{sep}{JUNK_Q}"}
    r = _get(auth, path, cache, ("ok", path))
    if kind == "OPEN":
        return _res(r, 200 <= r["status"] < 300, f"HTTP {r['status']}")
    if r["status"] == 0 or r["status"] >= 400:
        return {**_res(r, False, f"cannot check - the call itself answered HTTP {r['status']}"), "status": "skipped"}
    if kind in ("JSON", "SHAPE") and r["status"] == 204:
        return {**_res(r, True, ""), "status": "skipped", "reason": "not judged: it answers 204 No Content (nothing to send just now), so there is no reply to read"}
    if kind == "JSON":
        if r.get("truncated"):
            return {**_res(r, True, "the reply is a live feed, or bigger than 25 MB: only its start was read, so it cannot be judged"), "status": "skipped"}
        good = r["json"] is not None and "json" in r["ctype"].lower()
        return _res(r, good, "valid JSON" if good else f"not JSON (content type '{r['ctype'] or 'none'}')")
    if kind == "FAST" and r.get("truncated"):
        return {**_res(r, True, ""), "status": "skipped", "reason": "a live feed or a very big reply: its time says nothing"}
    if kind == "FAST" and r["ms"] > SLOW_MS:                     # once can be the network: slow means slow twice
        again = auth.call("GET", path)
        r = r if again["ms"] > SLOW_MS else again
    if kind == "FAST":
        return _res(r, r["ms"] <= SLOW_MS, f"{r['ms']} ms")
    if kind == "LEAK":
        found, unsure = leak_in(r["text"])
        if unsure and not found:
            return {**_res(r, True, ""), "status": "skipped", "reason": "not judged: the reply has a \"password\" field with a plain word. It may be a label (a translation) or a real password: look at it"}
        return _res(r, not found, "clean" if not found else f"found '{redact(found, 40)}'")
    if kind == "SHAPE":
        return _shape_check(shapes.get(c["endpoint"]), r)
    return {"status": "skipped", "reason": "unknown check"}


def _shape_check(want, r):
    res = _res(r, True, "fields unchanged")
    got = res["body_keys"]
    known = (want or {}).get("keys") or (want or {}).get("item_keys") or []
    why = ("exploring saw no field in this reply, so there is nothing to compare with" if not known else
           "the reply is an empty list, so no field could be looked at" if r["json"] == [] else
           "the reply holds no object whose fields could be looked at" if got is None else "")
    if why:
        return {**res, "status": "skipped", "reason": "not judged: " + why}
    miss = [k for k in known if k not in got]
    if miss:
        return {**res, "status": "failed", "detail": f"missing fields: {', '.join(miss[:8])}"}
    return res


def said(r):
    """What the site really answered for one case, in one plain line: the Actual Result of the test case file."""
    if r.get("status") == "skipped":
        why = str(r.get("reason") or r.get("detail") or "see the run").strip()
        return (why[0].upper() + why[1:] if why.lower().startswith("not judged") else f"Not judged: {why}")[:240]
    head = f"HTTP {r['http']}" if r.get("http") else "No answer from the site"
    if r.get("http") and r.get("ms") is not None:
        head += f" in {r['ms']} ms"
    d = str(r.get("detail") or "")
    out = f"{d} (in {r['ms']} ms)" if d.startswith("HTTP") and r.get("ms") is not None else f"{head}: {d}" if d else head      # never "HTTP 500 ...: HTTP 500 ..."
    if r.get("status") == "passed" and r.get("body_keys"):
        k = r["body_keys"]
        out += f"; reply fields: {', '.join(k[:6])}" + (f" and {len(k) - 6} more" if len(k) > 6 else "")
    return out[:240]


def _limited(r):
    """A rate limiter's answer: 429, or a 503 that says when to come back (or says that there were too many requests)."""
    return r["status"] == 429 or (r["status"] == 503 and bool(r.get("retry_after") or BOT_WALL.search(r.get("text") or "")))


def _res(r, passed, detail):
    body = r["json"]
    keys = sorted(body.keys()) if isinstance(body, dict) else (sorted({k for row in body if isinstance(row, dict) for k in row}) if isinstance(body, list) and body and isinstance(body[0], dict) else None)          # a list: a field one row leaves out is not lost
    return {"status": "passed" if passed else "failed", "detail": detail, "http": r["status"], "ms": r["ms"],
            "snippet": redact(r["text"], 600), "body_keys": keys, **({"limited": True} if _limited(r) else {})}
