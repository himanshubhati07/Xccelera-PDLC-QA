"""Step 1 - DISCOVER. Find every API a site uses, in two ways that are merged:

  A. OpenAPI file (if the site publishes one): the full list of operations with tags and parameters.
  B. Browser capture: sign in through the real login form, open every page reachable from the menu (navigation only,
     nothing is clicked), and record each API call the page makes. This also tells us WHICH TAB calls which API and
     captures the login call so the test runner can sign in without a browser.
"""
import json
import re
from urllib.parse import urlparse

from core import NO_LOGIN, SITE, THIRD_PARTY, Http, api_path, bare_path, host_of, go, is_site_api, norm_path, place_of, redact
import inside

OPENAPI_PATHS = ["/api/v1/openapi.json", "/openapi.json", "/api/openapi.json", "/swagger.json", "/api/swagger.json", "/v1/openapi.json",
                 "/v3/api-docs", "/api-docs", "/docs/api-docs.json", "/docs?api-docs.json", "/swagger/v1/swagger.json", "/api/docs/openapi.json"]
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


def _spec_prefix(spec, doc_url, base):
    """What stands before every path of the document (servers: /api/v2, basePath: /v1). A document that names a host we do not test (production, localhost) is read as describing the host it was found on."""
    from urllib.parse import urljoin
    servers = spec.get("servers") or []
    raw = str((servers[0] or {}).get("url") or "") if servers and isinstance(servers[0], dict) else str(spec.get("basePath") or "")
    if "{" in raw:
        raw = bare_path(raw) if "{" not in bare_path(raw) else ""
    at = urljoin(doc_url or base, "/")
    url = urljoin(at, raw or "/")
    if not is_site_api(url, base):
        url = at.rstrip("/") + bare_path(url)
    return api_path(url, base).rstrip("/")


def from_openapi(spec, doc_url="", base=""):
    out, prefix, guarded = [], _spec_prefix(spec, doc_url, base) if base else "", bool(spec.get("security")) or any("security" in o for p in spec.get("paths", {}).values() if isinstance(p, dict) for o in p.values() if isinstance(o, dict))
    for path, ops in spec.get("paths", {}).items():
        shared = ops.get("parameters", []) if isinstance(ops, dict) else []
        host_part = prefix[:len(prefix) - len(bare_path(prefix))] if prefix.startswith("http") else ""
        sub_path = prefix[len(host_part):] if prefix and prefix != host_part else ""
        path = host_part + (path if not sub_path or path == sub_path or path.startswith(sub_path + "/") else sub_path + path)
        for m, op in (ops.items() if isinstance(ops, dict) else []):
            if m not in METHODS or not isinstance(op, dict):
                continue
            params = [{"name": p.get("name"), "in": p.get("in"), "required": bool(p.get("required"))}
                      for p in shared + op.get("parameters", []) if isinstance(p, dict)]
            out.append({"method": m.upper(), "path": norm_path(path), "raw_path": path, "tag": (op.get("tags") or ["(untagged)"])[0],
                        "summary": op.get("summary") or op.get("operationId") or "", "params": params,
                        "has_body": "requestBody" in op, "body": _body_of(op, spec), "sources": ["openapi"], "screens": [], "sample_path": None, "shape": None,
                        **({"visitor": "open"} if guarded and not (op["security"] if "security" in op else spec.get("security")) else {})})      # the document protects other calls but not this one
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


CONSENT = [re.compile(p, re.I) for p in (r"^(reject|decline|refuse|deny)( all)?( (optional|non.?essential))?( cookies)?$", r"^(only|use|accept|allow)?\s*(strictly )?(necessary|essential|required)( cookies)?( only)?$",
                                        r"^(accept|allow|agree)( all)?( cookies)?( (and|&) (close|continue))?$", r"^(ok|okay|got it|i agree|i understand)[.!]?$")]


def close_consent(page):
    """A cookie question covers many public sites and swallows every click. Answered like a careful visitor: "reject" or "only necessary" first, "accept" when there is no other way.
    Only a button inside a box that talks about cookies or consent is pressed."""
    try:
        box = page.locator("[role=dialog]:visible, [id*=cookie i]:visible, [class*=cookie i]:visible, [id*=consent i]:visible, [class*=consent i]:visible, [aria-label*=cookie i]:visible").filter(has_text=re.compile(r"cookie|consent", re.I))
        for rx in CONSENT:
            b = box.get_by_role("button", name=rx)
            if b.count():
                b.first.click(timeout=3000)
                page.wait_for_timeout(500)
                return True
    except Exception:                                                       # a banner we cannot close is not a reason to stop
        pass
    return False


NAME_JS = """() => {
  const vis = el => { const r = el.getBoundingClientRect(), s = getComputedStyle(el); return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
  document.querySelectorAll('[data-atlas-user]').forEach(e => e.removeAttribute('data-atlas-user'));
  for (const i of document.querySelectorAll('input')) {
    if (!vis(i) || !['text', 'email', 'tel', ''].includes(i.getAttribute('type') || '')) continue;
    const who = (i.autocomplete + ' ' + i.name + ' ' + i.id).toLowerCase(), box = i.closest('form') || i.parentElement.parentElement || i.parentElement;
    const btn = [...box.querySelectorAll('button, input[type=submit], [role=button]')].filter(vis).map(b => (b.innerText || b.value || '').trim());
    if (!/user|mail|login|identifier|account/.test(who) || /subscri|newsletter|search/i.test(who + ' ' + box.innerText + ' ' + btn.join(' '))) continue;
    if (!btn.some(t => /^(next|continue|log ?in|sign ?in)\\b/i.test(t))) continue;
    i.setAttribute('data-atlas-user', '1');
    return true;
  }
  return false;
}"""


def name_first(page, email):
    """A login in two parts: the name, then Next, then the password. Only a box that belongs to a login is filled (never a newsletter box)."""
    try:
        if not page.evaluate(NAME_JS):
            return False
        page.locator("[data-atlas-user]").first.fill(email)
        page.locator("[data-atlas-user]").first.press("Enter")
        page.locator('input[type="password"]:visible').first.wait_for(timeout=10000)
        return True
    except Exception:
        return False


def open_public(page, base):
    """A site without a login: open it. False when it does not open or sends every visitor to a login page."""
    r = page.goto((base or "") + (SITE.get(host_of(base), {}).get("start") or "") or "/", wait_until="domcontentloaded")
    try:
        page.wait_for_load_state("networkidle", timeout=10000)
    except Exception:
        pass
    close_consent(page)
    return (r is None or r.status < 400) and not is_login_page(page)


LOGIN_AT = {}                # host -> the page where the login form was found last time: tried first, which is faster and does not depend on a slow start page
REFUSED = re.compile(r"(invalid|incorrect|wrong|unknown|not (correct|recogni[sz]ed|valid|match)|failed|locked|does not match)", re.I)


def ui_login(page, base, email, password):
    """Fill the login form. Tries the usual login addresses first and skips a sign-up form (it has 2 password boxes).
    Returns True when no password box is left on a non-login page."""
    def login_form():
        n = page.locator('input[type="password"]:visible').count()
        return n == 1 and "signup" not in page.url.lower() and "register" not in page.url.lower()
    if email == NO_LOGIN:
        return open_public(page, base)
    found = two = False
    start = SITE.get(host_of(base), {}).get("start") or ""
    for p in ([LOGIN_AT[host_of(base)]] if host_of(base) in LOGIN_AT else []) + ([start] if start else []) + ["/login", "/signin", "/sign-in", "/auth/login", ""]:
        go(page, base + p, wait_until="domcontentloaded")
        page.wait_for_timeout(900)
        if (not p or p == LOGIN_AT.get(host_of(base))) and not login_form():                                      # the last try: a slow page may still be drawing its form
            try:
                page.locator('input[type="password"]:visible').first.wait_for(timeout=5000)
            except Exception:
                pass
        if login_form():
            found = True
            break
        close_consent(page)
        if p and name_first(page, email):
            found = two = True
            break
    if not found:                                                           # the login has an address of its own: follow the link on the first page
        try:
            page.get_by_role("link", name=re.compile(r"^(log ?in|sign ?in)$", re.I)).or_(page.get_by_role("button", name=re.compile(r"^(log ?in|sign ?in)$", re.I))).first.click(timeout=8000)
            try:
                page.locator('input[type="password"]:visible').first.wait_for(timeout=6000)
            except Exception:
                pass
        except Exception:
            return False
        found = login_form()
        if not found:
            found = two = name_first(page, email)
    if not found:
        return False
    pw = page.locator('input[type="password"]:visible').first
    if not two and host_of(page.url) == host_of(base):
        LOGIN_AT[host_of(base)] = place_of(page.url)
    em = page.locator('input[type="email"]:visible, input[name*="mail" i]:visible, input[name*="user" i]:visible, input[type="text"]:visible').first
    if not two:
        em.fill(email)
    pw.fill(password)
    pw.press("Enter")
    try:
        page.wait_for_load_state("networkidle", timeout=20000)
    except Exception:
        pass
    for _ in range(40):                                                     # a single-page site asks its API and only then leaves the form: wait for that, not for a fixed time
        try:
            if not page.locator('input[type="password"]:visible').count() or page.evaluate(OTP_JS):
                break
            if _ > 3 and REFUSED.search(" ".join(page.locator("[role=alert]:visible, [class*=error i]:visible, [class*=alert i]:visible, [class*=invalid i]:visible").all_inner_texts())):
                break
        except Exception:                                                   # the page is changing right now
            pass
        page.wait_for_timeout(300)
    page.wait_for_timeout(900)
    if not code_step(page, base):
        return False
    return not is_login_page(page) and page.locator('input[type="password"]:visible').count() == 0


STATIC_FILE = re.compile(r"\.(svg|html?|css|m?js|map|json|xml|txt|png|jpe?g|gif|webp|avif|ico|woff2?|ttf|wasm|pdf|mp4|webm|lottie)$", re.I)


def _links(page, origin):
    """(nav_links, content_links) as [(path, label)]. Menu links keep their text; a content link (a row, a card) is labelled by its path pattern."""
    raw = page.evaluate("Array.from(document.querySelectorAll('a[href]')).map(a=>({h:a.getAttribute('href').match(/^#(?!!?\\/\\w)/)?'':a.href,t:(b=>(b?(a.innerText||'').replace(b.innerText,''):(a.innerText||'')).trim().split('\\n')[0].trim().slice(0,40).replace(/[\\uD800-\\uDBFF]$/, ''))([...a.querySelectorAll('*')].find(x=>!x.children.length&&/^\\d+\\+?$/.test((x.innerText||'').trim()))),n:!!a.closest('nav,aside,[role=navigation]')}))")
    seen, nav, other = set(), [], []
    for l in raw:
        href = l["h"] or ""
        if not re.search(r"#!?/\w", href):                                    # /#/products is a page of its own, /page#top is not
            href = href.split("#")[0]
        if not href or href.startswith(("mailto:", "tel:", "javascript:")) or SKIP_LINK.search(href):
            continue
        u = urlparse(href)
        if u.netloc and u.netloc.lower() != origin:
            continue
        path = place_of(href)
        key = norm_path(path)
        if key in seen or key.startswith("/api/"):
            continue
        seen.add(key)
        (nav if l["n"] and l["t"] else other).append((path, l["t"] if l["n"] and l["t"] else pattern_label(path)))
    return nav, other


def pattern_label(path):
    """Label of a content link by its pattern: /playbooks/bugfix -> 'Playbooks › detail' (the last part is a record name, not a page)."""
    segs = [s for s in norm_path(path).split("/") if s.strip("#!") and not re.fullmatch(r"index\.\w+", s, re.I)]
    head = [re.sub(r"(?<=[a-z])(?=[A-Z])", " ", s).replace("-", " ").replace("_", " ").title() for s in segs[:-1]]
    return " › ".join(head + ["detail"]) if len(segs) > 1 else (segs[0].title() if segs else "Home")


def parent_of(path):
    return "/".join(norm_path(path).split("/")[:-1])


def is_login_page(page):
    """Bounced to the login page? Judge by the address, not by a password box: Account and API-key pages have password boxes too."""
    p = place_of(page.url).split("?")[0].lower()
    return any(re.sub(r"\.\w+$", "", s) in ("login", "signin", "sign-in", "sign_in", "log-in", "auth") for s in p.split("/"))          # whole words: /authors is not a login page


SURFACE_JS = """() => {
  const vis = el => { const r = el.getBoundingClientRect(), s = getComputedStyle(el); return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
  const clean = t => (t || '').trim().replace(/\\s+/g, ' ');
  const labelFor = el => {
    let t = el.getAttribute('aria-label') || '';
    if (!t && el.id) { const l = document.querySelector('label[for="' + CSS.escape(el.id) + '"]'); if (l) t = l.innerText; }
    if (!t) { const l = el.closest('label'); if (l) t = l.innerText; }
    for (let p = el.parentElement, i = 0; !t && p && i < 3; p = p.parentElement, i++) { const x = clean((p.innerText || '').split('\\n')[0]); if ([...p.querySelectorAll('option')].some(o => clean(o.text) === x) || [...p.querySelectorAll('h1')].some(h => clean(h.innerText) === x)) break; if (x && x.length <= 80) t = x; }
    return clean(t || el.name || el.placeholder || '').slice(0, 80).replace(/[\\uD800-\\uDBFF]$/, '');
  };
  const files = [...document.querySelectorAll('input[type=file]')].map(e => ({accept: e.accept || '', multiple: e.multiple, label: labelFor(e), name: e.name || e.id || ''}));
  const boxes = [...document.querySelectorAll('textarea,[contenteditable=""],[contenteditable="true"],[role=textbox],input[type=text],input[type=number],input[type=url],input[type=email],input[type=tel],input[type=search],input[type=date],input:not([type]),select')].filter(vis).map(e => ({
    tag: e.tagName.toLowerCase(), type: e.type || '', placeholder: clean(e.placeholder || e.getAttribute('aria-label') || e.getAttribute('data-placeholder') || '').slice(0, 80).replace(/[\\uD800-\\uDBFF]$/, ''),
    name: e.name || e.id || '', label: labelFor(e), inForm: !!e.closest('form'), inDialog: !!e.closest('[role=dialog],dialog,.modal'), rows: e.rows || 0, required: !!e.required || e.getAttribute('aria-required') === 'true',
    readonly: !!e.readOnly || !!e.disabled, maxlength: e.maxLength > 0 ? e.maxLength : 0, pattern: e.pattern || '', min: e.min || '', max: e.max || '', options: e.tagName === 'SELECT' ? [...e.options].slice(0, 8).map(o => clean(o.text)) : []}));
  const rowOf = b => b.closest('tr,[role=row],li');
  const grp = b => { const r = rowOf(b); if (!r || !r.parentElement || b.closest('nav,header,[role=navigation],[role=tablist]')) return '';
    const q = 'button,[role=button]', i = [...r.querySelectorAll(q)].indexOf(b), like = [...r.parentElement.children].filter(x => x !== r && x.tagName === r.tagName && x.querySelectorAll(q)[i]);
    if (like.length < 2) return '';
    if (r.matches('tr,[role=row]') && like.length >= 4 && new Set([r, ...like].map(x => clean(x.querySelectorAll(q)[i].innerText))).size >= 4) return 'row:' + r.tagName + ':' + i + ':*';          // a column of record names in a table
    const first = t => clean(t.innerText || t.getAttribute('aria-label') || '').split(' ')[0].toLowerCase(), w = first(b);
    return like.filter(x => first(x.querySelectorAll(q)[i]) === w).length >= 2 ? 'row:' + r.tagName + ':' + i + ':' + w : ''; };
  const btns = [...document.querySelectorAll('button,[role=button],input[type=submit]')].filter(vis).map(b => ({...(grp(b) ? {grp: grp(b)} : {}),
    text: clean(b.innerText || b.value || b.getAttribute('aria-label') || b.title).slice(0, 60).replace(/[\\uD800-\\uDBFF]$/, ''), disabled: !!b.disabled || b.getAttribute('aria-disabled') === 'true',
    inNav: !!b.closest('nav,aside,header,[role=navigation]'), inDialog: !!b.closest('[role=dialog],dialog,.modal')}));
  const chips = [...document.querySelectorAll('button,[role=button],a')].filter(b => vis(b) && !/^(https?:|\\/|#\\/|mailto:|tel:)/.test(b.getAttribute('href') || '') && !b.closest('nav,aside,header,[role=navigation]')).map(b => clean(b.innerText))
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
    return {i, name: (parts[0] || '').slice(0, 40).replace(/[\\uD800-\\uDBFF]$/, ''), state: (parts[1] || '').slice(0, 30).replace(/[\\uD800-\\uDBFF]$/, ''), summary: parts.slice(2).join(' | ').slice(0, 220).replace(/[\\uD800-\\uDBFF]$/, ''), check: /check/.test(svg), current: !!li.querySelector('[aria-current]')};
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


def tab_walk(page, path, base, snap, limit=20):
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
            if place_of(page.url).rstrip("/") != path.rstrip("/"):
                go(page, base + path, wait_until="domcontentloaded")
                page.wait_for_timeout(500)
                continue
            after = inspect_surfaces(page)
            seen = {json.dumps(x, sort_keys=True) for x in before["btns"] + before["boxes"] + before["files"]}
            fresh = lambda k: [x for x in after[k] if json.dumps(x, sort_keys=True) not in seen]                    # noqa: E731
            out.append({"name": n, "buttons": [b["text"] for b in fresh("btns") if b["text"] and not b["inNav"]][:40],
                        "fields": [b.get("label") or b.get("placeholder") for b in fresh("boxes")][:30], "files": [f.get("label") or "file" for f in fresh("files")][:4]})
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


def deep_inspect(page, path, base, snap, limit=12):
    """The forms and dialogs that open from this page (see inside.py for how far it looks and what it never presses). Returns [{via, files, boxes, btns, checks}]."""
    return inside.look_inside(page, path, base, snap, inspect_surfaces)["deep"][:limit]


def html_api(path, headers):
    """A data call that answers with a piece of HTML (an /api/ address, or an htmx call): it is tested like any data call, so a reply that repeats the address back is caught."""
    return bool(re.search(r"(^|/)api(/|$)", path or "") or str((headers or {}).get("hx-request", "")).lower() == "true")


def browse(base, email, password, max_pages=100, progress=lambda m: None, headless=True, deep=False):
    """Sign in and open pages. Returns {'screens': [...], 'endpoints': [...], 'login': {...}|None, 'signed_in': bool}."""
    from playwright.sync_api import sync_playwright
    origin, calls, login, cur = host_of(base), {}, {}, {"name": "(login page)"}
    others = {}                                               # API hosts of another owner that the pages use: only listed, never called
    screens, signed_in = [], False
    with sync_playwright() as pw:
        br = pw.chromium.launch(headless=headless, slow_mo=0 if headless else 350)
        ctx = br.new_context(viewport={"width": 1440, "height": 900}, service_workers="block" if deep else "allow")          # a service worker would send requests past the guard
        page = ctx.new_page()
        guard, nav_done, left_pages = inside.Guard(ctx), set(), []
        page.route("**/fonts.googleapis.com/**", lambda r: r.abort())
        page.route("**/fonts.gstatic.com/**", lambda r: r.abort())

        def on_request(req):
            if req.method == "POST" and req.resource_type in ("fetch", "xhr") and is_site_api(req.url, base) and not login:
                try:
                    body = json.loads(req.post_data or "{}")
                except ValueError:
                    return
                if isinstance(body, dict):
                    pk = next((k for k in body if re.search(r"pass", k, re.I)), None)
                    ek = next((k for k in body if re.search(r"mail|user|login", k, re.I)), None)
                    if pk and ek:
                        login.update({"path": api_path(req.url, base), "method": "POST", "email_key": ek, "password_key": pk,
                                      "extra": {k: v for k, v in body.items() if k not in (pk, ek) and isinstance(v, (str, bool, int))}})

        def on_response(resp):
            req = resp.request
            if req.resource_type not in ("fetch", "xhr"):
                return
            u, host, kind = urlparse(resp.url), host_of(resp.url), (resp.headers.get("content-type") or "").lower()
            if not is_site_api(resp.url, base):
                if "json" in kind and 200 <= resp.status < 300 and req.method in ("GET", "POST") and not THIRD_PARTY.search(host):
                    o = others.setdefault(host, {"calls": 0, "example": f"{req.method} {u.path[:80]}"})
                    o["calls"] += 1
                return
            if u.path.startswith(("/cdn-cgi/", "/_next/", "/_nuxt/")) or "_rsc=" in u.query or "x-component" in kind or (req.method == "GET" and (STATIC_FILE.search(u.path) or re.match(r"(image|font|text/css|application/javascript|text/javascript)", kind)
                                                                                                              or (kind.startswith("text/html") and not html_api(u.path, req.headers)))):
                return                                   # Cloudflare's own traffic, files and pieces of pages: not the product's API
            path = api_path(resp.url, base)
            if req.method == "POST" and login and path == login.get("path"):
                return                                   # the login call is stored separately
            key = (req.method, norm_path(path))
            e = calls.setdefault(key, {"method": req.method, "path": key[1], "sources": ["browser"], "screens": [], "statuses": [],
                                       "sample_path": path + (("?" + u.query) if u.query else ""), "shape": None, "params": [],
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
            if 200 <= resp.status < 300 and "json" not in e:
                e["json"] = "json" in ct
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
            if deep:
                inside.settle(page)
            land = place_of(page.url)
            nav, other = _links(page, origin)
            links = nav
            land_label = next((t for lp, t in nav if norm_path(lp) == norm_path(land)), None) or ("Home" if land in ("/", "/home", "/index.html") else pattern_label(land))
            for e in calls.values():                          # calls made while the landing page loaded belong to it
                e["screens"] = [land_label if x == "(login page)" else x for x in e["screens"]]
            queue, content_budget, seen_parents = [(land, land_label)] + links, 40 if deep else 8, set()
            for lp, lt in other:
                if parent_of(lp) not in seen_parents and len(queue) < max_pages:
                    queue.append((lp, lt))
                    seen_parents.add(parent_of(lp))
            done, retried = set(), set()
            while queue and len(screens) < max_pages:
                path, label = queue.pop(0)
                k = norm_path(path)
                if k in done:
                    continue
                done.add(k)
                cur["name"] = label if label and len(label) > 1 else path
                progress(f"Opening {cur['name']} ({len(screens) + 1})")
                try:
                    resp = go(page, base.rstrip("/") + path, wait_until="domcontentloaded", timeout=30000)
                    try:
                        page.wait_for_load_state("networkidle", timeout=15000)
                    except Exception:
                        pass
                    page.wait_for_timeout(600)
                    if deep:
                        inside.settle(page)
                    if not any(cur["name"] in e["screens"] for e in calls.values()) and not is_login_page(page):
                        progress(f"{cur['name']}: no call was seen, loading it once more, slowly")      # a slow page can finish after the first wait: do not record a thin map
                        page.reload(wait_until="domcontentloaded", timeout=30000)
                        try:
                            page.wait_for_load_state("networkidle", timeout=25000)
                        except Exception:
                            pass
                        page.wait_for_timeout(2500)
                except Exception as exc:
                    if k not in retried:                              # a slow moment of the site: once more, at the end
                        retried.add(k)
                        done.discard(k)
                        queue.append((path, label))
                        continue
                    screens.append({"name": cur["name"], "path": path, "error": redact(str(exc).split(chr(10))[0], 120)})
                    continue
                if is_login_page(page) and email != NO_LOGIN and ui_login(page, base.rstrip("/"), email, password):          # the site signed Atlas out on the way: sign in again, once per page
                    progress(f"Signed in again, opening {cur['name']} once more")
                    resp = go(page, base.rstrip("/") + path, wait_until="domcontentloaded", timeout=30000)
                    page.wait_for_timeout(1200)
                if is_login_page(page):                                          # bounced back to login
                    screens.append({"name": cur["name"], "path": path, "error": "redirected to login"})
                    continue
                if resp is not None and resp.status >= 400 and not any(cur["name"] in e["screens"] for e in calls.values()):
                    screens.append({"name": cur["name"], "path": path, "error": f"the page answers HTTP {resp.status}"})      # a broken link, not a page: the link check reports it once
                    continue
                screens.append({"name": cur["name"], "path": path, "title": page.title()[:80], "shows": page_words(page), "surfaces": inspect_surfaces(page)})
                stp = stepper_info(page)
                if stp:                                                       # a staged workflow (for example a tender): read every stage
                    screens[-1]["stepper"] = stp
                    with guard:                                              # a stage button can act at once: nothing that saves gets out
                        screens[-1]["stages"] = stage_walk(page, stp, snap)
                    progress(f"{cur['name']}: read {len(stp)} stages")
                pressed_to, early = [], _links(page, origin)          # read the links now, while the page is as it was drawn
                if deep:
                    with guard:
                        screens[-1]["tabs"] = tab_walk(page, path, base.rstrip("/"), snap)
                    got = inside.look_inside(page, path, base.rstrip("/"), snap, inspect_surfaces, guard, nav_done)
                    screens[-1].update({k: got[k] for k in ("deep", "inside", "left", "thin") if k in got})
                    pressed_to = got["found"]
                snap(f"{cur['name']}  ·  {len(calls)} APIs so far")
                if hasattr(progress, "emit"):
                    progress.emit({"kind": "page", "label": cur["name"], "path": path, "apis": len(calls)})
                late = _links(page, origin)
                nav2, other2 = (early[n] + [x for x in late[n] if x not in early[n]] for n in (0, 1))
                by_press = [(lp, pattern_label(lp)) for lp, _ in pressed_to if not SKIP_LINK.search(lp)]
                for lp, lt in nav2 + (other2 + by_press if content_budget > 0 else []):
                    is_nav = (lp, lt) in nav2
                    if norm_path(lp) in done or any(norm_path(q[0]) == norm_path(lp) for q in queue):
                        continue
                    if not is_nav and (parent_of(lp) in seen_parents):
                        continue                              # one example per kind of record page is enough
                    queue.append((lp, lt))
                    if not is_nav:
                        seen_parents.add(parent_of(lp))
                        content_budget -= 1
            left_pages = [{"path": p, "label": t, "why": f"the limit of {max_pages} pages was reached"} for p, t in {norm_path(q[0]): q for q in queue if norm_path(q[0]) not in done}.values()]
            if signed_in and len([x for x in screens if not x.get("error")]) <= 2:           # the menu has no links with addresses (buttons in a single-page app): click through it
                try:
                    from driver import never_press
                    go(page, base.rstrip("/") + land, wait_until="domcontentloaded", timeout=30000)
                    try:
                        page.wait_for_load_state("networkidle", timeout=15000)
                    except Exception:
                        pass
                    page.wait_for_timeout(1000)
                    with guard:
                        menu_walk(page, base, cur, calls, screens, progress, snap, max_pages, land_label, never_press, guard)
                except Exception as exc:                                  # noqa: BLE001
                    progress("Could not walk the menu: " + redact(str(exc).split(chr(10))[0], 120))
        area = False
        if signed_in and email != NO_LOGIN:
            progress("Looking at the same pages as a visitor, to know which data is public on purpose")
            try:
                area = visitor_walk(br, base, screens, calls)
            except Exception as exc:                          # noqa: BLE001
                progress("Could not look as a visitor: " + redact(str(exc).split(chr(10))[0], 120))
        br.close()
    return {"screens": screens, "left_pages": left_pages, "endpoints": list(calls.values()), "login": login or None, "signed_in": signed_in, "public_area": area, "other_hosts": others}


def visitor_walk(br, base, screens, calls, limit=14):
    """Open the pages again without signing in. A call that a page makes for every visitor and that answers is public on purpose (the catalogue of a shop): marked visitor = open.
    On a site with public pages, a call nobody could check like this is marked visitor = unseen. Only pages are opened. Returns True when the site has pages for visitors."""
    page = br.new_context(viewport={"width": 1440, "height": 900}).new_page()
    answered, where, area, looked = set(), {}, False, set()

    def on_resp(r):
        q = r.request
        if q.resource_type in ("fetch", "xhr") and is_site_api(r.url, base) and 200 <= r.status < 300:
            answered.add((q.method, norm_path(api_path(r.url, base))))
    page.on("response", on_resp)
    good, bounced = [s for s in screens if not s.get("error") and s.get("path") and not s.get("via")], 0
    for s in good[:limit]:
        try:
            go(page, base.rstrip("/") + s["path"], wait_until="domcontentloaded", timeout=30000)
            try:
                page.wait_for_load_state("networkidle", timeout=8000)
            except Exception:
                pass
            page.wait_for_timeout(500)
            login = is_login_page(page) or page.locator('input[type="password"]:visible').count() > 0
        except Exception:
            continue
        looked.add(s["name"])
        area, bounced = area or not login, bounced + login
        if bounced >= 4 and not area:                                  # every page asks to sign in: nothing here is for visitors
            break
    page.context.close()
    for k, e in calls.items():
        if k in answered:
            e["visitor"] = "open"
        elif area and not (set(e["screens"]) & looked):
            e["visitor"] = "unseen"
    return area


TOKEN_JS = """() => {
  const out = [];
  for (const st of [localStorage, sessionStorage]) for (let i = 0; i < st.length; i++) {
    const k = st.key(i), v = st.getItem(k) || '';
    if (/token|jwt|auth|session|bearer/i.test(k) && v.length > 16 && v.length < 4000) out.push([k, v]);
  }
  return out;
}"""


KEEP_HEADER = re.compile(r"^(authorization|apikey|api-key|x-(?!requested-with|playwright|forwarded)[\w-]+)$", re.I)


def browser_session(base, email, password, headless=True):
    """Runs the sign-in in its own thread: Playwright's sync API refuses to start inside a thread that already has a browser loop running."""
    import concurrent.futures
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as ex:
        return ex.submit(_browser_session, base, email, password, headless).result(timeout=240)


def _browser_session(base, email, password, headless=True):
    """Sign in the way a person does (password, then the second step if the site has one) and return the headers that make API calls signed in:
    {"Authorization": ..., "Cookie": ...}. None when the sign-in did not work. Used when the plain API login cannot do the second step."""
    from playwright.sync_api import sync_playwright
    origin, seen, other = host_of(base), {}, {}
    with sync_playwright() as pw:
        br = pw.chromium.launch(headless=headless)
        try:
            ctx = br.new_context()
            page = ctx.new_page()

            def on_req(r):
                try:
                    if host_of(r.url) != origin and r.resource_type in ("fetch", "xhr") and is_site_api(r.url, base):        # an API on another host: what the page sends there, kept for that host only
                        mine = other.setdefault(host_of(r.url), {"_url": r.url})
                        mine.update({k: v for k, v in r.headers.items() if KEEP_HEADER.match(k)})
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
            for host, h in other.items():
                jar = "; ".join(f"{c['name']}={c['value']}" for c in ctx.cookies(h.pop("_url")))
                if jar:
                    h["Cookie"] = jar
            other = {k: v for k, v in other.items() if v}
            if other:
                headers["_hosts"] = other                              # core.Http sends each part only to its own host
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


def menu_walk(page, base, cur, calls, screens, progress, snap, max_pages, land_label, never_press, guard=None):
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
        stopped = len(guard.held) if guard else 0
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
        screens.append({"name": label, "path": urlparse(page.url).path or "/", "via": label, "title": page.title()[:80], "shows": shows, **({"route": "#" + route} if route else {}), "surfaces": inspect_surfaces(page), **({"denied": True} if denied else {}),
                        **({"thin": "opening it sends a request that could save data, which Atlas stopped, so the page may be incomplete"} if guard and len(guard.held) > stopped else {})})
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
            e.update({k: b[k] for k in ("json", "visitor") if k in b})
            e["stream"], e["multipart"] = b.get("stream", False), b.get("multipart", False)
            e["sources"] = ["openapi", "browser"]
            for p in b["params"]:
                if not any(x["name"] == p["name"] for x in e["params"]):
                    e["params"].append(p)
        else:
            by[k] = b
    return list(by.values())
