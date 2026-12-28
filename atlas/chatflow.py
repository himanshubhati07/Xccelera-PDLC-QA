"""Understanding the tester: free text, talking while a job runs, and every chat button (events).

Moved out of studio.py. Shared state, constants and helpers are reached through S (the studio module),
so tests that replace studio.<name> still reach this code."""
import json
import re
import threading
import time
import covlist
import urllib.parse
import explorer_ext, studio_ext
import brain
import discover
import docs as docs_mod

import studio as S

def _match_items(cid, text):
    """Suite item ids that the words in `text` point at (title, area, scenario words)."""
    words = {w for w in re.findall(r"[a-z0-9]{3,}", text.lower()) if w not in {"test", "check", "the", "tab", "page", "feature", "section", "form", "and", "only", "karo", "sirf", "ko", "ka", "ki", "for"}}
    scored = []
    for it in S.state(cid)["suite"]:
        hay = f"{it['title']} {it.get('area', '')} {it.get('promise', '')}".lower()
        sc = sum(1 for w in words if w in hay)
        if sc:
            scored.append((sc, it["id"]))
    scored.sort(reverse=True)
    return [i for sc, i in scored if sc == scored[0][0]] if scored else []


def _route(cid, text):
    """Free text from the tester: decide what they want (test all / a part / what is new / a question) and do it."""
    s, c = S.state(cid), S.API.conn(cid)
    t = text.lower()
    if re.search(r"\b(coverage|untested|not (yet )?tested|what (is|was|has been) tested)\b", t) and not re.search(r"\b(gap|gaps|docs?|documents?|guide)\b", t):
        cov = S.coverage_of(cid)
        return S.say(cid, (covlist.summary(cov) + " The full list is in the Coverage tab.") if cov["items"] else "Nothing is explored yet. Build the test suite first.", "text")
    if re.search(r"\b(gap|gaps|coverage|not covered|documents? (vs|versus|against)|compare (the )?(docs|documents|guide)|guide (vs|versus|against))\b", t):
        return S.handle(cid, {"type": "action", "action": "gap_report"}, quiet=True)
    if explorer_ext.route(cid, text) or studio_ext.route(cid, t):
        return None
    if re.search(r"auto.?approv|approve (the )?gates? (for me|automatically|by itself)|approvals? (on|off|policy)", t):
        return S.handle(cid, {"type": "action", "action": "autoapprove_info"}, quiet=True)
    if re.search(r"\be-?mail\b|\bmail\b", t) and re.search(r"\b(report|draft|bugs?|problems?|results?|write|team|send|bhej)\b", t):
        return S.handle(cid, {"type": "action", "action": "mail_draft"}, quiet=True)
    if re.search(r"\b(new feature|what.?s new|anything new|any new|changes?|updates?|updated|naya|naye)\b", t):
        return S.handle(cid, {"type": "action", "action": "check_changes"}, quiet=True)
    if re.search(r"\b(continue|resume|carry on|aage)\b", t) and re.search(r"\b(workflow|stages?|record|" + "|".join({re.escape(S.record_noun({"tab": i.get("area")})) for i in s["suite"] if i["type"] == "workflow"} or {"workflow"}) + r")\b", t) and re.search(r"\b(where|from|stage|approved|baaki|rest)\b", t) and s["suite"]:
        return S.handle(cid, {"type": "action", "action": "wf_resume"}, quiet=True)
    wfs = [i["id"] for i in s["suite"] if i["type"] == "workflow"]
    if wfs and re.search(r"\b(workflow|stages)\b", t) and re.search(r"\b(run|start|test|chalao|chala)\b", t) and not re.search(r"\b(all|everything|whole)\b", t):
        return S.handle(cid, {"type": "action", "action": "run_items", "ids": wfs}, quiet=True)           # "run the workflow" means the staged workflow, nothing else
    if re.search(r"\bapis?\b", t) and re.search(r"\b(documents?|docs?|technical|tech doc|architecture|from the (guide|spec))\b", t) and re.search(r"\b(test|write|make|banao|check|generate)\b", t):
        return S.handle(cid, {"type": "action", "action": "doc_api_tests"}, quiet=True)
    if re.search(r"\bapis?\b", t) and re.search(r"\b(create|post|put|patch|negative|invalid|bad input|write|add|update)\b", t) and re.search(r"\b(test|run|check|chalao)\b", t):
        ids = [i["id"] for i in s["suite"] if i["type"] == "apiwrite"]
        if ids:
            return S.handle(cid, {"type": "action", "action": "run_items", "ids": ids}, quiet=True)
        return S.say(cid, "There are no create/update API tests in this suite yet. Build the suite first; I add them for every call that saves data and takes a JSON body.", buttons=[S.btn("Build my suite", "build", "pri")])
    if re.search(r"\b(all|whole|entire|everything|poora|saara|sab)\b", t) and re.search(r"\b(test|run|start|check|chalao)\b", t) and s["suite"]:
        return S.handle(cid, {"type": "action", "action": "run"}, quiet=True)
    if not brain.available():
        ids = S._match_items(cid, text) if re.search(r"\b(test|run|check|chalao)\b", t) else []
        if ids:
            return S.handle(cid, {"type": "action", "action": "run_items", "ids": ids}, quiet=True)
        return S.say(cid, "I can build and run the suite. Free questions need the AI part, which is not available on this computer.")
    ctx = S._chat_context(cid)
    items = [{"id": i["id"], "title": i["title"], "area": i.get("area", "")} for i in s["suite"]][:80]
    try:
        r = brain.ask_json(
            f"Project {c['name']} ({c['url']}). Documents: {[d.get('name') for d in S.docs_of(cid)]}. Suite items: {items}.\n{ctx}"
            f"The tester wrote: {text!r}\nRead it together with THE CONVERSATION SO FAR: it usually refers to what Atlas just said (a count, a card, a list). Use the same numbers and words as THE LAST RUN; "
            "never contradict a count Atlas already showed. Decide what they want. Return JSON: "
            '{"intent":"run_all|run_some|redo_unclean|whats_new|build|answer","ids":["item ids that match, for run_some"],"reply":"short friendly answer in English; for answer give the real answer"} '
            "(redo_unclean = fix and run again the tests of the last run that were skipped or were test problems).",
            "You are Atlas, a QA assistant inside a testing tool. You route requests and answer briefly.", timeout=120)
    except Exception as exc:                                       # noqa: BLE001
        return S.say(cid, f"I could not ask the AI: {S.redact(str(exc), 120)}")
    it = r.get("intent")
    if it == "run_all" and s["suite"]:
        return S.handle(cid, {"type": "action", "action": "run"}, quiet=True)
    if it == "run_some" and r.get("ids"):
        ids = [i for i in r["ids"] if any(x["id"] == i for x in s["suite"])]
        if ids:
            return S.handle(cid, {"type": "action", "action": "run_items", "ids": ids}, quiet=True)
    if it == "redo_unclean":
        return S.handle(cid, {"type": "action", "action": "redo_unclean"}, quiet=True)
    if it == "whats_new":
        return S.handle(cid, {"type": "action", "action": "check_changes"}, quiet=True)
    if it == "build":
        return S.handle(cid, {"type": "action", "action": "build"}, quiet=True)
    S.say(cid, r.get("reply") or "Tell me what to test, or press a button.")


def control(cid, what):
    """pause / resume / stop / skip_next / skip_current from a button or from free text. Returns True when there was a run to control."""
    s, ctl = S.state(cid), S.CTL.get(cid)
    if not (S.live(cid) and ctl):
        return False
    run, items = s["run"], s["suite"]
    S.audit(cid, "run_" + what, "", "tester")
    if what == "pause":
        ctl["pause"] = True
        S.say(cid, "I will pause as soon as the test in progress finishes. Nothing new starts after that.", "text", buttons=[S.btn("Resume", "resume", "pri"), S.btn("Stop the run", "stop", "bad")])
    elif what == "resume":
        ctl["pause"] = False
        ctl["go"].set()
        if run.get("state") == "paused":
            S.CMDS[cid].put({"cmd": "continue"})
    elif what == "stop":
        ctl["stop"], ctl["pause"] = True, False
        ctl["go"].set()
        if run.get("state") == "paused" or cid in S.WAITING:                # waiting at a problem or at a question: Stop must end the wait
            S.CMDS[cid].put({"cmd": "stop"})
        else:
            S.say(cid, "Stopping after the test in progress. The report is saved.", "text")
    elif what in ("skip_next", "skip_current"):
        if run.get("state") == "paused":                              # waiting at a problem: skipping means "go on"
            S.CMDS[cid].put({"cmd": "skip"})
            return True
        idx = run.get("idx", 0) + (1 if run.get("state") == "running" else 0)    # running: the next test; paused by the user: the one it waits before
        if run.get("state") == "paused_by_user":
            idx = run.get("idx", 0)
        ids = ctl["ids"]
        if idx < len(ids):
            ctl["skip"].add(ids[idx])
            S.say(cid, f"OK, I will skip “{next((x['title'] for x in items if x['id'] == ids[idx]), ids[idx])}”.", "text")
        else:
            S.say(cid, "There is no next test to skip, that was the last one.", "text")
    return True


def _last_problem(cid):
    """The latest failed result of this run with its bug report (if one was saved)."""
    run = S.state(cid)["run"]
    bad = [r for r in run.get("results", []) if r["status"] in ("failed", "test_problem")]
    if not bad:
        return None, None
    r = bad[-1]
    b = next((x for x in reversed(S.bugs_of(cid)) if x.get("item") == r["item"]), None)
    return r, b


def explain_last(cid):
    r, b = S._last_problem(cid)
    if not r:
        return S.say(cid, "Nothing has failed in this run so far.")
    lines = [r.get("summary", "")]
    dg = r.get("diagnosis") or {}
    if dg.get("plain"):
        lines.append(dg["plain"])
    if b:
        lines += [f"{b['id']} · {b['severity']} · likely cause: {b['suspected_cause']}", f"Expected: {b['expected']}", f"Actual: {b['actual']}"]
    S.say(cid, "", "card", title=f"Why “{r['title']}” failed", lines=[x for x in lines if x][:6])


def show_screenshot(cid):
    _, b = S._last_problem(cid)
    if not (b and b.get("screenshot")):
        return S.say(cid, "There is no saved screenshot yet. A screenshot is saved when a screen test fails. You can also watch the live picture on the right.")
    S.say(cid, "", "card", title=f"Screenshot of {b['id']}", lines=[b["title"]], image=b["screenshot"])


def tell_status(cid):
    S.say(cid, S.status_now(cid), "text")
    return True


def retry_now(cid):
    """'retry' typed while a run waits at a problem: run that test again (same as the button)."""
    if S.live(cid) and S.state(cid)["run"].get("state") == "paused" and cid in S.CMDS:
        S.say(cid, "Running it again.", "text")
        S.CMDS[cid].put({"cmd": "retry"})
        return True
    S.say(cid, "Nothing is waiting to be run again. Retry works when the run has stopped at a problem.", "text")
    return False


def stop_work(cid):
    """Stop a job that is not a test run (building, updating, exploring). True when there was one to stop."""
    if S.live(cid) and S.CTL.get(cid):
        return False
    if S.API.job_stop(cid):
        S.audit(cid, "job_stop", "", "tester")
        S.say(cid, "Stopping. I will stop at the next step, so it can take a few seconds.", "text")
        return True
    return False


def talk_live(cid, text):
    """Handle a sentence that is about the run that is happening right now. True if it was handled."""
    if not (S.live(cid) and S.CTL.get(cid)):
        return bool(re.search(r"\b(stop|cancel|abort|band karo|bas karo)\b", text, re.I)) and S.stop_work(cid)
    for rx, fn in S.LIVE_TALK:
        if rx.search(text):
            fn(cid)
            return True
    return False


def status_now(cid):
    """The truth about what Atlas is doing this moment, from the run itself (never from a guess): which test, how far, how long, what it is waiting for, what just finished."""
    s = S.state(cid)
    run, op = s.get("run") or {}, s.get("op")
    st = run.get("state")
    if st not in ("running", "paused", "paused_by_user"):
        last = (run.get("results") or [])[-1:] or []
        return "Nothing is running right now." + (f" The last test I ran was “{last[0]['title']}”: {last[0]['status']}." if last else "") + " Say what you want me to do, or press a button below."
    ids = (S.CTL.get(cid) or {}).get("ids") or []
    idx, total = run.get("idx", 0), run.get("total", 0)
    title = next((i["title"] for i in s["suite"] if idx < len(ids) and i["id"] == ids[idx]), "")
    done = run.get("results") or []
    ok = sum(1 for x in done if x["status"] == "passed")
    bad = sum(1 for x in done if x["status"] == "failed")
    el = time.time() - (run.get("started") or time.time())
    out = [f"A run is going: test {min(idx + 1, total)} of {total}" + (f", “{title}”" if title else "") + f". It has been running for {int(el // 60)} min {int(el % 60)} s."]
    if op and op.get("ended") is None and op.get("detail"):
        out.append("Right now: " + op["detail"] + ".")
    if st == "paused":
        out.append("It is waiting for YOU in the chat: a test found a problem and needs a decision (Continue, Run again, Skip or Stop).")
    elif st == "paused_by_user":
        out.append("You paused it. Say “resume” to carry on.")
    if done:
        out.append(f"So far: {ok} passed, {bad} failed, {len(done) - ok - bad} skipped or other. Last finished: “{done[-1]['title']}” ({done[-1]['status']}).")
    if idx > 0 and el > 60:
        out.append(f"At this speed about {int(el / max(idx, 1) * max(total - idx - 1, 0) // 60)} more minutes are needed.")
    return " ".join(out)


def _run_summary(cid):
    """The last run in full: its name, every count, and which tests (with the reason) did not simply pass. The Result card counts “skipped or test problems” together."""
    s = S.state(cid)
    run = s["run"] if s["run"].get("results") else ((S._runs_old_to_new(cid) or [{}])[-1])
    res = run.get("results") or []
    if not res:
        return "THE LAST RUN: none yet."
    by = {}
    for r in res:
        by.setdefault(r.get("status", "?"), []).append(r)
    head = f"THE LAST RUN ({run.get('name') or 'run'}, {run.get('state') or ''}, {len(res)} of {run.get('total') or len(res)} tests): " + ", ".join(
        f"{len(v)} {S.STATUS_WORDS.get(k, k)}" for k, v in sorted(by.items(), key=lambda kv: kv[0] != "passed"))
    other = len(by.get("skipped", [])) + len(by.get("test_problem", []))
    if other:
        head += f". The Result card shown to the tester called {other} of them “skipped or test problems” (skipped + test problems together)."
    lines = [head]
    for k in ("failed", "test_problem", "skipped", "needs_review", "unstable", "waiting"):
        for r in by.get(k, [])[:14]:
            lines.append(f"- {r.get('item') or r.get('id', '?')} [{S.STATUS_WORDS.get(k, k)}] {r.get('title', '')[:70]}: {(r.get('summary') or '')[:160]}")
    return "\n".join(lines)


def _conversation(cid, n=16, cap=4500):
    """The last messages of this chat, oldest first, so a question like “run the 12 skipped ones” is read with what was just said."""
    out = []
    for m in S.state(cid)["msgs"][-n:]:
        who = "Tester" if m.get("who") == "user" else "Atlas"
        txt = " ".join(x for x in [m.get("title") or "", m.get("text") or "", " | ".join(m.get("lines") or [])] if x).strip()
        if txt:
            out.append(f"{who}: {txt[:600]}")
    body = "\n".join(out)
    return "THE CONVERSATION SO FAR (latest last):\n" + body[-cap:] if body else ""


def _chat_context(cid):
    """What Atlas knows right now, so a question like “which client did the test use?” can be answered from facts instead of guessing."""
    s = S.state(cid)
    d = S.load_json(S.API.cdir(cid) / "discovery.json", None) or {}
    parts = ["RIGHT NOW (this is the truth about the run, never say anything different): " + S.status_now(cid), S._run_summary(cid)]
    talk = S._conversation(cid)
    if talk:
        parts.append(talk)
    if d.get("screens") or d.get("endpoints"):
        calls = "; ".join(f"{e.get('method', 'GET')} {str(e.get('path', ''))[:80]}" for e in (d.get("endpoints") or [])[:15])
        kinds = {}
        for i in s["suite"]:
            kinds[i["type"]] = kinds.get(i["type"], 0) + 1
        parts.append(f"WHAT EXPLORING FOUND: {len(d.get('screens') or [])} pages and {len(d.get('endpoints') or [])} API calls" + (f" ({calls})" if calls else "")
                     + f". THE SUITE HAS: {', '.join(f'{v} {k}' for k, v in sorted(kinds.items())) or 'nothing yet'}. "
                     + " ".join(S._api_note(cid, kinds.get("api", 0))))
    last = next((m for m in reversed(s["msgs"]) if m.get("kind") == "issue"), None)
    if last:
        it = next((i for i in s["suite"] if i["id"] == last.get("item")), None)
        parts.append("The latest problem shown to the tester: " + " | ".join(last.get("lines", []))[:1200])
        if it and it.get("steps"):
            parts.append(f"The steps of that test ({it['title']}): " + json.dumps(it["steps"])[:1500] + f" Test data it uses: {it.get('test_data') or 'none'}.")
    ft = S.forms_text(d)
    if ft:
        parts.append("Forms found on the site:\n" + ft[:2500])
    if S.state(cid).get("brief") and s["brief"].get("summary"):
        parts.append("What the product does: " + s["brief"]["summary"])
    docs = S.docs_of(cid)
    if docs:
        parts.append("DOCUMENT EXCERPTS (answer from these when the question is about the product):\n" + docs_mod.pack(docs, cap=9000))
    return ("\n".join(parts) + "\nIf the answer is in the context above, answer it directly and say which test step or document line it comes from. Do not say you lack information that is above.\n") if parts else ""


def _route_scoped(cid, text):
    """Answer a typed message. The AI needs a few seconds, so say so while it works (otherwise the screen looks dead)."""
    show = not S.live(cid) and not (S.state(cid).get("op") and not S.state(cid)["op"].get("ended"))
    if show:
        S.op_start(cid, "Reading your message", detail="Thinking about what you wrote (the AI usually answers in 5 to 20 seconds)")
    try:
        with brain.project(cid):
            S._route(cid, text)
    finally:
        if show:
            S.op_end(cid, True)


def _start(cid, kind, fn, label, echo=True):
    if echo:
        S.say(cid, label, "text", who="user")
    def guarded(progress):
        host = discover.host_of((S.API.conn(cid) or {}).get("url", "")) if S.API.conn(cid) else ""
        if host:
            discover.MFA_BY_HOST[host] = lambda lab, attempt=0: S.need_code(cid, lab, attempt)
        S.op_start(cid, label)
        try:
            with brain.project(cid):
                out = fn(progress)
            S.op_end(cid, True)
            return out
        except S.JobStopped:
            S.op_end(cid, False, "Stopped by you")
            if S.build_checkpoint(cid):
                S.say(cid, "Stopped. The part of the build that was finished is kept: you can go on from there later.", "text",
                    buttons=[S.btn("Go on with the build", "build_resume", "pri"), S.btn("Start the build over", "build_fresh")])
                S.save(cid)
                return None
            S.say(cid, "Stopped. Nothing was lost: what was already saved is kept.", "text", buttons=[S.btn("Update the test suite", "build", "pri")] if S.state(cid)["suite"] else [S.btn("Build my test suite", "build", "pri")])
            S.save(cid)
            return None
        except Exception as exc:                                      # noqa: BLE001
            S.op_end(cid, False, S.redact(str(exc).split("\n")[0], 160))
            st = S.state(cid)
            if st["run"].get("state") in ("running", "paused"):
                st["run"]["state"], st["run"]["ended"], st["run"]["error"] = "stopped", int(time.time()), S.redact(str(exc).split("\n")[0], 160)
                if st["run"].get("id"):
                    S._save_run(cid, st["run"])
            msg = S.redact(str(exc).split("\n")[0], 260)
            if not any(m["kind"] == "form" and m.get("name") == "access" for m in st["msgs"][-3:]):
                S.say(cid, "Something stopped the work.", "card", title="I could not finish", lines=[msg],
                    buttons=[S.btn("Try again", "run" if st["suite"] else "build", "pri")])
            S.save(cid)
            raise
    _, err = S.API.start_job(cid, "studio", guarded)
    if err:
        S.say(cid, err)


def handle(cid, ev, quiet=False):
    if cid == S.HOME:
        return S.handle_home(ev)
    s = S.state(cid)
    t = ev.get("type")
    if t == "hello":
        if not s["msgs"]:
            S.say(cid, f"Project “{S.API.conn(cid)['name']}” is selected. I can test it end to end, test one part, or check what is new.", "text",
                buttons=[S.btn("Start testing everything", "run", "pri"), S.btn("Is anything new on the site?", "check_changes")] if s["suite"] else [S.btn("Build my test suite", "build", "pri")])
        return {"id": cid}
    if t == "form":
        if ev.get("name") == "access":
            S.submit_access(cid, ev.get("values") or {})
        elif ev.get("name") == "role_login":
            studio_ext.role_login(cid, ev.get("values") or {})
        elif ev.get("name") == "explore":
            explorer_ext.submit(cid, ev.get("values") or {})
        elif ev.get("name") == "answer" and S.live(cid):
            v = str((ev.get("values") or {}).get("value", "")).strip()
            first = str((ev.get("values") or {}).get("opener", "")).strip()
            with S.LOCK:
                for m in S.state(cid)["msgs"]:
                    if m["kind"] == "form" and m.get("name") == "answer":
                        m.update(kind="text", text=f"(you answered: {v or 'nothing'}{' after pressing ' + first if first else ''})", fields=[], buttons=[])
            S.save(cid)
            S.CMDS[cid].put({"cmd": "answer", "value": v, "opener": first})
        elif ev.get("name") == "secret" and S.live(cid):
            vals = ev.get("values") or {}
            with S.LOCK:
                for m in S.state(cid)["msgs"]:
                    if m["kind"] == "form" and m.get("name") == "secret":
                        m.update(kind="text", text="(secret form: done, the value is not kept in the chat)", fields=[], buttons=[])
            S.save(cid)
            S.CMDS[cid].put({"cmd": "secret", "value": vals.get("value", ""), "save": vals.get("save") in (True, "true", "on", 1)})
        elif ev.get("name") == "target" and S.live(cid):
            v = (ev.get("values") or {}).get("target", "").strip()
            S.say(cid, v, "text", who="user")
            S.CMDS[cid].put({"cmd": "target", "value": v})
        return {"id": cid}
    if t == "docs":
        if s.get("waiting_file") and S.live(cid):                        # a file dropped while Atlas waits for one is the answer, not a new document
            paths = [str(S.API.cdir(cid) / "uploads" / re.sub(r"[^A-Za-z0-9._-]", "_", f)) for f in (ev.get("files") or [])]
            S.say(cid, ", ".join(ev.get("files") or []), "text", who="user")
            S.CMDS[cid].put({"cmd": "file", "path": paths[0] if paths else "", "paths": paths})
            return {"id": cid}
        S.add_docs(cid, ev.get("files") or [], ev.get("kind") or "user_guide")
        return {"id": cid}
    if t == "need_file" and S.live(cid):
        S.say(cid, ", ".join(ev.get("files") or []), "text", who="user")
        paths = [str(S.API.cdir(cid) / "uploads" / re.sub(r"[^A-Za-z0-9._-]", "_", f)) for f in (ev.get("files") or [])]
        S.CMDS[cid].put({"cmd": "file", "path": paths[0] if paths else "", "paths": paths})
        return {"id": cid}
    if t == "action":
        a = ev.get("action")
        if a == "access_public":
            S.access_public(cid)
        elif a == "access_login":
            S.ask_access(cid, login_only=True)
        elif a == "no_docs":
            S.say(cid, "No documents. I explore the site and build the suite from what I see.", "text", who="user")
            S.say(cid, "Ready when you are.", "text", buttons=[S.btn("Build my test suite", "build", "pri")])
        elif a == "build":
            if s["suite"]:
                S._start(cid, "studio", lambda p: S.update_suite(cid, p), "Update my test suite (add what is new, fix what changed)", echo=not quiet)
            else:
                S._start(cid, "studio", lambda p: S.build_suite(cid, p), "Build my test suite", echo=not quiet)
        elif a == "build_resume":
            if S.build_checkpoint(cid):
                S._start(cid, "studio", lambda p: S.build_suite(cid, p, resume=True), "Go on with the cut-off build", echo=not quiet)
            else:
                S.say(cid, "There is nothing to go on with (the build finished, or it was more than a day ago). Build the suite again.", "text", buttons=[S.btn("Build my test suite", "build_fresh", "pri")])
        elif a == "build_fresh":
            S._start(cid, "studio", lambda p: S.build_suite(cid, p), "Start over: rebuild the whole suite", echo=not quiet)
        elif a == "run_updated":
            lu = s.get("last_update") or {}
            ids = [i for i in (lu.get("added") or []) + (lu.get("changed") or []) if any(x["id"] == i for x in s["suite"])]
            if not ids:
                S.say(cid, "There is nothing added or changed to run. Press “Re-run the whole suite” instead.", "text", buttons=[S.btn("Re-run the whole suite", "run", "pri")])
            else:
                S._start(cid, "studio", lambda p: S.run_suite(cid, p, only=ids, kind="new", note=f"{len(lu.get('added') or [])} added, {len(lu.get('changed') or [])} changed by the last update"),
                       "Run the new and changed tests", echo=not quiet)
        elif a == "update_run":
            def go_ur(p):
                out = S.update_suite(cid, p)
                return S.run_suite(cid, p, kind="update_run", note=f"{out.get('added', 0)} added, {out.get('changed', 0)} renamed, {out.get('stale', 0)} to look at") if S.state(cid)["suite"] else out
            S._start(cid, "studio", go_ur, "Update the suite, then run everything again", echo=not quiet)
        elif a == "run":
            if not s["suite"]:
                S.say(cid, "There is no suite yet. Build it first.", "text", buttons=[S.btn("Build my test suite", "build", "pri")])
            else:
                S._start(cid, "studio", lambda p: S.run_suite(cid, p), "Re-run the whole suite" if S._ran_before(cid) else "Start testing everything", echo=not quiet)
        elif a == "run_items":
            ids = ev.get("ids") or []
            names = [i["title"] for i in s["suite"] if i["id"] in ids]
            S._start(cid, "studio", lambda p: S.run_suite(cid, p, only=ids), "Test only: " + "; ".join(names)[:140], echo=not quiet)
        elif a == "reground":
            r = S.reground_suite(cid)
            ch = r["changes"]
            if r["no_ground_truth"]:
                S.say(cid, "I do not have the real words of the pages yet. Press “Is anything new on the site?” first: it explores the site again and keeps them.", "text", buttons=[S.btn("Is anything new on the site?", "check_changes")])
            else:
                S.say(cid, "Checked every expected word in the scenarios against the real pages.", "card", title="Test cases cleaned",
                    lines=[f"{ch.get('checked', 0)} checks looked at the page as it loads: {ch.get('kept', 0)} confirmed, {ch.get('converted', 0) + ch.get('fixed', 0)} corrected, {ch.get('dropped', 0)} removed because the page never shows those words",
                           f"{ch.get('after_action', 0)} more checks name text that only appears after an action (a new record, an error message): left as they were",
                           f"Words not on the real page: {r['before']['checks_on_invented_words']} before, {r['after']['checks_on_invented_words']} now"])
        elif a == "negatives":
            def go_neg(p):
                ids = S.build_negative_items(cid, p)
                det = [i for i in S.edge_items(cid, S.load_json(S.API.cdir(cid) / "discovery.json", {}) or {}, s["suite"])]
                s["suite"] += det
                S.save(cid)
                return S.run_suite(cid, p, only=ids + [i["id"] for i in det if i.get("variant") == "negative"], kind="new", note="New edge-case scenarios") if (ids or det) else {}
            S._start(cid, "studio", go_neg, "Write and run negative scenarios", echo=not quiet)
        elif a == "edge_cases":
            def go_edge(p):
                d = S.load_json(S.API.cdir(cid) / "discovery.json", None) or {}
                new = S.edge_items(cid, d, s["suite"])
                if not new:
                    S.say(cid, "There are no fields to try awkward values on, or the edge cases are already in the suite.", "text")
                    return {}
                s["suite"] += new
                S.save(cid)
                S.say(cid, f"Added {len(new)} edge-case scenarios (awkward values typed into the fields, never saved).", "text", buttons=[S.btn("Run them now", "run_items", ids=[i["id"] for i in new])])
                return S.run_suite(cid, p, only=[i["id"] for i in new], kind="new", note="New edge-case scenarios")
            S._start(cid, "studio", go_edge, "Add and run edge cases", echo=not quiet)
        elif a == "find_playbooks":
            S._start(cid, "studio", lambda p: {"items": len(studio_ext.refresh(cid, p))}, "Find playbooks and roles", echo=not quiet)
        elif a == "add_role_login":
            studio_ext.ask_role_login(cid)
        elif a in ("api_host_yes", "api_host_no"):
            S.answer_other_host(cid, str(ev.get("host") or ""), a == "api_host_yes")
        elif a == "explore_form":
            explorer_ext.ask_goal(cid)
        elif a == "check_changes":
            S._start(cid, "studio", lambda p: S.check_changes(cid, p), "Is anything new on the site?", echo=not quiet)
        elif a == "test_new":
            def go(p):
                keep = list((s.get("pending_new") or {}).get("impacted") or [])
                ids = S.build_new_items(cid, p)
                return S.run_suite(cid, p, only=ids + keep, kind="new", note=f"{len(ids)} new test item(s) and {len(keep)} affected existing test(s)")
            S._start(cid, "studio", go, "Test the new things", echo=not quiet)
        elif a == "replay":
            rid = ev.get("run") or ""
            S._start(cid, "studio", lambda p: S.replay(cid, p, rid), "Replay that run", echo=not quiet)
        elif a == "retest_impacted":
            ids = list((s.get("pending_new") or {}).get("impacted") or [])
            s["pending_new"] = None
            S.save(cid)
            if not ids:
                return S.say(cid, "There are no affected tests to re-test. Press “Is anything new on the site?” to look again.", "text")
            S._start(cid, "studio", lambda p: S.run_suite(cid, p, only=ids, kind="new", note="Tests touched by what changed on the site"), "Re-test the affected tests", echo=not quiet)
        elif a == "doc_api_tests":
            def go_doc(p):
                items = S.build_doc_api_items(cid, p)
                return S.run_suite(cid, p, only=[i["id"] for i in items], kind="new", note="API checks written from the technical document") if items else {}
            S._start(cid, "studio", go_doc, "Write API tests from the documents", echo=not quiet)
        elif re.fullmatch(r"opt_\d+", a) and S.live(cid):
            lab = next((b["label"] for m in reversed(s["msgs"]) for b in m.get("buttons", []) if b.get("action") == a), a)
            S.say(cid, lab, "text", who="user")
            S.CMDS[cid].put({"cmd": a})
        elif a == "wf_issue":
            st = s.get("wf_stall") or {}
            bug = S.bug_new(cid, {"title": f"Workflow stopped after {st.get('done', '?')} of {st.get('total') or '?'} stages without an approval or an error message",
                                "steps": ["Open the workflow page " + str(st.get("page", "")), "Start the workflow and let it run stage by stage", "Wait for the next stage to start"],
                                "expected": "Every stage starts and finishes, or the product says what it needs", "actual": st.get("summary", "") + " " + " ".join(st.get("notes", [])),
                                "severity": "High", "module": "Workflow", "by": "Atlas"})
            S.say(cid, f"Reported as {bug['id']}: {bug['title']}", "text")
        elif a == "wf_resume":
            wf = next((i for i in s["suite"] if i["type"] == "workflow"), None)
            if not wf:
                return S.say(cid, "There is no workflow test in this suite.", "text")
            s["wf_resume"] = True
            S.save(cid)
            S._start(cid, "studio", lambda p: S.run_suite(cid, p, only=[wf["id"]], kind="workflow"), "Continue the workflow from where it is", echo=not quiet)
        elif a == "visual_accept":
            S.visual_accept(cid)
        elif a == "roles_accept":
            S.roles_accept(cid)
        elif a == "redo_unclean":
            if S.live(cid):
                return S.say(cid, "A run is going right now. Wait for it to finish, or stop it first.", "text")
            S._start(cid, "studio", lambda p: S.redo_unclean(cid, p), "Fix and re-run the tests that did not run cleanly")
        elif a == "resume_run":
            if S.live(cid):
                return S.say(cid, "A run is going right now. Wait for it to finish, or stop it first.", "text")
            S.resume_run(cid)
        elif a in ("allow_load", "deny_load"):
            s["allow_load"] = a == "allow_load"
            S.audit(cid, "load_check_allowed" if s["allow_load"] else "load_check_denied", "", "tester")
            S.save(cid)
            S.say(cid, "Yes, allow it" if s["allow_load"] else "Not now", "text", who="user")
            S.say(cid, "Allowed. The next run includes the load check." if s["allow_load"] else "Fine. The load check stays skipped until you allow it.", "text",
                buttons=[S.btn("Run the load check now", "run_items", "pri", ids=["LOAD-basic"])] if s["allow_load"] else [])
        elif a in ("allow_signup", "deny_signup"):
            s["allow_signup"] = a == "allow_signup"
            S.audit(cid, "signup_checks_allowed" if s["allow_signup"] else "signup_checks_denied", "", "tester")
            S.save(cid)
            S.say(cid, "Yes, allow them" if s["allow_signup"] else "Not now", "text", who="user")
            S.say(cid, "Allowed. The next run creates test accounts on the sign-up." + ("" if S.test_inbox(cid) else " Add a test inbox in the Credentials tab to also check the confirmation e-mail and the first sign-in.")
                if s["allow_signup"] else "Fine. The sign-up check stays skipped until you allow it.", "text",
                buttons=[S.btn("Run the sign-up check now", "run_items", "pri", ids=["AUTH-signup"])] if s["allow_signup"] else [])
        elif a in ("allow_auth", "deny_auth"):
            s["allow_auth"] = a == "allow_auth"
            S.audit(cid, "auth_checks_allowed" if s["allow_auth"] else "auth_checks_denied", "", "tester")
            S.save(cid)
            S.say(cid, "Yes, allow them" if s["allow_auth"] else "Not now", "text", who="user")
            S.say(cid, "Allowed. I will try wrong passwords and wrong codes the next time the suite runs." if s["allow_auth"] else "Fine. The login-security check stays skipped until you allow it.", "text",
                buttons=[S.btn("Run the whole suite now", "run", "pri")] if s["allow_auth"] else [])
        elif re.fullmatch(r"opt_\d+", a) and S.live(cid):
            lab = next((b["label"] for m in reversed(s["msgs"]) for b in m.get("buttons", []) if b.get("action") == a), a)
            S.say(cid, lab, "text", who="user")
            S.CMDS[cid].put({"cmd": a})
        elif a == "wf_resume":
            wf = next((i for i in s["suite"] if i["type"] == "workflow"), None)
            if not wf:
                return S.say(cid, "There is no workflow test in this suite.", "text")
            s["wf_resume"] = True
            S.save(cid)
            S._start(cid, "studio", lambda p: S.run_suite(cid, p, only=[wf["id"]], kind="workflow"), "Continue the workflow from where it is", echo=not quiet)
        elif a == "visual_accept":
            S.visual_accept(cid)
        elif a.startswith("wf_pick_") and S.live(cid):
            try:
                pick = (s.get("wf_candidates") or [])[int(a[8:])]
            except (ValueError, IndexError):
                return {"id": cid}
            S.say(cid, f"Use {pick['path']}", "text", who="user")
            S.CMDS[cid].put({"cmd": "target", "value": pick["path"]})
        elif a in ("heal_yes", "heal_no"):
            S.heal_apply(cid, a == "heal_yes")
        elif a == "mail_draft":
            d = S.mail_draft(cid)
            S.say(cid, "Here is a short e-mail for your team. Nothing is sent from here: open it in your mail app and press Send there.\n\n**Subject:** " + d["subject"] + "\n\n" + d["body"],
                buttons=[S.btn("Open in my mail app", "open_url", "pri", url=d["mailto"]), S.btn("Open the full report", "open_url", url=f"/api/studio/report.html?id={urllib.parse.quote(cid)}")])
        elif a == "autoapprove_info":
            pol = S.approval_policy(cid)
            S.say(cid, ("**Auto-approve is ON** for this test site: when a staged workflow stops at an approval or sign-off, Atlas presses it, writes what the confirmation said in the chat and in the audit log, and carries on (at most " + str(S.MAX_AUTO_GATES) + " gates per run)."
                      if pol["active"] else "**Auto-approve is OFF.** Atlas never approves on its own: a workflow stops at each approval and waits for you.") +
                "\n\nTurn it on only for a site that is yours to test. It never works on a site that is not marked as a TEST site, and a real approval in a live product cannot be undone.",
                buttons=[S.btn("Turn it OFF", "autoapprove_off", "pri")] if pol["on"] else [S.btn("Yes: this is our TEST site, approve gates automatically there", "autoapprove_on", "pri")])
        elif a in ("autoapprove_on", "autoapprove_off"):
            c2 = dict(S.API.conn(cid))
            on = a == "autoapprove_on"
            c2["auto_approve"] = on
            if on:
                c2["safe_hosts"] = sorted(set(c2.get("safe_hosts", [])) | {S._host(c2.get("url", ""))})
            S.API.save_conn(c2)
            S.audit(cid, "auto_approve_on" if on else "auto_approve_off", c2.get("url", ""), "tester")
            S.say(cid, "Auto-approve is now ON for this test site. Workflows will approve their gates and carry on by themselves." if on else "Auto-approve is now OFF. Atlas will stop at every approval again.")
        elif a == "gap_report":
            S._start(cid, "studio", lambda p: S.docs_vs_app(cid, p), "Compare the documents with the application", echo=not quiet)
        elif a == "gap_tests":
            def go_gap(p):
                ids = S.build_gap_items(cid, p)
                return S.run_suite(cid, p, only=ids, kind="new", note="Tests for what the documents say and the site does not do") if ids else {}
            S._start(cid, "studio", go_gap, "Write tests for the untested features", echo=not quiet)
        elif a == "not_now":
            S.say(cid, "Not now", "text", who="user")
            s["pending_new"] = None
            S.save(cid)
        elif a == "stop" and S.stop_work(cid):
            S.say(cid, "Stop", "text", who="user")
        elif a in ("pause", "resume", "stop", "skip_next") and S.live(cid) and S.CTL.get(cid) and not (a == "stop" and s["run"].get("state") == "paused"):
            S.say(cid, {"pause": "Pause", "resume": "Resume", "stop": "Stop the run", "skip_next": "Skip the next test"}[a], "text", who="user")
            S.control(cid, a)
        elif a in S.ACTION_TEXT and S.live(cid):
            S.say(cid, S.ACTION_TEXT[a], "text", who="user")
            S.CMDS[cid].put({"cmd": {"skip_agents": "skip"}.get(a, a)})
        return {"id": cid}
    if t == "text":
        text = (ev.get("text") or "").strip()
        if not text:
            return {"id": cid}
        if not quiet:
            S.say(cid, text, "text", who="user")
        if s.get("waiting_file") and S.live(cid) and cid in S.CMDS and not S.talk_live(cid, text):        # a typed answer while Atlas waits for a file
            if re.search(r"wrong|galat|again|dobara|provide|upload|myself|khud|change|different|another|instead|not (this|that)", text, re.I):
                S.CMDS[cid].put({"cmd": "again", "text": text})
                S.say(cid, f"Sorry. Let us do “{s['waiting_file']['label']}” again, with nothing chosen for you.", "text")
            else:
                S.say(cid, f"I am waiting for your file for “{s['waiting_file']['label']}”. Use the upload button above, drop the file here, or press Back / Skip.", "text")
            return {"id": cid}
        if S.talk_live(cid, text) and not (s["run"].get("state") == "paused" and S.YES.match(text)):
            return {"id": cid}
        if s["run"].get("state") == "paused" and cid in S.CMDS and S.YES.match(text):
            S.CMDS[cid].put({"cmd": "continue"})
        elif s["run"].get("state") == "paused" and cid in S.CMDS and S.NO.match(text):
            S.CMDS[cid].put({"cmd": "stop"})
        elif S.live(cid):
            threading.Thread(target=S._route_scoped, args=(cid, text), daemon=True).start()
        else:
            threading.Thread(target=S._route_scoped, args=(cid, text), daemon=True).start()
    return {"id": cid}


def handle_home(ev):
    S.greet_home()
    if ev.get("type") == "text":
        text = (ev.get("text") or "").strip()
        if not text:
            return {"id": S.HOME}
        S.say(S.HOME, text, "text", who="user")
        m = re.search(r"(?:called|named|name is|name:)\s+[\"“']?([^\"”'.,!?]+)", text, re.I)
        name = m.group(1).strip() if m else re.sub(r"^(create|new|make|start|banao|bana do)( a)?( new)?( project)?[:\s]+", "", text, flags=re.I).strip() or text
        chatty = re.match(r"^(i |i'|we |can you|could you|please|pls|want|let'?s|hello|hi\b|hey|help|test |create$|new project$)", name, re.I) and not m
        if chatty or len(name) > 60 or len(name.split()) > 6:
            S.say(S.HOME, "Sure. What is the project called? Just the name, for example: My web shop.")
            return {"id": S.HOME}
        return {"id": S.start_project(name)}
    return {"id": S.HOME}


def view(cid, since=0):
    if cid == S.HOME:
        S.greet_home()
    elif not S.state(cid)["msgs"]:
        S.handle(cid, {"type": "hello"})
    s = S.state(cid)
    return {"msgs": s["msgs"][since:], "total": len(s["msgs"]), "run": {k: s["run"].get(k) for k in ("state", "idx", "total", "started")}, "suite": len(s["suite"]), "resume": bool(s.get("pending_resume")) or any(r.get("status") == "waiting" for r in (s["run"].get("results") or [])),
            "resume_run": len((S.stopped_run(cid) or (None, []))[1]) if cid != S.HOME and s["run"].get("state") not in ("running", "paused", "paused_by_user") else 0,
            "ai": {"available": brain.available(), **(brain.USAGE if cid == S.HOME else S.ai_usage(cid))}, "op": s.get("op"), "now": time.time()}
