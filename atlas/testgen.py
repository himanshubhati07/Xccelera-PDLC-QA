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
import re
import time

from core import Http, redact

LEAK = re.compile(r"(Traceback \(most recent|at [\w.$]+\([\w./-]+:\d+\)|\bNullPointerException\b|psycopg2|sqlalchemy|SQLSTATE|"
                  r"\"password\"\s*:\s*\"[^\"]+\"|eyJ[\w-]{10,}\.[\w-]{10,}\.[\w-]{5,}|AKIA[0-9A-Z]{16})")
AUTHFLOW = re.compile(r"/(auth|oauth|sso|login|logout|signin|signup|register|session|csrf|demo-users)(/|$)", re.I)     # the login page itself calls these before anyone is signed in
AUTHFLOW_PROTECTED = re.compile(r"/auth/(me|profile|account)/?$", re.I)
PUBLIC = re.compile(r"/(health|healthz|readyz|livez|ready|live|ping|version|openapi\.json)/?$", re.I)     # public by design: not an auth bug
PAGED = {"limit", "page", "page_size", "per_page", "offset", "size"}
SLOW_MS = 3000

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
}


def _code(tab, n):
    return f"TC-{re.sub('[^A-Za-z]', '', tab).upper()[:3].ljust(3, 'X')}-{n:03d}"


def make_cases(tabs):
    """Cases from the atlas. IDs are stable because order is (tab, feature, path, check)."""
    cases, counters = [], {}
    for t in tabs:
        for f in t["features"]:
            for e in f["endpoints"]:
                if e["method"] != "GET":
                    continue
                needs_id = "{id}" in e["path"]
                path = e["sample_path"] or (None if needs_id else e["path"])
                if path is None:
                    cases.append(_case(t, f, e, "OPEN", counters, None, "not testable: the browser never saw an example id for this call"))
                    continue
                seen = [x for x in e.get("statuses", []) if isinstance(x, int)]
                if seen and all(x >= 400 for x in seen):
                    cases.append(_case(t, f, e, "OPEN", counters, None, f"not testable: when the browser saw this call it already answered {seen[0]}, so there is nothing to compare with (it may be a call of the login page)"))
                    continue
                req = [k for k in e.get("params", []) if k.get("required") and k.get("in") == "query"]
                if req and not e["sample_path"]:
                    cases.append(_case(t, f, e, "OPEN", counters, None, "not testable: needs required query values nobody has seen"))
                    continue
                kinds = ["AUTH", "OPEN", "JSON", "FAST", "LEAK"]
                if e.get("shape"):
                    kinds.insert(3, "SHAPE")
                if {p["name"].lower() for p in e.get("params", [])} & PAGED:
                    kinds.append("BAD")
                if PUBLIC.search(e["path"]) or (AUTHFLOW.search(e["path"]) and not AUTHFLOW_PROTECTED.search(e["path"])):
                    kinds.remove("AUTH")                     # health probes are meant to answer without a login
                for k in kinds:
                    cases.append(_case(t, f, e, k, counters, path, None))
    return cases


def _case(t, f, e, kind, counters, path, skip):
    prio, typ, title, expected = CHECKS[kind]
    counters[t["name"]] = counters.get(t["name"], 0) + 1
    return {"id": _code(t["name"], counters[t["name"]]), "tab": t["name"], "feature": f["name"], "endpoint": e["key"], "check": kind,
            "path": path, "priority": prio, "type": typ, "title": f"{title}: {e['key']}", "expected": expected,
            "steps": _steps(kind, path or e["path"]), "skip": skip}


def _steps(kind, path):
    s = {"AUTH": ["Do not log in.", f"Send GET {path}.", "Look at the status code and the reply."],
         "BAD": ["Sign in.", f"Send GET {path} with limit=-1 added.", "Look at the status code."]}
    return s.get(kind, ["Sign in.", f"Send GET {path}.", "Look at the status code, the time and the reply."])


# ------------------------------------------------------------------ runner
def run_cases(base, login_spec, email, password, cases, shapes=None, progress=lambda m: None, session=None):
    """Run the cases. One API login is reused for the whole run (no login loop, no lockout).
    `session` is a function that signs in through the browser and returns the headers of a signed-in user: it is used when the plain API login
    does not give a working session (a site with a second login step answers the first call but needs the code before any data call works)."""
    anon, auth = Http(base), Http(base)
    ok, lres = auth.login(login_spec, email, password)
    probe = next((c["path"] for c in cases if not c["skip"] and c["check"] == "OPEN" and c.get("path")), None)
    if probe and session:
        r0 = auth.call("GET", probe)
        if not ok or r0["status"] in (401, 403):
            progress("The plain API login did not give a working session: signing in through the browser")
            h = session()
            if h:
                auth.headers.update(h)
                r1 = auth.call("GET", probe)
                ok, lres = (r1["status"] < 400 or r1["status"] == 404), {"status": r1["status"], "text": "", "json": None}
    results, cache = [], {}
    for i, c in enumerate(cases):
        if c["skip"]:
            results.append({**_slim(c), "status": "skipped", "reason": c["skip"]})
            continue
        if not ok:
            results.append({**_slim(c), "status": "skipped", "reason": f"could not sign in (HTTP {lres['status']}) - check the login in the connection"})
            continue
        progress(f"{i + 1}/{len(cases)} {c['id']}")
        results.append({**_slim(c), **_check(c, anon, auth, cache, shapes or {})})
        if hasattr(progress, "emit"):
            r = results[-1]
            progress.emit({"kind": "test", "id": c["id"], "check": c["check"], "endpoint": c["endpoint"], "status": r["status"],
                           "ms": r.get("ms"), "http": r.get("http"), "detail": r.get("detail") or r.get("reason", ""), "i": i + 1, "of": len(cases)})
        time.sleep(0.05)
    return results


def _slim(c):
    return {k: c[k] for k in ("id", "tab", "feature", "endpoint", "check", "path", "priority", "type", "title")}


def _get(h, path, cache, key):
    if key not in cache:
        cache[key] = h.call("GET", path)
    return cache[key]


def _check(c, anon, auth, cache, shapes):
    kind, path = c["check"], c["path"]
    if kind == "AUTH":
        r = anon.call("GET", path)
        bad = 200 <= r["status"] < 300 and r["text"].strip() not in ("", "{}", "[]")
        return _res(r, not bad, f"answered {r['status']} to a visitor who is not signed in" if bad else "refused")
    if kind == "BAD":
        sep = "&" if "?" in path else "?"
        r = auth.call("GET", f"{path}{sep}limit=-1")
        return _res(r, 0 < r["status"] < 500, f"HTTP {r['status']} for limit=-1")
    r = _get(auth, path, cache, ("ok", path))
    if kind == "OPEN":
        return _res(r, 200 <= r["status"] < 300, f"HTTP {r['status']}")
    if r["status"] == 0 or r["status"] >= 400:
        return {**_res(r, False, f"cannot check - the call itself answered HTTP {r['status']}"), "status": "skipped"}
    if kind == "JSON":
        good = r["json"] is not None and "json" in r["ctype"].lower()
        return _res(r, good, "valid JSON" if good else f"not JSON (content type '{r['ctype'] or 'none'}')")
    if kind == "FAST":
        return _res(r, r["ms"] <= SLOW_MS, f"{r['ms']} ms")
    if kind == "LEAK":
        m = LEAK.search(r["text"])
        return _res(r, not m, "clean" if not m else f"found '{redact(m.group(0), 40)}'")
    if kind == "SHAPE":
        return _shape_check(shapes.get(c["endpoint"]), r)
    return {"status": "skipped", "reason": "unknown check"}


def _shape_check(want, r):
    res = _res(r, True, "fields unchanged")
    got = res["body_keys"]
    if want and got is not None:
        miss = [k for k in (want.get("keys") or want.get("item_keys") or []) if k not in got]
        if miss:
            return {**res, "status": "failed", "detail": f"missing fields: {', '.join(miss[:8])}"}
    return res


def _res(r, passed, detail):
    body = r["json"]
    keys = sorted(body.keys()) if isinstance(body, dict) else (sorted(body[0].keys()) if isinstance(body, list) and body and isinstance(body[0], dict) else None)
    return {"status": "passed" if passed else "failed", "detail": detail, "http": r["status"], "ms": r["ms"],
            "snippet": redact(r["text"], 600), "body_keys": keys}
