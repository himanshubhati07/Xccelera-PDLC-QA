"""Page quality checks that need no scenario: does each page fit a phone and a tablet, is it usable with a screen reader, does it load fast, is the console clean.

Read-only: pages are only opened and looked at. Findings come back as cards in the same shape as the API findings, so bugs, reports and developer copy work unchanged.
"""
import time

import checked
from core import go, pages_to_open, is_site_api, redact, snap

PHONE, TABLET, DESKTOP = (390, 800), (768, 900), (1366, 800)
SLOW_MS = 4000
MAX_PAGES = 12

LOOK_JS = """() => {
  const vis = e => { const r = e.getBoundingClientRect(), s = getComputedStyle(e); return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
  const name = e => (e.getAttribute('aria-label') || e.getAttribute('aria-labelledby') || e.innerText || e.title || e.value || '').trim();
  const imgs = [...document.images].filter(vis).filter(i => !i.hasAttribute('alt')).map(i => (i.src || '').split('/').pop().slice(0, 40).replace(/[\\uD800-\\uDBFF]$/, ''));
  const inputs = [...document.querySelectorAll('input:not([type=hidden]):not([type=submit]):not([type=button]),select,textarea')].filter(vis).filter(e => {
    if (e.getAttribute('aria-label') || e.getAttribute('aria-labelledby') || e.title || e.getAttribute('placeholder')) return false;
    if (e.id && document.querySelector('label[for="' + CSS.escape(e.id) + '"]')) return false;
    return !e.closest('label'); }).map(e => e.name || e.type);
  // an icon inside can carry the name: a picture text, a title or a label of its own
  const namedInside = e => [...e.querySelectorAll('img[alt]:not([alt=""]),svg title,[aria-label]:not([aria-label=""]),[aria-labelledby],img[title]:not([title=""]),svg[title]')].some(x => !x.closest('[aria-hidden=true]'));
  const btns = [...document.querySelectorAll('button,[role=button],a[href]')].filter(vis).filter(e => !name(e) && !namedInside(e)).map(e => e.outerHTML.slice(0, 70).replace(/[\\uD800-\\uDBFF]$/, ''));
  return {imgs, inputs, btns, title: document.title, lang: document.documentElement.lang, overflow: document.documentElement.scrollWidth - window.innerWidth};
}"""

LAYOUT_JS = r"""() => {
  // Only what a person would see and agree with. In doubt nothing is said: an ordinary link, a normal checkbox or text meant for screen readers is no finding.
  const css = e => getComputedStyle(e), box = e => e.getBoundingClientRect();
  const seen = e => {
    if (!e.checkVisibility({opacityProperty: true, visibilityProperty: true, contentVisibilityAuto: true}) || e.closest('[aria-hidden=true],[inert]')) return false;
    const r = box(e);
    if (r.width < 3 || r.height < 3 || r.right <= 0 || r.bottom + scrollY <= 0 || r.left >= document.documentElement.clientWidth) return false;
    for (let p = e; p && p !== document.body; p = p.parentElement) {
      const s = css(p), q = box(p);
      if ((s.clipPath !== 'none' && q.width < 3) || (s.clip !== 'auto' && s.position === 'absolute')) return false;
      if (p !== e && s.overflow !== 'visible' && s.display !== 'inline' && (Math.min(q.right, r.right) - Math.max(q.left, r.left) < 3 || Math.min(q.bottom, r.bottom) - Math.max(q.top, r.top) < 3)) return false;
    }
    return true;
  };
  const words = e => (e.innerText || '').trim().replace(/\s+/g, ' ');
  const label = e => (e.getAttribute('aria-label') || words(e) || e.value || e.title || e.name || '').trim().replace(/\s+/g, ' ').slice(0, 30).replace(/[\uD800-\uDBFF]$/, '');
  const out = {};

  // Too small: a control drawn smaller than 20 px AND with another control so close that a finger hits the wrong one (the spacing rule of WCAG 2.5.8).
  // Text links, small marks inside a sentence and boxes the browser itself draws are not counted; the label of a box is part of what can be clicked.
  const all = [...document.querySelectorAll('button,a[href],input:not([type=hidden]),select,textarea,[role=button]')].filter(seen);
  const area = e => { const rs = [e, ...(e.labels || [])].map(box); return {l: Math.min(...rs.map(r => r.left)), r: Math.max(...rs.map(r => r.right)), t: Math.min(...rs.map(r => r.top)), b: Math.max(...rs.map(r => r.bottom))}; };
  const grows = e => ['::before', '::after'].some(p => { const s = getComputedStyle(e, p); return s.content !== 'none' && s.position === 'absolute'; });
  const native = e => e.matches('input,select') && css(e).appearance !== 'none' && e.matches('select,[type=checkbox],[type=radio],[type=range],[type=color],[type=file]');
  const block = e => { let p = e.parentElement; while (p.parentElement && css(p).display === 'inline') p = p.parentElement; return p; };
  const isTiny = e => { const a = area(e); return (a.r - a.l < 20 || a.b - a.t < 20) && !e.closest('table') && !native(e) && !grows(e) && !(e.matches('a[href]') && (words(e) || (css(e).display === 'inline' && words(block(e))))); };
  const crowded = e => { const a = area(e), x = (a.l + a.r) / 2, y = (a.t + a.b) / 2;
    return all.some(o => { if (o === e || o.contains(e) || e.contains(o)) return false; const b = area(o);
      if (isTiny(o)) return Math.hypot((b.l + b.r) / 2 - x, (b.t + b.b) / 2 - y) < 24;
      return Math.hypot(Math.max(b.l - x, 0, x - b.r), Math.max(b.t - y, 0, y - b.b)) < 12; }); };
  out.tiny = all.filter(isTiny).filter(crowded).map(e => label(e) || 'one without a name');

  // Small text: words of more than 3 letters under 11 px. Raised or lowered marks (sup, sub) are small on purpose.
  out.small = [...document.querySelectorAll('p,li,td,span,label,a,button')].filter(e => e.children.length === 0 && words(e).length > 3 && parseFloat(css(e).fontSize) < 11 && !e.closest('sup,sub') && seen(e)).map(label);

  // Cut off: a piece of text really runs over the edge that hides it. An ellipsis, a scroll area and text that is hidden as a whole (a closed menu) are meant that way.
  const cut = e => { const s = css(e); if (!['hidden', 'clip'].includes(s.overflowX) || e.clientWidth < 8) return false;
    const r = box(e), left = r.left + e.clientLeft, right = left + e.clientWidth, w = document.createTreeWalker(e, NodeFilter.SHOW_TEXT);
    for (let n; (n = w.nextNode());) { if (!n.data.trim() || !seen(n.parentElement)) continue;
      let meant = false; for (let p = n.parentElement; p; p = p.parentElement) { const c = css(p); if (c.textOverflow === 'ellipsis' || c.animationName !== 'none') meant = true; if (p === e) break; }
      if (meant) continue;
      const g = document.createRange(); g.selectNodeContents(n);
      for (const q of g.getClientRects()) if ((q.right > right + 3 && q.left < right - 8 && q.left > left - 3) || (q.left < left - 3 && q.right > left + 8 && q.right < right + 3)) return true; }
    return false; };
  out.clipped = [...document.querySelectorAll('button,a[href],label,h1,h2,h3,[role=button],[role=tab]')].filter(seen).filter(cut).map(label);

  // Not lined up: two neighbours side by side that share neither top, middle, bottom nor line of text, or two buttons with words where one is twice as high.
  const rows = new Map();
  for (const b of document.querySelectorAll('button,a.btn,[role=button]')) if (seen(b) && b.parentElement && !['absolute', 'fixed', 'sticky'].includes(css(b).position) && css(b).float === 'none') (rows.get(b.parentElement) || rows.set(b.parentElement, []).get(b.parentElement)).push(b);
  const drawn = e => { const s = css(e); return s.backgroundColor !== 'rgba(0, 0, 0, 0)' || s.backgroundImage !== 'none' || parseFloat(s.borderTopWidth) > 0; };
  const plain = e => /[a-z\u00c0-\uffff]{2}/i.test(words(e)) && words(e).length <= 30 && drawn(e);
  const line = e => { const g = document.createRange(); g.selectNodeContents(e); return g.getBoundingClientRect().bottom; };                   // where the words stand
  out.crooked = [];
  for (const bs of rows.values()) for (let i = 1; i < bs.length; i++) {
    const a = box(bs[i - 1]), b = box(bs[i]), low = Math.min(a.height, b.height);
    if (Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) < low / 2 || (a.right > b.left + 1 && b.right > a.left + 1)) continue;           // one below the other, or on top of each other
    const off = Math.min(Math.abs(a.top - b.top), Math.abs(a.bottom - b.bottom), Math.abs((a.top + a.bottom - b.top - b.bottom) / 2), Math.abs(line(bs[i - 1]) - line(bs[i])));
    if (plain(bs[i - 1]) && plain(bs[i]) && (off > 4 || Math.max(a.height, b.height) >= 2 * low)) { out.crooked.push([bs[i - 1], bs[i]].map(label).join(' / ')); break; }
  }

  // No heading of any level, also not inside a web component. A page made of frames or a picture cannot be judged.
  const deep = r => !!r.querySelector('h1,h2,h3,h4,h5,h6,[role=heading]') || [...r.querySelectorAll('*')].some(e => e.shadowRoot && deep(e.shadowRoot));
  out.noh = !deep(document) && !document.querySelector('iframe,frame,canvas');
  return out;
}"""
SAME_AFTER_MS = 1500                # a layout finding must still be there after this: moving parts and pages that draw themselves late are no defects


LAYOUT_CODES = ("p_tiny", "p_smalltext", "p_clipped", "p_crooked", "p_noheading")


def layout(page, path="*"):
    """What LAYOUT_JS finds both times it looks."""
    def look():
        try:
            return page.evaluate(LAYOUT_JS)
        except Exception:                                             # noqa: BLE001
            return {}
    first = look()
    if not first:
        checked.skip(LAYOUT_CODES, path)
    if not any(first.values()):
        return {}
    page.wait_for_timeout(SAME_AFTER_MS)
    again = look()
    if not again:
        checked.skip(LAYOUT_CODES, path)
    return {k: (v and again.get(k)) if k == "noh" else [x for x in v if x in (again.get(k) or [])] for k, v in first.items()}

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
    "p_tiny": ("product bug", "Some buttons or fields are very small, hard to click or tap.", "", ["A control smaller than 20 px", "Icon button without padding"], "Frontend", "Low", "Controls are at least 24 px wide and high, or have that much room around them (WCAG 2.5.8)"),
    "p_smalltext": ("product bug", "Some text is smaller than 11 px, hard to read.", "", ["A tiny font size in the style sheet"], "Frontend", "Low", "Text is at least 12 px"),
    "p_clipped": ("product bug", "Some button or heading text is cut off.", "", ["A fixed width smaller than the text", "overflow hidden without an ellipsis"], "Frontend", "Low", "Whole words are visible"),
    "p_crooked": ("product bug", "Buttons in the same row are not lined up (different height or a few pixels off).", "", ["Different padding or font size on sibling buttons", "Mixed button classes"], "Frontend", "Low", "Buttons in a row have the same height and line up"),
    "p_noheading": ("product bug", "The page has no heading, so a visitor cannot tell where they are.", "", ["No h1/h2 on the page"], "Frontend", "Low", "Every page has a clear heading"),
    "p_console": ("product bug", "The browser reported errors in the console while the page loaded.", "", ["A script failed to run", "A call to an API or file failed"], "Frontend", "Medium", "No errors in the browser console"),
}


CAUSES.update({
    "p_lcp": ("product bug", "The main content of the page appears late (Largest Contentful Paint), so the visitor waits for a blank or half-drawn page.", "",
              ["A large picture or font", "Content that waits for an API call", "Render-blocking scripts"], "Frontend", "Low", "The main content is drawn within 2.5 seconds (Core Web Vitals)"),
    "p_cls": ("product bug", "Things jump around while the page loads (Cumulative Layout Shift), so a visitor can click the wrong thing.", "",
              ["Pictures or ads without a fixed size", "Content inserted above what is already shown", "Late fonts"], "Frontend", "Low", "Layout shift stays under 0.1 (Core Web Vitals)"),
    "p_axe_critical": ("product bug", "A serious accessibility rule is broken (WCAG), so some people cannot use this part of the page at all.", "",
                       ["Found by axe-core, the standard accessibility checker"], "Frontend", "High", "No critical WCAG 2.1 A/AA violation (axe-core)"),
    "p_axe_serious": ("product bug", "An accessibility rule is broken (WCAG), which makes the page hard to use with a keyboard, a screen reader or low vision.", "",
                      ["Found by axe-core, the standard accessibility checker"], "Frontend", "Medium", "No serious WCAG 2.1 A/AA violation (axe-core)"),
})
PAGE_CODES = tuple(k for k in CAUSES if k.startswith("p_"))           # what one opened page is checked for (cross-browser and visual add their own)
LCP_MS, CLS_MAX = 2500, 0.1                     # Google's "good" limits for Core Web Vitals
VITALS = {}                                     # path -> {"lcp": ms, "cls": n, "axe": count} of the last check, for the proof lines
VITALS_JS = """() => new Promise(res => {
  let lcp = 0, cls = 0;
  try { new PerformanceObserver(l => { for (const e of l.getEntries()) lcp = Math.max(lcp, e.renderTime || e.loadTime || e.startTime); }).observe({type: 'largest-contentful-paint', buffered: true}); } catch (e) {}
  try { new PerformanceObserver(l => { for (const e of l.getEntries()) if (!e.hadRecentInput) cls += e.value; }).observe({type: 'layout-shift', buffered: true}); } catch (e) {}
  setTimeout(() => res({lcp: Math.round(lcp), cls: Math.round(cls * 1000) / 1000}), 400);
})"""
AXE_COVERED = {"image-alt", "label", "button-name", "link-name", "html-has-lang", "document-title"}        # already reported by the checks above, in plainer words
AXE_JS = """async () => {
  const r = await window.axe.run(document, {runOnly: {type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa']}, resultTypes: ['violations']});
  return r.violations.filter(v => v.impact === 'critical' || v.impact === 'serious')
    .map(v => ({id: v.id, impact: v.impact, help: v.help, n: v.nodes.length, where: ((v.nodes[0] || {}).target || []).join(' ').slice(0, 80).replace(/[\\uD800-\\uDBFF]$/, '')}));
}"""
_AXE = None


def axe_source():
    """The axe-core script (from the axe-playwright-python package). '' when it is not installed: the accessibility deep check is then skipped, the rest still runs."""
    global _AXE
    if _AXE is None:
        try:
            import axe_playwright_python
            from pathlib import Path
            _AXE = (Path(axe_playwright_python.__file__).parent / "axe.min.js").read_text(encoding="utf-8")
        except Exception:                                         # noqa: BLE001
            _AXE = ""
    return _AXE


def axe_violations(page):
    """Serious and critical WCAG 2.1 A/AA violations on the page as axe-core sees them. None when axe is not available or the page refuses it: nothing was checked."""
    src = axe_source()
    if not src:
        return None
    try:
        if not page.evaluate("() => !!window.axe"):
            page.evaluate(src + "\n;0")                       # run through the browser's devtools channel, so the page's own script rules cannot block it
        return [v for v in page.evaluate(AXE_JS) if v["id"] not in AXE_COVERED]
    except Exception:                                             # noqa: BLE001
        return None


def _card(key, path, detail, name=""):
    klass, en, hi, causes, owner, sev, exp = CAUSES[key]
    steps = {"p_overflow": [f"Open {path} in a browser", "Make the window as narrow as a phone or tablet (390 or 768 pixels wide)", "Look for sideways scrolling or cut-off content"],
             "p_slow": [f"Open {path} after signing in", "Measure how long until the page is ready"],
             "p_console": [f"Open {path} after signing in", "Open the browser developer tools > Console", "Look for red errors"]}.get(key, [f"Open {path} after signing in", "Inspect the page (developer tools > Accessibility, or a screen reader)", detail])
    where = {"tab": name or path, "feature": "page quality", "endpoint": path}
    copy = "\n".join([f"[P2] {en}", f"Class: {klass}   Owner: {owner}   Severity: {sev}", f"Where: page {path}", f"What: {detail}", "Likely causes: " + "; ".join(causes[:2]), "Steps: " + "  ".join(f"{i}) {s}" for i, s in enumerate(steps, 1))])
    return {"key": key, "class": klass, "tester": en + " " + detail, "causes": causes, "owner": owner, "severity": sev, "where": where,
            "developer": {"http": None, "ms": None, "path": path, "detail": detail, "response": "", "method": "OPEN", "body": ""}, "copy": copy, "steps": steps, "expected": exp, "actual": detail}


# How far a visitor can scroll sideways. A page that switches sideways scrolling off (a drawer waiting off screen) does not scroll, however wide it is inside.
SIDEWAYS_JS = """() => {
  const d = document.documentElement, W = window.innerWidth, over = d.scrollWidth - W;
  const top = getComputedStyle(d).overflowX, x = top !== 'visible' || !document.body ? top : getComputedStyle(document.body).overflowX;
  if (over <= 8 || !['hidden', 'clip'].includes(x)) return {over, cut: false};
  const aside = e => { for (; e && e !== document.body; e = e.parentElement) { const s = getComputedStyle(e);
    if (s.position === 'absolute' || s.position === 'fixed' || s.transform !== 'none' || s.overflowX !== 'visible') return true; } return false; };
  const cut = [...document.querySelectorAll('body *')].some(e => { const r = e.getBoundingClientRect();
    return !e.children.length && r.height > 0 && r.left < W && r.right > W + 8 && (e.innerText || '').trim() && !aside(e); });
  return {over: 0, cut};
}"""


def check_page(page, base, path, name=""):
    """(cards, notes) for one page. Never presses anything."""
    cards, errs = [], []

    def on_console(m):
        if m.type != "error" or "favicon" in m.text:
            return
        at = str((m.location or {}).get("url") or "")
        failed = "Failed to load resource" in m.text
        if failed and (not is_site_api(at, base) or "/cdn-cgi/" in at or " 401 " in m.text or " 429 " in m.text):
            return                                                # another company's tracker, the bot check, or "who am I?" asked by a visitor: no fault of the product
        errs.append(m.text + (f" [{redact(at.split('?')[0], 90)}]" if failed and at else ""))
    page.on("console", on_console)
    page.set_viewport_size({"width": DESKTOP[0], "height": DESKTOP[1]})
    t0 = time.time()
    try:
        go(page, base + path, wait_until="load", timeout=30000)
    except Exception as exc:                                      # noqa: BLE001
        raise RuntimeError(f"could not open {path}: {redact(str(exc).splitlines()[0], 120)}")
    checked.ok(PAGE_CODES, path)
    ms = int((time.time() - t0) * 1000)
    page.wait_for_timeout(700)
    if errs or ms > SLOW_MS:                                      # once can be the network or our own speed: a finding is something that happens again
        first, t0 = list(errs), time.time()
        errs.clear()
        try:
            page.reload(wait_until="load", timeout=30000)
            ms = min(ms, int((time.time() - t0) * 1000))
            page.wait_for_timeout(1200)
            errs[:] = [e for e in dict.fromkeys(errs) if e in first]
        except Exception:                                         # noqa: BLE001
            errs[:] = []
            checked.skip("p_console", path)
    page.remove_listener("console", on_console)
    try:
        page.wait_for_load_state("networkidle", timeout=4000)     # parts of the page that come with its data: also look at those
    except Exception:                                             # noqa: BLE001
        pass
    page.wait_for_timeout(500)
    look = page.evaluate(LOOK_JS)
    try:
        vit = page.evaluate(VITALS_JS)
    except Exception:                                             # noqa: BLE001
        vit = {"lcp": 0, "cls": 0}
        checked.skip("p_cls", path)
    if not vit["lcp"] or vit["lcp"] > 60000:                      # not measured
        checked.skip("p_lcp", path)
    if vit["lcp"] > LCP_MS and vit["lcp"] <= 60000:
        cards.append(_card("p_lcp", path, f"the main content appeared after {vit['lcp']} ms (good is under {LCP_MS} ms)", name))
    if vit["cls"] > CLS_MAX:
        cards.append(_card("p_cls", path, f"layout shift {vit['cls']} (good is under {CLS_MAX})", name))
    axe = axe_violations(page)
    if axe is None or len(axe) > 5:                               # it could not run, or more rules are broken than are reported
        checked.skip(("p_axe_critical", "p_axe_serious"), path)
    axe = axe or []
    for v in axe[:5]:
        cards.append(_card("p_axe_critical" if v["impact"] == "critical" else "p_axe_serious", path,
                           f"{v['help']} ({v['id']}, {v['n']} place(s){', for example ' + v['where'] if v['where'] else ''})", name))
    VITALS[path] = {**vit, "axe": len(axe)}
    if ms > SLOW_MS:
        cards.append(_card("p_slow", path, f"it took {ms} ms to load", name))
    if len(errs) > 4:
        checked.skip("p_console", path)
    if errs:
        cards += [_card("p_console", path, d, name) for d in dict.fromkeys(redact(" ".join(e.split()), 160) for e in errs[:4])]          # each message is a defect of its own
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
    lay = layout(page, path)
    if lay.get("tiny"):
        cards.append(_card("p_tiny", path, f"{len(lay['tiny'])} control(s) smaller than 20 px and too close to the next one, for example “{lay['tiny'][0]}”", name))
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
        wide = page.evaluate(SIDEWAYS_JS)
        over = wide["over"]
        if wide["cut"]:                                          # no scrolling, but words are cut off at the edge: a person should look
            checked.skip("p_overflow", path)
        if over > 8:
            cards.append(_card("p_overflow", path, f"on a {label} screen the page is {over} px wider than the screen", name))
    page.set_viewport_size({"width": DESKTOP[0], "height": DESKTOP[1]})
    return cards, ms


def run(page, base, screens, progress=lambda m: None, signed_out=lambda: False):
    """Check up to MAX_PAGES pages. Returns (cards, per_page_rows). signed_out() tells whether the site ended the session (and signs in again): what was seen then is not judged, the page is opened again."""
    todo = pages_to_open(screens, MAX_PAGES)
    cards, rows = [], []
    for i, s in enumerate(todo):
        progress(f"{i + 1}/{len(todo)} {s['path']}")
        try:
            try:
                c, ms = check_page(page, base, s["path"] + (s.get("route") or ""), s.get("name", ""))
                again = bool(c) and signed_out()
            except RuntimeError:
                again = signed_out()
                if not again:
                    raise
            if again:
                checked.forget(s["path"] + (s.get("route") or ""))
                c, ms = check_page(page, base, s["path"] + (s.get("route") or ""), s.get("name", ""))
            rows.append({"path": s["path"], "ms": ms, "findings": len(c), **VITALS.get(s["path"] + (s.get("route") or ""), {})})
            snap(progress, page, f"Page quality: {s['path']}")
            cards += c
        except RuntimeError as exc:
            checked.skip(PAGE_CODES, s["path"] + (s.get("route") or ""))
            rows.append({"path": s["path"], "error": str(exc), "findings": 0})
        if hasattr(progress, "emit"):
            error = rows[-1].get("error")                                  # not opened: nothing was looked at, so neither passed nor failed
            progress.emit({"kind": "test", "id": f"PQ-{i + 1}", "check": "PAGE", "endpoint": s["path"], "status": "blocked" if error else "passed" if not rows[-1]["findings"] else "failed", "ms": rows[-1].get("ms"),
                           "http": None, "detail": f"did not open, so it was not checked: {error[:120]}" if error else f"{rows[-1]['findings']} finding(s)", "i": i + 1, "of": len(todo)})
    return cards, rows
