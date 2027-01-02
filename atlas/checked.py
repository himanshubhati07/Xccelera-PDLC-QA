"""What each whole-site check really did.

Such a check returns "passed" although it has findings, or although it left something out (a page that did not open, a
tool that was missing, a limit that was reached), so the status alone proves nothing. Each check reports here, for every
finding code and place: ok, found, not checked, or n/a (there is nothing of that kind to check). Verifying bugs, the
compliance report, the test case table and the test map all read this one record. A code that nobody reported was not
checked, and neither was anything in an old run without the record.

A place is a page path, or "*" for something that is true of the whole site."""
import contextlib
import re
import threading

# the whole-site test types, and how strong each mark is when one place gets two (a place that was partly left out is not proven)
TYPES = ("pagecheck", "sitecheck", "crossbrowser", "visual", "authcheck", "signupcheck", "loadcheck", "seccheck", "compliance", "revokecheck")
RANK = {"na": 0, "ok": 1, "found": 2, "not": 3}
_local = threading.local()


def bug_key(card):
    """The key under which a finding becomes a bug: the same page problem on 8 pages is ONE bug, each broken rule, link or message is its own."""
    w, dev, key = card.get("where") or {}, card.get("developer") or {}, card["key"]
    if w.get("feature") not in ("page quality", "site health"):
        return f"api:{key}:{w.get('endpoint', '')}"
    detail = str(dev.get("detail", ""))
    if key in ("s_link", "s_ext"):
        return f"page:{key}:{detail[:80]}"
    if key == "p_console":
        return f"page:{key}:" + re.sub(r"\d+", "#", detail)[:80]
    if key.startswith("p_axe"):
        rule = axe_rule(detail)
        return f"page:{key}:{rule}" if rule else f"page:{key}"
    return f"page:{key}"


def axe_rule(text):
    """The accessibility rule named in a finding's detail: "... (color-contrast, 3 place(s)...)" -> "color-contrast"."""
    m = re.search(r"\(([a-z0-9-]+), \d+ place\(s\)", str(text or ""))
    return m.group(1) if m else ""


class Recorder:
    def __init__(self):
        self.codes, self.fine, self.missed = {}, set(), set()

    def put(self, code, place, state):
        places = self.codes.setdefault(code, {})
        if RANK[state] >= RANK.get(places.get(place), -1):
            places[place] = state

    def result(self, cards):
        """The record to save with the result. Every finding counts, also those beyond the number of cards that become bugs."""
        for c in cards or []:
            self.put(c["key"], (c.get("where") or {}).get("endpoint") or "*", "found")
        return {"codes": self.codes, "keys": sorted({bug_key(c) for c in cards or []}), "fine": sorted(self.fine - self.missed)}


@contextlib.contextmanager
def recording():
    before, _local.rec = getattr(_local, "rec", None), Recorder()
    try:
        yield _local.rec
    finally:
        _local.rec = before


def _mark(codes, place, state):
    rec = getattr(_local, "rec", None)
    if rec:
        for code in (codes,) if isinstance(codes, str) else codes:
            rec.put(code, place, state)


def ok(codes, place="*"):
    _mark(codes, place, "ok")


def skip(codes, place="*"):
    _mark(codes, place, "not")


def found(codes, place="*"):
    _mark(codes, place, "found")


def na(codes, place="*"):
    _mark(codes, place, "na")


def forget(place):
    """A page that is looked at again (the site had signed us out) is judged by the second look only."""
    rec = getattr(_local, "rec", None)
    for places in (rec.codes.values() if rec else ()):
        places.pop(place, None)


def link(name, fine):
    """A link was fetched and answers (fine), or was left out or refused (not fine): a broken-link bug is about one link."""
    rec = getattr(_local, "rec", None)
    if rec:
        (rec.fine if fine else rec.missed).add(name)


def link_missed(name):
    rec = getattr(_local, "rec", None)
    return bool(rec and name in rec.missed)


def state(records, code):
    """What the records together say about one code: "found", "not" (something was left out), "ok", "na", or None (never looked at)."""
    seen = {s for r in records for s in ((r or {}).get("codes") or {}).get(code, {}).values()}
    return next((s for s in ("found", "not", "ok", "na") if s in seen), None)


def _marks(result):
    return {s for places in (((result or {}).get("checked") or {}).get("codes") or {}).values() for s in places.values()}


def unproven(result, kind=None):
    """True for a whole-site check that says "passed" with nothing to show for it: an old run without the record, or one that
    left everything out. kind = the test type, for results saved without one. Counts, scores and CI do not take it as a pass."""
    if (result or {}).get("status") != "passed" or (kind or result.get("type")) not in TYPES:
        return False
    marks = _marks(result)
    return not (marks & {"ok", "found"} or marks == {"na"})


def judged(result, kind=None):
    """A saved result as every count, chip, export and sentence has to read it: a "passed" that unproven() refuses reads "unproven",
    which is neither a pass nor a failure. A copy: the saved run is not changed. THE place that decides this; ask here, not the raw status."""
    return {**result, "status": "unproven"} if unproven(result, kind) else result


def judged_run(run, kinds=None):
    """A copy of a saved run with every result read by judged(). kinds = {item id: test type} of the suite, for results saved without one."""
    run = run or {}                                           # no run yet: no results
    return {**run, "results": [judged(x, (kinds or {}).get(x.get("item"))) for x in run.get("results") or []]}


def label(status):
    """The words a person reads for a result status."""
    return "not proven" if status == "unproven" else str(status or "").replace("_", " ")


def left_out(result):
    """True when a whole-site check says it left a part out."""
    return "not" in _marks(result)


def proven(record, code, place):
    """True when this code was really checked at this place (or for the whole site)."""
    places = ((record or {}).get("codes") or {}).get(code, {})
    return places.get(place, places.get("*")) in ("ok", "found")
