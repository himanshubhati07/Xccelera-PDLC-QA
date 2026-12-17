"""Run a step-by-step scenario in a real browser, read-only by default.

A scenario is a list of steps made once by the AI from the documents; running it is plain code (cheap and repeatable):
  {"do": "goto",          "value": "/dashboard"}
  {"do": "click",         "target": "Tenders"}                   (a visible button / link / tab with that text)
  {"do": "fill",          "target": "Search", "value": "fire"}   (matched by label, placeholder or name)
  {"do": "press",         "value": "Enter"}
  {"do": "expect_text",   "value": "Tender list"}                (visible within 8 s)
  {"do": "expect_no_text","value": "Something went wrong"}
  {"do": "expect_url",    "value": "/tenders"}                   (substring or regex)
  {"do": "expect_visible","target": "New tender"}
  {"do": "wait",          "value": "2"}                          (seconds, at most 5)
Clicks that could change data (delete, pay, send, approve, sign off, submit, publish...) are NOT done: the step is marked skipped and says why.
Every 5xx answer from the site's own API while a scenario runs is reported too, even when the screen looked fine.
"""
import re
import time
from urllib.parse import urlparse

from core import host_of

RISKY = re.compile(r"delete|remove|discard|pay\b|purchase|buy\b|send\b|approve|sign.?off|publish|submit|confirm|archive|cancel subscription|transfer|invite|save changes|create|upload|import", re.I)
ROLES = ("button", "link", "tab", "menuitem", "checkbox", "radio", "combobox", "option")


def _pat(t):
    return re.compile(re.escape(str(t).strip()), re.I)


def locate(page, target):
    """First visible element matching `target` by role+name, label, placeholder or text. Returns (locator, how) or (None, why)."""
    t = str(target or "").strip()
    if not t:
        return None, "no target given"
    tries = [(lambda r=r: page.get_by_role(r, name=_pat(t)), f"{r} '{t}'") for r in ROLES]
    tries += [(lambda: page.get_by_label(_pat(t)), f"field labelled '{t}'"), (lambda: page.get_by_placeholder(_pat(t)), f"field '{t}'"),
              (lambda: page.get_by_text(_pat(t)), f"text '{t}'")]
    for mk, how in tries:
        try:
            loc = mk()
            for i in range(min(loc.count(), 6)):
                if loc.nth(i).is_visible():
                    return loc.nth(i), how
        except Exception:
            continue
    return None, f"nothing visible matches '{t}'"


def page_hint(page):
    """What the page offers right now, to explain a step that could not be done."""
    try:
        btns = [x.strip() for x in page.locator("button:visible,a:visible,[role=tab]:visible").all_inner_texts() if x.strip()][:14]
        heads = [x.strip() for x in page.locator("h1:visible,h2:visible").all_inner_texts() if x.strip()][:4]
        return {"url": page.url, "headings": heads, "buttons": btns}
    except Exception:
        return {"url": page.url, "headings": [], "buttons": []}


def do_step(page, base, st, wait_ms=8000):
    """Run one step. Returns (status, detail). status: passed | failed | skipped."""
    do, tgt, val = st.get("do"), st.get("target"), st.get("value")
    if do in ("click", "expect_visible") and not tgt:
        tgt = val                                  # the AI sometimes puts the label in "value"
    if do == "goto":
        path = str(val or "/")
        page.goto(path if path.startswith("http") else base.rstrip("/") + (path if path.startswith("/") else "/" + path), wait_until="domcontentloaded")
        try:
            page.wait_for_load_state("networkidle", timeout=8000)
        except Exception:
            pass
        return "passed", f"opened {path}"
    if do == "click":
        if RISKY.search(str(tgt or "")):
            return "skipped", f"'{tgt}' could change data, so Atlas does not press it (flows are read-only)"
        loc, how = locate(page, tgt)
        if not loc:
            return "failed", f"could not find {how}"
        loc.click(timeout=6000)
        page.wait_for_timeout(900)
        try:
            page.wait_for_load_state("networkidle", timeout=5000)
        except Exception:
            pass
        return "passed", f"clicked {how}"
    if do == "fill":
        loc, how = locate(page, tgt)
        if not loc:
            return "failed", f"could not find {how}"
        loc.fill(str(val or ""), timeout=6000)
        return "passed", f"typed into {how}"
    if do == "press":
        page.keyboard.press(str(val or "Enter"))
        page.wait_for_timeout(700)
        return "passed", f"pressed {val}"
    if do == "expect_text":
        try:
            page.get_by_text(_pat(val)).first.wait_for(state="visible", timeout=wait_ms)
            return "passed", f"'{val}' is on the page"
        except Exception:
            return "failed", f"the text '{val}' did not appear within {wait_ms // 1000} s"
    if do == "expect_no_text":
        if page.get_by_text(_pat(val)).count() and page.get_by_text(_pat(val)).first.is_visible():
            return "failed", f"the page shows '{val}' but it should not"
        return "passed", f"'{val}' is not shown"
    if do == "expect_url":
        deadline = time.time() + wait_ms / 1000
        while time.time() < deadline:
            u = urlparse(page.url)
            if str(val) in (u.path + ("?" + u.query if u.query else "")) or re.search(str(val), page.url):
                return "passed", f"address contains {val}"
            page.wait_for_timeout(400)
        return "failed", f"the address is {urlparse(page.url).path}, not {val}"
    if do == "expect_visible":
        loc, how = locate(page, tgt)
        return ("passed", f"{how} is visible") if loc else ("failed", f"{how}")
    if do == "wait":
        page.wait_for_timeout(int(min(float(val or 1), 5) * 1000))
        return "passed", "waited"
    return "failed", f"unknown step '{do}'"


def run_flow(page, base, steps, progress=None, shot=None):
    """Run the steps until one fails. Returns a result dict; the browser page stays open for the caller."""
    origin = host_of(base)
    bad = []

    def on_resp(r):
        try:
            if r.status >= 500 and host_of(r.url) == origin and r.request.resource_type in ("fetch", "xhr"):
                bad.append({"method": r.request.method, "path": urlparse(r.url).path, "status": r.status})
        except Exception:
            pass
    page.on("response", on_resp)
    out, ok = [], True
    for i, st in enumerate(steps):
        t0 = time.time()
        try:
            status, detail = do_step(page, base, st)
        except Exception as exc:                                              # noqa: BLE001
            status, detail = "failed", str(exc).split("\n")[0][:200]
        rec = {"n": i + 1, "do": st.get("do"), "target": st.get("target"), "value": st.get("value"), "status": status, "detail": detail, "ms": int((time.time() - t0) * 1000)}
        out.append(rec)
        if progress:
            progress.emit({"kind": "step", "n": i + 1, "of": len(steps), "do": st.get("do"), "target": st.get("target") or st.get("value") or "", "status": status, "detail": detail})
        if shot:
            try:
                shot(page.screenshot(type="jpeg", quality=55), f"step {i + 1}: {st.get('do')}")
            except Exception:
                pass
        if status == "failed":
            ok = False
            rec["hint"] = page_hint(page)
            break
    try:
        page.remove_listener("response", on_resp)
    except Exception:
        pass
    return {"ok": ok and not bad, "steps_ok": ok, "steps": out, "api_errors": bad[:6]}
