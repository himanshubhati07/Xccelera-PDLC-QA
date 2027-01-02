"""API testing agent for calls that CHANGE data (POST / PUT / PATCH with a JSON body).

For every such call it sends a valid request and then the ways a careless user, a broken client or an attacker would get it wrong:
a missing required field, a wrong type, an empty body, a very long text, a script/SQL string, and no login at all.
A good API answers every one of those with a polite 4xx. A 5xx (crash), a silent 2xx (accepted rubbish) or an answer without a login is a finding.

Safety (the caller must also hold the tester's "yes, create test records"):
 - DELETE is never sent. PUT/PATCH on a path that needs an id are skipped.
 - Only JSON bodies are sent (uploads are the browser scenarios' job).
 - Every text value is marked ATLAS-TEST so the records can be found and cleaned up.
"""
import re
import time

from core import NO_LOGIN, NOT_TAKEN, Http, full_url, keep_ids, redact

LONG = "A" * 300
SCRIPT = "<script>alert(1)</script>' OR 1=1 --"
SLOW_MS = 3000

# (class, tester wording, (unused), likely causes, owner, severity)
CAUSES = {
    "w_missing_ok": ("product bug", "The API accepted a request with a required field missing, so rubbish can be saved.",
                     "",
                     ["The server does not check that required fields are present", "Validation exists only in the browser form, not on the server"], "Backend", "High"),
    "w_type_ok": ("product bug", "The API accepted a value of the wrong type (for example text where a number is expected).",
                  "",
                  ["The server does not check field types", "The value is stored without conversion"], "Backend", "Medium"),
    "w_empty_ok": ("product bug", "The API accepted an empty request and created something from nothing.",
                   "",
                   ["No validation of the request body", "Defaults are filled in silently"], "Backend", "High"),
    "w_crash": ("product bug", "The server crashed (HTTP 5xx) on input it should have refused politely with a 4xx message.",
                "",
                ["An unhandled exception on unexpected input", "A missing null/length/type check before the value is used"], "Backend", "High"),
    "w_noauth": ("product bug", "The API did the work without anybody being signed in. That is a security problem.",
                 "",
                 ["The login check is missing on this route", "The route was meant to be internal but is public"], "Backend / Security", "Critical"),
    "w_reflect": ("product bug", "The API sent a script back exactly as typed. That can run in another user's browser (XSS).",
                  "",
                  ["User text is returned without escaping", "No output encoding on this field"], "Backend / Security", "High"),
    "w_valid_5xx": ("product bug", "A correct request was answered with a server error.",
                    "",
                    ["The create/update code path throws an exception", "A dependency (database, service) is failing"], "Backend", "High"),
    "w_idea_ok": ("product bug", "The API accepted a request it should have refused (a test Atlas thought of for this product).",
                  "",
                  ["The server does not check this input", "The check exists only in the browser, not on the server"], "Backend", "High"),
    "w_slow": ("flaky", "The call is very slow.", "", ["A slow query or a slow dependency", "A cold start"], "Backend", "Low"),
}

NAMED = [(re.compile(r"e-?mail", re.I), "atlas.test@example.com"), (re.compile(r"phone|mobile", re.I), "9999999999"),
         (re.compile(r"url|link|website", re.I), "https://example.com/atlas-test"), (re.compile(r"date", re.I), "2030-01-15"),
         (re.compile(r"pass(word)?$", re.I), "Atlas-Test-1!"), (re.compile(r"name|title|subject", re.I), "ATLAS-TEST sample")]


def sample(field, i=1):
    """A harmless valid value for one field."""
    if field.get("enum"):
        return field["enum"][0]
    t, fmt, name = field.get("type", "string"), field.get("format", ""), field.get("name", "")
    if t in ("integer", "number"):
        return 1 if t == "integer" else 1.5
    if t == "boolean":
        return False
    if t == "array":
        return []
    if t == "object":
        return {}
    if fmt == "date-time":
        return "2030-01-15T10:00:00Z"
    if fmt == "date":
        return "2030-01-15"
    if fmt == "email":
        return "atlas.test@example.com"
    for rx, val in NAMED:
        if rx.search(name):
            return val
    return f"ATLAS-TEST {name or 'value'} {i}"


def valid_body(fields):
    """Required fields always; optional ones too, so the call looks like a real one."""
    return {f["name"]: sample(f) for f in fields}


def testable(ep):
    """Why this endpoint cannot be tested, or '' when it can."""
    if ep["method"] not in ("POST", "PUT", "PATCH"):
        return "not a create/update call"
    if "{" in ep["path"]:
        return "needs an existing record id in the address"
    body = ep.get("body") or {}
    if not any("json" in t for t in body.get("types", [])):
        return "does not take a JSON body (uploads are covered by the browser scenarios)"
    if not body.get("fields"):
        return "the fields it accepts are not known"
    return ""


def _wrong_type(f):
    return "not-a-number" if f.get("type") in ("integer", "number") else (12345 if f.get("type") == "string" else {"x": 1})


def plan(ep):
    """The cases for one endpoint. Each case: check, title, expected, body, auth (bool), expect ('ok'|'refuse'|'safe')."""
    fields = ep["body"]["fields"]
    good = valid_body(fields)
    req = [f for f in fields if f.get("required")]
    texts = [f for f in fields if f.get("type") == "string" and not f.get("enum") and f.get("format") not in ("date", "date-time", "email", "binary")]
    out = [{"check": "VALID", "title": "A correct request is accepted", "expected": "2xx and a sensible reply", "body": good, "auth": True, "expect": "ok",
            "steps": ["Sign in.", f"Send {ep['method']} {ep['path']} with every field filled in correctly.", "The call should succeed."]}]
    for f in req[:6]:
        b = {k: v for k, v in good.items() if k != f["name"]}
        out.append({"check": f"MISSING:{f['name']}", "title": f"Required field '{f['name']}' left out is refused", "expected": "4xx with a message, nothing saved",
                    "body": b, "auth": True, "expect": "refuse", "symptom": "w_missing_ok",
                    "steps": ["Sign in.", f"Send {ep['method']} {ep['path']} without '{f['name']}'.", "The call should be refused with a clear 4xx message."]})
    typed = next((f for f in fields if f.get("type") in ("integer", "number", "string", "boolean") and not f.get("enum") and f.get("format") not in ("date", "date-time", "email")), None)
    if typed:
        out.append({"check": "TYPE", "title": f"Wrong kind of value in '{typed['name']}' is refused", "expected": "4xx with a message",
                    "body": {**good, typed["name"]: _wrong_type(typed)}, "auth": True, "expect": "refuse", "symptom": "w_type_ok",
                    "steps": ["Sign in.", f"Send {ep['method']} {ep['path']} with a wrong kind of value in '{typed['name']}'.", "The call should be refused."]})
    if req:
        out.append({"check": "EMPTY", "title": "An empty request is refused", "expected": "4xx with a message", "body": {}, "auth": True, "expect": "refuse", "symptom": "w_empty_ok",
                    "steps": ["Sign in.", f"Send {ep['method']} {ep['path']} with nothing in it.", "The call should be refused."]})
    if texts:
        t = texts[0]
        out.append({"check": "LONG", "title": f"A very long text in '{t['name']}' does not crash the server", "expected": "2xx or a polite 4xx, never 5xx",
                    "body": {**good, t["name"]: LONG}, "auth": True, "expect": "safe",
                    "steps": ["Sign in.", f"Send {ep['method']} {ep['path']} with 300 letters in '{t['name']}'.", "No crash."]})
        out.append({"check": "INJECT", "title": f"A script or SQL string in '{t['name']}' is handled safely", "expected": "no crash and the text is not sent back as a live script",
                    "body": {**good, t["name"]: SCRIPT}, "auth": True, "expect": "safe", "reflect": True,
                    "steps": ["Sign in.", f"Send {ep['method']} {ep['path']} with a script and an SQL trick in '{t['name']}'.", "No crash, nothing reflected as a live script."]})
    out.append({"check": "NOAUTH", "title": "Without signing in, the call is refused", "expected": "401 or 403", "body": good, "auth": False, "expect": "noauth", "symptom": "w_noauth",
                "steps": ["Do not sign in.", f"Send {ep['method']} {ep['path']} with a correct body.", "The call should be refused (401/403)."]})
    return out


FOR_VISITORS = re.compile(r"register|sign-?up|login|log-in|sign-?in|contact|subscribe|newsletter|forgot|reset|feedback|cart|basket|search|webhook|callback|consent", re.I)


def _judge(case, r):
    """(status, detail, symptom). Never a failure for something the tester must supply (real data)."""
    h, how = r["status"], case["expect"]
    if h == 0:
        return "failed", f"no answer: {redact(r['text'], 120)}", "w_crash"
    if how == "noauth":
        if h in (401, 403):
            return "passed", f"refused with HTTP {h}", ""
        if h < 300 and (case.get("open_site") or FOR_VISITORS.search(case.get("path", ""))):
            return "skipped", f"HTTP {h} without a login. Visitors may be meant to use this (a contact form, a sign-up, a basket): look at it and decide", ""
        return ("failed", f"HTTP {h}: the work was done without a login", "w_noauth") if h < 300 else ("passed", f"HTTP {h}", "")
    if h >= 500:
        return "failed", f"HTTP {h}: server error ({redact(r['text'], 100)})", "w_valid_5xx" if how == "ok" else "w_crash"
    if how == "ok":
        if 200 <= h < 300:
            return ("failed", f"HTTP {h} but took {r['ms']} ms", "w_slow") if r["ms"] > SLOW_MS else ("passed", f"HTTP {h} in {r['ms']} ms", "")
        return "skipped", f"HTTP {h}: the site wants real values here ({redact(r['text'], 100)}). Give real test data to cover this.", ""
    if how == "refuse":
        if 400 <= h < 500:
            return "passed", f"refused with HTTP {h}", ""
        return "failed", f"HTTP {h}: accepted although it should have been refused", case["symptom"]
    if how == "safe":
        if case.get("reflect") and SCRIPT.split("'")[0] in (r.get("text") or ""):
            return "failed", "the script text came back exactly as typed", "w_reflect"
        return "passed", f"HTTP {h}, no crash", ""
    return "passed", f"HTTP {h}", ""


def card(res, base=""):
    """The same card shape the other findings use, so bugs, reports and the developer copy work unchanged."""
    klass, en, hi, causes, owner, sev = CAUSES[res["symptom"]]
    where = {"tab": res.get("tab", ""), "feature": res.get("feature", ""), "endpoint": res.get("endpoint", "")}
    dev = {"http": res.get("http"), "ms": res.get("ms"), "path": res.get("path"), "detail": res.get("detail"), "method": res.get("method"),
           "response": redact(res.get("snippet", ""), 600), "body": res.get("body_sent", "")}
    copy = "\n".join([f"[{res.get('priority', 'P1')}] {res.get('title')}", f"Class: {klass}   Owner: {owner}   Severity: {sev}",
                      f"Where: tab '{where['tab']}' > feature '{where['feature']}' > {where['endpoint']}", f"What: {en}  ({res.get('detail', '')})",
                      f"Request: {res.get('method')} {full_url(base, res.get('path'))}   Body: {dev['body']}   Status: {dev['http']}   Time: {dev['ms']} ms",
                      f"Response (trimmed): {dev['response'][:300]}", "Likely causes: " + "; ".join(causes[:2]),
                      "Steps: " + "  ".join(f"{i}) {s}" for i, s in enumerate(res.get("steps", []), 1))])
    return {"key": res["symptom"], "class": klass, "tester": en, "causes": causes, "owner": owner, "severity": sev, "where": where, "developer": dev, "copy": copy}


def make_cases(endpoints, keep=None):
    """All cases for the endpoints (dicts from the atlas, with tab/feature/key/body). Untestable ones become one skipped row each."""
    out, n = [], 0
    for ep in endpoints:
        why = testable(ep)
        if why:
            if ep["method"] in ("POST", "PUT", "PATCH"):
                n += 1
                out.append({"id": f"W-{n:03d}", "endpoint": ep["key"], "tab": ep["tab"], "feature": ep["feature"], "check": "SKIP", "title": f"{ep['key']}", "skip": why,
                            "method": ep["method"], "path": ep["path"], "priority": "P2"})
            continue
        for c in plan(ep):
            n += 1
            out.append({**c, "id": f"W-{n:03d}", "endpoint": ep["key"], "tab": ep["tab"], "feature": ep["feature"], "method": ep["method"], "path": ep["path"],
                        "priority": "P0" if c["check"] == "NOAUTH" else "P1", "skip": ""})
    return keep_ids(out, keep, "write")


def run(base, login_spec, email, password, cases, progress=lambda m: None, record=None):
    """Send the cases. `record(endpoint, body, response)` is told about every record that was really created (for clean-up)."""
    anon, auth = Http(base), Http(base)
    ok, lres = auth.login(login_spec, email, password)
    if email == NO_LOGIN:
        cases = [c for c in cases if c["check"] != "NOAUTH"]
    res = []
    for i, c in enumerate(cases):
        base_row = {k: c[k] for k in ("id", "endpoint", "tab", "feature", "check", "title", "method", "path", "priority", "steps") if k in c}
        if c.get("skip"):
            res.append({**base_row, "status": "skipped", "reason": c["skip"]})
            continue
        if not ok:
            res.append({**base_row, "status": "skipped", "reason": f"could not sign in (HTTP {lres['status']})"})
            continue
        progress(f"{i + 1}/{len(cases)} {c['id']} {c['check']}")
        h = (auth if c["auth"] else anon)
        r = h.call(c["method"], c["path"], c["body"])
        status, detail, sym = ("skipped", NOT_TAKEN, "") if r.get("moved") else _judge(c, r)
        row = {**base_row, "status": status, "http": r["status"], "ms": r["ms"], "detail": detail, "snippet": r["text"][:600], "body_sent": str(c["body"])[:300]}
        if status == "skipped":
            row["reason"] = detail
        if sym:
            row["symptom"] = sym
        res.append(row)
        if record and c["check"] == "VALID" and 200 <= r["status"] < 300:
            record(c["endpoint"], c["body"], r["json"])
        if hasattr(progress, "emit"):
            progress.emit({"kind": "test", "id": c["id"], "check": c["check"], "endpoint": c["endpoint"], "status": status, "ms": r["ms"], "http": r["status"],
                           "detail": detail, "i": i + 1, "of": len(cases)})
        time.sleep(0.05)
    return res
