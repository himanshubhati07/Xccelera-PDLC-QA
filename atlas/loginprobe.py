"""Does this website have a login at all, and does it need one to be looked at?

Atlas used to ask every tester for a login before it did anything. Many sites have none, and many can be tested for the most part without one.
So the tester gives only the address; this module looks at the site's front door like a visitor and answers with one of four words:

  required     the site sends every visitor to a login first (or answers 401/403): nothing can be tested without one
  optional     pages are open, but there is also a sign-in / sign-up: test the public part now, a login can be added later
  none         pages are open and no sign-in is to be seen: a site without a login
  unreachable  the address did not answer

Only the front page is opened (read-only). Nothing is typed, nothing is pressed.
"""
import re

LOGIN_WORDS = re.compile(r"\b(log\s?in|sign\s?in|login|signin|my account|member area|staff login|admin login)\b", re.I)
SIGNUP_WORDS = re.compile(r"\b(sign\s?up|signup|register|create (an )?account|join now|get started free)\b", re.I)
LOGIN_PATH = ("login", "signin", "sign-in", "sign_in", "log-in", "auth", "sso", "oauth", "authorize", "account/login")

FACTS_JS = """() => {
  const vis = el => { const r = el.getBoundingClientRect(), s = getComputedStyle(el); return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
  const clean = t => (t || '').trim().replace(/\\s+/g, ' ').slice(0, 60).replace(/[\\uD800-\\uDBFF]$/, '');
  const pw = [...document.querySelectorAll('input[type=password]')].filter(vis).length;
  const labels = [...document.querySelectorAll('a,button,[role=button],[role=link]')].filter(vis).map(e => clean(e.innerText || e.getAttribute('aria-label') || e.title)).filter(Boolean).slice(0, 300);
  const text = (document.body && document.body.innerText || '').trim();
  return {passwords: pw, labels, text_len: text.length, title: document.title || ''};
}"""


def _path(url):
    m = re.match(r"^[a-z]+://[^/]+(/[^?#]*)?", url or "", re.I)
    return (m.group(1) if m and m.group(1) else "/").lower()


def is_login_path(url):
    """Judged by whole words of the address, so /authors is not a login page."""
    parts = [re.sub(r"\.\w+$", "", p) for p in _path(url).split("/") if p]
    return any(p in LOGIN_PATH for p in parts)


def classify(facts):
    """facts: {status, final_url, passwords, labels, text_len}. Pure function, so every case can be tested without a browser."""
    st = facts.get("status") or 0
    if facts.get("error") or st >= 500 or st == 404 or st == 0:
        return {"verdict": "unreachable", "reason": facts.get("error") or (f"the site answered {st}" if st else "no answer")}
    if st in (401, 403):
        return {"verdict": "required", "reason": f"the site answers {st}: it wants a login before showing anything"}
    labels = facts.get("labels") or []
    login_links = [x for x in labels if LOGIN_WORDS.search(x)]
    signup_links = [x for x in labels if SIGNUP_WORDS.search(x)]
    pw, rich = facts.get("passwords", 0), facts.get("text_len", 0) >= 700
    if is_login_page_url(facts):
        return {"verdict": "required", "reason": "the front page sent me to a login page"}
    if pw and not rich:
        return {"verdict": "required", "reason": "the front page is only a login form"}
    if pw or login_links or signup_links:
        what = "a password box" if pw else f"a “{(login_links or signup_links)[0]}” button"
        return {"verdict": "optional", "reason": f"pages open to a visitor, and I also see {what}"}
    return {"verdict": "none", "reason": "pages open to a visitor and no sign-in to be seen"}


def is_login_page_url(facts):
    return is_login_path(facts.get("final_url", "")) and not is_login_path(facts.get("start_url", ""))


def collect(url, timeout=20):
    """Open the front page in a headless browser and gather the facts. Never raises."""
    facts = {"start_url": url, "final_url": url, "status": 0, "passwords": 0, "labels": [], "text_len": 0}
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            b = p.chromium.launch()
            try:
                pg = b.new_page(viewport={"width": 1280, "height": 800})
                resp = pg.goto(url, wait_until="domcontentloaded", timeout=timeout * 1000)
                try:
                    pg.wait_for_load_state("networkidle", timeout=6000)          # single-page sites draw their login after the first load
                except Exception:
                    pass
                facts.update(status=resp.status if resp else 0, final_url=pg.url, **pg.evaluate(FACTS_JS))
            finally:
                b.close()
    except Exception as exc:
        facts["error"] = f"I could not open it: {str(exc).splitlines()[0][:120]}"
    return facts


def probe(url, timeout=20):
    facts = collect(url, timeout)
    out = classify(facts)
    out["final_url"] = facts.get("final_url", url)
    return out
