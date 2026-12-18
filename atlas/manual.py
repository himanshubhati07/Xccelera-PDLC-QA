"""Manual testing data: the tester's own test cases, execution results (Pass / Fail / Blocked / Not applicable), review and approval, edits to AI-written cases,
requirement links and exploratory session notes. One file per project: manual.json. Pure data helpers, no network.
"""
import time

from core import load_json, save_json, slug

APPROVAL = ("draft", "in_review", "approved", "rejected")
RESULTS = ("pass", "fail", "blocked", "na")
EDITABLE = ("scenario", "module", "preconditions", "steps", "expected", "priority", "test_data")
PRIORITIES = ("P0", "P1", "P2", "P3")


def default():
    return {"cases": {}, "own": [], "results": {}, "settings": {"require_approval": False}, "requirements": [], "sessions": []}


def load(folder):
    d = load_json(folder / "manual.json", None) or {}
    return {**default(), **d, "settings": {**default()["settings"], **(d.get("settings") or {})}}


def save(folder, d):
    save_json(folder / "manual.json", d)


def _clip(v, n):
    return str(v or "").strip()[:n]


def add_own(d, f, by=""):
    """A test case the tester wrote. IDs are MT-001, MT-002, ..."""
    steps = [x.strip() for x in (f.get("steps") if isinstance(f.get("steps"), list) else str(f.get("steps") or "").splitlines()) if str(x).strip()][:40]
    title = _clip(f.get("scenario") or f.get("title"), 200)
    if not title or not steps:
        raise ValueError("a test case needs a title and at least one step")
    cid = f"MT-{len(d['own']) + 1:03d}"
    pr = f.get("priority") if f.get("priority") in PRIORITIES else "P2"
    d["own"].append({"id": cid, "scenario": title, "module": _clip(f.get("module"), 80) or "Manual", "preconditions": _clip(f.get("preconditions"), 400), "steps": [_clip(x, 300) for x in steps],
                     "expected": _clip(f.get("expected"), 600), "priority": pr, "test_data": _clip(f.get("test_data"), 300), "created": int(time.time()), "by": _clip(by, 60)})
    d["cases"].setdefault(cid, {})["approval"] = "draft"
    return cid


def edit(d, case, f):
    """Change the words of a case. Only text fields; automation steps are never touched."""
    own = next((c for c in d["own"] if c["id"] == case), None)
    clean = {}
    for k in EDITABLE:
        if k in f:
            v = f[k]
            if k == "steps":
                v = [_clip(x, 300) for x in (v if isinstance(v, list) else str(v or "").splitlines()) if str(x).strip()][:40]
            elif k == "priority":
                v = v if v in PRIORITIES else None
            else:
                v = _clip(v, 600)
            if v not in (None, "", []):
                clean[k] = v
    if own is not None:
        own.update(clean)
    else:
        d["cases"].setdefault(case, {}).setdefault("edits", {}).update(clean)
    return clean


def set_approval(d, case, state, note="", by=""):
    if state not in APPROVAL:
        raise ValueError(f"unknown state {state}")
    c = d["cases"].setdefault(case, {})
    c.setdefault("history", []).append({"at": int(time.time()), "from": c.get("approval", "draft"), "to": state, "by": _clip(by, 60), "note": _clip(note, 300)})
    c["approval"] = state
    c["approval_note"], c["reviewer"] = _clip(note, 300), _clip(by, 60)


def record_result(d, case, status, comment="", by="", shot="", bug=""):
    if status not in RESULTS:
        raise ValueError("status must be pass, fail, blocked or na")
    r = {"at": int(time.time()), "status": status, "comment": _clip(comment, 1000), "by": _clip(by, 60), "shot": shot, "bug": bug}
    d["results"].setdefault(case, []).append(r)
    d["results"][case] = d["results"][case][-30:]
    return r


def last_result(d, case):
    rs = d["results"].get(case) or []
    return rs[-1] if rs else None


def overlay(row, d):
    """A structured() row with edits applied, plus approval and the latest manual result."""
    c = d["cases"].get(row["id"], {})
    out = {**row, **(c.get("edits") or {})}
    out["approval"] = c.get("approval", "draft")
    out["approval_note"] = c.get("approval_note", "")
    out["reviewer"] = c.get("reviewer", "")
    out["edited"] = bool(c.get("edits"))
    out["req"] = c.get("req", [])
    out["manual"] = last_result(d, row["id"])
    out["manual_runs"] = len(d["results"].get(row["id"], []))
    return out


def own_rows(d):
    rows = []
    for c in d["own"]:
        r = {"id": c["id"], "item": "", "module": c["module"], "scenario": c["scenario"], "preconditions": c["preconditions"], "steps": c["steps"], "expected": c["expected"],
             "priority": c["priority"], "test_data": c["test_data"], "kind": "Manual", "new": False}
        rows.append(r)
    return rows


def summary(rows):
    """Counts for the manual side: how many cases were executed by a person and with what result."""
    n = {k: 0 for k in RESULTS}
    for r in rows:
        if r.get("manual"):
            n[r["manual"]["status"]] += 1
    n["total"] = len(rows)
    n["not_run"] = n["total"] - sum(n[k] for k in RESULTS)
    n["approved"] = sum(1 for r in rows if r.get("approval") == "approved")
    n["in_review"] = sum(1 for r in rows if r.get("approval") == "in_review")
    n["rejected"] = sum(1 for r in rows if r.get("approval") == "rejected")
    return n


# ---- exploratory sessions
def start_session(d, charter, by=""):
    s = {"id": f"ES-{len(d['sessions']) + 1:03d}", "charter": _clip(charter, 300) or "Explore the application", "by": _clip(by, 60), "started": int(time.time()), "ended": None, "notes": []}
    d["sessions"].append(s)
    return s


def add_note(d, sid, kind, text, shot=""):
    s = next((x for x in d["sessions"] if x["id"] == sid), None)
    if not s or s["ended"] or not _clip(text, 10):
        return None
    if kind not in ("note", "bug", "question", "idea", "done"):
        kind = "note"
    n = {"at": int(time.time()), "kind": kind, "text": _clip(text, 1000), "shot": shot}
    s["notes"].append(n)
    return n


def end_session(d, sid):
    s = next((x for x in d["sessions"] if x["id"] == sid), None)
    if s and not s["ended"]:
        s["ended"] = int(time.time())
    return s
