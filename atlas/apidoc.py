"""API tests written from the technical documents.

The documents (technical guide, architecture, API reference) often name calls such as "GET /api/tenders" that the browser never made, so the site map does not know them.
Those calls are found in the text (always, by pattern) and, when the AI part is available, read in more depth (what a call is for, which fields it takes).
Then each call is tested: does it exist (a documented call that answers 404 is a finding), does it need a login, does it answer JSON, is it fast.
Calls that save data go to the API agent (missing field, wrong type, ...) as long as the document says which fields they take.
Nothing here ever sends DELETE, and read checks never change data.
"""
import re

import apiagent
from core import NO_LOGIN, NOT_TAKEN, Http, acts_when_opened, bare_path, norm_path, redact

EP_RX = re.compile(r"\b(GET|POST|PUT|PATCH)\s+`?(/[A-Za-z0-9_\-./{}:]*[A-Za-z0-9_}])`?")
SKIP_EXT = re.compile(r"\.(png|jpe?g|gif|svg|css|js|ico|pdf|md|html?)$", re.I)
PUBLIC = re.compile(r"health|status|ping|version|openapi|docs|login|signin|sign-in|register|signup|forgot|reset|callback|webhook|public", re.I)
SLOW_MS = 3000

apiagent.CAUSES.update({
    "d_missing": ("product bug", "The technical document names this call, but the site answers “not found”. Either the document is wrong or the call was removed.", "",
                  ["The document is out of date", "The route was renamed or removed", "The route is not deployed on this environment"], "Backend / Documentation", "Medium"),
    "d_nojson": ("product bug", "This API call should answer JSON but the reply is not valid JSON.", "",
                 ["An HTML error page is returned instead of JSON", "The server wrote extra text before or after the JSON"], "Backend", "Medium"),
})


def _key(method, path):
    return f"{method} {norm_path(path)}"


def extract(docs):
    """{key: endpoint} from the text of the documents. `:id` is treated as `{id}`."""
    found = {}
    for d in docs:
        text = d.get("text", "")
        for m in EP_RX.finditer(text):
            method, path = m.group(1), re.sub(r":([A-Za-z_]\w*)", r"{\1}", m.group(2).rstrip(".,;:)"))
            if len(path) < 3 or SKIP_EXT.search(path) or path.startswith("//"):
                continue
            k = _key(method, path)
            if k not in found:
                line = text[max(0, text.rfind("\n", 0, m.start()) + 1):text.find("\n", m.end())].strip()
                found[k] = {"method": method, "path": path, "key": k, "source": d.get("name", ""), "purpose": line[:140], "body": None}
    return found


AI_PROMPT = """From these technical documents list every HTTP API call of the product that they describe (not third-party services).
Return JSON: {{"endpoints": [{{"method": "GET|POST|PUT|PATCH", "path": "/api/...", "purpose": "one short line", "fields": [{{"name": "...", "type": "string|integer|number|boolean|array|object", "required": true}}]}}]}}
"fields" is only for calls that send a JSON body. Do not invent calls that the documents do not name. Skip DELETE.

DOCUMENTS:
{docs}"""


def enrich_with_ai(found, docs_text, brain):
    """Add what the AI could read in more depth. A failure changes nothing: the pattern results stay."""
    try:
        r = brain.ask_json(AI_PROMPT.format(docs=docs_text[:30000]), "You read technical documents and list the API calls they name. Be exact. Never invent.")
    except Exception:                                              # noqa: BLE001
        return found
    for e in (r or {}).get("endpoints", [])[:80]:
        m, p = str(e.get("method", "")).upper(), str(e.get("path", "")).strip()
        if m not in ("GET", "POST", "PUT", "PATCH") or not p.startswith("/"):
            continue
        k = _key(m, re.sub(r":([A-Za-z_]\w*)", r"{\1}", p))
        cur = found.setdefault(k, {"method": m, "path": re.sub(r":([A-Za-z_]\w*)", r"{\1}", p), "key": k, "source": "AI reading", "purpose": "", "body": None})
        cur["purpose"] = str(e.get("purpose") or cur["purpose"])[:140]
        fields = [{"name": str(f["name"])[:60], "type": f.get("type") if f.get("type") in ("string", "integer", "number", "boolean", "array", "object") else "string", "required": bool(f.get("required")),
                   "format": "", "enum": []} for f in (e.get("fields") or [])[:20] if isinstance(f, dict) and f.get("name")]
        if fields and m != "GET":
            cur["body"] = {"types": ["application/json"], "fields": fields}
    return found


def place(eps, known):
    """The documents write /products; the site may call it on https://api.shop.com or under /api/v2. The place is learned from the calls the browser really made: when a documented path is
    the end of a known address, or every known call lives on ONE other host, that place is used. Returns the calls with the right address and drops the ones already known."""
    from urllib.parse import urlparse
    paths = [k.split(" ", 1)[1] for k in known]
    hosts = {f"{urlparse(p).scheme}://{urlparse(p).netloc}" for p in paths if p.startswith("http")}
    home = next(iter(hosts)) if len(hosts) == 1 and not any(p.startswith("/") for p in paths) else ""
    out = {}
    for k, e in eps.items():
        method, path = k.split(" ", 1)
        if any(q.split(" ", 1)[0] == method and (q.split(" ", 1)[1] == path or (path.count("/") > 0 and len(path) > 3 and bare_path(q.split(" ", 1)[1]).endswith(path))) for q in known):
            continue
        if home:
            e = {**e, "path": home + e["path"], "key": f"{method} {home}{path}"}
        out[e["key"]] = e
    return out


def collect(docs, known_keys, brain=None):
    """The documented calls the site map does not know yet: ({key: endpoint}, how many were already known)."""
    found = extract(docs)
    if brain is not None and docs:
        found = enrich_with_ai(found, "\n\n".join(f"== {d.get('name')}\n{d.get('text', '')[:15000]}" for d in docs), brain)
    known = set(known_keys)
    new = place(found, known)
    return new, len(found) - len(new)


def as_write_endpoint(ep):
    return {**ep, "tab": "Documented API", "feature": (lambda p: p.strip("/").split("/")[1 if p.startswith("/api") and p.count("/") > 1 else 0])(norm_path(bare_path(ep["path"]))) or "api"}


def _row(n, check, ep, status, r=None, detail="", sym="", title="", steps=None):
    row = {"id": f"D-{n:03d}", "check": check, "endpoint": ep["key"], "tab": "Documented API", "feature": as_write_endpoint(ep)["feature"], "method": ep["method"], "path": ep["path"], "priority": "P1" if check in ("EXISTS", "AUTH") else "P2",
           "title": title, "status": status, "detail": detail, "steps": steps or [], "http": (r or {}).get("status"), "ms": (r or {}).get("ms"), "snippet": redact((r or {}).get("text", ""), 300)}
    if sym:
        row["symptom"] = sym
    return row


def run_reads(base, login_spec, email, password, eps, progress=lambda m: None, public_area=False):
    """Read checks for documented GET calls. Calls with {id} in the address are skipped: no real id is known."""
    anon, auth = Http(base), Http(base)
    ok, lres = auth.login(login_spec, email, password)
    out, n = [], 0
    for i, ep in enumerate(eps):
        def add(check, status, r=None, detail="", sym="", title="", steps=None):
            nonlocal n
            n += 1
            out.append(_row(n, check, ep, status, r, detail, sym, title, steps))
        if "{" in ep["path"]:
            add("EXISTS", "skipped", detail="needs a real id in the address, which nobody has seen", title=f"{ep['key']} exists")
            continue
        if acts_when_opened(ep["path"]):
            add("EXISTS", "skipped", detail="not called by itself: the address says it would end the session, hand out a file or change something", title=f"{ep['key']} exists")
            continue
        if not ok:
            add("EXISTS", "skipped", detail=f"could not sign in (HTTP {lres['status']})", title=f"{ep['key']} exists")
            continue
        progress(f"{i + 1}/{len(eps)} {ep['key']}")
        r = auth.call("GET", ep["path"])
        steps = ["Sign in.", f"Send GET {ep['path']}.", "Look at the status code and the reply."]
        if r.get("moved"):
            add("EXISTS", "skipped", r, NOT_TAKEN, title=f"{ep['key']} exists")
            continue
        if r["status"] == 0:
            add("EXISTS", "failed", r, f"no answer: {redact(r['text'], 100)}", "w_crash", f"{ep['key']} answers", steps)
            continue
        if r["status"] in (404, 405):
            add("EXISTS", "failed", r, f"HTTP {r['status']}: the document names this call ({ep['source']}) but the site does not have it", "d_missing", f"Documented call {ep['key']} exists", steps)
            continue
        if r["status"] >= 500:
            add("EXISTS", "failed", r, f"HTTP {r['status']}: server error ({redact(r['text'], 100)})", "w_valid_5xx", f"{ep['key']} answers without a server error", steps)
            continue
        if r["status"] in (401, 403):
            add("EXISTS", "skipped", r, f"HTTP {r['status']}: this account is not allowed to call it", title=f"{ep['key']} exists")
            continue
        if not 200 <= r["status"] < 300:
            add("EXISTS", "skipped", r, f"HTTP {r['status']}: it probably needs query values nobody has seen", title=f"{ep['key']} exists")
            continue
        add("EXISTS", "passed", r, f"HTTP {r['status']} in {r['ms']} ms", title=f"{ep['key']} exists")
        if r["json"] is None and "/api" in ep["path"] and "json" in (r["ctype"] or "").lower():
            add("JSON", "failed", r, "the reply says it is JSON but is not valid JSON", "d_nojson", f"{ep['key']} answers valid JSON", steps)
        if r["ms"] > SLOW_MS:
            add("FAST", "failed", r, f"took {r['ms']} ms", "w_slow", f"{ep['key']} is fast", steps)
        if not PUBLIC.search(ep["path"]) and email != NO_LOGIN:
            a = anon.call("GET", ep["path"])
            steps2 = ["Do not sign in.", f"Send GET {ep['path']}.", "The call should be refused (401/403)."]
            if 200 <= a["status"] < 300 and public_area:
                add("AUTH", "skipped", a, f"HTTP {a['status']} without a login. This site has pages for visitors, so it may be meant to be public: look at the reply and decide", title=f"{ep['key']} needs a login")
            elif 200 <= a["status"] < 300 and (a["json"] is None) and r["json"] is not None:
                add("AUTH", "passed", a, "a visitor gets a page, not the data", title=f"{ep['key']} needs a login")
            elif 200 <= a["status"] < 300:
                add("AUTH", "failed", a, f"HTTP {a['status']}: answered without a login", "w_noauth", f"{ep['key']} needs a login", steps2)
            else:
                add("AUTH", "passed", a, f"HTTP {a['status']} without a login", title=f"{ep['key']} needs a login")
    return out
