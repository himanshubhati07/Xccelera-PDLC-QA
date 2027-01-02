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
  {"do": "upload",        "target": "Drawings", "file": "dxf"}   (a sample file Atlas makes, or one the tester gives)
Clicks are checked: delete / pay / send / publish ... are never pressed; Approve / Sign off ask the tester (hooks["gate"]); clicks that write data
(create, save, submit, upload, run ...) are done only when test data is allowed (hooks["allow_write"]). Otherwise the step is skipped and says why.
Every 5xx answer from the site's own API while a scenario runs is reported too, even when the screen looked fine.
"""
import difflib
import re
import time
from collections import Counter
from urllib.parse import urlparse

import readguard
from core import NeedsTester, api_path, go, is_site_api, place_of

DESTRUCTIVE = re.compile(r"delete|remove|discard|pay\b|purchase|buy\b|send\b|publish|archive|cancel subscription|transfer|invite", re.I)   # never pressed
GATE = re.compile(r"(?<![a-z])approve(?!d)|\bsign.?off\b", re.I)          # "Approve", "Sign off"; never a status such as "SOW not approved"
SIGN_BTN = re.compile(r"\b(log\s*-?\s*(in|out|off)|sign\s*-?\s*(in|out|up|off)|register|join now|forgot)\b", re.I)                       # never pressed to look for something                                                                                            # the tester decides
WRITE = re.compile(r"create|new\b|add\b|save|submit|confirm|upload|import|continue to|proceed|run\b|start\b|analy[sz]e|generate", re.I)       # only when test data is allowed
ROLES = ("button", "link", "tab", "menuitem", "checkbox", "radio", "combobox", "option")


def _pat(t):
    return re.compile(re.escape(str(t).strip()), re.I)


def _squash(t):
    return re.sub(r"\s+", " ", str(t or "")).strip().lower()


def page_says(page, t):
    """The visible text of the page contains these words, whatever line breaks or styling split them ("Find your next<br>set of notes")."""
    want = _squash(t)
    if len(want) < 3:
        return False
    try:
        return want in _squash(page.evaluate("() => document.body ? document.body.innerText : ''"))
    except Exception:                                                  # noqa: BLE001
        return False


def seen_text(page, t):
    """Every VISIBLE place that shows the text. The same words often stand in a closed menu too, before the ones a person sees."""
    return page.get_by_text(_pat(t)).locator("visible=true")


def readable(page, t):
    """seen_text(), plus what a person can read in a field: the choices of a list and the grey hint in an empty box."""
    return seen_text(page, t).or_(page.locator("select:visible").filter(has=page.locator("option", has_text=_pat(t)))).or_(page.get_by_placeholder(_pat(t)).locator("visible=true"))


PICK_JS = r"""(want) => {
  const norm = x => (x || '').toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim(), w = norm(want);
  const vis = e => { const r = e.getBoundingClientRect(), st = getComputedStyle(e); return r.width > 0 && r.height > 0 && st.visibility !== 'hidden' && st.display !== 'none'; };
  const dl = [...document.querySelectorAll('[role=dialog],[role=alertdialog],dialog[open],[aria-modal=true]')].filter(vis), root = dl.length ? dl[dl.length - 1] : document;
  document.querySelectorAll('[data-atlas-pick]').forEach(e => e.removeAttribute('data-atlas-pick'));
  // what a person SEES on the thing: its own text, or the name an icon-only control gets from aria-label. Visible text always beats a hidden aria-label.
  const seen = e => norm(e.innerText || e.value || '');
  const hid = e => norm(e.getAttribute('aria-label') || e.getAttribute('title') || '');
  const cands = [...root.querySelectorAll('button,a[href],[role=button],[role=tab],[role=menuitem],[role=link],[role=option],input[type=submit],input[type=button],summary')].filter(vis)
    .concat([...root.querySelectorAll('label')].filter(l => vis(l) && norm(l.innerText) === w && (l.control || l.querySelector('input')) && /^(checkbox|radio)$/.test((l.control || l.querySelector('input')).type)));      // a tick box with exactly this name beats a link that only contains it
  const rank = e => { const t = seen(e), h = hid(e), tab = e.getAttribute('role') === 'tab';
    if (t === w) return tab ? 0 : 1;                       // the visible text IS the target (a tab first)
    if (t && t.split(' ').length <= w.split(' ').length + 2 && (' ' + t + ' ').includes(' ' + w + ' ')) return 2;     // the target is a whole word of a short label
    if (!t && h === w) return 3;                           // an icon button whose name is the target
    if (!t && (' ' + h + ' ').includes(' ' + w + ' ') && !/^(about|actions? for|more|open|help)\b/.test(h)) return 4;
    if (w && (' ' + h + ' ').includes(' ' + w + ' ') && !/^(about|actions? for|more|open|help)\b/.test(h)) return 5;   // last: the hidden name holds the target although the visible text is short ("Search /" named "Search or jump to, type / to search")
    return 9; };
  // a link to the page we are already on (a site menu's "Code" next to a "Code" button that opens a menu) does nothing when pressed: any other match of the same rank wins
  const here = e => /^(page|true)$/.test(e.getAttribute('aria-current') || '') || (e.tagName === 'A' && !!e.href && e.href.split('#')[0] === location.href.split('#')[0]);
  let best = null, br = 9;
  for (const e of cands) { const r = rank(e); const rr = r < 9 && here(e) ? r + 0.5 : r; if (rr < br) { best = e; br = rr; } }
  if (!best || br >= 9) return -1;
  best.setAttribute('data-atlas-pick', '1');
  return Math.floor(br);
}"""


def pick_control(page, t):
    """The button / tab / link a person would press for the name `t`: inside an open dialog first, a tab before a button, visible text before an icon's hidden name, and never the
    'About …' / 'Actions for …' helper icons. Returns (locator, how) or (None, '')."""
    try:
        rank = page.evaluate(PICK_JS, t)
    except Exception:                                                  # noqa: BLE001
        return None, ""
    if rank is None or rank < 0:
        return None, ""
    return page.locator('[data-atlas-pick="1"]').first, (f"tab '{t}'" if rank == 0 else f"button '{t}'")


def locate(page, target):
    """First visible element matching `target`: a control by what a person sees (dialog first, tab before button), then by role+name, label, placeholder or text.
    Returns (locator, how) or (None, why)."""
    t = str(target or "").strip()
    if not t:
        return None, "no target given"
    loc, how = pick_control(page, t)
    if loc:
        return loc, how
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


def _norm(t):
    return re.sub(r"[^a-z0-9 ]", "", str(t).lower()).strip()


def _kinds(label):
    return (bool(DESTRUCTIVE.search(label)), bool(GATE.search(label)), bool(WRITE.search(label)))


def heal(page, target, field=False):
    """The label on the page that most likely IS `target` after a small rename (typo, extra word, plural). Never across risk classes:
    a harmless label can not turn into a delete / approve / write button. Returns the label or None."""
    t = _norm(target)
    if len(t) < 3:
        return None
    cands = []
    try:
        cands += page.locator("button:visible,a:visible,[role=tab]:visible,[role=menuitem]:visible").all_inner_texts()
        cands += page.locator("[aria-label]:visible").evaluate_all("els => els.map(e => e.getAttribute('aria-label'))")
        if field:
            cands += page.locator("label:visible").all_inner_texts()
            cands += page.locator("input:visible,textarea:visible,select:visible").evaluate_all("els => els.map(e => e.placeholder || e.getAttribute('aria-label') || e.name || '')")
    except Exception:
        return None
    if not field:
        try:        # the main button of an open dialog often changes its words ("Create and open" -> "Create anyway"): the same first word and the same kind of action is the same button
            first = t.split()[0] if t.split() else ""
            dlg = page.evaluate("""() => { const vis = e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
                const d = [...document.querySelectorAll('[role=dialog],[role=alertdialog],dialog[open],[aria-modal=true]')].filter(vis).pop();
                return d ? [...d.querySelectorAll('button,[role=button]')].filter(vis).map(e => (e.innerText || '').trim()).filter(Boolean) : []; }""")
            same = [c for c in dlg if len(first) >= 3 and _norm(c).split()[:1] == [first] and _kinds(c) == _kinds(str(target)) and _norm(c) != t]
            if len(same) == 1:
                return same[0]
        except Exception:                                              # noqa: BLE001
            pass
    best, score = None, 0.0
    for c in {x.strip() for x in cands if x and 2 < len(x.strip()) <= 80}:
        n = _norm(c)
        r = difflib.SequenceMatcher(None, t, n).ratio()
        if n and min(len(t), len(n)) >= 4 and (t in n or n in t):
            r = max(r, 0.85)
        if r > score and _kinds(c) == _kinds(str(target)):
            best, score = c, r
    return best if score >= 0.75 and _norm(best) != t else None


INVALID_JS = r"""() => {
  const vis = e => { const r = e.getBoundingClientRect(), st = getComputedStyle(e); return r.width > 0 && r.height > 0 && st.visibility !== 'hidden' && st.display !== 'none'; };
  const dl = [...document.querySelectorAll('[role=dialog],[role=alertdialog],dialog[open],[aria-modal=true]')].filter(vis), d = dl[dl.length - 1];
  document.querySelectorAll('[data-atlas-bad]').forEach(e => e.removeAttribute('data-atlas-bad'));
  if (!d) return {items: [], atLeast: false};
  const fieldSel = 'select,textarea,input:not([type=checkbox]):not([type=radio]):not([type=hidden]):not([type=submit]):not([type=button]),[role=combobox]';
  const bad = new Set([...d.querySelectorAll('[aria-invalid=true],input:invalid,select:invalid,textarea:invalid')].filter(e => vis(e) && e.matches(fieldSel)));
  d.querySelectorAll('[role=alert],[class*=red-],[class*=error],[class*=danger],[class*=invalid]').forEach(er => {          // an error message next to a field that is still empty
    const t = (er.innerText || '').trim(); if (!t || t.length > 120 || er.matches(fieldSel)) return;
    let box = er.parentElement;
    for (let i = 0; i < 3 && box && box !== d.parentElement; i++, box = box.parentElement) {
      const c = [...box.querySelectorAll(fieldSel)].find(x => vis(x) && !x.value && !bad.has(x));
      if (c) { bad.add(c); break; }
    }
  });
  const items = [...bad].map((e, i) => { e.setAttribute('data-atlas-bad', i);
    const lab = [...(e.labels || [])].map(l => l.innerText).join(' ') || e.getAttribute('aria-label') || e.getAttribute('placeholder') || e.id || 'field';
    return {i, label: lab.replace(/\s+/g, ' ').trim().slice(0, 50).replace(/[\uD800-\uDBFF]$/, ''), tag: e.tagName.toLowerCase(), type: e.type || '', empty: !e.value}; });
  return {items, atLeast: /at least one|choose one|select one/i.test(d.innerText)};
}"""


def complete_invalid(page, submit_loc):
    """A form that stays open after Create/Save and marks fields as required: fill what it asks for (the first real option of a list, ATLAS-TEST text, a future date,
    one tick when it wants 'at least one'), then press the same button again. At most two rounds. Returns words for the step's report ('' when nothing was needed)."""
    said = []
    for _ in range(2):
        try:
            info = page.evaluate(INVALID_JS)
        except Exception:                                              # noqa: BLE001
            return ""
        todo = [x for x in info["items"] if x["empty"]]
        ticked = False
        if info["atLeast"]:
            box = page.locator("[role=dialog] input[type=checkbox]:not(:checked):visible, dialog[open] input[type=checkbox]:not(:checked):visible").first
            try:
                if box.count():
                    box.check(timeout=3000)
                    ticked = True
                    said.append("ticked the first option it asked for")
            except Exception:                                          # noqa: BLE001
                pass
        if not todo and not ticked:
            break
        for x in todo:
            f = page.locator(f'[data-atlas-bad="{x["i"]}"]').first
            try:
                if x["type"] == "date":
                    f.fill("2030-01-15", timeout=3000)
                    said.append(f"“{x['label']}”: 2030-01-15")
                elif x["tag"] == "select":
                    said.append(f"“{x['label']}”: " + fill_smart(page, f, "", x["label"]).split(" in ")[0])
                else:
                    said.append(f"“{x['label']}”: " + fill_smart(page, f, f"ATLAS-TEST {x['label']}", x["label"]).split(" into ")[0])
            except Exception as exc:                                   # noqa: BLE001
                said.append(f"“{x['label']}” could not be filled ({str(exc).splitlines()[0][:60]})")
        try:
            submit_loc.click(timeout=4000)
            page.wait_for_timeout(1000)
        except Exception:                                              # noqa: BLE001
            break
    return ". The form asked for more, so I " + "; ".join(said) + " and pressed it again" if said else ""


def fill_smart(page, loc, val, how=""):
    """Put a value into a field the way a person would, whatever kind of field it is.
    A drop-down list (<select>): choose the option with that text, or the first real option. A combobox ('choose a client or type a new name'): type the text, then pick the existing
    entry with that name if the list shows one, otherwise accept the new name with Enter. A plain box: type."""
    tag = loc.evaluate("e => e.tagName.toLowerCase()")
    if tag == "select":
        opts = loc.locator("option").all_inner_texts()
        for o in opts:
            if val and o.strip().lower() == val.strip().lower():
                loc.select_option(label=o, timeout=2500)
                return f"chose “{o.strip()}” in {how}"
        real = [o for o in opts if o.strip() and not re.match(r"^(select|choose|--|—|pick)", o.strip(), re.I)]
        if not real:
            raise RuntimeError(f"{how} has no option to choose")
        loc.select_option(label=real[0], timeout=6000)
        return f"chose the first option “{real[0].strip()}” in {how} (“{val}” is not in the list)"
    editable = loc.evaluate("e => ['input','textarea'].includes(e.tagName.toLowerCase()) || e.isContentEditable")
    wrapper = False
    if not editable:
        # the label led to the box around the field (a drop-down wrapper or a button that opens a search list): find the real text box inside it, or open it and type into what gets focus
        wrapper = True
        inner = loc.locator("input:visible, textarea:visible, [contenteditable=true]:visible").first
        if inner.count():
            loc = inner
        else:
            loc.click(timeout=4000)
            page.wait_for_timeout(400)
            focused = page.locator("input:focus, textarea:focus, [contenteditable=true]:focus").first
            if focused.count():
                loc = focused
            else:
                page.keyboard.type(val, delay=20)
                loc = None
    if loc is not None:
        loc.fill(val, timeout=6000)
    combo = wrapper or loc.evaluate("e => e.getAttribute('role') === 'combobox' || !!e.getAttribute('aria-autocomplete') || e.getAttribute('aria-haspopup') === 'listbox' || !!e.closest('[role=combobox]')")
    if not combo or not val:
        return f"typed into {how}"
    page.wait_for_timeout(500)
    opt = page.get_by_role("option", name=re.compile(re.escape(val.strip()), re.I)).first
    try:
        if opt.is_visible():
            label = opt.inner_text().strip().split("\n")[0]
            opt.click(timeout=4000)
            page.wait_for_timeout(300)
            return f"typed into {how} and chose the existing entry “{label}”"
    except Exception:                                                  # noqa: BLE001
        pass
    page.keyboard.press("Enter")
    page.wait_for_timeout(400)
    return f"typed the new name into {how} (no existing entry has this name) and pressed Enter"


FIELD_JS = """(want) => {
  const norm = x => (x || '').toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim(), w = norm(want), wt = new Set(w.split(' ').filter(t => t.length > 2));
  const vis = e => { const r = e.getBoundingClientRect(), st = getComputedStyle(e); return r.width > 0 && r.height > 0 && st.visibility !== 'hidden' && st.display !== 'none'; };
  const dlgs = [...document.querySelectorAll('[role=dialog],[role=alertdialog],dialog[open],[aria-modal=true]')].filter(vis);
  const root = dlgs.length ? dlgs[dlgs.length - 1] : document;                 // a dialog that is open is where the person is typing
  const els = [...root.querySelectorAll('input:not([type=hidden]):not([type=checkbox]):not([type=radio]):not([type=submit]):not([type=button]),textarea,select,[role=combobox],[contenteditable=true],[role=textbox]')].filter(vis);
  const names = e => [...(e.labels || [])].map(l => l.innerText).concat([e.getAttribute('aria-label'), e.getAttribute('placeholder'), e.getAttribute('name'), e.id,
      (e.closest('label') || {}).innerText, (e.closest('div,fieldset') || {}).firstElementChild && (e.closest('div,fieldset').firstElementChild !== e ? e.closest('div,fieldset').firstElementChild.innerText : '')]).map(norm).filter(Boolean);
  let best = null, bs = 0, tie = false;
  for (const e of els) {
    let sc = 0;
    for (const n of names(e)) {
      if (n === w) sc = Math.max(sc, 5);
      else if (n.split(' ').includes(w) || (w.split(' ').length > 1 && n.includes(w))) sc = Math.max(sc, 4);
      else if (w.includes(n) && n.length > 3) sc = Math.max(sc, 3);
      else { const ov = [...wt].filter(t => n.split(' ').includes(t)).length; if (ov && ov === wt.size) sc = Math.max(sc, 3); else if (ov) sc = Math.max(sc, 1); }
    }
    if (sc > bs) { best = e; bs = sc; tie = false; } else if (sc === bs && sc) tie = true;
  }
  document.querySelectorAll('[data-atlas-field]').forEach(e => e.removeAttribute('data-atlas-field'));
  if (!best || bs < 3 || (tie && bs < 4)) return '';
  best.setAttribute('data-atlas-field', '1');
  return norm(names(best)[0] || '') || 'field';
}"""


def find_field(page, tgt):
    """The text box / list / combobox for a field name. Works inside an open dialog first, and only among things you can type or choose in (never the card or button that merely contains the word)."""
    try:
        label = page.evaluate(FIELD_JS, str(tgt or ""))
    except Exception:                                                  # noqa: BLE001
        return None, ""
    if not label:
        return None, ""
    return page.locator('[data-atlas-field="1"]').first, f"field '{tgt}' ({label})"


OPENERS = re.compile(r"^\W*(filters?|filter by|sort( by)?|menu|more|more options|options|refine|refine by|settings|advanced( search)?|show (more|filters|all)|categories|view options|☰|⋯|…|\.\.\.)\W*$", re.I)
OPENER_JS = """() => [...document.querySelectorAll('button,a,[role=button],[role=tab],summary,[aria-haspopup],[aria-expanded]')].filter(e => {
  const r = e.getBoundingClientRect(), s = getComputedStyle(e); return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none' && e.getAttribute('aria-expanded') !== 'true'
  && (e.tagName !== 'A' || e.getAttribute('role') === 'button' || !e.getAttribute('href') || e.getAttribute('href').startsWith('#') || e.getAttribute('href').startsWith('javascript'))
  && !(e.tagName === 'BUTTON' && e.form && (e.getAttribute('type') || 'submit').toLowerCase() === 'submit' && !e.hasAttribute('aria-expanded') && !e.hasAttribute('aria-haspopup')); })
  .map(e => ((e.innerText || e.getAttribute('aria-label') || e.title || '').trim().replace(/\\s+/g, ' ')).slice(0, 40).replace(/[\\uD800-\\uDBFF]$/, '')).filter(Boolean)"""


PANEL_JS = """() => [...document.querySelectorAll('[role=tab], [role=dialog] button, dialog button, aside button, [role=dialog] [role=button], aside [role=button]')].filter(e => {
  const r = e.getBoundingClientRect(), s = getComputedStyle(e); return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none' && e.getAttribute('aria-selected') !== 'true' && !e.querySelector('input'); })
  .map(e => ((e.innerText || e.getAttribute('aria-label') || e.title || '').trim().replace(/\\s+/g, ' ')).slice(0, 30).replace(/[\\uD800-\\uDBFF]$/, '')).filter(Boolean)"""
PANEL_SKIP = re.compile(r"^\W*(close|clear|reset|apply|done|cancel|ok|show \d+|view \d+|x|×)(\W.*)?$", re.I)


def _panel_names(page):
    try:
        return page.evaluate(PANEL_JS)
    except Exception:                                                  # noqa: BLE001
        return []


def reveal(page, tgt, field=False, hooks=None, look=None):
    """The thing is not on the page: maybe it sits behind a button that opens a panel (Filters, Sort, Menu, More), and maybe inside one of that panel's own tabs
    (Filters > Price). Press such buttons (never a risky one) and look again. Returns (locator, how) or (None, why). A panel that did not help is closed again."""
    try:
        if page.locator('input[type="password"]:visible').count():      # a login page: nothing worth finding sits behind its buttons, and pressing one signs in or out
            return None, "this is a login page, so no menu was opened"
        names = page.evaluate(OPENER_JS)
    except Exception:                                                  # noqa: BLE001
        return None, "no menu to open"
    seen, tried = set(), []
    look = look or (lambda: _try(page, tgt, field))                    # what counts as found: a control by name (default), or some text (expect_text)

    def press(name):
        btn, _ = locate(page, name)
        if not btn:
            return False
        btn.click(timeout=3000)
        page.wait_for_timeout(600)
        return True

    for n in sorted(names, key=lambda x: 0 if OPENERS.match(x) else 1):
        if n.lower() in seen or DESTRUCTIVE.search(n) or GATE.search(n) or WRITE.search(n) or SIGN_BTN.search(n):
            continue
        seen.add(n.lower())
        if not OPENERS.match(n) and len(tried) >= 2:                 # only the usual panel buttons, plus two unknown ones that say they open something
            continue
        if len(tried) >= 5:
            break
        tried.append(n)
        try:
            before = set(_panel_names(page))
            start = page.url
            if not press(n):
                continue
            if page.url != start:                                      # it was a link to another page: go back and carry on
                page.go_back(wait_until="domcontentloaded")
                page.wait_for_timeout(800)
                continue
            loc, how = look()
            if loc:
                if hooks is not None:
                    hooks["revealed_now"] = {"was": str(tgt), "after": n}
                return loc, how + f" (it was behind “{n}”, which I opened)"
            for tab in [x for x in _panel_names(page) if x not in before and not PANEL_SKIP.match(x) and not (DESTRUCTIVE.search(x) or GATE.search(x) or WRITE.search(x) or SIGN_BTN.search(x))][:8]:
                if page.url != start:
                    break
                if not press(tab):                                     # the panel's own tabs (Sort by, Category, Subject, Price): look inside each
                    continue
                loc, how = look()
                if loc:
                    if hooks is not None:
                        hooks["revealed_now"] = {"was": str(tgt), "after": f"{n} › {tab}"}
                    return loc, how + f" (it was behind “{n}” › “{tab}”, which I opened)"
            page.keyboard.press("Escape")
            page.wait_for_timeout(300)
        except Exception:                                              # noqa: BLE001
            continue
    return None, "nothing behind the menus either"


def _try(page, label, field):
    if " › " in str(label):                                            # "Filters › Free only": press Filters first, then look for Free only
        *first, last = [x.strip() for x in str(label).split(" › ")]
        for f in first:
            op, _ = locate(page, f)
            if op:
                try:
                    op.click(timeout=3000)
                    page.wait_for_timeout(700)
                except Exception:                                      # noqa: BLE001
                    pass
        label = last
    if field:
        loc, how = find_field(page, label)
        if loc:
            return loc, how
    return locate(page, label)


def signed_out_page(page):
    """The page asks for a password (sign-in, first sign-up, 'create your admin account'): the test is not signed in any more."""
    try:
        p = place_of(page.url).split("?")[0].lower()
        return any(re.sub(r"\.\w+$", "", s) in ("login", "signin", "sign-in", "sign_in", "log-in", "auth") for s in p.split("/")) \
            or page.locator('input[type="password"]:visible').count() > 0
    except Exception:                                                    # noqa: BLE001  the page is changing right now
        return False


def _find(page, tgt, hooks, field=False):
    """locate(), then a name the tester taught earlier (hooks["learned"]), then the same element under a slightly changed label (hooks["healed_now"]),
    and last of all ask the tester what it is called (hooks["ask_target"]); the answer is kept for next time (hooks["learned_now"])."""
    learned = (hooks or {}).get("learned") or {}
    deadline = time.time() + 4.0                                     # a dialog or list may still be drawing itself: look again for a few seconds before saying it is not there
    while True:
        if field:
            loc, how = find_field(page, tgt)
            if loc:
                return loc, how
        loc, how = locate(page, tgt)
        if loc:
            return loc, how
        if str(tgt) in learned or time.time() >= deadline:         # a name the tester taught us needs no waiting
            break
        page.wait_for_timeout(500)
    if str(tgt) in learned:
        loc2, how2 = _try(page, learned[str(tgt)], field)
        if loc2:
            return loc2, how2 + f" (as you told me earlier: '{learned[str(tgt)]}')"
    loc3, how3 = reveal(page, tgt, field, hooks)
    if loc3:
        return loc3, how3
    alt = heal(page, tgt, field)
    if alt:
        loc2, how2 = locate(page, alt)
        if loc2:
            if hooks is not None:
                hooks["healed_now"] = {"was": str(tgt), "now": alt}
            return loc2, how2 + f" (the page now calls it '{alt}', the test said '{tgt}')"
    ask = (hooks or {}).get("ask_target")
    if ask and signed_out_page(page):
        hooks["signed_out_seen"] = True                                 # the login ended: the test signs in again and runs once more, nobody is asked for a name
        return loc, how + " (the page is a sign-in page: the login seems to have ended)"
    if ask and str(tgt) not in hooks.setdefault("asked", set()):
        hooks["asked"].add(str(tgt))
        told = ask(str(tgt), field)
        if told:
            loc2, how2 = _try(page, told, field)
            if loc2:
                hooks["learned_now"] = {"was": str(tgt), "now": told}
                return loc2, how2 + f" (you told me it is called '{told}')"
    return loc, how


def file_input(page, target):
    """The file field called `target` (by its label, the text next to it), else the only/first file field on the page."""
    t = str(target or "").strip()
    try:
        inputs = page.locator('input[type="file"]')
        n = inputs.count()
        if n == 0:
            return None
        if t:
            for i in range(n):
                el = inputs.nth(i)
                near = el.evaluate("e => ((e.closest('label')||e.parentElement||{}).innerText||'') + ' ' + (e.getAttribute('aria-label')||'') + ' ' + (e.getAttribute('name')||'')")
                if re.search(re.escape(t), near, re.I):
                    return el
        return inputs.first
    except Exception:
        return None


def page_hint(page):
    """What the page offers right now, to explain a step that could not be done."""
    try:
        btns = [x.strip() for x in page.locator("button:visible,a:visible,[role=tab]:visible").all_inner_texts() if x.strip()][:14]
        heads = [x.strip() for x in page.locator("h1:visible,h2:visible").all_inner_texts() if x.strip()][:4]
        fields = [x.strip() for x in page.locator("input:visible,textarea:visible,select:visible").evaluate_all(
            "els => els.map(e => ((e.closest('label')||{}).innerText || e.getAttribute('aria-label') || e.placeholder || e.name || '').split('\\n')[0])") if x and x.strip()][:12]
        return {"url": page.url, "headings": heads, "buttons": btns, "fields": fields, "error_shown": visible_error(page)}
    except Exception:
        return {"url": page.url, "headings": [], "buttons": []}


CANCELISH = re.compile(r"^(cancel|close|back|dismiss|no thanks|not now|discard|skip|later)\\b", re.I)
CRASH_TEXT = re.compile(r"something went wrong|unexpected error|application error|internal server error|traceback \(most recent|cannot read propert|undefined is not|unhandled (runtime )?(error|exception)|\b50[0234] (error|bad gateway|service)", re.I)
ERRORISH = re.compile(r"fail|error|invalid|incorrect|wrong|refus|denied|not allowed|unauthori[sz]ed|forbidden|required|cannot|can't|unable|try again", re.I)
ERROR_TEXT = re.compile(r"wrong|invalid|incorrect|error|fail|denied|not allowed|unauthori[sz]ed|forbidden|required|cannot|can't|unable|try again|not found|expired", re.I)


def visible_error(page):
    """The error message the page is showing right now (an alert, a red message under a field), or ''."""
    try:
        texts = page.locator('[role=alert]:visible, [aria-live]:visible, [class*="error" i]:visible, [class*="invalid" i]:visible, [class*="danger" i]:visible, [class*="alert" i]:visible, [class*="toast" i]:visible').all_inner_texts()
        for t in texts:
            t = " ".join(t.split())
            if t and len(t) < 200 and ERROR_TEXT.search(t):
                return t
        for t in page.locator("p:visible, span:visible, div:visible, small:visible").evaluate_all(
                "els => els.filter(e => e.children.length === 0).map(e => e.innerText).filter(Boolean).slice(0, 400)"):
            t = " ".join(str(t).split())
            if 3 < len(t) < 120 and ERROR_TEXT.search(t):
                return t
    except Exception:
        pass
    return ""


SECRET_FIELD = re.compile(r"pass(word)?|otp|one.?time|\bpin\b|api.?key|secret|token|verification code", re.I)


BUSY_JS = """() => [...document.querySelectorAll('[aria-busy=true],[role=progressbar],[class*=spinner i],[class*=skeleton i],[class*=loading i],[class*=loader i]')]
  .some(e => { const r = e.getBoundingClientRect(), c = getComputedStyle(e); return r.width > 0 && r.height > 0 && c.visibility !== 'hidden' && c.display !== 'none'; })"""


def _busy(page):
    try:
        return bool(page.evaluate(BUSY_JS))
    except Exception:                                                  # noqa: BLE001
        return False


NOT_JUDGED = "not judged"          # a step Atlas could not decide: the test is then neither passed nor a bug
NOT_A_FORM_TEXT = "the button did not open a form (no boxes to fill in), so there is nothing to send empty: this check does not apply here"


def _crash_words(page):
    """(how often each crash message stands on the page, the page's text). "Something went wrong? Contact us" asks a question, it is no crash."""
    try:
        body = page.inner_text("body")
    except Exception:                                                  # noqa: BLE001
        return Counter(), ""
    return Counter(m.group(0).lower() for m in CRASH_TEXT.finditer(body) if not body[m.end():].lstrip(" \t").startswith("?")), body


def _is_blank(page, body):
    """Nothing to read and nothing to use: a short page is not a blank one."""
    if body.strip():
        return False
    try:
        return not page.locator("input:visible,textarea:visible,select:visible,button:visible,a[href]:visible,img:visible,svg:visible,canvas:visible,video:visible,iframe:visible").count()
    except Exception:                                                  # noqa: BLE001
        return True


# Where a field may be checked only when something is sent: inside a form or dialog, or on a page with a button that saves or sends.
LATER_JS = """e => !!e.closest('form,[role=dialog],[role=alertdialog],dialog,[aria-modal=true]') || [...document.querySelectorAll('button,[role=button],input[type=submit]')]
  .some(b => b.getClientRects().length && /save|submit|send|apply|create|add|continue|next|sign\\s?up|register|subscribe|update|confirm/i.test(b.innerText || b.value || ''))"""


def _refusal(page, loc, how, tgt, hooks):
    """A field that was to refuse its value, with no invalid mark on it: (status, detail). Only a value that was kept, with no message, and with its
    chance to be checked, was accepted."""
    typed = (hooks.get("typed") or {}).get(str(tgt))
    try:
        got, kind, low, high = loc.evaluate("e => [e.value, e.type || '', e.min || '', e.max || '']")
    except Exception:                                                  # noqa: BLE001
        got, kind, low, high = None, "", "", ""
    if typed is not None and isinstance(got, str) and got != typed:          # the field corrected what was typed
        if kind == "number":
            try:
                if got == "" or (not low or float(got) >= float(low)) and (not high or float(got) <= float(high)):
                    return "passed", f"the field does not keep this value (it now holds “{got}”)"
            except ValueError:
                pass
        elif typed == "":
            return "passed", "the field does not stay empty"
        else:
            return "skipped", f"{NOT_JUDGED}: the field changed what was typed (it now holds “{got[:40]}”), so it is not known if it accepts the value"
    shown = visible_error(page)
    if shown and shown != hooks.get("error_before"):
        return "passed", f"the page shows a message: “{shown}”"
    try:
        later = not hooks.get("sent") and loc.evaluate(LATER_JS)
    except Exception:                                                  # noqa: BLE001
        later = False
    if later:
        return "skipped", f"{NOT_JUDGED}: this field may be checked only when the form is sent, and this test does not send it"
    return "failed", f"{how} accepted this value without complaint"


def do_step(page, base, st, wait_ms=8000, hooks=None):
    """Run one step. Returns (status, detail). status: passed | failed | skipped."""
    do, tgt, val = st.get("do"), st.get("target"), st.get("value")
    if do in ("expect_text", "expect_no_text", "expect_url") and str(val if val is not None else "").strip() in ("", "undefined", "null", "None"):
        return "skipped", "this check had no text to look for (the AI left it empty), so I did not run it"
    if do in ("click", "expect_visible") and not tgt:
        tgt = val                                  # the AI sometimes puts the label in "value"
    hooks = {} if hooks is None else hooks
    if do == "goto":
        hooks.pop("crash_before", None)
        hooks["typed"] = {}
        path = str(val or "/")
        go(page, path if path.startswith("http") else base.rstrip("/") + (path if path.startswith("/") else "/" + path), wait_until="domcontentloaded")
        try:
            page.wait_for_load_state("networkidle", timeout=8000)
        except Exception:
            pass
        return "passed", f"opened {path}"
    if do == "click":
        label = str(tgt or "")
        if DESTRUCTIVE.search(label):
            return "skipped", f"'{tgt}' could destroy or send data, so Atlas never presses it"
        for _ in range(5):                                            # a real button may still be on its way
            if pick_control(page, label)[0]:
                break
            page.wait_for_timeout(300)
        else:                                                         # the name of a choice in a drop-down list: nobody can press it, a person chooses it (never past the approval and read-only rules below)
            box = page.locator("select:visible").filter(has=page.locator("option", has_text=re.compile("^\\s*" + re.escape(label.strip()) + "\\s*$", re.I)))
            if box.count() and not GATE.search(label) and not WRITE.search(label):
                try:
                    return "passed", fill_smart(page, box.first, label, f"the list “{label}” is in")
                except Exception:                                      # noqa: BLE001  a grey first line such as "Select a subject" cannot be chosen: pressing it only opens the list
                    box.first.click(timeout=4000)
                    return "passed", f"opened the list that shows “{label}”"
        loc, how = _find(page, tgt, hooks)
        if not loc:
            return "failed", f"could not find {how}"
        who = ""
        if (hooks or {}).get("guard") and not hooks.get("allow_signout") and signs_out(loc, label):
            return "skipped", _signout_note(f"'{tgt}'")
        if GATE.search(label):
            ans = (hooks or {}).get("gate", lambda _l: "skip")(label)
            if ans == "skip":
                return "skipped", f"'{tgt}' is a human decision and was skipped"
            if ans == "tester":
                page.reload(wait_until="domcontentloaded")
                return "passed", f"'{tgt}' was done by the tester"
            who = " (Atlas pressed it after you said so)"
        elif WRITE.search(label) and not (hooks or {}).get("allow_write"):
            return open_only(page, loc, tgt, label, how)
        disabled = False
        for _ in range(8):                                            # a form may need a moment to switch its button on: only one that stays off is called disabled
            try:
                disabled = bool(loc.evaluate("e => !!e.disabled || e.getAttribute('aria-disabled') === 'true'"))
            except Exception:                                          # noqa: BLE001
                disabled = False
            if not disabled:
                break
            page.wait_for_timeout(300)
        if disabled:                                                   # a disabled button cannot be pressed: for a scenario that expects a refusal that IS the refusal
            if (hooks or {}).get("negative"):
                return "passed", f"{how} is disabled: the product does not let an incomplete form be sent"
            return "failed", f"{how} is disabled, so it cannot be pressed (a required field may still be empty)"
        in_dialog = False
        try:
            in_dialog = bool(loc.evaluate("e => !!e.closest('[role=dialog],[role=alertdialog],dialog,[aria-modal=true]')"))
        except Exception:                                              # noqa: BLE001
            pass
        was = page.url
        hooks["sent"] = True
        if (hooks or {}).get("guard"):
            hooks["guard"].followed(loc)
        try:
            loc.click(timeout=6000)
        except Exception:                                              # noqa: BLE001  a slow page: the click worked and the next page was still coming when the time was up
            page.wait_for_timeout(1500)
            if page.url == was:
                raise
        page.wait_for_timeout(900)
        extra = ""
        if in_dialog and WRITE.search(label) and (hooks or {}).get("allow_write"):          # only a Create/Save INSIDE a form, never the button that opens the form
            extra = complete_invalid(page, loc)
        try:
            page.wait_for_load_state("networkidle", timeout=5000)
        except Exception:
            pass
        return "passed", f"clicked {how}{who}{extra}"
    if do == "fill":
        if not (hooks or {}).get("allow_write") and re.search(r"ATLAS-TEST", str(val or "")):
            return "skipped", "typing test data is not allowed (read-only)"
        sv = re.fullmatch(r"\{\{\s*(?:secret\s*:\s*)?([^}]+?)\s*\}\}", str(val or ""))      # {{secret:Admin password}} or a {{key}} the tester never gave
        if sv or (not str(val or "").strip() and SECRET_FIELD.search(str(tgt or ""))):
            val = (hooks or {}).get("need_value", lambda _l: None)(sv.group(1) if sv else str(tgt))
            if val is None:
                return "skipped", "this field needs a value from the tester and none was given"
        loc, how = _find(page, tgt, hooks, field=True)
        if not loc:
            return "failed", f"could not find {how}"
        if "crash_before" not in hooks:                              # what stood there before anything was typed is not caused by typing
            hooks["crash_before"] = _crash_words(page)[0]
        hooks["error_before"], hooks["sent"] = visible_error(page), False
        try:
            done = fill_smart(page, loc, str(val or ""), how)
            hooks.setdefault("typed", {})[str(tgt)] = str(val or "")
            return "passed", done
        except Exception:                                              # noqa: BLE001
            crash = list(_crash_words(page)[0] - hooks["crash_before"])
            if crash:                                                  # the page broke while the value was typed: that is the finding, not a test fault
                return "failed", f"the page broke while this value was typed into {how}: “{crash[0]}”"
            raise
    if do == "upload":
        if not (hooks or {}).get("allow_write"):
            return "skipped", "uploading a file writes data and test data is not allowed (read-only)"
        path = (hooks or {}).get("need_file", lambda *_a: None)(str(tgt or "file"), st.get("file"))
        if not path:
            return "skipped", "no file was given, so this part is skipped"
        inp = file_input(page, tgt)
        if not inp:
            return "failed", f"could not find a file field for '{tgt}'"
        inp.set_input_files(path)
        page.wait_for_timeout(1500)
        return "passed", f"added a file to '{tgt}'"
    if do == "press":
        if str(val or "Enter").lower().endswith("enter"):
            hooks["sent"] = True
        page.keyboard.press(str(val or "Enter"))
        page.wait_for_timeout(700)
        return "passed", f"pressed {val}"
    if do == "expect_text":
        try:
            readable(page, val).first.wait_for(state="visible", timeout=wait_ms)
            return "passed", f"'{val}' is on the page"
        except Exception:
            if ERRORISH.search(str(val or "")):                                        # the test expected an error message in its own words: accept the page's own error message
                shown = visible_error(page)
                if shown:
                    return "passed", f"the page shows an error message: “{shown}” (the test said “{val}”; the wording differs, which is fine)"
            extra = 0
            while extra < 12 and _busy(page):                                           # the page is still loading (a spinner is showing): a slow answer is not a missing one
                page.wait_for_timeout(1000)
                extra += 1
                if readable(page, val).count():
                    return "passed", f"'{val}' is on the page (it appeared after {wait_ms // 1000 + extra} s, the page was still loading)"
            if page_says(page, val):                                                    # the words are there, only broken over two lines or split by styling
                return "passed", f"'{val}' is on the page (shown over more than one line)"

            def text_found():
                loc = readable(page, val)
                return (loc.first, f"'{val}' is shown") if loc.count() or page_says(page, val) else (None, "")
            loc, how = reveal(page, val, hooks=hooks, look=text_found)
            if loc:
                return "passed", how
            return "failed", f"the text '{val}' did not appear within {wait_ms // 1000 + extra} s" + (" (the page was still loading)" if extra >= 12 else "") + ", also not behind a menu or panel"
    if do == "submit_form":
        if not (hooks or {}).get("allow_write"):
            return "skipped", "sending a form writes data and test data is not allowed (read-only)"
        box = page.locator("[role=dialog],[role=alertdialog],dialog,[aria-modal=true]")
        scope = box.last if box.count() else page.locator("form").first
        try:
            fields = scope.locator("input:not([type=hidden]):visible,textarea:visible,select:visible,[contenteditable=true]:visible").count() if (box.count() or page.locator("form").count()) else 0
        except Exception:                                              # noqa: BLE001
            fields = 0
        if not fields:
            return "skipped", NOT_A_FORM_TEXT
        cands = scope.locator("button:visible,input[type=submit]:visible,[role=button]:visible")
        pick, label = None, ""
        for i in range(cands.count() - 1, -1, -1):                     # the main action sits last (to the right of Cancel)
            el = cands.nth(i)
            try:
                txt = (el.inner_text() or el.get_attribute("value") or el.get_attribute("aria-label") or "").strip()
            except Exception:                                          # noqa: BLE001
                continue
            if txt and not CANCELISH.search(txt):
                pick, label = el, txt
                break
        if pick is None:
            return "failed", "could not find the form's main button"
        if DESTRUCTIVE.search(label) or GATE.search(label):
            return "skipped", f"'{label}' could destroy or send data, or is a human decision, so Atlas never presses it"
        hooks["refused"] = False
        try:
            if pick.evaluate("e => !!e.disabled || e.getAttribute('aria-disabled') === 'true'"):
                hooks["refused"] = True
                return "passed", f"the main button '{label}' is disabled while the form is empty: the product refuses it"
        except Exception:                                              # noqa: BLE001
            pass
        pick.click(timeout=6000)
        hooks["sent"] = True
        page.wait_for_timeout(1200)
        return "passed", f"pressed '{label}' on the empty form"
    if do == "expect_refused":
        if (hooks or {}).get("refused"):
            return "passed", "the product refused the empty form (its button was disabled)"
        try:
            ev = page.evaluate("""() => {
              const vis = e => { const r = e.getBoundingClientRect(), c = getComputedStyle(e); return r.width > 0 && r.height > 0 && c.visibility !== 'hidden' && c.display !== 'none'; };
              const bad = [...document.querySelectorAll('input,textarea,select')].filter(vis).some(e => (e.validity && !e.validity.valid) || e.getAttribute('aria-invalid') === 'true');
              const dlg = [...document.querySelectorAll('[role=dialog],[role=alertdialog],dialog,[aria-modal=true]')].some(vis);
              return {bad, dlg};
            }""")
        except Exception:                                              # noqa: BLE001
            ev = {"bad": False, "dlg": False}
        shown = visible_error(page)
        if ev["bad"]:
            return "passed", "a field is marked invalid: the product refused the empty form"
        if shown:
            return "passed", f"the page shows a message: “{shown}”"
        if ev["dlg"]:
            return "passed", "the form is still open and nothing was saved"
        return "failed", "the empty form was accepted: no field was marked invalid, no message appeared and the form closed"
    if do == "expect_healthy":
        said, body = _crash_words(page)
        before = hooks.get("crash_before")
        new = list(said - (before or Counter()))
        if new:
            return "failed", f"the page shows a crash message after this input: “{new[0]}”"
        if said:
            return "skipped", f"{NOT_JUDGED}: the page showed “{next(iter(said))}” already before anything was typed, so it is not known what the input did"
        return ("failed", "the page went blank after this input") if _is_blank(page, body) else ("passed", "the page still works after this input")
    if do == "expect_invalid":
        loc, how = _find(page, tgt, hooks, field=True)
        if not loc:
            return "failed", f"could not find {how}"
        try:
            bad = loc.evaluate("e => !!e.validity && !e.validity.valid || e.getAttribute('aria-invalid') === 'true'")
            why = loc.evaluate("e => e.validationMessage || ''")
        except Exception as exc:                                       # noqa: BLE001
            return "failed", f"could not read the field: {str(exc).splitlines()[0][:80]}"
        return ("passed", f"the field refuses it ({why or 'marked invalid'})") if bad else _refusal(page, loc, how, tgt, hooks)
    if do == "expect_valid":
        loc, how = _find(page, tgt, hooks, field=True)
        if not loc:
            return "failed", f"could not find {how}"
        try:
            bad = loc.evaluate("e => !!e.validity && !e.validity.valid || e.getAttribute('aria-invalid') === 'true'")
            why = loc.evaluate("e => e.validationMessage || ''")
            got, kind, odd = loc.evaluate("e => [e.value || '', e.type || '', !!e.validity && (e.validity.patternMismatch || e.validity.stepMismatch)]")
        except Exception as exc:                                       # noqa: BLE001
            return "failed", f"could not read the field: {str(exc).splitlines()[0][:80]}"
        want = str(val or "")
        filler = len(want) > 0 and want == "x" * len(want)             # made-up text of a given length
        if bad and (odd or filler and len(got) >= len(want)):
            return "skipped", f"{NOT_JUDGED}: the field marks this made-up value as invalid ({why or 'its form'}); it may want another kind of value, so the limit is not shown to be the reason"
        if bad:
            return "failed", f"{how} refused a value that is exactly at the allowed limit ({why or 'marked invalid'})"
        if want and got != want:
            if kind == "number":
                try:
                    if float(got) == float(want):
                        return "passed", "the value at the limit is accepted"
                except ValueError:
                    pass
                return "failed", f"{how} did not keep the value at the limit: typed {want}, it holds “{got}”"
            if got and want.startswith(got):
                return "failed", f"{how} cut the value short: it kept {len(got)} of {len(want)} characters, although this length is allowed"
            return "skipped", f"{NOT_JUDGED}: the field kept only some of the characters typed, so it is not known if this length is allowed"
        return "passed", "the value at the limit is accepted"
    if do == "expect_no_text":
        if seen_text(page, val).count():
            return "failed", f"the page still shows “{val}”, but after this step it should not"
        return "passed", f"'{val}' is not shown"
    if do == "expect_url":
        deadline = time.time() + wait_ms / 1000
        while time.time() < deadline:
            u = urlparse(page.url)
            if str(val) in (u.path + ("?" + u.query if u.query else "")) or re.search(str(val), page.url):
                return "passed", f"address contains {val}"
            page.wait_for_timeout(400)
        return "failed", f"the address is {place_of(page.url)}, not {val}"
    if do == "expect_visible":
        loc, how = _find(page, tgt, hooks)
        return ("passed", f"{how} is visible") if loc else ("failed", f"{how}")
    if do == "wait":
        page.wait_for_timeout(int(min(float(val or 1), 5) * 1000))
        return "passed", "waited"
    return "failed", f"unknown step '{do}'"


OPENS = re.compile(r"^\+?\s*(new|add|create|upload|import|attach)\b", re.I)
READ_ONLY = "(read-only)"


SIGN_OUT_NAME = re.compile(r"^\W*(?:log[ -]?(?:out|off)|sign[ -]?out)\b", re.I)
CONTROL_JS = """e => { const c = e.closest('a,button,input,summary,[role=button],[role=menuitem],[role=link]') || e; const a = c.closest('a[href]');
  return {names: [c.getAttribute('aria-label'), c.getAttribute('title'), c.value, c.innerText], href: a ? a.href : ''}; }"""


def signs_out(loc, label):
    """Would pressing this end the session? Told by the name the test uses, the name the control has, and where its link goes."""
    if SIGN_OUT_NAME.search(label):
        return True
    try:
        c = loc.evaluate(CONTROL_JS)
    except Exception:                                                  # noqa: BLE001
        return False
    return any(SIGN_OUT_NAME.search(str(n)) for n in c["names"] if n) or readguard.sign_out_address(c["href"])


def _signout_note(what):
    return f"{what} signs the test user out, and that needs your permission (Settings > Permissions > Sign-out check), so it was not done {READ_ONLY}"


def open_only(page, loc, tgt, label, how):
    """Read-only mode and a button like "New tender": it usually only opens a form, which is safe to look at. It is pressed while the browser stops every request that could save
    something. A button inside a form, or one that tries to save at once, stays not done."""
    no = f"'{tgt}' writes data and test data is not allowed {READ_ONLY}"
    try:
        inside = bool(loc.evaluate("e => !!e.closest('form,[role=dialog],[role=alertdialog],dialog,[aria-modal=true]')"))
    except Exception:                                                  # noqa: BLE001
        inside = True
    if inside or not OPENS.search(label):
        return "skipped", no
    stopped = []

    def only_reads(route):
        if route.request.method in ("GET", "HEAD", "OPTIONS", "QUERY"):
            return route.fallback()
        stopped.append(route.request.url)
        return route.abort()
    page.context.route("**/*", only_reads)                             # a popup counts too
    try:
        loc.click(timeout=6000)
        page.wait_for_timeout(1200)
    finally:
        page.context.unroute("**/*", only_reads)
    if stopped:
        return "skipped", f"'{tgt}' saves something at once, so the browser stopped it {READ_ONLY}"
    return "passed", f"clicked {how} (only to open it)"


def _held_note(requests):
    return f"Atlas stopped a request that could save something ({', '.join(dict.fromkeys(requests))[:160]}), so this is not judged {READ_ONLY}"


def run_flow(page, base, steps, progress=None, shot=None, hooks=None):
    """Run the steps until one fails. Returns a result dict with the evidence a bug report needs.

    A project that may not create test records runs behind the read-only guard (readguard.py): a request that could save something never
    reaches the site, and a test with such a request is not judged (`held`). Its page is left when the steps are done; `last` keeps what it showed."""
    hooks = {} if hooks is None else hooks
    if hooks.get("allow_write") or getattr(page, "context", None) is None:          # (no context: not a browser page, so there is nothing to guard)
        readguard.may_write(page)
        return _run_steps(page, base, steps, progress, shot, hooks, None)
    guard = readguard.guard_of(page.context)
    guard.base, guard.page, guard.held, guard.dropped = base, page, [], []
    guard.outs, guard.no_signout = [], not hooks.get("allow_signout")
    before = list(page.context.pages)
    hooks["guard"] = guard
    try:
        with guard:
            try:
                return _run_steps(page, base, steps, progress, shot, hooks, guard)
            finally:
                guard.settle()
                guard.leave(page)                                      # still closed: what is saved on the way out is stopped
                for p in [p for p in page.context.pages if p not in before]:
                    try:
                        p.close()
                    except Exception:                                  # noqa: BLE001
                        pass
    finally:
        hooks.pop("guard", None)
        guard.page, guard.no_signout = None, False


def _run_steps(page, base, steps, progress, shot, hooks, guard):
    bad, net, console, allcalls, dead_docs = [], [], [], [], set()          # dead_docs: pages that answered an error when opened

    def on_resp(r):
        try:
            if r.status >= 400 and r.request.resource_type == "document" and r.frame == page.main_frame:
                dead_docs.add(api_path(r.url, base).split("?")[0].rstrip("/"))
            if is_site_api(r.url, base) and r.request.resource_type in ("fetch", "xhr"):
                allcalls.append({"m": r.request.method, "p": api_path(r.url, base)[:120], "s": r.status})
                if r.status >= 500:
                    bad.append({"method": r.request.method, "path": api_path(r.url, base), "status": r.status})
                if r.status >= 400:
                    net.append({"method": r.request.method, "path": api_path(r.url, base), "status": r.status})
        except Exception:
            pass

    def on_console(m):
        try:
            if m.type == "error":
                console.append(m.text[:300])
        except Exception:
            pass

    def on_pageerror(e):
        console.append(("Uncaught: " + str(e))[:300])

    def on_reqfail(r):
        try:
            if is_site_api(r.url, base) and r.resource_type in ("fetch", "xhr"):
                net.append({"method": r.method, "path": api_path(r.url, base), "status": 0, "failure": str(r.failure)[:120]})
        except Exception:
            pass
    page.on("response", on_resp)
    page.on("console", on_console)
    page.on("pageerror", on_pageerror)
    page.on("requestfailed", on_reqfail)
    out, ok, evidence, healed, frames, last_jpeg = [], True, {}, [], [], None
    stopped = False
    for i, st in enumerate(steps):
        if hooks.get("should_stop") and hooks["should_stop"]():                     # the tester pressed Stop: do not run the remaining steps
            stopped, ok = True, False
            out.append({"n": i + 1, "do": st.get("do"), "target": st.get("target"), "value": st.get("value"), "status": "skipped", "detail": "stopped by you", "ms": 0})
            break
        t0 = time.time()
        c0, k0 = len(allcalls), len(console)
        hooks["healed_now"] = None
        try:
            at = place_of(page.url) if i else ""                                  # the page this step acts on (the coverage list counts per page)
        except Exception:                                                     # noqa: BLE001
            at = ""
        n_held, n_outs = (len(guard.held), len(guard.outs)) if guard else (0, 0)
        if guard and st.get("do") == "goto":
            guard.leave(page)
            guard.from_load = True
        try:
            status, detail = do_step(page, base, st, hooks=hooks)
            if guard:
                guard.settle(page)
                if i == 0:
                    guard.collect(page)
                    guard.dropped.clear()                             # what an earlier test left behind is not part of this one
        except NeedsTester:
            raise                                                             # a helper browser hands the whole test back to the main browser
        except Exception as exc:                                              # noqa: BLE001
            status, detail = "failed", str(exc).split("\n")[0][:200]
        if guard:
            guard.settle()
            if len(guard.outs) > n_outs:                                # its page would have signed us out: not asked for
                status, detail = "skipped", _signout_note(f"the address {guard.outs[n_outs].split(' ', 1)[1]}")
            elif len(guard.held) > n_held:
                status, detail = "skipped", _held_note(guard.held[n_held:])
            elif status == "failed" and guard.collect(page):               # a page was left and its save was stopped: what is missing now may be what it saved
                guard.held.append(guard.dropped[0])
                status, detail = "skipped", _held_note(guard.dropped[:1])
        if status in ("failed", "passed") and any(NOT_A_FORM_TEXT in x["detail"] for x in out):     # there was no form: what comes after says nothing about the product
            status, detail = "skipped", "not judged: there was no form to send"
        if status == "failed" and any(READ_ONLY in x["detail"] for x in out):         # it needed what a skipped step would have done: that says nothing about the product
            status, detail = "skipped", "not judged: an earlier step was not allowed, and this one builds on it"
        rec = {"n": i + 1, "do": st.get("do"), "target": st.get("target"), "value": st.get("value"), "status": status, "detail": detail, "ms": int((time.time() - t0) * 1000), **({"at": at} if at else {})}
        if hooks.get("healed_now"):
            rec["healed"] = hooks["healed_now"]
            healed.append({"n": i + 1, **hooks["healed_now"]})
        out.append(rec)
        if progress:
            progress.emit({"kind": "step", "n": i + 1, "of": len(steps), "do": st.get("do"), "target": st.get("target") or st.get("value") or "", "status": status, "detail": detail})
        jpeg = None
        try:
            jpeg = page.screenshot(type="jpeg", quality=55)
        except Exception:
            pass
        if shot and jpeg:
            shot(jpeg, f"step {i + 1}: {st.get('do')}")
        if jpeg:
            last_jpeg = jpeg
            frames.append({"n": i + 1, "label": f"{st.get('do')} {st.get('target') or st.get('value') or ''}".strip()[:70], "status": status, "jpeg": jpeg,
                           "url": page.url, "ms": rec["ms"], "calls": allcalls[c0:][:6], "console": console[k0:][:3], "detail": detail})
        if status == "failed":
            ok = False
            rec["hint"] = page_hint(page)
            evidence = {"screenshot": jpeg, "url": page.url, "failed_step": i + 1}
            break
    for ev, fn in (("response", on_resp), ("console", on_console), ("pageerror", on_pageerror), ("requestfailed", on_reqfail)):
        try:
            page.remove_listener(ev, fn)
        except Exception:
            pass
    last = None
    if guard:
        try:
            last = {"url": page.url, "text": page.inner_text("body")[:3000]}
        except Exception:                                              # noqa: BLE001
            last = {"url": page.url, "text": ""}
        n_held = len(guard.held)
        guard.leave(page)                                              # what is saved on the way out (on blur, on unload) is stopped here
        if len(guard.held) > n_held and out and out[-1]["status"] == "passed":
            out[-1].update(status="skipped", detail=_held_note(guard.held[n_held:]))
    if ok and last_jpeg and "screenshot" not in evidence:
        evidence = {"screenshot": last_jpeg, "url": page.url}                   # the proof of a pass: how the page looked at the end
    evidence.update(console=console[:8], network=net[:10])
    here = api_path(evidence.get("url") or "", base).split("?")[0].rstrip("/")
    if here in dead_docs:
        evidence["dead"] = here
    if not ok and "screenshot" not in evidence:
        evidence["screenshot"] = None
    return {"ok": ok and not bad, "stopped": stopped, "steps_ok": ok, "steps": out, "api_errors": bad[:6], "evidence": evidence, "healed": healed, "frames": frames[-30:],
            "held": list(guard.held) + list(guard.outs) if guard else [], "last": last}
