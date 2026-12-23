"""Step 1 - DISCOVER. Find every API a site uses, in two ways that are merged:

  A. OpenAPI file (if the site publishes one): the full list of operations with tags and parameters.
  B. Browser capture: sign in through the real login form, open every page reachable from the menu (navigation only,
     nothing is clicked), and record each API call the page makes. This also tells us WHICH TAB calls which API and
     captures the login call so the test runner can sign in without a browser.
"""
import json
import re
from urllib.parse import urlparse

from core import Http, host_of, norm_path, redact

OPENAPI_PATHS = ["/api/v1/openapi.json", "/openapi.json", "/api/openapi.json", "/swagger.json", "/api/swagger.json", "/v1/openapi.json"]
SKIP_LINK = re.compile(r"log.?out|sign.?out|delete|remove|/download|\.(pdf|png|jpe?g|zip|xlsx?|csv|docx?)$", re.I)
METHODS = ("get", "post", "put", "patch", "delete")


# ------------------------------------------------------------------ A. OpenAPI
def find_openapi(base):
    """(url, spec) of the first OpenAPI document found, else (None, None). A SPA that answers HTML for every path is rejected."""
    h = Http(base, timeout=20)
    for p in OPENAPI_PATHS:
        r = h.call("GET", p)
        if r["status"] == 200 and isinstance(r["json"], dict) and isinstance(r["json"].get("paths"), dict):
            return base.rstrip("/") + p, r["json"]
    return None, None


def _resolve(node, spec, depth=0):
    """Follow a $ref (#/components/...) so a request body schema can be read."""
    while isinstance(node, dict) and "$ref" in node and depth < 6:
        cur = spec
        for part in node["$ref"].lstrip("#/").split("/"):
            cur = cur.get(part, {}) if isinstance(cur, dict) else {}
        node, depth = cur, depth + 1
    return node


def _body_of(op, spec):
    """{'types': [content types], 'fields': [{'name','type','format','required'}]} for an operation's request body, or None."""
    rb = _resolve(op.get("requestBody"), spec) if op.get("requestBody") else None
    if not isinstance(rb, dict):
        return None
    types, fields = [], []
    for ct, media in (rb.get("content") or {}).items():
        types.append(ct)
        sch = _resolve((media or {}).get("schema"), spec)
        if isinstance(sch, dict) and not fields:
            req = set(sch.get("required") or [])
            for name, prop in (sch.get("properties") or {}).items():
                prop = _resolve(prop, spec) or {}
                if prop.get("type") == "array":
                    prop = {**prop, **(_resolve(prop.get("items"), spec) or {}), "type": "array"}
                fields.append({"name": name, "type": prop.get("type", "string"), "format": prop.get("format", ""), "required": name in req,
                               "enum": (prop.get("enum") or [])[:8], "title": prop.get("title", "")})
    return {"types": types, "fields": fields}


def from_openapi(spec):
    out = []
    for path, ops in spec.get("paths", {}).items():
        shared = ops.get("parameters", []) if isinstance(ops, dict) else []
        for m, op in (ops.items() if isinstance(ops, dict) else []):
            if m not in METHODS or not isinstance(op, dict):
                continue
            params = [{"name": p.get("name"), "in": p.get("in"), "required": bool(p.get("required"))}
                      for p in shared + op.get("parameters", []) if isinstance(p, dict)]
            out.append({"method": m.upper(), "path": norm_path(path), "raw_path": path, "tag": (op.get("tags") or ["(untagged)"])[0],
                        "summary": op.get("summary") or op.get("operationId") or "", "params": params,
                        "has_body": "requestBody" in op, "body": _body_of(op, spec), "sources": ["openapi"], "screens": [], "sample_path": None, "shape": None})
    return out


# ------------------------------------------------------------------ B. Browser capture
def _shape(body):
    if isinstance(body, dict):
        return {"type": "object", "keys": sorted(body.keys())[:40]}
    if isinstance(body, list):
        first = body[0] if body and isinstance(body[0], dict) else {}
        return {"type": "list", "item_keys": sorted(first.keys())[:40], "len": len(body)}
    return None


MFA_BY_HOST = {}            # host -> function(label) -> the 6-digit code the tester gives (set by the studio while a job of that project runs)
OTP_JS = """() => {
  const vis = el => { const r = el.getBoundingClientRect(), s = getComputedStyle(el); return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
  const ins = [...document.querySelectorAll('input')].filter(i => vis(i) && !['password','hidden','checkbox','radio','submit','button','file'].includes(i.type));
  const lab = i => ((i.closest('label') || {}).innerText || i.getAttribute('aria-label') || i.placeholder || i.name || i.id || '').split('\\n')[0].trim();
  const singles = ins.filter(i => i.maxLength === 1);
  const one = ins.find(i => i.autocomplete === 'one-time-code' || /otp|one.?time|verif|authenticator|2fa|mfa|6.?digit|security code|\\bcode\\b|\\btoken\\b/i.test(lab(i) + ' ' + i.name + ' ' + i.id));
  const text = document.body.innerText || '';
  const wants = /authenticator|verification code|6.?digit|one.?time|two.?step|2.?step|two.?factor|mfa/i.test(text);
  if (singles.length >= 4) return {kind: 'boxes', label: 'the 6-digit code', n: singles.length};
  if (one || (wants && ins.length === 1)) { const i = one || ins[0]; return {kind: 'one', label: lab(i) || 'the 6-digit code'}; }
  return null;
}"""


def fill_code_step(page, code):
    info = page.evaluate(OTP_JS)
    if not info:
        return False
    if info["kind"] == "boxes":
        page.locator("input[maxlength='1']:visible").first.click()
        page.keyboard.type(code, delay=60)
    else:
        box = page.locator('input[autocomplete="one-time-code"]:visible, input:not([type=password]):not([type=hidden]):not([type=checkbox]):visible').first
        box.fill(code)
        box.press("Enter")
    return True


def code_step(page, base):
    """Signed in with the password but the site wants a second step (a code from an authenticator app)? Ask the tester for the code and type it.
    Returns True when there was no code step or it was accepted, False when a code was needed and not given or not accepted."""
    tried = set()
    for attempt in range(3):
        try:
            info = page.evaluate(OTP_JS)
        except Exception:
            info = None
        if not info:
            return True
        ask = MFA_BY_HOST.get(host_of(base))
        code = ask(info["label"], attempt) if ask else None
        if not code or str(code) in tried:                                  # never send the same wrong code twice: the site may lock the account
            return False
        tried.add(str(code))
        fill_code_step(page, re.sub(r"\D", "", str(code)) or str(code))
        try:
            page.wait_for_load_state("networkidle", timeout=20000)
        except Exception:
            pass
        page.wait_for_timeout(1200)
    return not page.evaluate(OTP_JS)


def ui_login(page, base, email, password):
    """Fill the login form. Tries the usual login addresses first and skips a sign-up form (it has 2 password boxes).
    Returns True when no password box is left on a non-login page."""
    def login_form():
        n = page.locator('input[type="password"]:visible').count()
        return n == 1 and "signup" not in page.url.lower() and "register" not in page.url.lower()
    found = False
    for p in ("/login", "/signin", "/sign-in", "/auth/login", ""):
        page.goto(base + p, wait_until="domcontentloaded")
        page.wait_for_timeout(900)
        if login_form():
            found = True
            break
    if not found:
        return False
    pw = page.locator('input[type="password"]:visible').first
    em = page.locator('input[type="email"]:visible, input[name*="mail" i]:visible, input[name*="user" i]:visible, input[type="text"]:visible').first
    em.fill(email)
    pw.fill(password)
    pw.press("Enter")
    try:
        page.wait_for_load_state("networkidle", timeout=20000)
    except Exception:
        pass
    page.wait_for_timeout(900)
    if not code_step(page, base):
        return False
    return not is_login_page(page) and page.locator('input[type="password"]:visible').count() == 0


def _links(page, origin):
    """(nav_links, content_links) as [(path, label)]. Menu links keep their text; a content link (a row, a card) is labelled by its path pattern."""
    raw = page.evaluate("Array.from(document.querySelectorAll('a[href]')).map(a=>({h:a.getAttribute('href'),t:(a.innerText||'').trim().split('\\n')[0].slice(0,40),n:!!a.closest('nav,aside,[role=navigation]')}))")
    seen, nav, other = set(), [], []
    for l in raw:
        href = (l["h"] or "").split("#")[0]
        if not href or href.startswith(("mailto:", "tel:", "javascript:")) or SKIP_LINK.search(href):
            continue
        u = urlparse(href)
        if u.netloc and u.netloc.lower() != origin:
            continue
        path = u.path or "/"
        key = norm_path(path)
        if key in seen or key.startswith("/api/"):
            continue
        seen.add(key)
        (nav if l["n"] and l["t"] else other).append((path, l["t"] if l["n"] and l["t"] else pattern_label(path)))
    return nav, other


def pattern_label(path):
    """Label of a content link by its pattern: /playbooks/bugfix -> 'Playbooks › detail' (the last part is a record name, not a page)."""
    segs = [s for s in norm_path(path).split("/") if s]
    head = [s.replace("-", " ").replace("_", " ").title() for s in segs[:-1]]
    return " › ".join(head + ["detail"]) if len(segs) > 1 else (segs[0].title() if segs else "Home")


def parent_of(path):
    return "/".join(norm_path(path).split("/")[:-1])


def is_login_page(page):
    """Bounced to the login page? Judge by the address, not by a password box: Account and API-key pages have password boxes too."""
    p = urlparse(page.url).path.lower()
    return any(w in p for w in ("/login", "/signin", "/sign-in", "/auth"))


SURFACE_JS = """() => {
  const vis = el => { const r = el.getBoundingClientRect(), s = getComputedStyle(el); return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
  const clean = t => (t || '').trim().replace(/\\s+/g, ' ');
  const labelFor = el => {
    let t = el.getAttribute('aria-label') || '';
    if (!t && el.id) { const l = document.querySelector('label[for="' + CSS.escape(el.id) + '"]'); if (l) t = l.innerText; }
    if (!t) { const l = el.closest('label'); if (l) t = l.innerText; }
    for (let p = el.parentElement, i = 0; !t && p && i < 3; p = p.parentElement, i++) { const x = clean((p.innerText || '').split('\\n')[0]); if (x && x.length <= 80) t = x; }
    return clean(t || el.name || el.placeholder || '').slice(0, 80);
  };
  const files = [...document.querySelectorAll('input[type=file]')].map(e => ({accept: e.accept || '', multiple: e.multiple, label: labelFor(e), name: e.name || e.id || ''}));
  const boxes = [...document.querySelectorAll('textarea,[contenteditable=""],[contenteditable="true"],[role=textbox],input[type=text],input[type=number],input[type=url],input[type=email],input[type=tel],input[type=search],input[type=date],input:not([type]),select')].filter(vis).map(e => ({
    tag: e.tagName.toLowerCase(), type: e.type || '', placeholder: clean(e.placeholder || e.getAttribute('aria-label') || e.getAttribute('data-placeholder') || '').slice(0, 80),
    name: e.name || e.id || '', label: labelFor(e), inForm: !!e.closest('form'), inDialog: !!e.closest('[role=dialog],dialog,.modal'), rows: e.rows || 0, required: !!e.required || e.getAttribute('aria-required') === 'true',
    readonly: !!e.readOnly || !!e.disabled, maxlength: e.maxLength > 0 ? e.maxLength : 0, pattern: e.pattern || '', min: e.min || '', max: e.max || '', options: e.tagName === 'SELECT' ? [...e.options].slice(0, 8).map(o => clean(o.text)) : []}));
  const btns = [...document.querySelectorAll('button,[role=button],input[type=submit]')].filter(vis).map(b => ({
    text: clean(b.innerText || b.value || b.getAttribute('aria-label') || b.title).slice(0, 60), disabled: !!b.disabled || b.getAttribute('aria-disabled') === 'true',
    inNav: !!b.closest('nav,aside,header,[role=navigation]'), inDialog: !!b.closest('[role=dialog],dialog,.modal')}));
  const chips = [...document.querySelectorAll('button,[role=button],a')].filter(b => vis(b) && !b.closest('nav,aside,header,[role=navigation]')).map(b => clean(b.innerText))
    .filter(t => t.length >= 25 && t.length <= 220 && t.split(' ').length >= 5).slice(0, 8);
  const checks = [...document.querySelectorAll('input[type=checkbox],input[type=radio],[role=checkbox],[role=radio],[role=switch]')].map(e => ({kind: e.type || e.getAttribute('role'), label: labelFor(e), inDialog: !!e.closest('[role=dialog],dialog,.modal')})).filter(c => c.label);
  return {files, boxes, btns, chips, checks};
}"""
LAUNCH = re.compile(r"^\+?\s*(new|add|create|upload|import|attach|start)\b", re.I)
NO_LAUNCH = re.compile(r"chat|conversation|message|delete|remove|log.?out|sign.?out|invite|member|user", re.I)


STEPPER_JS = """() => {
  const lists = [...document.querySelectorAll('ol,ul')].filter(o => o.children.length >= 4 && o.children.length <= 12 && [...o.children].every(li => li.querySelector('button')) && [...o.children].filter(li => (li.innerText || '').trim().split('\\n').filter(Boolean).length >= 2).length >= o.children.length - 1);
  const numbered = o => [...o.children].every(li => /^\\s*\\d+\\s*[.)]/.test((li.querySelector('button').getAttribute('aria-label') || li.querySelector('button').innerText || '')));
  const ol = lists.find(o => numbered(o) || o.querySelector('[aria-current="step"]')) || null;
  if (!ol) return null;
  ol.setAttribute('data-atlas-stepper', '1');
  return [...ol.children].map((li, i) => {
    const parts = (li.innerText || '').trim().split('\\n').map(x => x.trim()).filter(Boolean);
    const svg = [...li.querySelectorAll('svg')].map(s => s.getAttribute('class') || '').join(' ');
    return {i, name: (parts[0] || '').slice(0, 40), state: (parts[1] || '').slice(0, 30), summary: parts.slice(2).join(' | ').slice(0, 220), check: /check/.test(svg), current: !!li.querySelector('[aria-current]')};
  });
}"""
DONE = re.compile(r"done|approved|complete|signed|passed|ready", re.I)
ATTENTION = re.compile(r"no price|unpriced|missing|unknown|deviat|fail|error|overdue|not met|rejected|blocked|\$0\b", re.I)
STAGE_ACTION = re.compile(r"^(continue to|analy[sz]e( again)?|read (again|every)|design again|proceed( again)?|re-?run|generate|extract|check|compare|start|sign off|approve)\b", re.I)


def stepper_info(page, strict=True):
    """A row of numbered stages (Inputs > CAD extraction > ... > Quotation) with a state and a one-line result each, or None.
    strict=False also accepts a brand-new record whose strip has no stage done or current yet (4 or more stages are enough)."""
    try:
        steps = page.evaluate(STEPPER_JS)
    except Exception:
        return None
    if not steps or (strict and sum(1 for s_ in steps if s_["check"] or s_["current"]) == 0) or (not strict and len(steps) < 4):
        return None
    for s_ in steps:
        s_["done"] = bool(s_["check"] or DONE.search(s_["state"]))
    return steps


def stage_walk(page, steps, snap):
    """Click each stage in the stepper (this only changes what is shown) and read what that stage offers: files, agent buttons, fields."""
    out = []
    for i, st in enumerate(steps):
        rec = {"i": i, "name": st["name"], "state": st["state"], "done": st["done"], "summary": st["summary"], "files": [], "actions": [], "boxes": [], "attention": []}
        try:
            page.locator(f"[data-atlas-stepper] > li:nth-child({i + 1}) button").first.click(timeout=4000)
            page.wait_for_timeout(1100)
            sf = inspect_surfaces(page)
            rec["files"] = sf["files"]
            rec["actions"] = [b["text"] for b in sf["btns"] if not b["inNav"] and STAGE_ACTION.search(b["text"]) and len(b["text"]) <= 50]
            rec["boxes"] = [{"label": b["label"], "tag": b["tag"], "placeholder": b["placeholder"]} for b in sf["boxes"] if b["tag"] != "select"][:4]
            rec["texts"] = [b["text"] for b in sf["btns"] if not b["inNav"] and len(b["text"]) > 12 and re.search(r"\d", b["text"])][:6]
            rec["attention"] = [t for t in [st["summary"]] + rec["texts"] if ATTENTION.search(t)][:4]
            snap(f"Stage {i + 1}: {st['name']}")
        except Exception as exc:                                                       # noqa: BLE001
            rec["error"] = redact(str(exc).split(chr(10))[0], 90)
        out.append(rec)
    return out


def tab_walk(page, path, base, snap, limit=8):
    """Click each tab of a page (this only switches what is shown) and note what that tab offers. Read-only: never types, never submits."""
    out = []
    try:
        names = [x.strip() for x in page.locator("[role=tab]:visible").all_inner_texts() if x.strip()]
    except Exception:
        return out
    names = [n for i, n in enumerate(names) if n not in names[:i] and len(n) <= 40][:limit]
    for n in names:
        try:
            before = inspect_surfaces(page)
            page.get_by_role("tab", name=n, exact=True).first.click(timeout=3000)
            page.wait_for_timeout(700)
            if urlparse(page.url).path.rstrip("/") != path.rstrip("/"):
                page.goto(base + path, wait_until="domcontentloaded")
                page.wait_for_timeout(500)
                continue
            after = inspect_surfaces(page)
            seen = {json.dumps(x, sort_keys=True) for x in before["btns"] + before["boxes"] + before["files"]}
            fresh = lambda k: [x for x in after[k] if json.dumps(x, sort_keys=True) not in seen]                    # noqa: E731
            out.append({"name": n, "buttons": [b["text"] for b in fresh("btns") if b["text"] and not b["inNav"]][:10],
                        "fields": [b.get("label") or b.get("placeholder") for b in fresh("boxes")][:8], "files": [f.get("label") or "file" for f in fresh("files")][:4]})
        except Exception:
            continue
    if out:
        snap(f"Looked at {len(out)} tabs")
    return out


def page_words(page, limit=60):
    """The real words a person reads on this page (headings first, then every short line): the ground truth that checks are written against."""
    try:
        heads = page.evaluate("() => [...document.querySelectorAll('h1,h2,h3,[role=heading],th,legend,label')].map(e => (e.innerText || '').trim().replace(/\\s+/g, ' ')).filter(t => t.length > 1 && t.length < 90)")
        body = page.inner_text("body")[:9000]
    except Exception:
        return []
    out, seen = [], set()
    for t in heads + [ln.strip() for ln in body.splitlines()]:
        if 2 < len(t) < 90 and t.lower() not in seen:
            seen.add(t.lower())
            out.append(t)
    return out[:limit]


def inspect_surfaces(page):
    """What a person could type or upload on this page. Reads the page only - nothing is clicked or typed."""
    try:
        return page.evaluate(SURFACE_JS)
    except Exception:
        return {"files": [], "boxes": [], "btns": [], "chips": [], "checks": []}


def deep_inspect(page, path, base, snap, limit=6):
    """OPTIONAL. Click buttons that open a form or dialog ('New tender', 'Upload') and read what is inside. Never submits anything.
    A rare site creates an empty draft when 'New...' is clicked, so this is off unless the tester switches it on."""
    out, before = [], inspect_surfaces(page)
    names = []
    for b in before["btns"]:
        if LAUNCH.search(b["text"]) and not NO_LAUNCH.search(b["text"]) and not b["inNav"] and not b["disabled"] and b["text"] not in names:
            names.append(b["text"])
    for name in names[:limit]:
        try:
            page.get_by_role("button", name=name, exact=True).first.click(timeout=4000)
            page.wait_for_timeout(900)
            after = inspect_surfaces(page)
            key = lambda it: json.dumps(it, sort_keys=True)                                            # noqa: E731
            seen = {key(x) for x in before["files"] + before["boxes"] + before["btns"] + before.get("checks", [])}
            new = {k: [x for x in after.get(k, []) if key(x) not in seen] for k in ("files", "boxes", "btns", "checks")}
            if new["files"] or new["boxes"] or new["checks"]:
                out.append({"via": name, **new})
                snap(f"Looked inside '{name}'")
            page.keyboard.press("Escape")
            page.wait_for_timeout(400)
            if urlparse(page.url).path.rstrip("/") != path.rstrip("/"):                                  # it navigated: go back
                page.goto(base + path, wait_until="domcontentloaded")
                page.wait_for_timeout(600)
        except Exception:
            continue
    return out


def browse(base, email, password, max_pages=30, progress=lambda m: None, headless=True, deep=False):
    """Sign in and open pages. Returns {'screens': [...], 'endpoints': [...], 'login': {...}|None, 'signed_in': bool}."""
    from playwright.sync_api import sync_playwright
    origin, calls, login, cur = host_of(base), {}, {}, {"name": "(login page)"}
    screens, signed_in = [], False
    with sync_playwright() as pw:
        br = pw.chromium.launch(headless=headless, slow_mo=0 if headless else 350)
        ctx = br.new_context(viewport={"width": 1440, "height": 900})
        page = ctx.new_page()
        page.route("**/fonts.googleapis.com/**", lambda r: r.abort())
        page.route("**/fonts.gstatic.com/**", lambda r: r.abort())

        def on_request(req):
            if req.method == "POST" and req.resource_type in ("fetch", "xhr") and host_of(req.url) == origin and not login:
                try:
                    body = json.loads(req.post_data or "{}")
                except ValueError:
                    return
                if isinstance(body, dict):
                    pk = next((k for k in body if re.search(r"pass", k, re.I)), None)
                    ek = next((k for k in body if re.search(r"mail|user|login", k, re.I)), None)
                    if pk and ek:
                        login.update({"path": urlparse(req.url).path, "method": "POST", "email_key": ek, "password_key": pk,
                                      "extra": {k: v for k, v in body.items() if k not in (pk, ek) and isinstance(v, (str, bool, int))}})

        def on_response(resp):
            req = resp.request
            if req.resource_type not in ("fetch", "xhr") or host_of(resp.url) != origin:
                return
            u = urlparse(resp.url)
            if req.method == "POST" and login and u.path == login.get("path"):
                return                                   # the login call is stored separately
            key = (req.method, norm_path(u.path))
            e = calls.setdefault(key, {"method": req.method, "path": key[1], "sources": ["browser"], "screens": [], "statuses": [],
                                       "sample_path": u.path + (("?" + u.query) if u.query else ""), "shape": None, "params": [],
                                       "tag": None, "summary": "", "has_body": req.method != "GET"})
            ct = (resp.headers.get("content-type") or "").lower()
            if "event-stream" in ct:
                e["stream"] = True
            if "multipart" in (req.headers.get("content-type") or "").lower():
                e["multipart"] = True
            if cur["name"] not in e["screens"]:
                e["screens"].append(cur["name"])
            if resp.status not in e["statuses"]:
                e["statuses"].append(resp.status)
            if e["shape"] is None and 200 <= resp.status < 300 and "json" in (resp.headers.get("content-type") or ""):   # never learn a shape from an error reply
                try:
                    e["shape"] = _shape(resp.json())
                except Exception:
                    pass
            for q in u.query.split("&"):
                n = q.split("=")[0]
                if n and not any(p["name"] == n for p in e["params"]):
                    e["params"].append({"name": n, "in": "query", "required": False})

        page.on("request", on_request)
        page.on("response", on_response)
        def snap(label):
            if hasattr(progress, "shot"):
                try:
                    progress.shot(page.screenshot(type="jpeg", quality=55), label)
                except Exception:
                    pass
        progress("Signing in through the login form")
        signed_in = ui_login(page, base.rstrip("/"), email, password)
        snap("Signed in" if signed_in else "Login did not work")
        if signed_in:
            progress("Signed in - reading the menu")
            land = urlparse(page.url).path or "/"
            nav, other = _links(page, origin)
            links = nav
            land_label = next((t for lp, t in nav if norm_path(lp) == norm_path(land)), None) or "Home"
            for e in calls.values():                          # calls made while the landing page loaded belong to it
                e["screens"] = [land_label if x == "(login page)" else x for x in e["screens"]]
            queue, content_budget, seen_parents = [(land, land_label)] + links, 8, set()
            for lp, lt in other:
                if parent_of(lp) not in seen_parents and len(queue) < 40:
                    queue.append((lp, lt))
                    seen_parents.add(parent_of(lp))
            done = set()
            while queue and len(screens) < max_pages:
                path, label = queue.pop(0)
                k = norm_path(path)
                if k in done:
                    continue
                done.add(k)
                cur["name"] = label if label and len(label) > 1 else path
                progress(f"Opening {cur['name']} ({len(screens) + 1})")
                try:
                    page.goto(base.rstrip("/") + path, wait_until="domcontentloaded", timeout=30000)
                    try:
                        page.wait_for_load_state("networkidle", timeout=15000)
                    except Exception:
                        pass
                    page.wait_for_timeout(600)
                    if not any(cur["name"] in e["screens"] for e in calls.values()) and not is_login_page(page):
                        progress(f"{cur['name']}: no call was seen, loading it once more, slowly")      # a slow page can finish after the first wait: do not record a thin map
                        page.reload(wait_until="domcontentloaded", timeout=30000)
                        try:
                            page.wait_for_load_state("networkidle", timeout=25000)
                        except Exception:
                            pass
                        page.wait_for_timeout(2500)
                except Exception as exc:
                    screens.append({"name": cur["name"], "path": path, "error": redact(str(exc).split(chr(10))[0], 120)})
                    continue
                if is_login_page(page):                                          # bounced back to login
                    screens.append({"name": cur["name"], "path": path, "error": "redirected to login"})
                    continue
                screens.append({"name": cur["name"], "path": path, "title": page.title()[:80], "shows": page_words(page), "surfaces": inspect_surfaces(page)})
                stp = stepper_info(page)
                if stp:                                                       # a staged workflow (for example a tender): read every stage
                    screens[-1]["stepper"] = stp
                    screens[-1]["stages"] = stage_walk(page, stp, snap)
                    progress(f"{cur['name']}: read {len(stp)} stages")
                if deep:
                    screens[-1]["deep"] = deep_inspect(page, path, base.rstrip("/"), snap)
                    screens[-1]["tabs"] = tab_walk(page, path, base.rstrip("/"), snap)
                snap(f"{cur['name']}  ·  {len(calls)} APIs so far")
                if hasattr(progress, "emit"):
                    progress.emit({"kind": "page", "label": cur["name"], "path": path, "apis": len(calls)})
                nav2, other2 = _links(page, origin)
                for lp, lt in nav2 + (other2 if content_budget > 0 else []):
                    is_nav = (lp, lt) in nav2
                    if norm_path(lp) in done or any(norm_path(q[0]) == norm_path(lp) for q in queue):
                        continue
                    if not is_nav and (parent_of(lp) in seen_parents):
                        continue                              # one example per kind of record page is enough
                    queue.append((lp, lt))
                    if not is_nav:
                        seen_parents.add(parent_of(lp))
                        content_budget -= 1
            if signed_in and len([x for x in screens if not x.get("error")]) <= 2:           # the menu has no links with addresses (buttons in a single-page app): click through it
                try:
                    from driver import never_press
                    page.goto(base.rstrip("/") + land, wait_until="domcontentloaded", timeout=30000)
                    try:
                        page.wait_for_load_state("networkidle", timeout=15000)
                    except Exception:
                        pass
                    page.wait_for_timeout(1000)
                    menu_walk(page, base, cur, calls, screens, progress, snap, max_pages, land_label, never_press)
                except Exception as exc:                                  # noqa: BLE001
                    progress("Could not walk the menu: " + redact(str(exc).split(chr(10))[0], 120))
        br.close()
    return {"screens": screens, "endpoints": list(calls.values()), "login": login or None, "signed_in": signed_in}


TOKEN_JS = """() => {
  const out = [];
  for (const st of [localStorage, sessionStorage]) for (let i = 0; i < st.length; i++) {
    const k = st.key(i), v = st.getItem(k) || '';
    if (/token|jwt|auth|session|bearer/i.test(k) && v.length > 16 && v.length < 4000) out.push([k, v]);
  }
  return out;
}"""


def browser_session(base, email, password, headless=True):
    """Runs the sign-in in its own thread: Playwright's sync API refuses to start inside a thread that already has a browser loop running."""
    import concurrent.futures
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as ex:
        return ex.submit(_browser_session, base, email, password, headless).result(timeout=240)


def _browser_session(base, email, password, headless=True):
    """Sign in the way a person does (password, then the second step if the site has one) and return the headers that make API calls signed in:
    {"Authorization": ..., "Cookie": ...}. None when the sign-in did not work. Used when the plain API login cannot do the second step."""
    from playwright.sync_api import sync_playwright
    origin, seen = host_of(base), {}
    with sync_playwright() as pw:
        br = pw.chromium.launch(headless=headless)
        try:
            ctx = br.new_context()
            page = ctx.new_page()

            def on_req(r):
                try:
                    a = r.headers.get("authorization")
                    if a and host_of(r.url) == origin and "auth" not in seen:
                        seen["auth"] = a
                except Exception:
                    pass
            page.on("request", on_req)
            if not ui_login(page, base.rstrip("/"), email, password):
                return None
            page.wait_for_timeout(2000)
            headers = {}
            cookies = "; ".join(f"{c['name']}={c['value']}" for c in ctx.cookies() if origin.split(":")[0].endswith(c["domain"].lstrip(".")) or c["domain"].lstrip(".") in origin)
            if cookies:
                headers["Cookie"] = cookies
            auth = seen.get("auth")
            if not auth:
                for k, v in page.evaluate(TOKEN_JS):
                    if re.fullmatch(r"[A-Za-z0-9._~+/=-]{16,}", v.strip('"')):
                        auth = "Bearer " + v.strip('"')
                        break
            if auth:
                headers["Authorization"] = auth
            return headers or None
        finally:
            br.close()


MENU_JS = """() => {
  const vis = el => { const r = el.getBoundingClientRect(), s = getComputedStyle(el); return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
  const roots = [...document.querySelectorAll('nav, aside, [role=navigation], [class*=sidebar i], [class*=sidenav i], [class*=side-nav i], [class*=menu i]')].filter(vis);
  const seen = new Set(), out = [];
  for (const r of roots) for (const e of r.querySelectorAll('a, button, [role=button], [role=menuitem], [role=tab], li')) {
    if (!vis(e)) continue;
    const t = (e.innerText || '').trim().split('\\n')[0].trim();
    if (t.length < 2 || t.length > 40 || seen.has(t) || /^\\d+$/.test(t)) continue;
    if (e.tagName === 'LI' && e.querySelector('a, button, [role=button]')) continue;
    seen.add(t); out.push(t);
  }
  return out.slice(0, 60);
}"""
DENIED = re.compile(r"not allowed|no access|(do not|don.t|does not|doesn.t|cannot|can.t) (have|get) (access|permission)|not authori[sz]ed|access (is )?(denied|required)|permission|locked|restricted|forbidden|unauthori[sz]ed|upgrade", re.I)


def menu_walk(page, base, cur, calls, screens, progress, snap, max_pages, land_label, never_press):
    """A site whose menu is made of buttons (no links with an address): click every menu item, read-only, and record what each one shows and calls."""
    labels = [t for t in page.evaluate(MENU_JS) if t != land_label]
    if not labels:
        return 0
    progress(f"The menu has {len(labels)} items without addresses: opening each one (read-only)")
    n = 0
    for label in labels:
        if len(screens) >= max_pages or never_press(label):
            continue
        cur["name"] = label
        progress(f"Opening {label} ({len(screens) + 1})")
        try:
            side = page.locator("nav, aside, [role=navigation], [class*=sidebar i], [class*=sidenav i]")
            try:
                side.get_by_text(label, exact=True).first.click(timeout=4000)                   # the menu itself first: the same words can also be a breadcrumb or a heading
            except Exception:
                page.get_by_role("link", name=label, exact=True).or_(page.get_by_role("button", name=label, exact=True)).or_(page.get_by_text(label, exact=True)).first.click(timeout=6000)
            try:
                page.wait_for_load_state("networkidle", timeout=12000)
            except Exception:
                pass
            page.wait_for_timeout(1200)
        except Exception as exc:
            screens.append({"name": label, "path": urlparse(page.url).path or "/", "via": label, "error": redact(str(exc).split(chr(10))[0], 120)})
            continue
        if is_login_page(page):
            screens.append({"name": label, "path": urlparse(page.url).path or "/", "via": label, "error": "redirected to login"})
            continue
        body = ""
        try:
            body = page.inner_text("body")[:6000]
        except Exception:
            pass
        denied = bool(DENIED.search(body[:1500])) and len(body) < 900
        shows = page_words(page)                                                                # the real words on the page, so the AI never has to guess what it says
        route = urlparse(page.url).fragment
        screens.append({"name": label, "path": urlparse(page.url).path or "/", "via": label, "title": page.title()[:80], "shows": shows, **({"route": "#" + route} if route else {}), "surfaces": inspect_surfaces(page), **({"denied": True} if denied else {})})
        snap(f"{label}  ·  {len(calls)} APIs so far")
        if hasattr(progress, "emit"):
            progress.emit({"kind": "page", "label": label, "path": urlparse(page.url).path or "/", "apis": len(calls)})
        n += 1
    return n


# ------------------------------------------------------------------ merge
def merge(openapi_eps, browser_eps):
    """Same method + normalised path = same endpoint. OpenAPI supplies tag/summary/params, the browser supplies tabs and samples."""
    by = {(e["method"], e["path"]): e for e in openapi_eps}
    for b in browser_eps:
        k = (b["method"], b["path"])
        if k in by:
            e = by[k]
            e["screens"], e["sample_path"], e["shape"] = b["screens"], b["sample_path"], b["shape"]
            e["statuses"] = b.get("statuses", [])
            e["stream"], e["multipart"] = b.get("stream", False), b.get("multipart", False)
            e["sources"] = ["openapi", "browser"]
            for p in b["params"]:
                if not any(x["name"] == p["name"] for x in e["params"]):
                    e["params"].append(p)
        else:
            by[k] = b
    return list(by.values())
