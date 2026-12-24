"""Page quality checks that need no scenario: does each page fit a phone and a tablet, is it usable with a screen reader, does it load fast, is the console clean.

Read-only: pages are only opened and looked at. Findings come back as cards in the same shape as the API findings, so bugs, reports and developer copy work unchanged.
"""
import time

from core import redact

PHONE, TABLET, DESKTOP = (390, 800), (768, 900), (1366, 800)
SLOW_MS = 4000
MAX_PAGES = 12

LOOK_JS = """() => {
  const vis = e => { const r = e.getBoundingClientRect(), s = getComputedStyle(e); return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
  const name = e => (e.getAttribute('aria-label') || e.getAttribute('aria-labelledby') || e.innerText || e.title || e.value || '').trim();
  const imgs = [...document.images].filter(vis).filter(i => !i.hasAttribute('alt')).map(i => (i.src || '').split('/').pop().slice(0, 40));
  const inputs = [...document.querySelectorAll('input:not([type=hidden]):not([type=submit]):not([type=button]),select,textarea')].filter(vis).filter(e => {
    if (e.getAttribute('aria-label') || e.getAttribute('aria-labelledby') || e.title || e.getAttribute('placeholder')) return false;
    if (e.id && document.querySelector('label[for="' + CSS.escape(e.id) + '"]')) return false;
    return !e.closest('label'); }).map(e => e.name || e.type);
  const btns = [...document.querySelectorAll('button,[role=button],a[href]')].filter(vis).filter(e => !name(e) && !e.querySelector('img[alt]:not([alt=""]),svg title')).map(e => e.outerHTML.slice(0, 70));
  return {imgs, inputs, btns, title: document.title, lang: document.documentElement.lang, overflow: document.documentElement.scrollWidth - window.innerWidth};
}"""

LAYOUT_JS = """() => {
  const vis = e => { const r = e.getBoundingClientRect(), s = getComputedStyle(e); return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
  const label = e => ((e.getAttribute('aria-label') || e.innerText || e.value || e.title || '').trim().replace(/\\s+/g, ' ')).slice(0, 30);
  const tiny = [...document.querySelectorAll('button,a[href],input:not([type=hidden]),select,[role=button]')].filter(vis).filter(e => { const r = e.getBoundingClientRect(); return (r.width < 20 || r.height < 20) && !e.closest('table'); }).map(label).filter(Boolean);
  const small = [...document.querySelectorAll('p,li,td,span,label,a,button')].filter(vis).filter(e => e.children.length === 0 && (e.innerText || '').trim().length > 3 && parseFloat(getComputedStyle(e).fontSize) < 11).map(label);
  const clipped = [...document.querySelectorAll('button,a[href],label,h1,h2,h3,[role=button],[role=tab]')].filter(vis).filter(e => { const s = getComputedStyle(e); return s.overflow !== 'visible' && e.scrollWidth > e.clientWidth + 3 && s.textOverflow !== 'ellipsis'; }).map(label);
  const rows = new Map();
  for (const b of document.querySelectorAll('button,a.btn,[role=button]')) { if (!vis(b)) continue; const p = b.parentElement; if (!p) continue; (rows.get(p) || rows.set(p, []).get(p)).push(b); }
  const crooked = [];
  for (const [p, bs] of rows) { if (bs.length < 2) continue; const tops = bs.map(b => b.getBoundingClientRect().top), hs = bs.map(b => b.getBoundingClientRect().height);
    const sameRow = Math.max(...tops) - Math.min(...tops) < 40; if (sameRow && (Math.max(...tops) - Math.min(...tops) > 4 || Math.max(...hs) - Math.min(...hs) > 8)) crooked.push(bs.map(label).filter(Boolean).slice(0, 3).join(' / ')); }
  const noh = !document.querySelector('h1,h2,[role=heading]');
  return {tiny: tiny.slice(0, 6), small: small.slice(0, 6), clipped: clipped.slice(0, 6), crooked: crooked.slice(0, 5), noh};
}"""

# key -> (class, tester wording, (unused), causes, owner, severity, expected)
CAUSES = {
    "p_overflow": ("product bug", "The page does not fit this screen width: the user has to scroll sideways.", "",
                   ["A fixed width element or table is wider than the screen", "Missing responsive CSS (media query / flex-wrap)"], "Frontend", "Medium", "The page fits the screen width with no sideways scrolling"),
    "p_alt": ("product bug", "Images have no alternative text, so a screen reader cannot describe them.", "",
              ["The <img> tag has no alt attribute"], "Frontend", "Low", "Every image has an alt attribute (empty for decoration)"),
    "p_label": ("product bug", "Input fields have no label, so a screen reader user does not know what to type.", "",
                ["No <label for> or aria-label on the field", "Only a placeholder is used"], "Frontend", "Medium", "Every field has a visible label or an aria-label"),
    "p_name": ("product bug", "Buttons or links have no text or name, so a screen reader reads nothing.", "",
               ["An icon-only button without aria-label"], "Frontend", "Medium", "Every button and link has a text or aria-label"),
    "p_title": ("product bug", "The page has no title, so the browser tab and search results show nothing useful.", "", ["Missing or empty <title>"], "Frontend", "Low", "A meaningful page title"),
    "p_lang": ("product bug", "The page does not declare its language, so screen readers may read it in the wrong voice.", "", ["Missing lang on <html>"], "Frontend", "Low", "<html lang=…> is set"),
    "p_slow": ("flaky", "The page is slow to load.", "", ["Large scripts or images", "A slow API call during load", "A cold start"], "Frontend / Backend", "Low", f"The page loads in under {SLOW_MS // 1000} seconds"),
    "p_tiny": ("product bug", "Some buttons or fields are very small, hard to click or tap.", "", ["A control smaller than 20 px", "Icon button without padding"], "Frontend", "Low", "Controls are at least about 24 px wide and high"),
    "p_smalltext": ("product bug", "Some text is smaller than 11 px, hard to read.", "", ["A tiny font size in the style sheet"], "Frontend", "Low", "Text is at least 12 px"),
    "p_clipped": ("product bug", "Some button or heading text is cut off.", "", ["A fixed width smaller than the text", "overflow hidden without an ellipsis"], "Frontend", "Low", "Whole words are visible"),
    "p_crooked": ("product bug", "Buttons in the same row are not lined up (different height or a few pixels off).", "", ["Different padding or font size on sibling buttons", "Mixed button classes"], "Frontend", "Low", "Buttons in a row have the same height and line up"),
    "p_noheading": ("product bug", "The page has no heading, so a visitor cannot tell where they are.", "", ["No h1/h2 on the page"], "Frontend", "Low", "Every page has a clear heading"),
    "p_console": ("product bug", "The browser reported errors in the console while the page loaded.", "", ["A script failed to run", "A call to an API or file failed"], "Frontend", "Medium", "No errors in the browser console"),
}


def _card(key, path, detail, name=""):
    klass, en, hi, causes, owner, sev, exp = CAUSES[key]
    steps = {"p_overflow": [f"Open {path} in a browser", "Make the window as narrow as a phone or tablet (390 or 768 pixels wide)", "Look for sideways scrolling or cut-off content"],
             "p_slow": [f"Open {path} after signing in", "Measure how long until the page is ready"],
             "p_console": [f"Open {path} after signing in", "Open the browser developer tools > Console", "Look for red errors"]}.get(key, [f"Open {path} after signing in", "Inspect the page (developer tools > Accessibility, or a screen reader)", detail])
    where = {"tab": name or path, "feature": "page quality", "endpoint": path}
    copy = "\n".join([f"[P2] {en}", f"Class: {klass}   Owner: {owner}   Severity: {sev}", f"Where: page {path}", f"What: {detail}", "Likely causes: " + "; ".join(causes[:2]), "Steps: " + "  ".join(f"{i}) {s}" for i, s in enumerate(steps, 1))])
    return {"key": key, "class": klass, "tester": en + " " + detail, "causes": causes, "owner": owner, "severity": sev, "where": where,
            "developer": {"http": None, "ms": None, "path": path, "detail": detail, "response": "", "method": "OPEN", "body": ""}, "copy": copy, "steps": steps, "expected": exp, "actual": detail}


def check_page(page, base, path, name=""):
    """(cards, notes) for one page. Never presses anything."""
    cards, errs = [], []
    page.on("console", lambda m: errs.append(m.text) if m.type == "error" and "favicon" not in m.text else None)
    page.set_viewport_size({"width": DESKTOP[0], "height": DESKTOP[1]})
    t0 = time.time()
    try:
        page.goto(base + path, wait_until="load", timeout=30000)
    except Exception as exc:                                      # noqa: BLE001
        raise RuntimeError(f"could not open {path}: {redact(str(exc).splitlines()[0], 120)}")
    ms = int((time.time() - t0) * 1000)
    page.wait_for_timeout(700)
    look = page.evaluate(LOOK_JS)
    if ms > SLOW_MS:
        cards.append(_card("p_slow", path, f"it took {ms} ms to load", name))
    if errs:
        cards.append(_card("p_console", path, "; ".join(redact(e, 100) for e in errs[:3]), name))
    if look["imgs"]:
        cards.append(_card("p_alt", path, f"{len(look['imgs'])} image(s) without alt, for example {look['imgs'][0]}", name))
    if look["inputs"]:
        cards.append(_card("p_label", path, f"{len(look['inputs'])} field(s) without a label: {', '.join(look['inputs'][:4])}", name))
    if look["btns"]:
        cards.append(_card("p_name", path, f"{len(look['btns'])} button(s)/link(s) without a name, for example {look['btns'][0]}", name))
    if not (look["title"] or "").strip():
        cards.append(_card("p_title", path, "the title is empty", name))
    if not (look["lang"] or "").strip():
        cards.append(_card("p_lang", path, "no lang on <html>", name))
    try:
        lay = page.evaluate(LAYOUT_JS)
    except Exception:                                             # noqa: BLE001
        lay = {}
    if lay.get("tiny"):
        cards.append(_card("p_tiny", path, f"{len(lay['tiny'])} control(s) smaller than 20 px, for example “{lay['tiny'][0]}”", name))
    if lay.get("small"):
        cards.append(_card("p_smalltext", path, f"text under 11 px, for example “{lay['small'][0]}”", name))
    if lay.get("clipped"):
        cards.append(_card("p_clipped", path, f"cut-off text, for example “{lay['clipped'][0]}”", name))
    if lay.get("crooked"):
        cards.append(_card("p_crooked", path, f"buttons not lined up: {lay['crooked'][0]}", name))
    if lay.get("noh"):
        cards.append(_card("p_noheading", path, "no heading found", name))
    for label, (w, h) in (("phone (390 px)", PHONE), ("tablet (768 px)", TABLET)):
        page.set_viewport_size({"width": w, "height": h})
        page.wait_for_timeout(350)
        over = page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")
        if over > 8:
            cards.append(_card("p_overflow", path, f"on a {label} screen the page is {over} px wider than the screen", name))
    page.set_viewport_size({"width": DESKTOP[0], "height": DESKTOP[1]})
    return cards, ms


def run(page, base, screens, progress=lambda m: None):
    """Check up to MAX_PAGES pages. Returns (cards, per_page_rows)."""
    todo, seen_paths = [], set()
    for s in screens:                       # a menu-driven site shows many screens on one address: open each address once
        key = (s.get("path") or "") + (s.get("route") or "")
        if not s.get("error") and s.get("path") and key not in seen_paths:
            seen_paths.add(key)
            todo.append(s)
    todo = todo[:MAX_PAGES]
    cards, rows = [], []
    for i, s in enumerate(todo):
        progress(f"{i + 1}/{len(todo)} {s['path']}")
        try:
            c, ms = check_page(page, base, s["path"] + (s.get("route") or ""), s.get("name", ""))
            rows.append({"path": s["path"], "ms": ms, "findings": len(c)})
            cards += c
        except RuntimeError as exc:
            rows.append({"path": s["path"], "error": str(exc), "findings": 0})
        if hasattr(progress, "emit"):
            progress.emit({"kind": "test", "id": f"PQ-{i + 1}", "check": "PAGE", "endpoint": s["path"], "status": "passed" if not rows[-1]["findings"] else "failed", "ms": rows[-1].get("ms"),
                           "http": None, "detail": f"{rows[-1]['findings']} finding(s)", "i": i + 1, "of": len(todo)})
    return cards, rows
