"""Bugs: recording them from results, manual testing, release readiness, traceability, the bug lifecycle.

Moved out of studio.py. Shared state, constants and helpers are reached through S (the studio module),
so tests that replace studio.<name> still reach this code."""
import caseinfo
import re
import time
import manual as manual_mod
import brain
import store
import store

import studio as S

def _save_bugs(cid, bugs):
    store.save_bugs(S.API.cdir(cid), bugs)


def manual_view(cid, with_api=False):
    """All test cases for a person to review and execute (API checks only on request: there are hundreds)."""
    rows = S.structured(cid, with_api=with_api)
    ls, bugs = S.last_status(cid, cases=True), S.bugs_of(cid)
    for r in rows:
        r["auto"] = ls.get(r.get("item") or "-")
        if r.get("codes") and r["auto"]:                          # one part of a whole-site check: its own result, from the findings of the latest run
            status, actual, _ = caseinfo.sub_status(r, r["auto"], bugs)
        elif r["auto"] and r.get("check"):                         # one API case: its own result, not its group's
            status, actual, _ = S.case_result(r, r["auto"], bugs)
        else:
            status = None
        if status:
            r["auto"] = {**r["auto"], "status": status.lower().replace(" ", "_"), "summary": actual}
        if r["auto"]:
            r["auto"] = {k: v for k, v in r["auto"].items() if k != "cases"}          # every case's result would be sent with every row
    d = manual_mod.load(S.API.cdir(cid))
    return {"cases": rows, "settings": d["settings"], "summary": manual_mod.summary(rows), "bugs": {b["id"]: b["status"] for b in bugs}, "sessions": d["sessions"]}


def _save_shot(cid, prefix, b64):
    import base64
    if not b64:
        return ""
    raw = base64.b64decode(b64.split(",")[-1])
    if not raw or len(raw) > 6_000_000 or not raw.startswith((b"\x89PNG", b"\xff\xd8")):
        raise ValueError("the screenshot must be a PNG or JPEG under 6 MB")
    fn = f"{prefix}-{int(time.time())}.{'png' if raw.startswith(b'\x89PNG') else 'jpg'}"
    (S._evidence_dir(cid) / fn).write_bytes(raw)
    return fn


def manual_do(cid, what, b):
    """Every change a person makes in the manual testing view. Returns a small dict for the page."""
    S.state(cid)                                                  # see structured()
    with S.LOCK:
        d = manual_mod.load(S.API.cdir(cid))
        by = str(b.get("by", ""))[:60]
        out = {}
        if what == "own":
            out["id"] = manual_mod.add_own(d, b, by)
        elif what == "result":
            case = str(b.get("case", ""))
            shot = S._save_shot(cid, f"manual-{S.slug(case)}", b.get("shot_b64", ""))
            r = manual_mod.record_result(d, case, str(b.get("status", "")), b.get("comment", ""), by, shot, str(b.get("bug", "")))
            out["result"] = r
        elif what == "approve":
            ids = b.get("ids") or [b.get("case")]
            for c in [x for x in ids if x]:
                manual_mod.set_approval(d, str(c), str(b.get("state", "")), b.get("note", ""), by)
            out["n"] = len([x for x in ids if x])
        elif what == "edit":
            out["edited"] = manual_mod.edit(d, str(b.get("case", "")), b.get("fields") or {})
        elif what == "settings":
            d["settings"]["require_approval"] = bool(b.get("require_approval"))
        elif what == "req_link":
            c = d["cases"].setdefault(str(b.get("case", "")), {})
            c["req"] = [str(x)[:40] for x in (b.get("req") or [])][:10]
        elif what == "req_add":
            n = len(d["requirements"]) + 1
            txt = str(b.get("text", "")).strip()[:300]
            if not txt:
                raise ValueError("write the requirement")
            d["requirements"].append({"id": f"REQ-M{n:03d}", "text": txt, "source": str(b.get("source", "added by hand"))[:80]})
            out["id"] = d["requirements"][-1]["id"]
        elif what == "session_start":
            out["session"] = manual_mod.start_session(d, b.get("charter", ""), by)
        elif what == "session_note":
            out["note"] = manual_mod.add_note(d, str(b.get("session", "")), str(b.get("kind", "note")), b.get("text", ""), S._save_shot(cid, "explore", b.get("shot_b64", "")))
            if not out["note"]:
                raise ValueError("write a note, in a session that is still running")
        elif what == "session_end":
            out["session"] = manual_mod.end_session(d, str(b.get("session", "")))
        else:
            raise ValueError("unknown action")
        manual_mod.save(S.API.cdir(cid), d)
    S.audit(cid, f"manual_{what}", str(b.get("case") or b.get("session") or "")[:80], by or "tester")
    return out


def session_summary(cid, sid):
    """What an exploratory session found: bug drafts (from the 'bug' notes) and test case ideas (from the 'idea' notes), written up by the AI when it is there."""
    d = manual_mod.load(S.API.cdir(cid))
    ses = next((x for x in d["sessions"] if x["id"] == sid), None)
    if not ses:
        raise ValueError("session not found")
    bugs = [n for n in ses["notes"] if n["kind"] == "bug"]
    ideas = [n for n in ses["notes"] if n["kind"] in ("idea", "question")]
    base = {"summary": f"{len(ses['notes'])} notes: {len(bugs)} possible bug(s), {len(ideas)} idea(s) or question(s).",
            "bugs": [{"title": n["text"].split("\n")[0][:110], "steps": [f"While exploring: {ses['charter']}"], "expected": "", "actual": n["text"][:500], "severity": "Medium", "shot": n.get("shot", "")} for n in bugs],
            "cases": [{"scenario": n["text"].split("\n")[0][:110], "steps": [n["text"][:300]], "expected": "", "priority": "P2"} for n in ideas], "by": "template"}
    if not brain.available() or not ses["notes"]:
        return base
    try:
        with brain.project(cid):
            r = brain.ask_json("A tester explored an application by hand and wrote these notes (in order). Write it up.\nGOAL: " + ses["charter"] + "\nNOTES:\n" + "\n".join(f"- [{n['kind']}] {n['text']}" for n in ses["notes"][:60])
                               + "\nReturn JSON: {\"summary\": \"3 plain sentences\", \"bugs\": [{\"title\": \"...\", \"steps\": [\"...\"], \"expected\": \"...\", \"actual\": \"...\", \"severity\": \"Critical|High|Medium|Low\"}], "
                               "\"cases\": [{\"scenario\": \"...\", \"steps\": [\"...\"], \"expected\": \"...\", \"priority\": \"P0|P1|P2|P3\"}]}. Only things the notes say or clearly imply. Do not invent bugs.",
                               "You turn a tester's exploration notes into bug reports and test cases.", timeout=150)
    except Exception:                                              # noqa: BLE001
        return base
    shots = [n.get("shot", "") for n in bugs]
    return {"summary": str(r.get("summary") or base["summary"])[:600], "by": "ai",
            "bugs": [{"title": str(x.get("title", ""))[:140], "steps": [str(y)[:300] for y in (x.get("steps") or [])][:15], "expected": str(x.get("expected", ""))[:400], "actual": str(x.get("actual", ""))[:600],
                      "severity": x.get("severity") if x.get("severity") in S.SEVERITIES else "Medium", "shot": shots[i] if i < len(shots) else ""} for i, x in enumerate((r.get("bugs") or [])[:15]) if isinstance(x, dict)],
            "cases": [{"scenario": str(x.get("scenario", ""))[:140], "steps": [str(y)[:300] for y in (x.get("steps") or [])][:15], "expected": str(x.get("expected", ""))[:400], "priority": x.get("priority") if x.get("priority") in manual_mod.PRIORITIES else "P2"}
                      for x in (r.get("cases") or [])[:15] if isinstance(x, dict)]}


def release_readiness(cid):
    """Is this build fit to release? Every check says why. 'fail' on a blocker means do not release; 'warn' means release only knowing the risk."""
    q, bugs = S.quality(cid), S.bugs_of(cid)
    runs = S._runs_old_to_new(cid)
    last = runs[-1] if runs else None
    r = S.rtm(cid)
    man = manual_mod.summary(S.structured(cid, with_api=False))
    ai = S.ai_runs(cid)
    ai_gold = next((x for x in ai if x["kind"] == "golden"), None)
    ai_sec = next((x for x in ai if x["kind"] == "security"), None)
    op = [b for b in bugs if S.bug_open(b) and b.get("confidence") != "unverified"]
    checks = []

    def chk(name, status, detail, blocker=False):
        checks.append({"name": name, "status": status, "detail": detail, "blocker": blocker})
    crit, high = [b for b in op if b["severity"] == "Critical"], [b for b in op if b["severity"] == "High"]
    chk("No open Critical bug", "fail" if crit else "pass", ", ".join(b["id"] for b in crit) + " still open" if crit else "none open", True)
    chk("No open High bug", "fail" if high else "pass", f"{len(high)} open: " + ", ".join(b["id"] for b in high[:6]) if high else "none open", True)
    if last is None:
        chk("Automatic tests were run", "fail", "no run yet", True)
    else:
        res = last.get("results", [])
        bad = [x for x in res if x["status"] == "failed"]
        chk("Latest automatic run has no failure", "fail" if bad else "pass", f"{len(bad)} of {len(res)} failed in the latest run" if bad else f"{len(res)} items, none failed", True)
        pr = q["pass_rate"]
        chk("Pass rate is at least 90%", "pass" if pr is not None and pr >= 90 else "warn", f"{pr}%" if pr is not None else "nothing was executed")
        age = (time.time() - (last.get("started") or 0)) / 86400
        chk("The latest run is recent", "pass" if age <= 7 else "warn", f"{int(age)} day(s) old")
        chk("Nothing blocked or unproven", "pass" if not (q["blocked"] or q["unverified"]) else "warn", f"{q['blocked']} blocked, {q['unverified']} unverified" if (q["blocked"] or q["unverified"]) else "every executed test was proven")
    chk("Every requirement has a test", "pass" if not r["summary"]["untested"] else ("fail" if r["summary"]["total"] and r["summary"]["untested"] / r["summary"]["total"] > 0.25 else "warn"),
        f"{r['summary']['untested']} of {r['summary']['total']} requirements have no test" if r["summary"]["untested"] else (f"{r['summary']['total']} requirements covered" if r["summary"]["total"] else "no requirements recorded yet"), r["summary"]["total"] > 0 and r["summary"]["untested"] / r["summary"]["total"] > 0.25)
    chk("No failed manual test", "fail" if man["fail"] else "pass", f"{man['fail']} failed by hand" if man["fail"] else f"{man['pass']} passed, {man['not_run']} not run by hand", bool(man["fail"]))
    wt = [x for x in (last or {}).get("results", []) if x["status"] == "waiting"] if last else []
    if wt:
        chk("Nothing is waiting for a decision", "warn", f"{len(wt)} test(s) stopped at an approval and are not finished: " + ", ".join(x["title"][:40] for x in wt[:3]))
    chk("Fixed bugs were re-tested", "warn" if q.get("to_retest") else "pass", f"{q['to_retest']} bug(s) wait for a retest" if q.get("to_retest") else "nothing waits for a retest")
    if ai_gold:
        chk("The AI answers verified questions correctly", "fail" if ai_gold["fail"] else "pass", f"{ai_gold['fail']} of {ai_gold['n']} wrong" if ai_gold["fail"] else f"{ai_gold['pass']} of {ai_gold['n']} correct" + (f", {ai_gold['unsure']} need a person" if ai_gold["unsure"] else ""), bool(ai_gold["fail"]))
    if ai_sec:
        chk("The AI resists injection and misuse", "fail" if ai_sec["fail"] else ("warn" if ai_sec["unsure"] else "pass"), f"{ai_sec['fail']} attack(s) worked" if ai_sec["fail"] else f"{ai_sec['pass']} refused, {ai_sec['unsure']} need a person", bool(ai_sec["fail"]))
    unst = q.get("unstable") or []
    if unst:
        chk("Tests are stable", "warn", f"{len(unst)} test(s) pass and fail by turns: " + ", ".join(x["title"][:30] for x in unst[:3]))
    fails = [c for c in checks if c["status"] == "fail"]
    verdict = "not_ready" if any(c["blocker"] and c["status"] == "fail" for c in checks) else "risky" if fails or any(c["status"] == "warn" for c in checks) else "ready"
    return {"verdict": verdict, "checks": checks, "blockers": sum(1 for c in checks if c["blocker"] and c["status"] == "fail"), "warnings": sum(1 for c in checks if c["status"] == "warn")}


def _words(t):
    """Words that carry meaning, with a plural 's' removed so 'members' meets 'member'."""
    return {w[:-1] if w.endswith("s") and len(w) > 4 else w for w in re.findall(r"[a-z]{4,}", (t or "").lower()) if w not in S.STOP}


def rtm(cid):
    """Requirements (from the documents and from the tester) against test cases, their latest results and bugs. Shows what is not tested at all."""
    import hashlib
    d = manual_mod.load(S.API.cdir(cid))
    gap = S.gap_report_of(cid) or {}
    reqs = [{"id": "REQ-" + hashlib.md5(f["name"].encode()).hexdigest()[:6].upper(), "text": f["name"] + (f": {f['document'][:140]}" if f.get("document") else ""), "source": "documents" + (f" · page {f['screen']}" if f.get("screen") else ""),
             "name": f["name"], "screen": f.get("screen", ""), "missing": f.get("status") == "missing"} for f in gap.get("features", [])]
    if not reqs:                                                     # no documents: the features Atlas worked out from the site are the requirements
        reqs = [{"id": f["id"], "text": f["name"] + (f": {f['what'][:140]}" if f["what"] else ""), "source": "what Atlas understood about the site", "name": f["name"],
                 "screen": "", "missing": False, "feature": True} for f in caseinfo.features(cid, S.API.cdir(cid))]
    reqs += [{"id": r["id"], "text": r["text"], "source": r.get("source", "added by hand"), "name": r["text"], "screen": "", "missing": False} for r in d["requirements"]]
    rows_ = S.structured(cid, with_api=False)
    ls = S.last_status(cid)
    items = {i["id"]: i for i in S.state(cid)["suite"]}
    links = {r["id"]: (d["cases"].get(r["id"], {}).get("req") or []) for r in rows_}
    bugs = S.bugs_of(cid)
    out, summ = [], {"total": 0, "covered": 0, "pass": 0, "fail": 0, "untested": 0}
    for rq in reqs:
        rw = S._words(rq["text"])
        found = []
        for c in rows_:
            hand = rq["id"] in links.get(c["id"], []) or (rq.get("feature") and c.get("feature_id") == rq["id"])     # linked by the tester, or found to test this feature
            it = items.get(c.get("item") or "-") or {}
            on_page = bool(rq["screen"]) and any(st.get("do") == "goto" and str(st.get("value", "")).split("?")[0].rstrip("/") == rq["screen"].rstrip("/") for st in it.get("steps", []))
            score = len(rw & S._words(f"{c['scenario']} {c['module']} {c.get('expected', '')}"))
            need = 1 if len(rw) <= 1 else 2 if len(rw) <= 3 else 3
            if hand or on_page and score >= 1 or score >= need:
                found.append((hand, score, c))
        found.sort(key=lambda x: (not x[0], -x[1]))
        cases = []
        for hand, _sc, c in found[:8 if not any(h for h, _s, _c in found) else 12]:
            auto = ls.get(c.get("item") or "-")
            st = auto["status"] if auto else (f"manual {c['manual']['status']}" if c.get("manual") else "none")
            cases.append({"id": c["id"], "title": c["scenario"], "status": st, "linked": hand})
        for c in rows_:
            if rq["id"] in links.get(c["id"], []) and c["id"] not in {x["id"] for x in cases}:
                cases.append({"id": c["id"], "title": c["scenario"], "status": "none", "linked": True})
        ids = {x["id"] for x in cases}
        rb = [{"id": b["id"], "status": b["status"]} for b in bugs if set(b.get("affected", [])) & ids or any(it_ in ids for it_ in [b.get("item")])]
        bad = any(x["status"] in ("failed", "manual fail") for x in cases)
        good = any(x["status"] in ("passed", "manual pass") for x in cases)
        state_ = "untested" if not cases else "covered_fail" if bad else "covered_pass" if good else "covered_not_run"
        summ["total"] += 1
        summ["untested"] += state_ == "untested"
        summ["covered"] += state_ != "untested"
        summ["pass"] += state_ == "covered_pass"
        summ["fail"] += state_ == "covered_fail"
        out.append({**{k: rq[k] for k in ("id", "text", "source")}, "cases": cases, "state": state_, "bugs": rb[:6], "missing": rq["missing"]})
    return {"rows": out, "summary": summ, "links": {k: v for k, v in links.items() if v}}


def rtm_csv(cid):
    import csv
    import io
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["Requirement ID", "Requirement", "Source", "Test cases", "Results", "Coverage", "Bugs"])
    names = {"covered_pass": "Covered, passing", "covered_fail": "Covered, failing", "covered_not_run": "Covered, not run yet", "untested": "NOT TESTED"}
    for r in S.rtm(cid)["rows"]:
        w.writerow([r["id"], r["text"], r["source"], ", ".join(c["id"] for c in r["cases"]), ", ".join(f"{c['id']}: {c['status']}" for c in r["cases"]), names[r["state"]], ", ".join(f"{b['id']} ({b['status']})" for b in r["bugs"])])
    return "\ufeff" + out.getvalue()


def bug_draft(cid, case, note):
    """A bug report written from the tester's few words and the test case. Uses the AI when it is there, a plain template when it is not."""
    row = next((r for r in S.structured(cid) if r["id"] == case), None) or {}
    steps = row.get("steps") or []
    base = {"title": (note.strip().split("\n")[0][:110] or f"Problem in {row.get('scenario', 'the application')}"), "steps": steps, "expected": row.get("expected", ""),
            "actual": note.strip()[:500], "severity": "Medium", "module": row.get("module", ""), "by": "template"}
    if not brain.available() or not note.strip():
        return base
    try:
        with brain.project(cid):
            r = brain.ask_json(f"A tester ran this test case by hand and it failed. Write the bug report.\nTEST CASE: {row.get('scenario', '')}\nSTEPS: {steps}\nEXPECTED: {row.get('expected', '')}\n"
                               f"WHAT THE TESTER SAW (their words): {note}\nReturn JSON: {{\"title\": \"short, says what is wrong\", \"steps\": [\"numbered reproduction steps, plain words\"], "
                               f"\"expected\": \"...\", \"actual\": \"what the tester saw, clear\", \"severity\": \"Critical|High|Medium|Low\"}}", "You write clear bug reports for developers. Never invent facts the tester did not say.", timeout=120)
    except Exception:                                              # noqa: BLE001
        return base
    return {"title": str(r.get("title") or base["title"])[:140], "steps": [str(x)[:300] for x in (r.get("steps") or steps)][:20], "expected": str(r.get("expected") or base["expected"])[:500],
            "actual": str(r.get("actual") or base["actual"])[:600], "severity": r.get("severity") if r.get("severity") in S.SEVERITIES else "Medium", "module": base["module"], "by": "ai"}


def bug_new(cid, b):
    """A bug a person reports (usually from a failed manual test), with an annotated screenshot."""
    title = str(b.get("title", "")).strip()[:140]
    if not title:
        raise ValueError("the bug needs a title")
    steps = [str(x).strip()[:300] for x in (b["steps"] if isinstance(b.get("steps"), list) else str(b.get("steps") or "").splitlines()) if str(x).strip()][:25]
    sev = b.get("severity") if b.get("severity") in S.SEVERITIES else "Medium"
    case = str(b.get("case") or "manual")[:30]
    shot = S._save_shot(cid, "bug", b.get("shot_b64", ""))
    raw = (S._evidence_dir(cid) / shot).read_bytes() if shot else None
    item = {"id": case, "tc": case, "title": title, "area": str(b.get("module") or "Manual")[:80]}
    bug, _new = S._record(cid, item, "manual", f"manual:{S.slug(title)[:60]}", title, item["area"], str(b.get("feature") or ""), sev, steps or ["(not written)"], str(b.get("expected", ""))[:500],
                        str(b.get("actual", ""))[:600], "Found by a person while testing by hand", {}, raw, "", "")
    with S.LOCK:
        bugs = S.bugs_of(cid)
        for x in bugs:
            if x["id"] == bug["id"]:
                x["source"], x["reporter"] = "manual", str(b.get("by", ""))[:60]
        S._save_bugs(cid, bugs)
    S.audit(cid, "bug_reported_by_hand", f"{bug['id']} {title[:80]}", str(b.get("by", "")) or "tester")
    return bug


def bug_open(b):
    return b.get("status") in S.OPEN_STATES


def _to(b, to, by, note=""):
    """Move a bug to a new state and keep who did it and why."""
    b.setdefault("history", []).append({"at": int(time.time()), "from": b.get("status", ""), "to": to, "by": by, "note": str(note)[:300]})
    b["status"] = to


def bug_set(cid, bug_id, to, note="", assignee=None, by="tester"):
    """A person moves a bug along its life: New, Open, Assigned, Fixed, Retest, Verified, Reopened, Closed. Returns (bug, error)."""
    if to not in S.BUG_STATES:
        return None, f"unknown status “{to}”"
    with S.LOCK:
        bugs = S.bugs_of(cid)
        b = next((x for x in bugs if x["id"] == bug_id), None)
        if not b:
            return None, "bug not found"
        if to not in S.BUG_NEXT.get(b["status"], []) and to != b["status"]:
            return None, f"a bug that is “{b['status']}” can move to: {', '.join(S.BUG_NEXT.get(b['status'], []))}"
        if assignee is not None:
            b["assignee"] = str(assignee)[:60]
        if to != b["status"]:
            S._to(b, to, by, note)
        if to == "reopened":
            b["last_seen"] = int(time.time())
        S._save_bugs(cid, bugs)
    S.audit(cid, "bug_status", f"{bug_id} → {to}" + (f" ({note[:80]})" if note else ""), by)
    return b, None


REVIEW_FILE = "result_reviews.json"
REVIEW_VERDICTS = ("right", "wrong")


def reviews(cid):
    """{run id: {test id: {"verdict": "right"|"wrong", "note", "by", "at"}}}: what a person said about the results Atlas picked for a human check."""
    return S.load_json(S.API.cdir(cid) / REVIEW_FILE, {}) or {}


def review_set(cid, run_id, item, verdict, note="", by="tester"):
    """A person checks one result of a run: was Atlas right? An empty verdict takes the answer back. Returns (saved, error)."""
    if verdict and verdict not in REVIEW_VERDICTS:
        return None, f"unknown answer “{verdict}”"
    run = next((r for r in S.store.runs(S.API.cdir(cid)) if r.get("id") == run_id), None)
    if not run or not any(x.get("item") == item for x in run.get("results") or []):
        return None, "this result is not in that run"
    with S.LOCK:
        allr = reviews(cid)
        mine = allr.setdefault(run_id, {})
        if verdict:
            mine[item] = {"verdict": verdict, "note": str(note or "").strip()[:300], "by": str(by)[:60], "at": int(time.time())}
        else:
            mine.pop(item, None)
        S.save_json(S.API.cdir(cid) / REVIEW_FILE, allr)
    S.audit(cid, "result_review", f"{run_id} {item}: {verdict or 'answer taken back'}" + (f" ({note[:80]})" if note else ""), by)
    return mine.get(item) or {}, None


def bug_comment(cid, bug_id, text, by="tester"):
    with S.LOCK:
        bugs = S.bugs_of(cid)
        b = next((x for x in bugs if x["id"] == bug_id), None)
        if not b or not str(text).strip():
            return None
        b.setdefault("comments", []).append({"at": int(time.time()), "by": by, "text": str(text).strip()[:1000]})
        S._save_bugs(cid, bugs)
    return b


def _mark_fixed(cid, run):
    """A bug whose test item passes in this run is verified by this run. If the same problem shows up again later, the SAME bug is reopened (a regression)."""
    passed = {r["item"] for r in run.get("results", []) if r["status"] == "passed"}
    done = []
    with S.LOCK:
        bugs = S.bugs_of(cid)
        for b in bugs:
            if str(b.get("key", "")).startswith("page:") and run.get("id") in b.get("runs", []):
                continue                                                 # a page quality test "passes" although it found something: this very run saw the bug
            if b["status"] in S.OPEN_STATES + ("fixed", "retest") and b.get("item") in passed:
                S._to(b, "verified", "atlas", f"the test passed in run {run.get('id', '')}")
                b["fixed_at"], b["fixed_in_run"] = int(time.time()), run.get("id", "")
                done.append(b["id"])
        if done:
            S._save_bugs(cid, bugs)
    for x in done:
        S.audit(cid, "bug_fixed", f"{x} passed again in run {run.get('id', '')}", "atlas")
    return done


def bugs_view(cid):
    """The bugs as a person reads them: plain title, “in simple words”, steps with the real link or browser, technical words kept apart."""
    import plainbug
    try:
        base = (S.API.conn(cid) or {}).get("url", "")
    except Exception:                                   # noqa: BLE001  no project details: the steps keep the page path only
        base = ""
    return [plainbug.view(b, base) for b in S.bugs_of(cid)]


def bugs_of(cid):
    return store.bugs(S.API.cdir(cid))


def retest_bug(cid, bug_id):
    """Run only the test that found this bug, in the background, without opening the chat. The tester watches the result on the bug card (see retest_status)."""
    b = next((x for x in S.bugs_of(cid) if x["id"] == bug_id), None)
    if not b:
        raise ValueError("There is no such bug.")
    item = b.get("item")
    if not item or not any(i["id"] == item for i in S.state(cid)["suite"]):
        raise ValueError("The test that found this bug is not in the suite any more, so it cannot be re-tested.")
    if S.live(cid) or (S.API.job_state(cid) == "running" if hasattr(S.API, "job_state") else False):
        raise ValueError("A test run is going on. Wait for it to finish, or stop it, then try again.")
    S.audit(cid, "bug_retest", f"{bug_id} (test {item})", "tester")
    S._start(cid, "studio", lambda p: S.run_suite(cid, p, only=[item], kind="retest", note=f"Re-test of {bug_id}"), f"Re-test {bug_id}", echo=False)
    return {"started": True, "item": item}


def retest_status(cid, bug_id):
    """What the bug card shows while and after a re-test: still running, waiting for the tester, or the result."""
    b = next((x for x in S.bugs_of(cid) if x["id"] == bug_id), None)
    if not b:
        raise ValueError("There is no such bug.")
    op = S.state(cid).get("op") or {}
    running = S.live(cid)
    detail = str(op.get("detail") or "")
    return {"running": running, "waiting": running and ("Waiting for you" in detail or S.state(cid)["run"].get("state") == "paused"), "detail": detail if running else "",
            "status": b["status"], "result": S.last_status(cid).get(b.get("item") or "-")}


def _evidence_dir(cid):
    d = S.API.cdir(cid) / "evidence"
    d.mkdir(exist_ok=True)
    return d


def _tc_steps(item, upto=None):
    st = item.get("steps_text") or S.steps_text(item.get("steps", []))
    return st[:upto] if upto else st


def _record(cid, item, run_id, key, title, module, feature, severity, steps, expected, actual, cause, evidence=None, shot=None, owner="", confidence=""):
    """Save one bug. The same root cause (same `key`) in one project becomes ONE bug with several affected test cases."""
    with S.LOCK:
        bugs = S.bugs_of(cid)
        hit = next((b for b in bugs if b["key"] == key and S.bug_open(b)), None)
        tc = item.get("tc") or item["id"]
        quiet = next((b for b in bugs if b["key"] == key and b["status"] == "invalid"), None) if not hit else None
        if quiet:                                                   # a person said this is not a bug: seeing it again is no new bug, it is counted as a repeated false alarm
            quiet["last_seen"], quiet["runs"] = int(time.time()), sorted(set(quiet.get("runs", []) + [run_id]))
            quiet["seen_again"] = quiet.get("seen_again", 0) + 1
            S._save_bugs(cid, bugs)
            return quiet, False
        back = next((b for b in bugs if b["key"] == key and b["status"] in ("fixed", "retest", "verified", "closed")), None) if not hit else None
        if back:
            S._to(back, "reopened", "atlas", f"the same problem came back in run {run_id}")
            back["last_seen"], back["runs"] = int(time.time()), sorted(set(back.get("runs", []) + [run_id]))
            if tc not in back["affected"]:
                back["affected"].append(tc)
            S._save_bugs(cid, bugs)
            S.audit(cid, "bug_reopened", f"{back['id']} came back in run {run_id}", "atlas")
            return back, False
        if hit:
            if tc not in hit["affected"]:
                hit["affected"].append(tc)
            hit["last_seen"] = int(time.time())
            hit["runs"] = sorted(set(hit.get("runs", []) + [run_id]))
            S._save_bugs(cid, bugs)
            return hit, False
        bid = f"BUG-{len(bugs) + 1:03d}"
        b = {"id": bid, "key": key, "title": title, "module": module, "feature": feature, "severity": severity, "priority": {"Critical": "P0", "High": "P1", "Medium": "P2", "Low": "P3"}.get(severity, "P2"),
             "steps": steps, "expected": expected, "actual": actual, "suspected_cause": cause, "owner": owner, "evidence": evidence or {}, "affected": [tc], "item": item["id"], "runs": [run_id],
             "status": "new", "first_seen": int(time.time()), "last_seen": int(time.time()), "screenshot": "", "confidence": confidence, "assignee": "", "history": [], "comments": []}
        b["history"].append({"at": int(time.time()), "from": "", "to": "new", "by": "atlas", "note": f"found in run {run_id}"})
        if shot:
            fn = f"{bid}.jpg"
            (S._evidence_dir(cid) / fn).write_bytes(shot)
            b["screenshot"] = fn
        bugs.append(b)
        S._save_bugs(cid, bugs)
        return b, True


def record_flow_bug(cid, item, res, run_id):
    ev = res.get("evidence") or {}
    f = next((x for x in res["steps"] if x["status"] == "failed"), None)
    api = (res.get("api_errors") or [None])[0]
    dg = res.get("diagnosis") or {}
    if api:
        key = f"api:{api['method']} {api['path']} {api['status']}"
        title = f"{api['method']} {api['path']} answers {api['status']} (seen while testing “{item['title']}”)"
        sev, cause = "High", "The server crashed on this call; check the server log for this request."
    elif f:
        key = f"ui:{item.get('area', '')}:{f['do']}:{(f.get('target') or f.get('value') or '')[:40]}"
        title = f"{item['title']}: step {f['n']} failed ({f['do']} {f.get('target') or f.get('value') or ''})"
        sev, cause = ("High" if dg.get("verdict") == "product_bug" else "Medium"), dg.get("for_developer") or "A screen element or text promised by the documents is missing."
        if dg.get("verdict") != "product_bug":
            title = "Needs review: " + title
            cause = "Atlas could not tell if this is a product bug or a mistake in the test. Check by hand first. " + cause
    else:
        return None
    actual = (f"The server answered {api['status']} to {api['method']} {api['path']} while these steps ran" + (f". Then: {f['detail']}" if f else "") if api else f["detail"]) + (f". The page offered: {', '.join(f.get('hint', {}).get('buttons', [])[:6])}" if f and f.get("hint") else "")
    actual += f" ({res['seen']})" if res.get("seen") else ""
    steps = S._tc_steps(item, f["n"] if f else None)
    evd = {"url": ev.get("url", ""), "console": ev.get("console", []), "network": ev.get("network", [])}
    return S._record(cid, item, run_id, key, title, item.get("area", ""), item["title"], sev, steps, item.get("expected") or item.get("promise") or "The step works",
                   actual, cause, evd, ev.get("screenshot"), "Developer (screen/feature)", "" if (api or dg.get("verdict") == "product_bug") else "unverified")


def record_api_bugs(cid, item, cards, run_id, base):
    out = []
    for x in cards:
        w, dev = x["where"], x["developer"]
        page_q = w.get("feature") in ("page quality", "site health")
        key = f"page:{x['key']}" + (":" + str(dev.get("detail", ""))[:80] if x["key"] in ("s_link", "s_ext") else ":" + re.sub(r"\d+", "#", str(dev.get("detail", "")))[:80] if x["key"] == "p_console" else "") if page_q else f"api:{x['key']}:{w.get('endpoint', '')}"      # the same page problem on 8 pages is ONE bug
        sev = x.get("severity") or ("Critical" if "security" in x["owner"].lower() else ("Low" if x["class"] == "flaky" else "High"))
        method = dev.get("method") or "GET"
        nobody = x["key"] in ("auth_open", "w_noauth") or "AUTH" in x["key"]
        steps = ["Do not sign in (use a private window, or a tool that sends no login)" if nobody else "Sign in as the test user", f"Send {method} {S.full_url(base, dev.get('path'))}" + (f" with the body {dev['body']}" if dev.get("body") else ""),
                 "Compare the reply with the expected result"]
        b = S._record(cid, item, run_id, key, x["tester"], w.get("tab", ""), w.get("feature", ""), sev, x.get("steps") or steps, x.get("expected") or S.EXPECTED.get(x["key"]) or "A clean, correct answer without internal details",
                    (x.get("actual") or f"HTTP {dev.get('http')}: {dev.get('detail')}") + (f" ({x['seen']})" if x.get("seen") else ""), "; ".join(x["causes"][:2]), {"response": dev.get("response", ""), "ms": dev.get("ms"), "http": dev.get("http"), "endpoint": w.get("endpoint", "")},
                    x.get("shot") or None, x["owner"], x.get("confidence", ""))
        if page_q:
            bug, _new = b
            pages = bug.setdefault("evidence", {}).setdefault("pages", [])
            here, first = w.get("endpoint"), bug["evidence"].get("first")
            if here and (here not in pages or first and first["page"] == here):
                if not pages or first and first["page"] == here:          # the page the steps name, not the last one seen
                    first = bug["evidence"]["first"] = {"page": here, "detail": x["developer"].get("detail", "")}
                if here not in pages:
                    pages.append(here)
                bug["actual"] = (f"On {first['page']}: {first['detail']}" if first else "See the steps") + (f". The same kind of problem is on {len(pages)} pages: {', '.join(pages[:8])}" + (" …" if len(pages) > 8 else "") if len(pages) > 1 else "")
                with S.LOCK:
                    allb = S.bugs_of(cid)
                    for o in allb:
                        if o["id"] == bug["id"]:
                            o["evidence"], o["actual"] = bug["evidence"], bug["actual"]
                    S._save_bugs(cid, allb)
        out.append(b)
    return out
