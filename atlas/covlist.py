"""The coverage list: every page, button, field, tab, upload and API that exploring found, and what really happened to each one.
  tested    a step or check that actually ran used it
  not_run   a test names it, but that step has not run (or was skipped)
  blocked   Atlas will not or could not use it, with the reason
  no_test   nothing uses it
Pure data: worked out each time from the saved map, the test suite and the saved runs. Opening a page while exploring is NOT a test."""
import csv
import io
import functools
import re

from core import norm_path
from flowrun import DESTRUCTIVE, GATE, WRITE

STATES = ("tested", "not_run", "no_test", "blocked")
WORDS = {"tested": "Tested", "not_run": "Has a test, not run", "no_test": "No test", "blocked": "Blocked"}
RAN = ("passed", "failed")
DOES = {"button": ("click",), "tab": ("click",), "field": ("fill", "click", "select"), "upload": ("upload",)}
SIGN_OUT = re.compile(r"log.?out|sign.?out", re.I)


def _key(t):
    return re.sub(r"\s+", " ", str(t or "")).strip().strip("*:+… ").casefold()


@functools.lru_cache(maxsize=20000)
def _place(p):
    return norm_path(str(p or "/").split("?")[0]).rstrip("/") or "/"


def _rows_by_name(btns):
    """Maps saved before rows were marked: four or more buttons that start with the same two words are one button repeated per record."""
    by = {}
    for b in btns:
        w = b["text"].split()
        if len(w) > 2 and not b.get("grp"):
            by.setdefault(" ".join(w[:2]).casefold(), set()).add(b["text"])
    return {t: f"name:{k}" for k, v in by.items() if len(v) >= 4 for t in v}


class _List:
    def __init__(self):
        self.items, self.by, self.pages, self.named = [], {}, {}, {}

    def add(self, kind, page, label, names=(), group="", **extra):
        label = re.sub(r"\s+", " ", str(label or "")).strip()
        if not label:
            return None
        ids = [(kind, page, _key(n)) for n in (label, *names) if _key(n)]
        it = self.by.get((kind, page, "g:" + group)) if group else None
        it = it or next((self.by[i] for i in ids if i in self.by), None)
        if not it:
            it = {"kind": kind, "page": page, "label": label, "names": set(), "status": "no_test", "reason": "", "tests": [], **extra}
            self.items.append(it)
        if group:
            self.by[(kind, page, "g:" + group)] = it
        if kind == "page":
            self.pages.setdefault(page, it)
            self.named.setdefault(_key(label), page)
        for i in ids:
            self.by.setdefault(i, it)
            it["names"].add(i[2])
        return it

    def find(self, do, page, target):
        for kind, ways in DOES.items():
            if do in ways:
                it = self.by.get((kind, page, _key(target))) or self.by.get((kind, "(menu)", _key(target)))
                if it:
                    return it
        return None


def _surface(L, page, sf, via, pages_by_name, menu):
    btns = [b for b in sf.get("btns", []) if b.get("text")]
    old = _rows_by_name(btns)
    for b in btns:
        if b.get("inNav") and b["text"] in menu:
            if _key(b["text"]) not in pages_by_name:                       # a menu entry is the page it opens, which is listed already
                L.add("button", "(menu)", b["text"], disabled=b.get("disabled"))
            continue
        if ("tab", page, _key(b["text"])) in L.by:
            continue
        it = L.add("button", page, b["text"], group=b.get("grp") or old.get(b["text"], ""), via=via, disabled=b.get("disabled"), in_form=bool(b.get("inDialog")))
        if it and not b.get("disabled"):
            it["disabled"] = False
    for b in sf.get("boxes", []):
        L.add("field", page, b.get("label") or b.get("placeholder") or b.get("name") or b.get("type") or b.get("tag"),
              names=(b.get("placeholder"), b.get("name")), via=via, disabled=b.get("readonly"))
    for c in sf.get("checks", []):
        L.add("field", page, c.get("label"), via=via)
    for f in sf.get("files", []):
        L.add("upload", page, f.get("label") or f.get("name") or "file", names=("file",), via=via)


def _inventory(d):
    L = _List()
    pages_by_name = {_key(s.get("name")) for s in d.get("screens", [])}
    screens, on = d.get("screens", []), {}
    for sc in screens:
        for t in {b.get("text") for b in (sc.get("surfaces") or {}).get("btns", []) if b.get("inNav")}:
            on[t] = on.get(t, 0) + 1
    menu = {t for t, n in on.items() if n >= min(3, max(2, len(screens)))}          # the same on several pages; a side panel of one page belongs to that page
    for sc in screens:
        page = _place(sc.get("path")) if not sc.get("via") else str(sc.get("route") or sc.get("path"))
        p = L.add("page", page, sc.get("name") or page)
        if p is None:
            continue
        if sc.get("error") or sc.get("denied"):
            p["status"], p["reason"] = "blocked", "the page did not open: " + str(sc.get("error") or "no permission")
            continue
        for t in sc.get("tabs") or []:                                      # first, so the button that is a tab is not listed a second time
            L.add("tab", page, t.get("name"))
        _surface(L, page, sc.get("surfaces") or {}, "", pages_by_name, menu)
        for t in sc.get("tabs") or []:
            for n in t.get("buttons", []):
                L.add("button", page, n, via=t.get("name"))
            for n in t.get("fields", []):
                L.add("field", page, n, via=t.get("name"))
        for x in list(sc.get("deep") or []) + list(sc.get("inside") or []):
            _surface(L, page, x, " › ".join(x.get("path") or [x.get("via", "")]), pages_by_name, menu)
            for n in x.get("tabs", []):
                L.add("tab", page, n)
        for x in sc.get("left") or []:                                      # seen but not looked into: say why
            it = L.add("button", page, x.get("label"))
            if it:
                it["not_explored"] = x.get("why", "")
    for e in d.get("endpoints", []):
        L.add("api", "(api)", f"{e['method']} {e['path']}", method=e["method"])
    return L


def _walk(L, steps, item_id, mark):
    """Follow a test's steps, keeping track of the page each one is on, and call mark(listed thing, step)."""
    here = "/"
    for st in steps or []:
        do, target = st.get("do"), st.get("target") or (st.get("value") if st.get("do") == "click" else "")
        if st.get("at"):
            here = _place(st["at"])
        elif do == "goto":
            here = _place(st.get("value"))
        it = None if do == "goto" else L.find(do, here, target)
        if it:
            mark(it, st, item_id)
        page = L.pages.get(here)
        if page and do not in (None, "wait"):                               # a check or an action on a page tests that page too
            mark(page, st, item_id)
        if do == "click" and not st.get("at") and _key(target) in L.named and (not it or it["page"] == "(menu)"):
            here = L.named[_key(target)]                                    # a click on a menu entry opens that page


def _set(it, status, item_id, reason=""):
    if item_id and item_id not in it["tests"]:
        it["tests"].append(item_id)
    if it["status"] == "tested" or (it["status"] == "blocked" and status != "tested"):
        return
    it["status"], it["reason"] = status, reason


def _ran(it, st, item_id):
    if st.get("status") in RAN and not str(st.get("detail", "")).startswith("could not find"):
        _set(it, "tested", item_id)
    else:
        _set(it, "not_run", item_id, st.get("detail") or f"the step was {st.get('status') or 'not run'}")


def _planned(it, st, item_id):
    _set(it, "not_run", item_id, "it has not been run yet")


def _api_key(L, text):
    m = re.search(r"\b(GET|POST|PUT|PATCH|DELETE|HEAD)\s+(\S+)", str(text or ""))
    if not m:
        return None
    idx = getattr(L, "_api_index", None)
    if idx is None or idx[0] != len(L.items):                   # one lookup table instead of a walk over every item per case (a big site has thousands)
        table = {}
        for i in L.items:
            if i["kind"] == "api":
                table.setdefault((i["method"], _place(i["label"].split(" ", 1)[1])), i)       # the first match wins, as before
        idx = L._api_index = (len(L.items), table)
    return idx[1].get((m.group(1), _place(m.group(2))))


def build(d, suite, runs=(), allow_write=False, cases=None, families=None):
    """d: the saved map; suite: the test items; runs: saved runs, oldest first; cases: {API case id: 'METHOD /path'};
    families: testgen.families() - an address that is the same call for another record is covered through its family's samples."""
    L, cases = _inventory(d or {}), cases or {}
    for item in suite:                                                      # what has a test
        _walk(L, item.get("steps"), item.get("id"), _planned)
        for cid_ in item.get("cases", []):
            it = _api_key(L, cases.get(cid_))
            if it:
                _planned(it, {}, item.get("id"))
        for e in item.get("endpoints", []):
            it = _api_key(L, e)
            if it:
                _planned(it, {}, item.get("id"))
    for run in runs:                                                        # what really ran
        for r in run.get("results", []):
            if r.get("status") in ("skipped", "blocked", "waiting"):
                for st in r.get("steps") or []:
                    if st.get("status") in RAN:
                        _walk(L, r["steps"], r.get("item"), _ran)
                        break
                continue
            _walk(L, r.get("steps"), r.get("item"), _ran)
            for got in (r.get("case_status") or {}).values():
                it = _api_key(L, got.get("endpoint"))               # the call that ran, whatever the id means today
                if it and got.get("status") in RAN:
                    _set(it, "tested", r.get("item"))
            for line in (r.get("proof") or {}).get("lines", []):
                it = _api_key(L, line)
                if it:
                    _set(it, "tested", r.get("item"))
                m = re.match(r"(/\S*) opened in ", line)                    # the page quality check measured this page
                if m:
                    for i in L.items:
                        if i["kind"] == "page" and i["page"] == _place(m.group(1)):
                            _set(i, "tested", r.get("item"))
    for p, fm in (families or {}).items():                                  # tested through samples with exactly the same reply
        if p in fm["samples"]:
            continue
        it = _api_key(L, f"GET {p}")
        if not it or it["status"] == "tested":
            continue
        reps = [x for x in (_api_key(L, f"GET {q}") for q in fm["samples"]) if x]
        done = next((x for x in reps if x["status"] == "tested"), None)
        if done:
            _set(it, "tested", (done["tests"] or [None])[0], "")
            it["reason"] = f"tested through {len(fm['samples'])} samples that give exactly the same reply ({fm['template']})"
        elif reps and reps[0]["status"] != "no_test":
            _set(it, reps[0]["status"], (reps[0]["tests"] or [None])[0], f"covered by its samples ({fm['template']}), which have not run yet")
    for it in L.items:                                                      # why the rest is not tested
        if it["status"] == "tested":
            continue
        label, why = it["label"], ""
        if it["kind"] == "button" and (DESTRUCTIVE.search(label) or SIGN_OUT.search(label)):
            why = "Atlas never presses this: it deletes, sends, pays, publishes or signs out"
        elif it["kind"] == "button" and GATE.search(label):
            why = "an approval: you decide it"
        elif it["kind"] == "button" and it.get("in_form") and WRITE.search(label) and not allow_write:
            why = "it saves data and test records are not allowed"
        elif it["kind"] == "api" and it["method"] == "DELETE":
            why = "Atlas never sends a delete"
        elif it["kind"] == "api" and it["method"] != "GET" and not allow_write:
            why = "it can save data and test records are not allowed"
        elif it.get("disabled"):
            why = "greyed out or read-only when Atlas looked"
        if why:
            it["status"], it["reason"] = "blocked", why
        elif it["status"] == "no_test" and it.get("not_explored"):
            it["reason"] = "not looked inside: " + it["not_explored"]
    for it in L.items:
        names = it.pop("names")
        it["count"] = max(1, len(names)) if it["kind"] == "button" else 1
        it["tests"] = it["tests"][:6]
        for k in ("disabled", "in_form", "method", "not_explored"):
            it.pop(k, None)
    n = lambda xs: {s: sum(1 for i in xs if i["status"] == s) for s in STATES} | {"all": len(xs)}             # noqa: E731
    return {"items": L.items, "totals": n(L.items), "by_kind": {k: n([i for i in L.items if i["kind"] == k]) for k in ("page", "button", "field", "tab", "upload", "api")},
            "pages_left": (d or {}).get("left_pages", []) + [{"path": s.get("path", ""), "label": s.get("name", ""), "why": s["thin"]} for s in (d or {}).get("screens", []) if s.get("thin")], "explored_at": (d or {}).get("at")}


def as_csv(cov):
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["Kind", "Page", "Name", "Same button on several rows", "Status", "Why", "Tests"])
    safe = lambda v: "'" + v if str(v).startswith(("=", "+", "-", "@")) else v                                 # noqa: E731  (a spreadsheet would run it)
    for i in cov["items"]:
        w.writerow([i["kind"], safe(i["page"]), safe(i["label"]), i["count"] if i["count"] > 1 else "", WORDS[i["status"]], safe(i["reason"]), " ".join(i["tests"])])
    for p in cov["pages_left"]:
        w.writerow(["page", safe(p.get("path", "")), safe(p.get("label", "")), "", "Not fully explored", safe(p.get("why", "")), ""])
    return out.getvalue()


def summary(cov):
    t = cov["totals"]
    return (f"{t['all']} things found: {t['tested']} tested, {t['not_run']} with a test that has not run, {t['no_test']} with no test, {t['blocked']} blocked."
            + (f" {len(cov['pages_left'])} pages were seen and not fully explored." if cov["pages_left"] else ""))
