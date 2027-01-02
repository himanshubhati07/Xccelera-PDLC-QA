"""Understanding the tester: free text, talking while a job runs, and every chat button (events).

Moved out of studio.py. Shared state, constants and helpers are reached through S (the studio module),
so tests that replace studio.<name> still reach this code."""
import json
import re
import threading
import time
import checked
import covlist
import explorer_ext, studio_ext
import brain
import discover
import docs as docs_mod

import understand as understand_mod
import activity
import chatactions
import chatagent
import planner
import studio as S

JOB_FORMS = ("answer", "secret", "target", "role_login_run")        # the forms that answer a waiting job: only these can be a late or second click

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
    if re.search(r"\b(positive|negative|edge)\b.*\b(missing|every feature|each feature|all features|har feature)\b|\b(missing|every feature|each feature|har feature)\b.*\b(positive|negative|edge)\b", t):
        return S.handle(cid, {"type": "action", "action": "variants"}, quiet=True)
    if re.search(r"\b(think of|more tests|other tests|what else (can|could|should) (we|i|you) test|aur (kya )?test|aur tests?)\b", t):
        return S.handle(cid, {"type": "action", "action": "ideas"}, quiet=True)
    if re.search(r"\b(what (is|does) (this|the) (site|product|app|website)|what did you (understand|learn)|understanding|samjh|samajh)\b", t):
        return S.handle(cid, {"type": "action", "action": "understand" if not understand_mod.load(S.API.cdir(cid)) else "show_understanding"}, quiet=True)
    if re.search(r"\b(test map|kinds of testing|types of testing|testing types|guide coverage)\b", t):
        return S.handle(cid, {"type": "action", "action": "test_map"}, quiet=True)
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


def control(cid, what, msg=None):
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
            S.answer(cid, {"cmd": "continue"}, msg)
    elif what == "stop":
        ctl["stop"], ctl["pause"] = True, False
        ctl["go"].set()
        drop_queue(cid)
        if hasattr(S.API, "job_stop") and run.get("state") == "running" and cid not in S.WAITING:
            S.API.job_stop(cid)                                       # the test in progress is dropped at its next step, not waited out
        if run.get("state") == "paused" or cid in S.WAITING:                # waiting at a problem or at a question: Stop must end the wait
            S.answer(cid, {"cmd": "stop"})
        else:
            S.say(cid, "Stopping now. The test in progress is dropped; the results so far are saved.", "text")
    elif what in ("skip_next", "skip_current"):
        if run.get("state") == "paused":                              # waiting at a problem: skipping means "go on"
            S.answer(cid, {"cmd": "skip"}, msg)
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
        S.answer(cid, {"cmd": "retry"})
        return True
    S.say(cid, "Nothing is waiting to be run again. Retry works when the run has stopped at a problem.", "text")
    return False


QUEUED = {}                  # project id -> [(kind, fn, label)] asked for while something else was running: done right after it, never refused

def queued(cid):
    return [label for _k, _f, label in QUEUED.get(cid) or []]


def drop_queue(cid):
    """Stop means stop: what was waiting to start is dropped too, and said so."""
    gone = QUEUED.pop(cid, None)
    if gone:
        S.say(cid, "I also dropped what was waiting to start: " + "; ".join(x[2] for x in gone) + ".", "text")


def _run_queued(cid):
    def wait():
        for _ in range(3000):                                  # the job that just ended still counts as running for a moment
            j = activity.job(cid)
            if not (j and j.get("state") == "running"):
                break
            time.sleep(0.2)
        todo = QUEUED.get(cid)
        if todo and cid not in S.GONE:
            kind, fn, label = todo.pop(0)
            S.say(cid, f"Now starting what you asked next: {label}.", "text")
            _start(cid, kind, fn, label, echo=False)
    threading.Thread(target=wait, daemon=True).start()


def stop_work(cid):
    """Stop a job that is not a test run (building, updating, exploring). True when there was one to stop."""
    if S.live(cid) and S.CTL.get(cid):
        return False
    drop_queue(cid)
    if hasattr(S.API, "job_stop") and S.API.job_stop(cid):
        if cid in S.WAITING and cid in S.CMDS:                          # a job that waits for an answer wakes up and ends
            S.answer(cid, {"cmd": "stop"})
        S.audit(cid, "job_stop", "", "tester")
        S.say(cid, "Stopping. I will stop at the next step, so it can take a few seconds.", "text")
        return True
    return False


def talk_live(cid, text):
    """Handle a sentence that is about the run that is happening right now. True if it was handled."""
    if not (S.live(cid) and S.CTL.get(cid)):
        return bool(S.STOP_RX.match(text)) and S.stop_work(cid)
    for rx, fn in S.LIVE_TALK:
        if rx.search(text):
            fn(cid)
            return True
    return False


EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
NOT_A_PASSWORD = {"and", "or", "with", "aur", "ke", "se", "is", "hai", "password", "pass", "pwd", "pw", "login", "use", "for", "the", "to", "id", "role"}


def logins_in_text(text):
    """Logins typed or pasted in the chat: a table (role, e-mail, password), "role: a@b.c password: x" lines, or "a@b.c x".
    Returns [(role, e-mail, password)]. A sentence that only names an e-mail gives nothing."""
    out = []
    for line in str(text or "").splitlines():
        found = list(EMAIL.finditer(line))
        for i, m in enumerate(found):
            rest = line[m.end():found[i + 1].start() if i + 1 < len(found) else len(line)]
            kw = re.search(r"\b(?:pass(?:word)?|pwd|pw)\b\s*(?:is|hai|:|=|-)?\s*(\S+)", rest, re.I)
            words = rest.replace("|", " ").replace(",", " ").replace(";", " ").split()
            pw = kw.group(1) if kw else (words[0] if words else "")
            pw = pw.strip(",;|\"'“”")
            if not pw or pw.lower() in NOT_A_PASSWORD or EMAIL.fullmatch(pw):
                continue
            if not (kw or "\t" in line or "|" in line or re.search(r"[\d\W_]", pw)):          # "write to a@b.c today" is a sentence, not a login
                continue
            before = line[found[i - 1].end():m.start()] if i else line[:m.start()]
            if i:
                before = before.split(pw, 1)[-1] if pw in before else before
            role = re.sub(r"(?i)\b(role|name|user ?name|e-?mail|login|id)\s*[:=-]?\s*$", "", before).strip(" \t:,;|-–•*")
            out.append((role[:60], m.group(0), pw))
    return out


def take_logins(cid, found):
    """Save logins given in the chat (Credentials tab, password only in the .env), and answer a login form the run waits at. Returns the plain line shown instead of the message."""
    s = S.state(cid)
    form = next((m for m in reversed(s["msgs"][-6:]) if m.get("kind") == "form" and m.get("name") == "role_login_run"), None) if cid in S.WAITING else None
    names = []
    for role, email, pw in found:
        label = role or email.split("@")[0].replace(".", " ").title()
        if form and email == found[0][1]:
            continue                                                    # the waiting run saves this one itself
        S.vault_save(cid, {"label": label, "kind": "login", "username": email, "secret": pw, "source": "given in the chat"})
        names.append(f"{label} ({email})")
    if form:
        role, email, pw = found[0]
        with S.LOCK:
            form.update(kind="text", text=f"(login for “{role or 'another role'}”: given in the chat, the password is not kept in the chat)", fields=[], buttons=[])
        S.CMDS[cid].put({"cmd": "role_login", "values": {"role": role or next((f.get("value") for f in form.get("fields", []) if f.get("name") == "role"), ""), "email": email, "password": pw}})
        names.insert(0, f"{role or 'the asked role'} ({email}, used by the run now)")
    S.save(cid)
    return f"(I gave {len(found)} login{'s' if len(found) != 1 else ''}: {', '.join(names)}. The passwords are not kept in the chat.)"


SKIPISH = re.compile(r"\b(skip|remove|chhod|chod|hata|hatao|ignore|leave it|report (it|a problem)|(it is|it's|ye|yeh) (an? )?(issue|problem|bug))\b", re.I)


def answer_waiting(cid, text):
    """While a run waits at a question, a typed "2", "skip it" or the words of a button answer it, the same as pressing the button. True when it did."""
    s = S.state(cid)
    if not (S.live(cid) and cid in S.WAITING and cid in S.CMDS):
        return False
    last = next((m for m in reversed(s["msgs"]) if m.get("who") == "atlas" and (m.get("buttons") or m.get("kind") == "form")), None)
    if not last:
        return False
    t = text.strip().strip(".!").lower()
    if last.get("kind") == "form" and last.get("name") == "answer":
        if not SKIPISH.search(t):
            return False
        with S.LOCK:
            last.update(kind="text", text="(you answered: skip it)", fields=[], buttons=[])
        S.CMDS[cid].put({"cmd": "answer", "value": "", "opener": ""})
        S.say(cid, "Skipped. I note it as a problem in this test, and the run goes on.", "text")
        return True
    opts = [b for b in last.get("buttons") or [] if re.fullmatch(r"opt_\d+", str(b.get("action", "")))]
    num = re.fullmatch(r"(?:option|choice|no\.?)?\s*(\d)", t)
    pick = opts[int(num.group(1)) - 1] if num and 1 <= int(num.group(1)) <= len(opts) else \
        next((b for b in opts if b["label"].strip().lower() == t), None) or (next((b for b in opts if b["label"].lower().startswith("skip")), None) if SKIPISH.search(t) else None)
    if not pick:
        return False
    S.say(cid, f"(you chose: {pick['label']})", "text")
    S.CMDS[cid].put({"cmd": pick["action"]})
    return True


def teach_names(cid, values):
    """The names the tester typed in the card shown after a run: kept for the next runs (the same place as a name taught during a test)."""
    s = S.state(cid)
    form = next((m for m in reversed(s["msgs"]) if m.get("kind") == "form" and m.get("name") == "teach_names"), None)
    if not form:
        return
    learned, got, ids = S.load_json(S.API.cdir(cid) / "learned.json", {}), [], []
    for i, u in enumerate(form.get("unfound") or []):
        v = str(values.get(f"n{i}") or "").strip()
        if v:
            learned[u["label"]] = v
            got.append(f"“{u['label']}” is “{v}”")
            if u.get("item"):
                ids.append(u["item"])
    with S.LOCK:
        form.update(kind="text", text="(names after the run: " + ("; ".join(got) if got else "none given") + ")", fields=[], buttons=[])
    if got:
        S.save_json(S.API.cdir(cid) / "learned.json", learned)
        S.audit(cid, "learned_name", "; ".join(got), "tester")
    S.save(cid)
    if got:
        S.say(cid, f"Thanks. I use {'this name' if len(got) == 1 else 'these names'} from now on.", "text",
              buttons=[S.btn(f"Run {'this test' if len(set(ids)) == 1 else 'these tests'} again", "run_items", "pri", ids=list(dict.fromkeys(ids)))] if ids else [])
    else:
        S.say(cid, "Fine, nothing changed. Those tests stay marked as test problems.", "text")


def status_now(cid):
    """The truth about what Atlas is doing this moment, from the run itself (never from a guess): which test, how far, how long, what it is waiting for, what just finished."""
    s = S.state(cid)
    run, op = s.get("run") or {}, s.get("op")
    st = run.get("state")
    kinds = {i["id"]: i.get("type") for i in s["suite"]}
    now = activity.activity(cid)
    if st not in ("running", "paused", "paused_by_user"):
        if now["state"] not in ("idle", "thinking"):
            return activity.sentence(cid)                                 # building, exploring, waiting for an answer, stopping: never "nothing is running"
        last = (run.get("results") or [])[-1:] or []
        return "Nothing is running right now." + (f" The last test I ran was “{last[0]['title']}”: {checked.label(checked.judged(last[0], kinds.get(last[0].get('item')))['status'])}." if last else "") + " Say what you want me to do, or press a button below."
    ids = (S.CTL.get(cid) or {}).get("ids") or []
    idx, total = run.get("idx", 0), run.get("total", 0)
    title = next((i["title"] for i in s["suite"] if idx < len(ids) and i["id"] == ids[idx]), "")
    done = checked.judged_run(run, kinds)["results"]
    ok = sum(1 for x in done if x["status"] == "passed")
    bad = sum(1 for x in done if x["status"] == "failed")
    hollow = sum(1 for x in done if x["status"] == "unproven")
    el = time.time() - (run.get("started") or time.time())
    out = [f"A run is going: test {min(idx + 1, total)} of {total}" + (f", “{title}”" if title else "") + f". It has been running for {int(el // 60)} min {int(el % 60)} s."]
    if op and op.get("ended") is None and op.get("detail"):
        out.append("Right now: " + op["detail"] + ".")
    if now["state"] == "stopping":
        out.append("Stop was pressed: I am finishing the current step.")
    elif now["state"] == "waiting" and st == "running":
        out.append("It is waiting for your answer: " + ((now["question"] or {}).get("title") or "see the card above")[:200] + " You can type the answer here, or say skip or stop.")
    if st == "paused":
        out.append("It is waiting for YOU in the chat: a test found a problem and needs a decision (Continue, Run again, Skip or Stop).")
    elif st == "paused_by_user":
        out.append("You paused it. Say “resume” to carry on.")
    if done:
        out.append(f"So far: {ok} passed, {bad} failed, " + (f"{hollow} not proven, " if hollow else "") + f"{len(done) - ok - bad - hollow} skipped or other. Last finished: “{done[-1]['title']}” ({checked.label(done[-1]['status'])}).")
    if idx > 0 and el > 60:
        out.append(f"At this speed about {int(el / max(idx, 1) * max(total - idx - 1, 0) // 60)} more minutes are needed.")
    return " ".join(out)


def _run_summary(cid):
    """The last run in full: its name, every count, and which tests (with the reason) did not simply pass. The Result card counts “skipped or test problems” together."""
    s = S.state(cid)
    run = s["run"] if s["run"].get("results") else ((S._runs_old_to_new(cid) or [{}])[-1])
    res = checked.judged_run(run, {i["id"]: i.get("type") for i in s["suite"]})["results"]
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
    for k in ("failed", "test_problem", "skipped", "unproven", "needs_review", "unstable", "waiting"):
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


def _start(cid, kind, fn, label, echo=True):
    if echo:
        S.say(cid, label, "text", who="user")
    j = activity.job(cid)
    if j and j.get("state") == "running":
        if label not in queued(cid):
            QUEUED.setdefault(cid, []).append((kind, fn, label))
        S.say(cid, f"I am still busy with something else. “{label}” starts right after it. Say “stop” to drop both.", "text")
        return
    def guarded(progress):
        host = discover.host_of((S.API.conn(cid) or {}).get("url", "")) if S.API.conn(cid) else ""
        if host:
            discover.MFA_BY_HOST[host] = lambda lab, attempt=0: S.need_code(cid, lab, attempt)
        S.op_start(cid, label)
        try:
            with brain.project(cid):
                out = fn(progress)
            S.op_end(cid, True)
            if QUEUED.get(cid):
                _run_queued(cid)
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
            if QUEUED.get(cid):
                _run_queued(cid)
            raise
    _, err = S.API.start_job(cid, "studio", guarded)
    if err:
        S.say(cid, err)


def handle(cid, ev, quiet=False):
    if cid == S.HOME:
        return S.handle_home(ev)
    s = S.state(cid)
    t = ev.get("type")
    if (t == "need_file" or (t == "form" and ev.get("name") in JOB_FORMS)) and S.live(cid) and S.stale_click(cid, ev.get("msg")):
        return {"id": cid}                                  # sent twice, or an older form: it must not answer (or close) the one that is open now
    if t == "hello":
        if not s["msgs"]:
            S.say(cid, f"Project “{S.API.conn(cid)['name']}” is selected. I can test it end to end, test one part, or check what is new.", "text",
                buttons=[S.btn("Start testing everything", "run", "pri"), S.btn("Is anything new on the site?", "check_changes")] if s["suite"] else [S.btn("Build my test suite", "build", "pri")])
        return {"id": cid}
    if t == "form":
        if ev.get("name") in JOB_FORMS and not S.live(cid):              # the work that asked has ended (restart, stop, error): say so, never swallow the answer
            for m in s["msgs"]:
                if m.get("kind") == "form" and m.get("name") == ev.get("name"):
                    m.update(kind="text", text="(this question is over: the work it belonged to has ended)", fields=[], buttons=[])
            S.save(cid)
            S.say(cid, "That question is over: the work it belonged to has ended, so nothing was waiting for it. Nothing is stuck. Tell me what to do next.", "text")
            return {"id": cid}
        if ev.get("name") == "access":
            S.submit_access(cid, ev.get("values") or {})
        elif ev.get("name") == "role_login":
            studio_ext.role_login(cid, ev.get("values") or {})
        elif ev.get("name") == "role_login_run" and S.live(cid):
            vals = ev.get("values") or {}
            with S.LOCK:
                for m in S.state(cid)["msgs"]:
                    if m["kind"] == "form" and m.get("name") == "role_login_run":
                        m.update(kind="text", text=f"(login for “{vals.get('role', '')}”: given, the password is not kept in the chat)", fields=[], buttons=[])
            S.save(cid)
            S.answer(cid, {"cmd": "role_login", "values": vals}, ev.get("msg"))
        elif ev.get("name") in ("plan_scope", "plan_run"):
            planner.submit(cid, ev.get("name"), ev.get("values") or {}, ev.get("msg"))
        elif ev.get("name") == "teach_names":
            teach_names(cid, ev.get("values") or {})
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
            S.answer(cid, {"cmd": "answer", "value": v, "opener": first}, ev.get("msg"))
        elif ev.get("name") == "secret" and S.live(cid):
            vals = ev.get("values") or {}
            with S.LOCK:
                for m in S.state(cid)["msgs"]:
                    if m["kind"] == "form" and m.get("name") == "secret":
                        m.update(kind="text", text="(secret form: done, the value is not kept in the chat)", fields=[], buttons=[])
            S.save(cid)
            S.answer(cid, {"cmd": "secret", "value": vals.get("value", ""), "save": vals.get("save") in (True, "true", "on", 1)}, ev.get("msg"))
        elif ev.get("name") == "target" and S.live(cid):
            v = (ev.get("values") or {}).get("target", "").strip()
            S.say(cid, v, "text", who="user")
            S.answer(cid, {"cmd": "target", "value": v}, ev.get("msg"))
        return {"id": cid}
    if t == "docs":
        if s.get("waiting_file") and S.live(cid):                        # a file dropped while Atlas waits for one is the answer, not a new document
            paths = [str(S.API.cdir(cid) / "uploads" / re.sub(r"[^A-Za-z0-9._-]", "_", f)) for f in (ev.get("files") or [])]
            S.say(cid, ", ".join(ev.get("files") or []), "text", who="user")
            S.answer(cid, {"cmd": "file", "path": paths[0] if paths else "", "paths": paths})
            return {"id": cid}
        S.add_docs(cid, ev.get("files") or [], ev.get("kind") or "user_guide")
        return {"id": cid}
    if t == "need_file" and not S.live(cid):
        S.say(cid, "I have the file, but the test that asked for it has ended. Run it again and I will use the file.", "text")
        return {"id": cid}
    if t == "need_file" and S.live(cid):
        S.say(cid, ", ".join(ev.get("files") or []), "text", who="user")
        paths = [str(S.API.cdir(cid) / "uploads" / re.sub(r"[^A-Za-z0-9._-]", "_", f)) for f in (ev.get("files") or [])]
        S.answer(cid, {"cmd": "file", "path": paths[0] if paths else "", "paths": paths}, ev.get("msg"))
        return {"id": cid}
    if t == "action":
        return chatactions.do(cid, s, ev, quiet)
    if t == "text":
        text = (ev.get("text") or "").strip()
        if not text:
            return {"id": cid}
        if not quiet and chatagent.take_secrets(cid, text, quiet):         # a password or code typed in the box: taken here, never shown or sent to the AI
            return {"id": cid}
        found = logins_in_text(text)
        if found and chatagent.sign_in_with(cid, text, found, quiet):    # the project had no login: this is the one to sign in with
            return {"id": cid}
        if found:                                                        # never keep a password in the chat: save the logins, show a line without them
            line = take_logins(cid, found)
            if not quiet:
                S.say(cid, line, "text", who="user")
            S.say(cid, "Saved in the Credentials tab. I use them for the role and access checks." + (" The run goes on with the first one." if "used by the run now" in line else ""), "text")
            return {"id": cid}
        if not quiet:
            S.say(cid, chatagent.mask(text), "text", who="user")
        if s.get("waiting_file") and S.live(cid) and cid in S.CMDS and not S.talk_live(cid, text):        # a typed answer while Atlas waits for a file
            if chatagent.GEN_RX.match(text):
                chatagent.generate(cid)
            elif S.SKIP_RX.match(text):
                S.answer(cid, {"cmd": "skip"})
                S.say(cid, "Skipped.", "text")
            elif re.search(r"wrong|galat|again|dobara|provide|upload|myself|khud|change|different|another|instead|not (this|that)", text, re.I):
                S.answer(cid, {"cmd": "again", "text": text})
                S.say(cid, f"Sorry. Let us do “{s['waiting_file']['label']}” again, with nothing chosen for you.", "text")
            elif brain.available() and ("?" in text or len(text.split()) > 3):
                chatagent.later(cid, chatagent.mask(text))
            else:
                S.say(cid, f"I am waiting for your file for “{s['waiting_file']['label']}”. Use the upload button above or drop the file here. Or say “skip”, or “make it yourself”.", "text")
            return {"id": cid}
        if not chatagent.fast(cid, text):
            chatagent.later(cid, chatagent.mask(text))                   # nothing said to be a password or code leaves this computer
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


def view(cid, since=0, held=()):
    if cid == S.HOME:
        S.greet_home()
    elif not S.state(cid)["msgs"]:
        S.handle(cid, {"type": "hello"})
    s = S.state(cid)
    closed = [s["msgs"][n] for n in held if 0 <= n < min(since, len(s["msgs"])) and not (s["msgs"][n].get("fields") or s["msgs"][n].get("buttons"))]
    return {"activity": activity.activity(cid), "closed": closed, "msgs": s["msgs"][since:], "total": len(s["msgs"]), "run": {k: s["run"].get(k) for k in ("state", "idx", "total", "started")}, "suite": len(s["suite"]), "resume": bool(s.get("pending_resume")) or any(r.get("status") == "waiting" for r in (s["run"].get("results") or [])),
            "resume_run": len((S.stopped_run(cid) or (None, []))[1]) if cid != S.HOME and s["run"].get("state") not in ("running", "paused", "paused_by_user") else 0,
            "ai": {"available": brain.available(), **(brain.USAGE if cid == S.HOME else S.ai_usage(cid))}, "op": s.get("op"), "now": time.time()}
