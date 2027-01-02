"""Cross-browser and visual checks. Read-only: pages are opened and looked at, nothing is pressed.

 - Cross-browser: every page is opened in Firefox and WebKit (Safari's engine) and compared with Chromium: does it open, is the title and the main heading the same,
   are the buttons and fields all there, does the console stay clean.
 - Visual regression: the first run saves a picture of each page as the baseline. Later runs compare with it and report pages that look different. The tester can accept
   a change as the new normal. Parts that change by themselves (dates, counters) are blurred before comparing, so they do not cause false alarms.
"""
import io
import re
import time

import checked
from core import go, redact, snap
import discover
import pagecheck

BROWSERS = ("firefox", "webkit")
MAX_PAGES = 8
VISUAL_LIMIT = 0.02            # more than 2% of the picture different = a finding
SIZE = (1366, 800)

SIGN_JS = """() => {
  const vis = e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0 && getComputedStyle(e).visibility !== 'hidden'; };
  const h = document.querySelector('h1,h2');
  return {title: document.title, h1: h ? h.innerText.trim().slice(0, 80).replace(/[\\uD800-\\uDBFF]$/, '') : '',
          buttons: [...document.querySelectorAll('button,[role=button]')].filter(vis).length,
          fields: [...document.querySelectorAll('input:not([type=hidden]),select,textarea')].filter(vis).length,
          links: [...document.querySelectorAll('a[href]')].filter(vis).length};
}"""

pagecheck.CAUSES.update({
    "p_xbrowser": ("product bug", "The page behaves differently in another browser.", "",
                   ["CSS or JavaScript that only one browser supports", "A feature not available in Safari/Firefox", "A browser-specific bug in a library"], "Frontend", "Medium", "The page opens and shows the same content in Chromium, Firefox and Safari (WebKit)"),
    "p_visual": ("product bug", "The page looks different from the saved baseline.", "",
                 ["A layout or style change (planned or not)", "A missing image, font or stylesheet", "Content that changed"], "Frontend", "Low", "The page looks the same as the baseline"),
})


def _signature(page, base, path):
    t0 = time.time()
    errs = []
    page.on("console", lambda m: errs.append(m.text) if m.type == "error" and "favicon" not in m.text else None)
    go(page, base + path, wait_until="load", timeout=30000)
    page.wait_for_timeout(700)
    sig = page.evaluate(SIGN_JS)
    sig["ms"], sig["errors"] = int((time.time() - t0) * 1000), errs[:3]
    return sig


def _same(a, b):
    """Differences worth reporting between two signatures (never exact pixels, never timing)."""
    out = []
    if a["title"].strip() != b["title"].strip():
        out.append(f"title “{a['title'][:40]}” vs “{b['title'][:40]}”")
    if a["h1"] != b["h1"]:
        out.append(f"main heading “{a['h1'][:40]}” vs “{b['h1'][:40]}”")
    for k, name in (("buttons", "buttons"), ("fields", "fields"), ("links", "links")):
        if abs(a[k] - b[k]) > max(1, int(0.15 * max(a[k], b[k]))):
            out.append(f"{a[k]} {name} vs {b[k]}")
    return out


def run_cross(pw, base, email, password, screens, progress=lambda m: None):
    """(cards, rows). One Chromium pass as the baseline, then each other browser."""
    todo = distinct(screens)[:MAX_PAGES]
    sigs, cards, rows = {}, [], []
    for name in ("chromium",) + BROWSERS:
        try:
            br = getattr(pw, name).launch(headless=True)
        except Exception as exc:                                       # noqa: BLE001
            rows.append({"browser": name, "error": f"not installed ({redact(str(exc).splitlines()[0], 80)})"})
            continue
        page = br.new_context(viewport={"width": SIZE[0], "height": SIZE[1]}).new_page()
        try:
            if not discover.ui_login(page, base, email, password):
                rows.append({"browser": name, "error": "could not sign in"})
                br.close()
                continue
            for i, s in enumerate(todo):
                progress(f"{name} {i + 1}/{len(todo)} {s['path']}")
                try:
                    sigs[(name, s["path"])] = _signature(page, base, s["path"])
                    snap(progress, page, f"{name}: {s['path']}")
                except Exception as exc:                               # noqa: BLE001
                    sigs[(name, s["path"])] = {"error": redact(str(exc).splitlines()[0], 100)}
        finally:
            br.close()
    for s in todo:
        base_sig = sigs.get(("chromium", s["path"]))
        if not base_sig or base_sig.get("error"):
            checked.skip("p_xbrowser", s["path"])
            continue
        for name in BROWSERS:
            sg = sigs.get((name, s["path"]))
            if sg is None:
                checked.skip("p_xbrowser", s["path"])
                continue
            checked.ok("p_xbrowser", s["path"])
            diff = [f"it did not open in {name}: {sg['error']}"] if sg.get("error") else _same(base_sig, sg) + ([f"console errors only in {name}: {redact('; '.join(sg['errors']), 100)}"] if sg["errors"] and not base_sig["errors"] else [])
            rows.append({"browser": name, "path": s["path"], "diff": diff})
            if diff:
                cards.append(pagecheck._card("p_xbrowser", s["path"], f"in {name}: " + "; ".join(diff), s.get("name", "")))
    return cards, rows


# ---------------------------------------------------------------- visual regression
def _blur_dynamic(img):
    """Soften the picture so small moving details do not count: compare structure, not single pixels."""
    from PIL import ImageFilter
    return img.convert("L").resize((SIZE[0] // 4, SIZE[1] // 4)).filter(ImageFilter.GaussianBlur(2))


def compare(old_png, new_png):
    """(fraction of the picture that is different, diff image as PNG bytes or None)."""
    from PIL import Image, ImageChops
    a, b = Image.open(io.BytesIO(old_png)), Image.open(io.BytesIO(new_png))
    if a.size != b.size:
        return 1.0, None
    d = ImageChops.difference(_blur_dynamic(a), _blur_dynamic(b)).point(lambda v: 255 if v > 28 else 0)
    frac = d.histogram()[255] / (d.size[0] * d.size[1])
    if frac <= VISUAL_LIMIT:
        return frac, None
    mark = Image.open(io.BytesIO(new_png)).convert("RGB")
    red = Image.new("RGB", mark.size, (255, 0, 0))
    mask = d.resize(mark.size)
    out = Image.composite(red, mark, mask.point(lambda v: 110 if v else 0))
    buf = io.BytesIO()
    out.save(buf, "PNG")
    return frac, buf.getvalue()


def distinct(screens):
    """One entry per real address: a menu-driven site shows many screens on one address, told apart by their #route (the path then carries it)."""
    out, seen = [], set()
    for s in screens:
        if s.get("error") or not s.get("path"):
            continue
        full = s["path"] + (s.get("route") or "")
        if full not in seen:
            seen.add(full)
            out.append({**s, "path": full})
    return out


def _slug(path):
    return re.sub(r"[^a-z0-9]+", "-", path.lower()).strip("-") or "home"


def run_visual(page, base, screens, folder, progress=lambda m: None):
    """(cards, rows, diffs{name: png}). `folder` holds baseline-<page>.png. A missing baseline is saved, not reported."""
    folder.mkdir(parents=True, exist_ok=True)
    cards, rows, diffs = [], [], {}
    page.set_viewport_size({"width": SIZE[0], "height": SIZE[1]})
    for i, s in enumerate(distinct(screens)[:MAX_PAGES]):
        progress(f"{i + 1} {s['path']}")
        try:
            go(page, base + s["path"], wait_until="load", timeout=30000)
            page.wait_for_timeout(900)
            now = page.screenshot(type="png", animations="disabled")
            snap(progress, page, f"Visual comparison: {s['path']}")
        except Exception as exc:                                       # noqa: BLE001
            rows.append({"path": s["path"], "state": "error", "detail": redact(str(exc).splitlines()[0], 100)})
            checked.skip("p_visual", s["path"])
            continue
        f = folder / f"baseline-{_slug(s['path'])}.png"
        if not f.exists():
            f.write_bytes(now)
            rows.append({"path": s["path"], "state": "baseline saved", "diff": 0})
            checked.skip("p_visual", s["path"])                    # nothing to compare with yet
            continue
        frac, img = compare(f.read_bytes(), now)
        checked.ok("p_visual", s["path"])
        if img:
            name = f"diff-{_slug(s['path'])}.png"
            diffs[name] = img
            (folder / f"new-{_slug(s['path'])}.png").write_bytes(now)
            rows.append({"path": s["path"], "state": "different", "diff": round(frac * 100, 1), "file": name})
            cards.append(pagecheck._card("p_visual", s["path"], f"{round(frac * 100, 1)}% of the picture is different from the baseline (red marks the changes)", s.get("name", "")))
        else:
            rows.append({"path": s["path"], "state": "same", "diff": round(frac * 100, 1)})
    return cards, rows, diffs


def accept_new(folder, path):
    """Make the latest picture of a page the new baseline."""
    n = folder / f"new-{_slug(path)}.png"
    if n.exists():
        n.replace(folder / f"baseline-{_slug(path)}.png")
        return True
    return False
