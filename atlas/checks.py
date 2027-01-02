"""How each kind of test runs (API, pages, site health, login, sign-up, load, flows, agents, workflows, AI answers).

Moved out of studio.py. Shared state, constants and helpers are reached through S (the studio module),
so tests that replace studio.<name> still reach this code."""
import json
import queue
import re
import shutil
import time
import uuid
import agentrun, edgegen
import agents
import apiagent
import apidoc
import checked
import crossbrowser
import pagecheck
import rolecheck
import authcheck
import controls
import signupcheck
import loadcheck
import seccheck
import sitecheck
import vault
import studio_ext
import brain
import discover
import explain
import flowrun
import testgen
from core import acts_when_opened

import studio as S

def ci_status(cid):
    """What a CI job needs: is a run going, and the result of the latest one. exit 0 = it finished, judged something, nothing failed and no open Critical/High bug;
    1 = something to look at. A run that never got to judge anything (login failed, everything skipped, stopped, no run at all) is not a success."""
    runs = S._runs_old_to_new(cid)
    last = runs[-1] if runs else None
    no_run = S.state(cid).get("ci_after") is not None and (last or {}).get("id", "") == S.state(cid)["ci_after"]
    if no_run:                                                         # the run CI asked for ended before it made a record: the older result is not its result
        last = None
    res = checked.judged_run(last, {i["id"]: i.get("type") for i in S.state(cid)["suite"]})["results"]
    n = lambda k: sum(1 for x in res if x["status"] == k)               # noqa: E731
    open_bugs = [b for b in S.bugs_of(cid) if S.bug_open(b)]
    bad_bugs = [b for b in open_bugs if b["severity"] in ("Critical", "High") and b.get("confidence") != "unverified"]
    running = S.live(cid) or S.unattended(cid)
    gold = next((r for r in S.ai_runs(cid) if r.get("kind") == "golden"), None)
    gate = (S.ai_run_get(cid, gold["id"]) or {}).get("gate") if gold else None
    judged = n("passed") + n("failed")
    return {"state": "running" if running else ("idle" if last else "did not run" if no_run else "never run"), "run": (last or {}).get("id"), "started": (last or {}).get("started"), "ai_gate": gate,
            "passed": n("passed"), "unproven": n("unproven"), "failed": n("failed"), "blocked": n("blocked"), "skipped": n("skipped"), "unverified": n("unverified"),
            "open_bugs": len(open_bugs), "critical_high_bugs": [{"id": b["id"], "severity": b["severity"], "title": b["title"]} for b in bad_bugs],
            "exit": 0 if not running and last and last.get("state", "done") == "done" and judged and not n("failed") and not bad_bugs and (not gate or gate.get("ok")) else 1}


def unattended(cid):
    t = S.UNATTENDED.get(cid)
    if t and time.time() - t > (S.MAX_RUN_MINUTES + 15) * 60:
        S.UNATTENDED.pop(cid, None)           # a leaked flag must never silence the questions of a later, attended run
        return False
    return bool(t)


def run_unattended(cid, why="scheduled"):
    """Start a run nobody watches: it never asks. Tests that need a decision or a file are skipped, nothing is created on the site (unless it was allowed before), agents only if approved before,
    and after a problem it carries on. Returns (started, reason)."""
    if cid == S.HOME or not S.API.conn(cid):
        return False, "no such project"
    if S.live(cid) or (S.API.job_state(cid) == "running" if hasattr(S.API, "job_state") else False):
        return False, "busy"
    s = S.state(cid)
    if not s["suite"]:
        return False, "no suite"
    email, pw = S.API.creds(S.API.conn(cid))
    if not (email and pw):
        return False, "no login saved for this project"
    S.UNATTENDED[cid] = time.time()
    before = S._runs_old_to_new(cid)
    s["ci_after"] = before[-1].get("id", "") if before else ""          # ci_status: with no newer run record, this attempt made none
    S.save(cid)
    S.audit(cid, "unattended_run", why, "scheduler")
    S.say(cid, f"Unattended run started ({why}). I will not ask anything: tests that need a decision or a file are skipped, and I carry on after a problem.", "text")

    def fn(p):
        try:
            return S.run_suite(cid, p, kind="ci" if "CI" in why else "scheduled")
        finally:
            S.UNATTENDED.pop(cid, None)
    S._start(cid, "studio", fn, f"Unattended run ({why})", echo=False)
    return True, "started"


def _stopping(cid):
    return bool((S.CTL.get(cid) or {}).get("stop") or (getattr(S.JOB_LOCAL, "job", None) or {}).get("stop"))


def _wait(cid, hours=6):
    """The tester's answer to the question just asked. An answer given on an older card (a second click on Continue) is thrown away, so it cannot answer this one unseen."""
    if S.unattended(cid):
        return {"cmd": "skip"}
    q = S.CMDS.setdefault(cid, queue.Queue())
    if _stopping(cid):                                   # Stop was already said: nothing more is asked
        return {"cmd": "stop"}
    of, asked = getattr(S.JOB_LOCAL, "asked", (cid, 0))
    asked = asked if of == cid else 0
    S.ASKING[cid] = asked
    S.WAITING.add(cid)
    end = time.time() + hours * 3600
    try:
        while True:
            cmd = q.get(timeout=max(end - time.time(), 0.01))
            if cmd.get("at", asked) >= asked or (cmd.get("cmd") == "stop" and _stopping(cid)):
                return cmd
    except queue.Empty:
        return {"cmd": "stop"}
    finally:
        S.WAITING.discard(cid)


def _issue(cid, item, title, lines, buttons=None):
    fix = [S.btn("Fix this test and run it again", "repair")] if item.get("type") == "flow" else []
    S.say(cid, title, "issue", item=item["id"], lines=lines,
        buttons=buttons or [S.btn("Continue", "continue", "pri")] + fix + [S.btn("Run this again", "retry"), S.btn("Skip it", "skip"), S.btn("Stop the run", "stop", "bad")])


def prune_generated(cid):
    """Automatic empty-form checks that were made for buttons which are not form openers (article buttons such as “Add & Norm”). They were made without AI; removing them costs nothing.
    Returns the removed items."""
    s = S.state(cid)
    bad = []
    for it in s["suite"]:
        if it.get("generated") != "negative":
            continue
        click = next((x.get("target") for x in it.get("steps", []) if x.get("do") == "click"), "")
        path = next((str(x.get("value") or "") for x in it.get("steps", []) if x.get("do") == "goto"), "")
        if click and not edgegen.is_form_opener(click, path):
            bad.append(it)
    if bad:
        s["suite"] = [i for i in s["suite"] if i not in bad]
        S.audit(cid, "suite_pruned", ", ".join(i["id"] for i in bad), "atlas")
        S.save(cid)
        S.say(cid, f"I removed {len(bad)} automatic check{'s' if len(bad) != 1 else ''} that tried to send an empty form where there is no form (buttons inside articles, such as “{next((x.get('target') for x in bad[0]['steps'] if x.get('do') == 'click'), '')}”).",
            "card", title="Suite cleaned", lines=[f"{i['id']}: {i['title'][:90]}" for i in bad[:10]])
    return bad


def _own_pages(cid, s, d, tabs):
    """The site map can change after the suite was built (a call moves from one page to another). Then one page's item still lists another page's
    checks, which also has them: the same check twice under one id, and the page's own calls never tested. Each such item gets its own page's checks. No AI."""
    items = {i["id"]: i for i in s["suite"] if i["type"] == "api" and i.get("cases")}
    seen = [x for i in items.values() for x in i["cases"]]
    if len(seen) == len(set(seen)):
        return
    page = {c["id"]: c["tab"] for c in testgen.make_cases(tabs, public=d.get("public"), keep=S.API.cdir(cid))}
    fixed, emptied = [], []
    for key, it in items.items():
        theirs = {x for x in it["cases"] if page.get(x) and page[x] != it.get("area")
                  and x in (items.get(f"API-{S.slug(page[x])}") or {}).get("cases", [])}
        if not theirs or key != f"API-{S.slug(it.get('area') or '')}":
            continue
        listed = {x for other in items.values() for x in other["cases"]}
        it["cases"] = [x for x in it["cases"] if x not in theirs] + [x for x, tab in page.items() if tab == it.get("area") and x not in listed]
        it["n"] = len(it["cases"])
        fixed.append(it)
        if not it["cases"]:
            emptied.append(it)
    if not fixed:
        return
    s["suite"] = [i for i in s["suite"] if i not in emptied]
    S.audit(cid, "suite_api_pages", "; ".join(f"{i['id']}: now {i['n']} checks of its own page" for i in fixed), "atlas")
    S.save(cid)
    S.say(cid, "The site map changed since the suite was built, so some API checks were listed twice. Each of these now tests its own page: "
               + ", ".join(f"{i['area']} ({i['n']} checks)" for i in fixed[:6]) + ".", "text")


def refresh_api_items(cid):
    """API items list the case ids Atlas made when the suite was built. Addresses that are the same call for another record are now tested through their family's
    samples (testgen.families), so those ids are no longer made: drop them, keep each item's count right, and remove an API item that this left with none.
    No AI. Returns the number of case ids dropped."""
    s = S.state(cid)
    api = [i for i in s["suite"] if i["type"] == "api" and i.get("cases")]
    d = S.load_json(S.API.cdir(cid) / "discovery.json", None) if api else None
    if not d:
        return 0
    tabs = S.tabs_of(cid, d)
    fam = testgen.families([e for t in tabs for f in t["features"] for e in f["endpoints"]])
    grouped = {p for p, info in fam.items() if p not in info["samples"]}                     # the same call for another record: tested through its family's samples
    _own_pages(cid, s, d, tabs)
    api = [i for i in s["suite"] if i["type"] == "api" and i.get("cases")]
    book = (S.load_json(S.API.cdir(cid) / "case_ids.json", {}) or {}).get("read", {})
    gone = {cid_ for k, cid_ in book.items() if len(k.split(" ")) >= 3 and k.split(" ")[2] in grouped}   # "CHECK GET /path" -> only the ids of those addresses
    dropped, emptied = 0, []
    for it in api:
        keep = [x for x in it["cases"] if x not in gone]
        if len(keep) == len(it["cases"]):
            continue
        dropped += len(it["cases"]) - len(keep)
        it["cases"], it["n"] = keep, len(keep)
        if not keep:
            emptied.append(it)
    if not dropped:
        return 0
    s["suite"] = [i for i in s["suite"] if i not in emptied]
    S.audit(cid, "suite_api_grouped", f"{dropped} API checks dropped, {len(emptied)} items removed", "atlas")
    S.save(cid)
    S.say(cid, f"I made the API checks shorter: {dropped} checks tested the same call again for another record (for example the same page data for another repository), "
               f"with exactly the same reply. Now 3 samples of each such call are tested, and the test case says how many addresses it stands for."
               + (f" {len(emptied)} API item(s) had nothing else and were removed." if emptied else ""), "card", title="Suite made shorter",
          lines=[f"{i['id']}: {i['title'][:90]}" for i in emptied[:8]])
    return dropped


def redo_unclean(cid, progress):
    """The tests that did not run cleanly in the last run: drop the automatic checks that never applied, rewrite the tests that were wrong (AI), and run them again."""
    s = S.state(cid)
    ids = list(s.get("redo_ids") or [])
    if not ids:
        last = (S._runs_old_to_new(cid) or [{}])[-1]
        ids = [r["item"] for r in last.get("results", []) if r.get("status") in ("test_problem", "skipped")]
    gone = {i["id"] for i in S.prune_generated(cid)}
    last = {r["item"]: r for r in ((S._runs_old_to_new(cid) or [{}])[-1].get("results") or [])}
    left = []
    for iid in ids:
        if iid in gone:
            continue
        item = next((i for i in s["suite"] if i["id"] == iid), None)
        if not item:
            continue
        res = last.get(iid) or {}
        if res.get("status") == "test_problem" and item.get("type") == "flow" and res.get("steps"):
            progress(f"Rewriting {iid}")
            S.repair_item(cid, item, res)
        left.append(iid)
    s["redo_ids"] = []
    S.save(cid)
    if not left:
        return S.say(cid, "Nothing is left to run again: the checks that did not apply were removed.", "text", buttons=[S.btn("Test everything again", "run")])
    return S.run_suite(cid, progress, only=left, kind="partial", note="The tests that did not run cleanly, fixed and run again")


def repair_item(cid, item, res):
    """The AI rewrites a scenario that failed, now knowing what the page really offered (its buttons and fields) and the forms found on the site. Returns True when the steps were replaced."""
    if not brain.available():
        S.say(cid, "The AI part is not available on this computer, so I can not rewrite the test.", "text")
        return False
    if item.get("repairs", 0) >= 2:
        S.say(cid, "I already rewrote this test twice. Please look at it by hand: it may be a real problem.", "text")
        return False
    d = S.load_json(S.API.cdir(cid) / "discovery.json", None) or {}
    f = next((x for x in res.get("steps", []) if x["status"] == "failed"), None) or {}
    hint = f.get("hint") or {}
    prompt = (f"This browser test failed. Rewrite its steps so it follows what the page REALLY offers.\nScenario: {item['title']}. Promise: {item.get('promise') or '-'}. Expected: {item.get('expected') or '-'}.\n"
              f"Current steps: {json.dumps(item['steps'])}\nThe failed step: {f.get('do')} {f.get('target') or f.get('value') or ''} -> {f.get('detail')}\n"
              f"The page offered buttons: {hint.get('buttons')}; fields: {hint.get('fields')}; headings: {hint.get('headings')}; address: {hint.get('url')}\n"
              f"{S.td_block(cid)}FORMS found on the site (exact labels):\n{S.forms_text(d) or '(none)'}\n"
              "A form that creates something needs EVERY field it asks for filled (use ATLAS-TEST names), then its own submit button, then a check of the result on the page that follows. "
              "A list page may show a parent (a client or project) instead of the new item: check where the new thing really appears.\n"
              f'Return JSON: {{"what_was_wrong": "one plain sentence for a non-technical tester", "steps": [ ... ]}}\n{S.STEPS_HELP}')
    try:
        r = brain.ask_json(prompt, S.BRIEF_SYSTEM, timeout=240)
    except Exception as exc:                                                       # noqa: BLE001
        S.say(cid, f"I could not rewrite the test: {S.redact(str(exc), 140)}", "text")
        return False
    steps = [x for x in (r.get("steps") or []) if isinstance(x, dict) and x.get("do") in S.ALLOWED_DO]
    if len(steps) < 2 or steps[0].get("do") != "goto":
        S.say(cid, "The AI's new steps were not usable, so I kept the old test.", "text")
        return False
    item["steps"], item["steps_text"], item["repairs"] = steps, S.steps_text(steps), item.get("repairs", 0) + 1
    S.save(cid)
    S.audit(cid, "test_rewritten", f"{item.get('tc') or item['id']}: {r.get('what_was_wrong', '')[:160]}", "atlas")
    S.say(cid, "I rewrote this test and run it again now.", "card", title="Test rewritten", lines=[r.get("what_was_wrong") or "The steps did not match the page."] + [f"{i + 1}. {x}" for i, x in enumerate(item["steps_text"])])
    return True


def _diagnose(cid, item, res):
    f = next((x for x in res["steps"] if x["status"] == "failed"), None)
    if not f or not brain.available():
        return None
    seen = (f"Scenario: {item['title']}. It checks this promise from the documents: {item.get('promise') or '-'}\n"
            f"Steps so far: {[(x['do'], x.get('target') or x.get('value'), x['status']) for x in res['steps']]}\n"
            f"Failed step: {f['do']} {f.get('target') or f.get('value')} -> {f['detail']}\n"
            f"The page offered: {f.get('hint')}\n")
    try:
        first = brain.ask_json(
            "A browser test failed. Decide if it is a PRODUCT bug or a TEST problem (the test used a wrong label or address).\n" + seen +
            'Return {"verdict":"product_bug|test_problem|data_missing|unclear","plain":"2 short sentences a non-technical tester understands",'
            '"for_developer":"1 sentence naming the screen or feature to check"}',
            "You are a precise QA engineer. Be honest when it is unclear.", timeout=120)
        if first.get("verdict") == "product_bug" and not res.get("api_errors") and S.OWN_FAULT.search(f["detail"]):
            return {**first, "verdict": "unclear", "plain": f"{first.get('plain', '')} Atlas itself could not do this step in time, and that alone does not prove a bug."}
        if first.get("verdict") == "product_bug" and not res.get("api_errors"):
            second = brain.ask_json(
                "A tester wants to report this failed browser test as a bug of the product. A wrong bug report is worse than none. Look for an innocent reason: the test expects records, dates or prices "
                "that people change, it guessed a wording or a behaviour nobody promised, it skipped a step, it was signed out, the page was still loading.\n" + seen +
                f"The tester says: {first.get('plain', '')}\n"
                'Return {"certain_bug": true or false, "reason": "1 short sentence"}. true only when no innocent reason fits.',
                "You are a sceptical senior QA engineer who checks bug reports before they are filed.", timeout=120)
            if second.get("certain_bug") is not True:
                first = {**first, "verdict": "unclear", "plain": f"{first.get('plain', '')} A second check was not sure: {second.get('reason', '')}"}
        return first
    except Exception:                                                  # noqa: BLE001
        return None


def input_mode(cid, what="files or details"):
    """Who provides the inputs (files, values) a test needs? Asked ONCE per run, before anything is typed or uploaded: 'own' (the tester gives real ones) or 'auto' (Atlas makes samples).
    A sample drawing is nearly blank, so a product that really reads drawings may refuse it: that is why the tester is asked first. A run nobody watches uses samples."""
    s = S.state(cid)
    if s.get("input_mode"):
        return s["input_mode"]
    if S.unattended(cid):
        return "auto"
    S.say(cid, f"Some tests need {what} before they can go on (for example a document, a table or a picture). Who should provide them?", "card", title="Inputs: yours or generated?",
        lines=["Your own: you upload real files and give real values. Best for a real result: the product reads them like a customer's files.",
               "Generated: Atlas makes small sample files itself. Quick, but a sample drawing is almost empty, so a product that reads drawings may answer “the drawing was not read” and the test cannot move on.",
               "Either way I ask nothing again during this run."],
        buttons=[S.btn("I will provide them", "in_own", "pri"), S.btn("Atlas generates sample ones", "in_auto"), S.btn("Skip the tests that need them", "skip")])
    S.op_detail(cid, "Waiting for you: will you provide the files and details, or should Atlas generate sample ones?")
    cmd = S._wait(cid).get("cmd")
    s["input_mode"] = {"in_own": "own", "in_auto": "auto"}.get(cmd, "skip")
    S.audit(cid, "input_mode", {"own": "the tester provides the inputs", "auto": "Atlas generates sample inputs", "skip": "tests that need inputs are skipped"}[s["input_mode"]], "tester")
    S.save(cid)
    return s["input_mode"]


def accepted_types(accept="", fmt=""):
    """['.dxf', '.dwg', '.pdf'] from an accept string like '.dxf,.dwg,.pdf' (falls back to the one format Atlas knows)."""
    out = [x if x.startswith(".") else "." + x for x in re.split(r"[,\s]+", (accept or "").lower()) if re.fullmatch(r"\.?[a-z0-9]{2,5}", x)]
    return out or ([("." + fmt.lstrip(".")).lower()] if fmt else [])


def choose(cid, question, options, lines=None, title="The product needs a decision", wait_text=""):
    """Put a question with buttons in the chat and wait for the answer. Returns the index of the chosen option, or None (nobody answered / skipped)."""
    S.say(cid, question, "card", title=title, lines=(lines if lines is not None else [question]) + [f"{i + 1}. {o}" for i, o in enumerate(options)],
        buttons=[S.btn(o, f"opt_{i}", "pri" if i == 0 else "") for i, o in enumerate(options)])
    S.op_detail(cid, wait_text or "Waiting for you: choose an option in the chat")
    m = re.fullmatch(r"opt_(\d+)", str(S._wait(cid).get("cmd", "")))
    return int(m.group(1)) if m else None


def ask_file(cid, label, fmt="", accept="", multiple=False, pos=None, can_back=False):
    """Ask the tester for a real file for ONE slot. Says which slot it is (File 2 of 3), every type it accepts, whether several files may be given.
    Files given earlier for THIS slot are only offered as a button, never used on their own. Returns a list of paths, None (skipped) or BACK."""
    types = S.accepted_types(accept, fmt)
    tf = S.API.cdir(cid) / "testfiles" / (S.slug(label) or "file")
    earlier = [f for f in sorted(tf.glob("*"), key=lambda f: -f.stat().st_mtime) if f.is_file() and (not types or f.suffix.lower() in types)][:3] if tf.exists() else []
    s = S.state(cid)
    where = f"File {pos[0]} of {pos[1]}: " if pos else ""
    while True:
        S.say(cid, f"{where}please upload your file for “{label}”. " + (f"Accepted: {', '.join(types)}. " if types else "") + ("You can choose several files. " if multiple else "One file.")
            + (" You gave these for this slot earlier: use one with the button, or upload another." if earlier else ""), "need_file", label=label, accept=",".join(types), multiple=bool(multiple),
            buttons=[S.btn(f"Use {f.name} (given earlier)", f"opt_{i}") for i, f in enumerate(earlier)] + ([S.btn("← Back to the previous file", "back")] if can_back else []) + [S.btn("Skip this test", "skip")])
        S.op_detail(cid, f"Waiting for you: {where}upload “{label}” ({', '.join(types) or 'any file'})")
        s["waiting_file"] = {"label": label}
        try:
            cmd = S._wait(cid)
        finally:
            s.pop("waiting_file", None)
        c = cmd.get("cmd")
        if c == "file":
            paths = [x for x in (cmd.get("paths") or [cmd.get("path")]) if x]
            try:
                tf.mkdir(parents=True, exist_ok=True)
                for pth in paths:
                    if S.Path(pth).parent != tf:
                        shutil.copy(pth, tf / S.Path(pth).name)
            except Exception:                                          # noqa: BLE001
                pass
            return paths
        m = re.fullmatch(r"opt_(\d+)", str(c))
        if m and int(m.group(1)) < len(earlier):
            return [str(earlier[int(m.group(1))])]
        if c == "back":
            return S.BACK
        if c == "again":
            earlier = []                                               # the tester said that was wrong: ask cleanly, offer nothing
            continue
        return None


def _hooks(cid):
    """Things a scenario may need from the tester while it runs: a file Atlas cannot make, or a decision at an approval."""
    s = S.state(cid)

    def need_file(label, fmt):
        fmt = (fmt or "").lower().lstrip(".")
        mode = S.input_mode(cid)
        if mode == "skip":
            return None
        if mode == "own":
            got = S.ask_file(cid, label, fmt)
            return got[0] if got and got != S.BACK else None
        if fmt in agents.MAKEABLE or fmt in ("pdf", "xlsx", "docx", "csv", "txt", "png", "dxf", "json", "md"):
            name, data, _ = agents.sample_file(fmt, label)
            folder = S.API.cdir(cid) / "auto" / uuid.uuid4().hex[:6]
            folder.mkdir(parents=True, exist_ok=True)
            (folder / name).write_bytes(data)
            S.td_created(cid, "file made", name, f"sample .{fmt} file for “{label}” (on this computer; it was added to the site only if the test uploaded it)", run_id=S.state(cid)["run"].get("id", ""))
            S.say(cid, f"I made a small sample .{fmt} file for “{label}” myself.", "text")
            return str(folder / name)
        tf = S.API.cdir(cid) / "testfiles"
        have = sorted(tf.glob(f"*.{fmt}")) if fmt and tf.exists() else []
        if have:
            S.say(cid, f"I used the .{fmt} file you gave me earlier ({have[0].name}) for “{label}”.", "text")
            return str(have[0])
        S.say(cid, f"I need a real file for “{label}”" + (f" (.{fmt})" if fmt else "") + ". I cannot make this type myself. Upload one, or skip this test. I keep it and reuse it next time.", "need_file",
            label=label, buttons=[S.btn("Skip this test", "skip")])
        cmd = S._wait(cid)
        if cmd.get("cmd") == "file":
            try:
                tf.mkdir(exist_ok=True)
                src = S.Path(cmd["path"])
                shutil.copy(src, tf / src.name)
            except Exception:                                      # noqa: BLE001
                pass
            return cmd["path"]
        return None

    def need_value(label):
        return S.need_secret(cid, label)

    def ask_target(label, field):
        """Never stops a run: the name is listed, and one card at the end of the run asks for all of them at once (the test is judged without it)."""
        run = S.state(cid)["run"]
        if run.get("state") in ("running", "paused"):
            ids, idx = (S.CTL.get(cid) or {}).get("ids") or [], run.get("idx", 0)
            un = run.setdefault("unfound", [])
            if not any(u["label"] == label for u in un):
                un.append({"label": label, "field": bool(field), "item": ids[idx] if idx < len(ids) else ""})
            return None
        return ask_target_now(label, field)

    def ask_target_now(label, field):
        what = "field" if field else "button or link"
        k = S.choose(cid, f"I cannot find the {what} “{label}” on this page.",
                   ["Tell me what it is called", "Skip it and report a problem"], title=f"I cannot find “{label}”",
                   lines=[f"This test needs to use “{label}”, but nothing on the page has that name (I also tried similar names).",
                          "Maybe the site calls it something else, or it is hidden inside another menu (for example behind a Filters button).",
                          "Choose: tell me its real name on the page and I remember it for next time, or skip it and I note it as a problem in this test."])
        if k != 0:
            return None
        S.say(cid, f"What is the {what} called on the page? (I use exactly this name, and remember it for “{label}”.)", "form", name="answer",
            fields=[{"name": "value", "label": f"Name of the {what} on the page", "placeholder": "Only the words you see on it, for example: Free"},
                    {"name": "opener", "label": "Do you have to press something else first? Type its name (optional)", "placeholder": "For example: Filters"}], submit="Use this name")
        S.op_detail(cid, f"Waiting for you: what is “{label}” called on the page?")
        cmd = S._wait(cid)
        told = str(cmd.get("value") or "").strip() if cmd.get("cmd") == "answer" else ""
        first = str(cmd.get("opener") or "").strip() if told else ""
        if first:
            told = f"{first} › {told}"                                  # remembered as one path: press the first thing, then look for the name
        if told:
            learned = S.load_json(S.API.cdir(cid) / "learned.json", {})
            learned[label] = told
            S.save_json(S.API.cdir(cid) / "learned.json", learned)
            S.audit(cid, "learned_name", f"“{label}” is called “{told}” on the page", "tester")
        return told or None

    def gate(label):
        S.say(cid, f"The test reached “{label}”. That is a human decision point. Who should do it?", "card", title="Needs a decision",
            lines=["I can press it myself, or you can do it (in the app, with your own judgement) and tell me when you are done."],
            buttons=[S.btn(f"You (Atlas) press “{label}”", "hitl_atlas", "pri"), S.btn("I will do it myself", "hitl_me"), S.btn("Skip this part", "skip")])
        cmd = S._wait(cid)
        k = cmd.get("cmd")
        S.audit(cid, "approval_point", f"“{label}”: " + {"hitl_me": "the tester did it", "hitl_atlas": "Atlas pressed it after the tester allowed it"}.get(k, "skipped"), "tester")
        if k == "hitl_me":
            S.say(cid, "OK. Do it now, then press Done and I carry on.", "card", title="Waiting for you", lines=[f"Do “{label}” yourself."], buttons=[S.btn("Done", "hitl_done", "pri")])
            S._wait(cid)
            return "tester"
        return "atlas" if k == "hitl_atlas" else "skip"
    return {"learned": S.load_json(S.API.cdir(cid) / "learned.json", {}), "ask_target": ask_target, "need_file": need_file, "need_value": need_value, "gate": gate, "allow_write": bool(s.get("allow_write")), "allow_signout": bool(s.get("allow_signout"))}


def _exec_api(cid, item, ctx, progress):
    c, d, email, pw = ctx["c"], ctx["d"], ctx["email"], ctx["pw"]
    tabs = S.tabs_of(cid, d)
    cases = [x for x in testgen.make_cases(tabs, public=d.get("public"), keep=S.API.cdir(cid)) if x["id"] in set(item["cases"])]
    shapes = {e["key"]: e["shape"] for t in tabs for f in t["features"] for e in f["endpoints"] if e.get("shape")}
    def session():
        if "api_headers" not in ctx:
            ctx["api_headers"] = discover.browser_session(c["url"], email, pw, True)             # asked once per run, shared by every API item
        return ctx["api_headers"]
    res = testgen.run_cases(c["url"], d["login"], email, pw, cases, shapes, progress, session)
    bad = [r for r in res if r["status"] == "failed"]
    n_ok, n_skip = sum(r["status"] == "passed" for r in res), sum(r["status"] == "skipped" for r in res)
    out = {"status": "failed" if bad else "passed", "summary": f"{n_ok} passed, {len(bad)} failed, {n_skip} skipped", "n_ok": n_ok,
           "case_status": {r["id"]: {"status": r["status"], "endpoint": r["endpoint"], "check": r.get("check", ""), "said": testgen.said(r)} for r in res},
           "transient": bool(bad) and all(r.get("http") in (0, 502, 503, 504) for r in bad),
           "proof_lines": [f"{r['id']} {r['check']} {r['endpoint']} → HTTP {r.get('http')} in {r.get('ms')} ms" for r in res if r["status"] == "passed"][:40]}
    if bad:
        out["cards"] = [{**explain.explain(r, base=c["url"]), "check": r.get("check", "")} for r in bad[:3]]
        out["more"] = max(0, len(bad) - 3)
    return out


def _write_cases(cid, item):
    d = S.load_json(S.API.cdir(cid) / "discovery.json", None)
    if not d:
        return []
    if item.get("own_cases"):                                            # data-call tests Atlas thought of ("Think of more tests"): each one is written out already
        return [{**x, "open_site": bool(d.get("public_area"))} for x in item["own_cases"] if not (d.get("public") and x["check"] == "NOAUTH")]
    tabs = S.tabs_of(cid, d)
    want = set(item.get("endpoints", []))
    docs = [apidoc.as_write_endpoint(e) for e in item.get("doc_endpoints", [])]
    every = [e for t in tabs for f in t["features"] for e in f["endpoints"] if apiagent.testable(e) == ""]            # numbered over the whole site, so W-001 is one test and not one per page
    want |= {e["key"] for e in docs}
    return [{**x, "open_site": bool(d.get("public_area"))} for x in apiagent.make_cases(every + docs, keep=S.API.cdir(cid)) if x["endpoint"] in want and not (d.get("public") and x["check"] == "NOAUTH")]


def build_doc_api_items(cid, progress=None):
    """Tests for the API calls the technical documents name and the site map does not know. Returns the new items (also saved in the suite)."""
    s = S.state(cid)
    docs = [d for d in S.docs_of(cid) if d.get("text")]
    if not docs:
        S.say(cid, "There are no documents in this project. Add the technical document and I write API tests from it.", "text")
        return []
    d = S.load_json(S.API.cdir(cid) / "discovery.json", None) or {"endpoints": []}
    known = {f"{e['method']} {S.norm_path(e['path'])}" for e in d.get("endpoints", [])}
    if progress:
        progress("Reading the documents for API calls")
    new, already = apidoc.collect(docs, known, brain if brain.available() else None)
    reads = [e for e in new.values() if e["method"] == "GET"]
    writes = [e for e in new.values() if e["method"] != "GET"]
    items = []
    if reads:
        items.append({"id": "APIDOC-read", "type": "apidoc", "title": "Documented APIs: exist, need a login, answer JSON, are fast", "area": "Documented API", "n": len(reads) * 3, "eps": reads, "new": True,
                      "promise": "every API call the technical document names is really there and behaves"})
    if writes:
        items.append({"id": "APIW-documented", "type": "apiwrite", "title": "Documented create/update APIs: refuse bad input, need a login", "area": "Documented API", "doc_endpoints": writes, "endpoints": [],
                      "n": len(writes), "writes": True, "new": True, "promise": "documented calls that save data check their input"})
    s["suite"] = [i for i in s["suite"] if i["id"] not in ("APIDOC-read", "APIW-documented")] + items
    S.save(cid)
    nf = sum(1 for e in writes if not e.get("body"))
    S.say(cid, f"The documents name {len(new) + already} API calls. {already} were already known from the site; {len(new)} are new to me ({len(reads)} read, {len(writes)} that save data)."
             + (f" {nf} of the write calls do not say which fields they take, so I can only check that they exist and need a login." if nf else "") if new else
        f"The documents name {already} API call{'s' if already != 1 else ''}, and I already know all of them from the site." if already else "I found no API calls (like “GET /api/…”) written in the documents.", "text")
    return items


def _exec_apidoc(cid, item, ctx, progress):
    c, d, email, pw = ctx["c"], ctx["d"], ctx["email"], ctx["pw"]
    res = apidoc.run_reads(c["url"], d["login"], email, pw, item["eps"], progress, bool(d.get("public_area")))
    bad = [r for r in res if r["status"] == "failed"]
    n_ok, n_skip = sum(r["status"] == "passed" for r in res), sum(r["status"] == "skipped" for r in res)
    out = {"status": "failed" if bad else "passed", "n_ok": n_ok, "transient": bool(bad) and all(r.get("http") in (0, 502, 503, 504) for r in bad),
           "summary": f"{n_ok} passed, {len(bad)} failed, {n_skip} skipped, of {len(item['eps'])} documented calls",
           "case_status": {r["id"]: {"status": r["status"], "endpoint": r["endpoint"], "check": r.get("check", ""), "said": testgen.said(r)} for r in res},
           "proof_lines": [f"{r['id']} {r['check']} {r['endpoint']} → {r['detail']}" for r in res if r["status"] == "passed"][:40],
           "skipped_why": [f"{r['endpoint']}: {r['detail']}" for r in res if r["status"] == "skipped"][:10]}
    if bad:
        out["cards"] = [{**apiagent.card(r, c["url"]), "check": r.get("check", "")} for r in bad[:5]]
        out["more"] = max(0, len(bad) - 5)
    return out


def _exec_apiwrite(cid, item, ctx, progress):
    c, d, email, pw = ctx["c"], ctx["d"], ctx["email"], ctx["pw"]
    cases = S._write_cases(cid, item)
    made = []
    res = apiagent.run(c["url"], d["login"], email, pw, cases, progress, record=lambda ep, body, r: made.append((ep, body)))
    for ep, body in made:
        S.td_created(cid, "API record", next((str(v) for v in body.values() if "ATLAS-TEST" in str(v)), ep), f"created by {ep} (a correct test request)", item["id"], ctx.get("run", ""))
    bad = [r for r in res if r["status"] == "failed"]
    n_ok, n_skip = sum(r["status"] == "passed" for r in res), sum(r["status"] == "skipped" for r in res)
    out = {"status": "failed" if bad else "passed", "summary": f"{n_ok} passed, {len(bad)} failed, {n_skip} skipped ({len(made)} test record{'s' if len(made) != 1 else ''} created, marked ATLAS-TEST)",
           "n_ok": n_ok, "transient": bool(bad) and all(r.get("http") in (0, 502, 503, 504) for r in bad),
           "case_status": {r["id"]: {"status": r["status"], "endpoint": r["endpoint"], "check": r.get("check", ""), "said": testgen.said(r)} for r in res},
           "proof_lines": [f"{r['id']} {r['check']} {r['endpoint']} → {r['detail']}" for r in res if r["status"] == "passed"][:40],
           "skipped_why": [f"{r['endpoint']}: {r.get('reason', '')}" for r in res if r["status"] == "skipped"][:10]}
    if bad:
        out["cards"] = [{**apiagent.card(r, c["url"]), "check": r.get("check", "")} for r in bad[:4]]
        out["more"] = max(0, len(bad) - 4)
    return out


def _exec_sitecheck(cid, item, ctx, progress):
    studio_ext.stay_signed_in(cid, ctx, progress, now=True)
    with checked.recording() as rec:
        cards, rows = sitecheck.run(ctx["page"], ctx["c"]["url"], ctx["d"]["screens"], progress, lambda: studio_ext.stay_signed_in(cid, ctx, progress, now=True))
    opened = [r for r in rows if not r.get("error")]
    out = {"status": "passed", "n_ok": len(opened), "transient": False, "cards": cards[:60], "checked": rec.result(cards),
           "proof_lines": [f"{r['path']}: {r['links']} new link(s) checked, {r['findings']} finding(s)" for r in opened],
           "summary": f"{len(opened)} of {len(rows)} pages checked, {sum(r.get('links', 0) for r in opened)} links followed; " + (f"{len(cards)} finding(s) logged as bugs (the run goes on)" if cards else "no broken link, picture or heading problem found")}
    if rows and not opened:
        out["status"], out["summary"] = "failed", "no page could be opened: " + rows[0].get("error", "")
        out["transient"] = True
    return out


CONTROLS_FILE = "controls.json"


def _exec_controls(cid, item, ctx, progress):
    """Buttons, links and menus: each one pressed, and what it should do checked. The list of controls is kept, so the test cases show one row per control."""
    studio_ext.stay_signed_in(cid, ctx, progress, now=True)
    journeys = [" ".join(str(x.get("target") or "") for x in i.get("steps", [])) for i in S.state(cid)["suite"] if i.get("type") == "flow"]
    cards, rows = controls.run(ctx["page"], ctx["c"]["url"], ctx["d"]["screens"], journeys, progress, lambda: studio_ext.stay_signed_in(cid, ctx, progress, now=True))
    S.save_json(S.API.cdir(cid) / CONTROLS_FILE, [{k: r[k] for k in ("id", "page", "name", "kind", "expected")} for r in rows])
    n = {st: sum(r["status"] == st for r in rows) for st in ("passed", "failed", "skipped")}
    out = {"status": "passed" if rows else "failed", "cards": cards[:60], "transient": not rows,
           "case_status": {r["id"]: {"status": r["status"], "said": r["said"], "endpoint": f"{r['page']} › {r['name']}"} for r in rows},
           "proof_lines": [f"{r['page']} › “{r['name']}”: {r['said']}" for r in rows if r["status"] != "skipped"][:40],
           "summary": (f"{len(rows)} buttons, links and menus: {n['passed']} did what they should, {n['failed']} did not, {n['skipped']} not pressed"
                       + (f"; {len(cards)} problem(s) logged as bugs with a picture (the run goes on)" if cards else "")) if rows else "no page could be opened to press its controls"}
    return out


def tag_context(cid, suite):
    """What the grouping needs once for the whole suite: the first normal-use scenarios (smoke) and the items that have a bug waiting for a re-check (sanity)."""
    positives = [i["id"] for i in suite if i["type"] == "flow" and (i.get("variant") or "positive") == "positive"][:5]
    recheck = {b.get("item") for b in S.bugs_of(cid) if b.get("status") in ("fixed", "retest", "reopened") and b.get("item")}
    return {"smoke": set(positives), "recheck": recheck}


def tags_of(item, ctx):
    """Groups an item belongs to: smoke (the basics, quick), sanity (a bug on it needs a re-check), integration (parts working together), equivalence (valid vs invalid input groups)."""
    t, iid = [], item["id"]
    if iid in ctx["smoke"] or iid in ("SITE-health", "PAGE-quality"):
        t.append("smoke")
    if iid in ctx["recheck"]:
        t.append("sanity")
    if item["type"] in ("workflow", "wffault", "agent", "rolecheck", "apiwrite"):
        t.append("integration")
    elif item["type"] == "flow":
        paths = {str(x.get("value") or x.get("target") or "") for x in item.get("steps", []) if x.get("do") in ("goto", "expect_url")}
        if len(paths) >= 2 or item.get("writes"):
            t.append("integration")
    if item["type"] == "flow" and ((item.get("variant") in ("edge", "negative")) or str(iid).startswith("EDGE-")):
        t.append("equivalence")
    return t


def role_logins(cid, main_email):
    """Extra users saved in the Credentials tab (kind login, with a username and a password): [(role name, email, password)]."""
    folder, out = S.API.cdir(cid), []
    for e in vault.listing(cid, folder):
        if e.get("kind") == "login" and e.get("username") and e["username"].lower() != (main_email or "").lower() and e.get("has_secret"):
            out.append((e["label"], e["username"], vault.secret_of(cid, folder, e["id"])))
    return out


# ------------------------------------------------------------------ checks that need the tester's permission
PERMS = {   # state key: (title, what it does, yes button, audit names (yes, no))
    "allow_auth": ("Allow login-security checks?",
                   "The login-security checks try wrong passwords and wrong second-step codes on the real sign-in. They use a made-up address for the repeated tries and at most "
                   "1 wrong password and 3 wrong codes on the real account, so it should not be locked, but some sites do count them.",
                   "Yes, allow them", ("auth_checks_allowed", "auth_checks_denied")),
    "allow_signup": ("Allow sign-up checks?",
                     "The sign-up checks CREATE ACCOUNTS on the site: test accounts with made-up example.com addresses (to see that a weak password and a bad address are refused) and, "
                     "if a test inbox is saved in the Credentials tab, one real account on that inbox (to read its confirmation e-mail and sign in). Nothing is deleted.",
                     "Yes, allow them", ("signup_checks_allowed", "signup_checks_denied")),
    "allow_load": ("Allow the load check?",
                   "The load check sends many requests at the same time (reading only: pages and calls the site made itself), and the security check sends one data call "
                   "many times quickly to see if the site slows it down. While it runs the site is slower for real visitors, so a test site or a quiet time is best.",
                   "Yes, allow it", ("load_check_allowed", "load_check_denied")),
    "allow_signout": ("Allow the sign-out check?",
                      "The security check signs out, to see that the old login is refused afterwards. It signs in in a separate window, but many sites then end every login of that account, "
                      "so other people who use the same test account are signed out too.",
                      "Yes, allow it", ("signout_check_allowed", "signout_check_denied")),
}
NEEDS_PERM = {"authcheck": ("allow_auth",), "signupcheck": ("allow_signup",), "loadcheck": ("allow_load",), "seccheck": ("allow_load", "allow_signout"), "rolecheck": ()}


def ask_permission(cid, key):
    """True when the tester allows this kind of check. Asked once in the chat (the run waits for the answer) and remembered; Settings can change it.
    A run with nobody there never asks: the check is skipped and the question stays open for the next run."""
    s = S.state(cid)
    if s.get(key) is not None:
        return bool(s[key])
    if S.unattended(cid):
        return False
    scope = s.get("scope") or {}
    kind = {"allow_load": "load", "allow_signup": "signup"}.get(key)
    if kind and scope and kind not in (scope.get("kinds") or []):        # left unticked in the list: that is the answer, so nothing waits for it
        return False
    title, what, yes, (a_yes, a_no) = PERMS[key]
    k = S.choose(cid, what + " May I?", [yes, "Not now"], lines=[what], title=title, wait_text=f"Waiting for you: {title.lower().rstrip('?')}")
    if k is None:                                                     # the run was stopped while waiting: nothing decided
        return False
    s[key] = k == 0
    S.audit(cid, a_yes if s[key] else a_no, "asked in the chat", "tester")
    S.save(cid)
    return s[key]


def ask_permissions(cid, items):
    """Ask, at the start of a run, every permission the chosen tests need, so a long run is not stopped half-way by a question."""
    visitor = (S.API.conn(cid) or {}).get("auth") == "none"              # a site without a login: there is nothing to sign out of
    for key in dict.fromkeys(k for i in items for k in NEEDS_PERM.get(i["type"], ())):
        if not (visitor and key == "allow_signout"):
            S.ask_permission(cid, key)


def not_allowed(cid, key, what):
    """The skip result of a check whose permission is missing, saying how to give it."""
    said_no = S.state(cid).get(key) is False
    why = (f"you chose not to allow {what}. Allow it in Settings > Permissions, then run it again" if said_no
           else f"nobody was there to allow {what} (a run by itself never asks). Run it once while you are here, or allow it in Settings > Permissions")
    return {"status": "skipped", "n_ok": 0, "transient": False, "cards": [], "proof_lines": [], "summary": "Skipped: " + why + "."}


def reset_permissions(cid, why):
    """Every yes belongs to one address. A switched environment or a changed project address starts with none of them, and without the test pages remembered on the old one."""
    s = S.state(cid)
    s["allow_write"], s["approved_agents"] = None, False
    for k in (*PERMS, "write_once", "workflow_target", "flow_urls", "wf_resume", "wf_candidates", "pending_resume"):
        s.pop(k, None)
    S.save(cid)
    S.audit(cid, "permissions_reset", why, "atlas")


# the kinds of entry point that take files or move a record on: their tests change what is on the site
CHANGES_RECORDS = ("upload", "form", "action", "workflow")


def changes_records(cid, item):
    """True for a workflow or AI item that uploads files or continues records, so a read-only project must leave it out."""
    if item["type"] in ("workflow", "wffault"):
        return True
    if item["type"] not in ("agent", "golden", "aisec", "aiqual"):
        return False
    try:
        e = S._entry(cid, item["entry"])[0]
    except (KeyError, TypeError):                                       # no map of the site any more: the item cannot run at all
        return False
    return bool(e) and (e.get("kind") in CHANGES_RECORDS or any(i.get("kind") == "file" for i in agents.plan(e).get("inputs", [])))


def drop_this_time(cid):
    """A yes given for “this time” on a live site ends with the run it was given in (a yes saved in Settings since then stays)."""
    s = S.state(cid)
    if s.pop("write_once", None) is not None:
        s["allow_write"] = None
        S.save(cid)


def permission_settings(cid):
    s = S.state(cid)
    return {**{k: ("ask" if s.get(k) is None else "allow" if s[k] else "no") for k in PERMS}, "roles_done": bool(s.get("roles_done"))}


def set_permission_settings(cid, values):
    s = S.state(cid)
    values = dict(values or {})
    if values.pop("ask_roles", False):
        s.pop("roles_done", None)                                      # ask for the logins of the other roles again
    for k, v in values.items():
        if k not in PERMS or v not in ("ask", "allow", "no"):
            raise ValueError("Choose ask, allow or no for each check.")
        s[k] = None if v == "ask" else v == "allow"
        S.audit(cid, {"ask": f"{k}_ask_in_chat", "allow": PERMS[k][3][0], "no": PERMS[k][3][1]}[v], "Settings", "tester")
    S.save(cid)
    return S.permission_settings(cid)


def _exec_authcheck(cid, item, ctx, progress):
    if not S.ask_permission(cid, "allow_auth"):
        return S.not_allowed(cid, "allow_auth", "login-security checks")
    S.audit(cid, "auth_check", "wrong passwords and wrong codes tried on the sign-in", "tester")
    with checked.recording() as rec:
        cards, proof, notes = authcheck.run(ctx["br"], ctx["c"]["url"], ctx["email"], ctx["pw"], progress)
    out = {"status": "passed", "n_ok": len(proof), "transient": False, "cards": cards, "proof_lines": proof, "checked": rec.result(cards),
           "summary": (f"{len(cards)} finding(s) logged as bugs (the run goes on)" if cards else "no weakness found in the sign-in") + (". Not checked: " + "; ".join(notes) if notes else "")}
    if not proof and not cards and notes:
        out["status"], out["summary"] = "skipped", "Not checked: " + "; ".join(notes)
    return out


def _exec_signupcheck(cid, item, ctx, progress):
    if not S.ask_permission(cid, "allow_signup"):
        return S.not_allowed(cid, "allow_signup", "sign-up checks")
    S.audit(cid, "signup_check", "test accounts created on the sign-up", "tester")
    with checked.recording() as rec:
        cards, proof, notes = signupcheck.run(ctx["br"], ctx["c"]["url"], S.test_inbox(cid), progress, S.INBOX_READER)
    out = {"status": "passed", "n_ok": len(proof), "transient": False, "cards": cards, "proof_lines": proof, "checked": rec.result(cards),
           "summary": (f"{len(cards)} finding(s) logged as bugs (the run goes on)" if cards else "the sign-up works and refuses what it must") + (". Note: " + "; ".join(notes) if notes else "")}
    if not proof and not cards:
        out["status"], out["summary"] = "skipped", "Not checked: " + ("; ".join(notes) or "nothing could be tried")
    return out


def _load_targets(ctx):
    d = ctx.get("d") or {}
    pages = [sc["path"] for sc in d.get("screens", []) if sc.get("path") and not sc.get("error") and not acts_when_opened(sc["path"])][:6]
    calls = [e["path"] for e in d.get("endpoints", []) if e.get("method") == "GET" and "browser" in (e.get("sources") or [])          # only calls the site was seen to make, never one only an API description names
             and str(e.get("path") or "").startswith("/") and "{" not in e["path"] and ":" not in e["path"].split("/")[-1] and not acts_when_opened(e["path"])][:6]
    return pages + calls


def _exec_loadcheck(cid, item, ctx, progress):
    s = S.state(cid)
    users, seconds = s.get("load_users") or loadcheck.DEFAULT_USERS, s.get("load_seconds") or loadcheck.DEFAULT_SECONDS
    if not S.ask_permission(cid, "allow_load"):
        return S.not_allowed(cid, "allow_load", "the load check")
    S.audit(cid, "load_check", f"{users} people at once, {seconds} s", "tester")
    auth = next((v for k, v in (ctx.get("api_headers") or {}).items() if k.lower() == "authorization"), None)
    headers = seccheck.login_headers(ctx["page"].context.cookies(), ctx["c"]["url"], auth)          # cookie domains carry no port
    with checked.recording() as rec:
        cards, rows, notes = loadcheck.run(ctx["c"]["url"], S._load_targets(ctx), headers, users, seconds, progress, lambda: bool((S.CTL.get(cid) or {}).get("stop")))
    proof = loadcheck.lines(rows)
    out = {"status": "passed", "n_ok": len(proof), "transient": False, "cards": cards, "proof_lines": proof, "load": rows, "checked": rec.result(cards),
           "summary": (f"{len(cards)} finding(s) logged as bugs" if cards else "the site stayed fast and error-free") + (": " + proof[-1] if proof else "") + (". Note: " + "; ".join(notes) if notes else "")}
    if not rows:
        out["status"], out["summary"] = "skipped", "Not checked: " + "; ".join(notes)
    return out


MAX_ROLE_ASKS = 4


def wanted_roles(cid):
    """The roles the site seems to have (from understanding the site): role names seen, else the kinds of users. At most MAX_ROLE_ASKS."""
    import understand
    prof = (understand.load(S.API.cdir(cid)) or {}).get("profile") or {}
    names = [str(r).strip() for r in ((prof.get("access") or {}).get("roles") or []) if str(r).strip()]
    names = names or [str(u.get("who", "")).strip() for u in prof.get("users") or [] if str(u.get("who", "")).strip()]
    return list(dict.fromkeys(names))[:MAX_ROLE_ASKS]


def _same_role(a, b):
    wa, wb = set(re.findall(r"[a-z]{3,}", a.lower())), set(re.findall(r"[a-z]{3,}", b.lower()))
    return bool(wa & wb)


def ask_login(cid, role):
    """Ask in the chat for the login of one role; the run waits. Saved in the Credentials tab. True when a login was given."""
    S.say(cid, f"Give me a login for “{role}”. It is kept in the Credentials tab; the password goes into the .env file on this computer, which git ignores.", "form", name="role_login_run",
          fields=[{"name": "role", "label": "Role", "value": role}, {"name": "email", "label": "Login e-mail or user name"}, {"name": "password", "label": "Password", "type": "password"}],
          submit="Use this login", buttons=[S.btn("Skip this role", "opt_0")])
    S.op_detail(cid, f"Waiting for you: a login for “{role}”")
    cmd = S._wait(cid)
    v = cmd.get("values") or {}
    name, user, pw = (str(v.get(k) or "").strip() for k in ("role", "email", "password"))
    if cmd.get("cmd") != "role_login" or not (user and pw):
        return False
    S.vault_save(cid, {"label": name or role, "kind": "login", "username": user, "secret": pw, "source": "role login"})
    S.audit(cid, "role_login_saved", f"“{name or role}” (asked during the role comparison)", "tester")
    return True


def gather_role_logins(cid, ctx, progress):
    """The extra logins for the role comparison. When the tester is here, Atlas asks for a login for each role the site seems to have
    (one at a time, at most MAX_ROLE_ASKS), and can make an ordinary account itself through the sign-up. Returns role_logins()."""
    roles = S.role_logins(cid, ctx["email"])
    s = S.state(cid)
    if S.unattended(cid) or s.get("roles_done"):
        return roles
    want = [r for r in S.wanted_roles(cid) if not any(_same_role(r, lab) for lab, _, _ in roles)]
    made_one = False
    for _ in range(MAX_ROLE_ASKS):
        if roles and not want:
            break
        role = want[0] if want else "another role"
        have = ", ".join(["the main login"] + [lab for lab, _, _ in roles])
        lines = [f"Logins I have: {have}."] + ([f"The site seems to have these roles: {', '.join(S.wanted_roles(cid))}."] if S.wanted_roles(cid) else []) + \
                ["Each extra login lets me check that one user cannot open another user's records or screens."]
        opts = [f"I will type a login for “{role}”"] + ([] if made_one else ["Make a new ordinary account yourself (sign-up)"]) + ["Skip this role", "Done: compare with the logins I have"]
        k = S.choose(cid, f"To compare users I need a login for {role}.", opts, lines=lines, title="Another login is needed", wait_text=f"Waiting for you: a login for {role}")
        pick = opts[k] if k is not None else "Done"
        if pick.startswith("Done"):
            if not roles:
                s["roles_done"] = True                                   # asked once: the next runs do not ask again (Settings > Permissions resets it)
                S.save(cid)
            break
        if pick.startswith("Skip") and not want:
            break
        if pick.startswith("I will type"):
            S.ask_login(cid, role if want else "Another role")
        elif pick.startswith("Make a new"):
            made_one = True
            if S.ask_permission(cid, "allow_signup"):
                email, pw, note = signupcheck.create_account(ctx["br"], ctx["c"]["url"], S.test_inbox(cid), progress, S.INBOX_READER)
                if email:
                    S.vault_save(cid, {"label": "New user (made by sign-up)", "kind": "login", "username": email, "secret": pw, "source": "made by Atlas"})
                    S.audit(cid, "role_login_made", email, "atlas")
                S.say(cid, note[0].upper() + note[1:] + ".", "text")
                continue                                                 # the same role can still be typed in
            S.say(cid, "Making an account needs the sign-up permission, so I did not make one.", "text")
            continue
        want = want[1:]
        roles = S.role_logins(cid, ctx["email"])
    return S.role_logins(cid, ctx["email"])


def _exec_rolecheck(cid, item, ctx, progress):
    base, screens = ctx["c"]["url"], rolecheck.distinct(ctx["d"]["screens"])
    roles = S.gather_role_logins(cid, ctx, progress)
    if not roles:
        return {"status": "skipped", "n_ok": 0, "transient": False, "cards": [], "proof_lines": [], "summary": "No second login: " + ("nobody was there to give one (a run by itself never asks)" if S.unattended(cid) else "none was given") + ". Run it while you are here and Atlas asks for one, or add one in the Credentials tab (kind: login, name it after the role, for example Viewer)."}
    main = "Main user"
    main_links, idor_hits = set(), []
    per_user = {main: rolecheck.probe_user(ctx["page"], base, screens, progress, links=main_links)}
    notes = []
    for label, email, pw in roles:
        pg = ctx["br"].new_context(viewport={"width": 1366, "height": 800}).new_page()
        try:
            if discover.ui_login(pg, base, email, pw):
                own = set()
                per_user[label] = rolecheck.probe_user(pg, base, screens, progress, links=own)
                idor_hits += [(label, p, n) for p, n in rolecheck.idor(pg, base, main_links, own, progress)]
                if left := [p for p in main_links - own if acts_when_opened(p)]:
                    notes.append(f"not typed for “{label}”, because the address itself may change something: {', '.join(sorted(left)[:4])}")
            else:
                notes.append(f"“{label}” could not sign in (wrong password, or a second step is needed)")
        except Exception as exc:                                              # noqa: BLE001
            notes.append(f"“{label}” could not sign in ({S.redact(str(exc).split(chr(10))[0], 80)})")
        finally:
            try: pg.context.close()
            except Exception: pass                                            # noqa: BLE001
    rows = rolecheck.matrix(per_user, screens)
    bfile, lfile = S.API.cdir(cid) / "roles_baseline.json", S.API.cdir(cid) / "roles_last.json"
    lfile.write_text(json.dumps(rolecheck.snapshot(rows)), encoding="utf-8")
    base_rows = rolecheck.load_baseline(bfile)
    problems, warns = rolecheck.judge(rows, main, base_rows)
    warns = [f"Possible IDOR: “{lab}” opened {p} by typing its address, although that record is only listed for “{main}”" + (f" (the page shows: “{n}”)" if n else "") + ". Check that this role is allowed to see it."
             for lab, p, n in idor_hits] + warns
    lines = [f"{r['name']}: " + ", ".join(f"{k} = {v}" for k, v in r["states"].items()) for r in rows]
    if len(per_user) < 2:
        return {"status": "failed", "n_ok": 0, "transient": False, "cards": [], "proof_lines": lines[:30], "summary": "; ".join(notes) or "no second user could be checked"}
    if base_rows is None:
        rolecheck.save_baseline(bfile, rows)
        S.say(cid, "First role comparison done. I saved it as the expected picture. Look at the table (who can open what). If it looks right, nothing more to do; if not, report it as a bug.", "card",
            title="Who can open what", lines=lines[:14] + warns[:4], buttons=[])
        summary = f"first picture saved for {len(per_user)} users over {len(rows)} screens" + (f"; {len(warns)} to check: {warns[0]}" if warns else "")
    else:
        summary = (f"{len(problems)} difference(s): {problems[0]}" if problems else f"same picture as before for {len(per_user)} users over {len(rows)} screens") + (f"; {len(warns)} to check: {warns[0]}" if warns else "")
        if problems:
            S.say(cid, "Someone can now open (or lost) a screen compared with the saved picture. If the change was planned, accept the new picture.", "card", title="Role difference",
                lines=problems[:8] + warns[:3], buttons=[S.btn("Accept the new picture", "roles_accept", "pri")])
    return {"status": "failed" if problems else "passed", "n_ok": len(rows), "transient": False, "cards": [], "proof_lines": lines[:30] + notes, "summary": summary}


def roles_accept(cid):
    last = rolecheck.load_baseline(S.API.cdir(cid) / "roles_last.json")
    if not last:
        return S.say(cid, "There is no new role picture to accept. Run the role comparison first.", "text")
    (S.API.cdir(cid) / "roles_baseline.json").write_text(json.dumps(last, indent=1), encoding="utf-8")
    S.audit(cid, "roles_baseline_accepted", f"{len(last)} screens", "tester")
    S.say(cid, "Done. The next role comparison uses this picture as the normal.", "text")


def _exec_pagecheck(cid, item, ctx, progress):
    studio_ext.stay_signed_in(cid, ctx, progress, now=True)
    with checked.recording() as rec:
        cards, rows = pagecheck.run(ctx["page"], ctx["c"]["url"], ctx["d"]["screens"], progress, lambda: studio_ext.stay_signed_in(cid, ctx, progress, now=True))
    opened = [r for r in rows if not r.get("error")]
    out = {"status": "passed", "n_ok": len(opened), "transient": False, "cards": cards[:60], "checked": rec.result(cards),
           "proof_lines": [f"{r['path']} opened in {r['ms']} ms" + (f", main content at {r['lcp']} ms, layout shift {r['cls']}" if r.get("lcp") else "") + (f", {r['axe']} accessibility rule(s) broken (axe-core)" if r.get("axe") else "") + f", {r['findings']} finding(s)" for r in opened],
           "summary": f"{len(opened)} of {len(rows)} pages checked; " + (f"{len(cards)} quality finding(s) logged as bugs (the run goes on)" if cards else "nothing to report on phone, tablet, accessibility, speed or console")}
    if rows and not opened:
        out["status"], out["summary"] = "failed", "no page could be opened: " + rows[0].get("error", "")
        out["transient"] = True
    return out


def _offer_heal(cid, item, healed):
    """A label changed on the page and the test still found it under the new name. Ask the tester what that means (never decide it silently)."""
    s = S.state(cid)
    pend = s.setdefault("pending_heal", [])
    for h in healed:
        if not any(p["item"] == item["id"] and p["n"] == h["n"] and p["now"] == h["now"] for p in pend):
            pend.append({"item": item["id"], "title": item["title"], "n": h["n"], "was": h["was"], "now": h["now"]})
    S.save(cid)
    S.say(cid, f"A name changed on the page: “{healed[0]['was']}” is now “{healed[0]['now']}” (test: {item['title']}). The test still worked because I found it under the new name.", "card",
        title="Self-healing: the page was renamed", lines=[f"Step {h['n']}: “{h['was']}” → “{h['now']}”" for h in healed[:4]] + ["Was this change planned? Yes: update the test to use the new name. No: it is a possible bug, I log it."],
        buttons=[S.btn("Yes, update the test", "heal_yes", "pri"), S.btn("No, log it as a bug", "heal_no")])


def heal_apply(cid, accept):
    s = S.state(cid)
    pend, s["pending_heal"] = s.get("pending_heal") or [], []
    if not pend:
        return S.say(cid, "There is nothing waiting for a decision.", "text")
    done = []
    for h in pend:
        it = next((i for i in s["suite"] if i["id"] == h["item"]), None)
        if not it:
            continue
        if accept:
            st = it["steps"][h["n"] - 1] if 0 < h["n"] <= len(it["steps"]) else None
            if st:
                for k in ("target", "value"):
                    if st.get(k) == h["was"]:
                        st[k] = h["now"]
            done.append(f"“{h['was']}” → “{h['now']}” in {it['title']}")
        else:
            S._record(cid, it, "heal", f"rename:{h['was']}:{h['now']}", f"A label was renamed: “{h['was']}” is now “{h['now']}”", it.get("area", ""), "wording", "Low",
                    [f"Open the page of “{it['title']}”", f"Look for “{h['was']}” (the documents and the test expect this name)", f"The page shows “{h['now']}”"], f"The page says “{h['was']}”", f"The page says “{h['now']}”",
                    "The label was changed without the documents or tests being updated", None, None, "Frontend", "unverified")
            done.append(f"logged: “{h['was']}” → “{h['now']}”")
    S.audit(cid, "heal_accepted" if accept else "heal_rejected", "; ".join(done)[:300], "tester")
    S.save(cid)
    S.say(cid, ("Updated the test: " if accept else "Logged as a possible bug: ") + "; ".join(done) + ".", "text")


def save_film(cid, rid, item, frames):
    """The step-by-step recording of one scenario: a small screenshot per step plus the calls and console errors of that step. Only the newest 3 runs keep theirs."""
    ev = S._evidence_dir(cid)
    keep_runs = {r.get("id") for r in S._runs_old_to_new(cid)[-2:]} | {rid}
    for f in ev.glob("film-*.jpg"):
        if f.name.split("-")[1] not in keep_runs:
            f.unlink(missing_ok=True)
    film = []
    for fr in frames:
        fn = f"film-{rid}-{S.slug(item['id'])}-{fr['n']}.jpg"
        (ev / fn).write_bytes(fr["jpeg"])
        film.append({"n": fr["n"], "label": fr["label"], "status": fr["status"], "file": fn, "url": fr.get("url", ""), "ms": fr.get("ms"),
                     "calls": fr.get("calls", []), "console": fr.get("console", []), "detail": (fr.get("detail") or "")[:160]})
    return film


def _exec_crossbrowser(cid, item, ctx, progress):
    with checked.recording() as rec:
        cards, rows = crossbrowser.run_cross(ctx["pw_"], ctx["c"]["url"], ctx["email"], ctx["pw"], ctx["d"]["screens"], progress)
    errs = [r for r in rows if r.get("error")]
    done = [r for r in rows if not r.get("error")]
    out = {"status": "passed", "n_ok": len(done), "transient": False, "cards": cards[:40], "checked": rec.result(cards),
           "proof_lines": [f"{r['browser']} {r['path']}: " + ("same as Chromium" if not r["diff"] else "; ".join(r["diff"])) for r in done][:40],
           "summary": f"{len(done)} page checks in Firefox and Safari (WebKit); " + (f"{len(cards)} difference(s) from Chromium logged as bugs" if cards else "all the same as Chromium")
           + ("; could not use: " + ", ".join(f"{e['browser']} ({e['error']})" for e in errs) if errs else "")}
    if not done:
        out["status"], out["summary"] = "skipped", "no other browser could be used: " + "; ".join(f"{e['browser']}: {e['error']}" for e in errs)
    return out


def _exec_visual(cid, item, ctx, progress):
    folder = S.API.cdir(cid) / "visual"
    studio_ext.stay_signed_in(cid, ctx, progress, now=True)
    with checked.recording() as rec:
        cards, rows, diffs = crossbrowser.run_visual(ctx["page"], ctx["c"]["url"], ctx["d"]["screens"], folder, progress)
    for name, png in diffs.items():
        (S._evidence_dir(cid) / f"visual-{ctx.get('run', 'x')}-{name}").write_bytes(png)
    for r in rows:
        if r.get("file"):
            r["file"] = f"visual-{ctx.get('run', 'x')}-{r['file']}"
    saved = [r for r in rows if r["state"] == "baseline saved"]
    ok = [r for r in rows if r["state"] in ("same", "different")]
    out = {"status": "passed", "n_ok": len(ok) + len(saved), "transient": False, "cards": cards[:30], "visual": rows, "checked": rec.result(cards),
           "proof_lines": [f"{r['path']}: {r['state']}" + (f" ({r['diff']}%)" if "diff" in r and r["state"] != "baseline saved" else "") for r in rows][:40],
           "summary": (f"{len(saved)} page picture(s) saved as the baseline; " if saved else "") + (f"{len(ok)} compared: {len(cards)} look different" if ok else "nothing to compare yet (the next run compares with these pictures)")}
    ctx["visual_diff"] = bool(cards)
    return out


def visual_accept(cid):
    folder, n = S.API.cdir(cid) / "visual", 0
    d = S.load_json(S.API.cdir(cid) / "discovery.json", None) or {}
    for sc in d.get("screens", []):
        if sc.get("path") and crossbrowser.accept_new(folder, sc["path"]):
            n += 1
    S.audit(cid, "visual_baseline_accepted", f"{n} page(s)", "tester")
    S.say(cid, f"Done. {n} page{'s' if n != 1 else ''} will be compared with the new look from the next run." if n else "There is no new picture waiting to be accepted.", "text")


def _exec_flow(cid, item, ctx, progress):
    ctx["hooks"]["should_stop"] = lambda: bool((S.CTL.get(cid) or {}).get("stop"))
    studio_ext.stay_signed_in(cid, ctx, progress)
    ctx["hooks"]["negative"] = (item.get("variant") or "positive") in ("negative", "edge")        # a scenario that is meant to be refused
    r = flowrun.run_flow(ctx["page"], ctx["c"]["url"], S.td_vars(item["steps"], S.td_values(cid)), progress, progress.shot, ctx["hooks"])
    if r.get("stopped"):
        return {"status": "skipped", "steps": r["steps"], "api_errors": [], "evidence": {}, "summary": "stopped by you before it finished"}
    left = any(x["status"] == "passed" and x["do"] == "click" and studio_ext.SIGN_OUT.search(str(x.get("target") or "")) for x in r["steps"])      # the test signed out on purpose: that is what it checks
    if (left or not r["ok"]) and studio_ext.stay_signed_in(cid, ctx, progress, now=True) and not left and not r["ok"]:
        # The site signed the test user out: what the test saw was a login page, so it says nothing about the product. Once more, signed in (never when the first try may have saved something).
        pressed = any(x["status"] == "passed" and x["do"] in ("click", "press", "upload") for x in r["steps"])
        if (not item.get("writes") or not pressed) and not ctx.get("signed_out_twice"):       # nothing can have been saved yet
            ctx["signed_out_twice"] = True
            try:
                return S._exec_flow(cid, item, ctx, progress)
            finally:
                ctx.pop("signed_out_twice", None)
        return {"status": "needs_review", "steps": r["steps"], "api_errors": [], "evidence": r.get("evidence") or {}, "summary": "the site signed the test user out while this test ran, so it could not be judged. Not reported as a bug."}
    done = sum(1 for x in r["steps"] if x["status"] == "passed")
    skipped = sum(1 for x in r["steps"] if x["status"] == "skipped")
    held = next((x for x in r["steps"] if flowrun.READ_ONLY in x["detail"] or flowrun.NOT_A_FORM_TEXT in x["detail"] or x["status"] == "skipped" and x["detail"].startswith(flowrun.NOT_JUDGED)), None)
    blocked = bool(r.get("held")) and not r["api_errors"]          # Atlas itself stopped a request: what failed after that says nothing (a server error seen is still the site's)
    out = {"status": "skipped" if blocked else "failed" if not r["ok"] else "skipped" if held else "passed", "steps": r["steps"], "api_errors": r["api_errors"], "evidence": r.get("evidence") or {}, "end_url": (r.get("evidence") or {}).get("url", ""),
           "healed": r.get("healed", []), "film": S.save_film(cid, ctx.get("run", "x"), item, r.get("frames", [])),
           "summary": f"{done}/{len(item['steps'])} steps ok" + (f", {skipped} skipped" if skipped else "") + (f". Not fully tested: {held['detail']}" if held and (r["ok"] or blocked) else "")
           + "".join(f". Label changed on the page: “{h['was']}” is now “{h['now']}” (waiting for your decision in the chat)" for h in r.get("healed", [])[:2])}
    if blocked:
        return out
    if not r["ok"] and any("no file was given" in x.get("detail", "") for x in r["steps"]) and not r["api_errors"]:
        out["status"], out["summary"] = "skipped", "needs a file you did not provide"
    elif not r["ok"] and not ctx.get("confirming"):                        # the repeat only asks: does it fail again?
        out["diagnosis"] = S._diagnose(cid, item, r)
    return out


def _entry(cid, eid):
    d = S.load_json(S.API.cdir(cid) / "discovery.json", None)
    return next((x for x in agents.detect(d["screens"], d["endpoints"]) if x["id"] == eid), None), d


def _ok_agents(cid):
    s = S.state(cid)
    if s.get("approved_agents"):
        return True
    S.say(cid, "Next are the agent tests. They send REAL input to the site's agent. That can cost money there and create records. Shall I go ahead?", "card",
        title="Approval needed", lines=["Chat agent: a few prompts (from the documents, vague, off-topic, injection)", "Staged workflow: only on a test page; I never approve or sign off without asking you"],
        buttons=[S.btn("Yes, run the agent tests", "approve", "pri"), S.btn("Skip the agent tests", "skip_agents")])
    if S._wait(cid).get("cmd") == "approve":
        s["approved_agents"] = True
        S.audit(cid, "agent_tests_approved", "the tester allowed real input to the site's agent", "tester")
        S.save(cid)
        return True
    S.audit(cid, "agent_tests_declined", "", "tester")
    return False


def write_setting(cid):
    """Whether Atlas may create ATLAS-TEST records in this project: 'ask' (the chat asks when a test needs it), 'allow' or 'readonly'. The same answer the chat card stores."""
    s, c = S.state(cid), S.API.conn(cid)
    mode = "ask" if s.get("allow_write") is None else "allow" if s["allow_write"] else "readonly"
    return {"mode": mode, "live": S.looks_live(c["url"], c), "host": S._host(c["url"])}


def set_write_setting(cid, mode, confirm=False, test_site=False):
    """Set it from the Settings tab. On a site that looks LIVE, allowing needs an explicit confirmation (written to the audit log), exactly like the chat card."""
    if mode not in ("ask", "allow", "readonly"):
        raise ValueError("Choose one of the three options.")
    c = S.API.conn(cid)
    if mode == "allow" and S.looks_live(c["url"], c) and not (confirm or test_site):
        raise ValueError("This site does not look like a test or staging site, so records made there are real. Tick the box to confirm, then save.")
    s = S.state(cid)
    s["allow_write"] = None if mode == "ask" else mode == "allow"
    s.pop("write_once", None)                                          # what is chosen here replaces a yes for one run, also for its Continue
    last = (S._runs_old_to_new(cid) or [{}])[-1]
    if last.pop("write_once", None):
        S._save_run(cid, last)
    if mode == "allow" and test_site:
        c2 = dict(c)
        c2["safe_hosts"] = sorted(set(c2.get("safe_hosts", [])) | {S._host(c["url"])})
        S.API.save_conn(c2)
    S.audit(cid, {"ask": "test_data_ask_in_chat", "readonly": "test_data_declined", "allow": "site_marked_as_test_site" if test_site else "live_write_override" if S.looks_live(c["url"], c) else "test_data_allowed"}[mode], c["url"], "tester")
    S.save(cid)
    return S.write_setting(cid)


def _ok_write(cid):
    """Ask once per environment whether test records may be created. On a site that looks LIVE the answer is NO unless the tester overrides it on purpose."""
    s = S.state(cid)
    if s.get("allow_write") is not None:
        return s["allow_write"]
    if S.unattended(cid):
        return False                          # nobody is there to say yes: read-only, and the question stays open for the next attended run
    url = S.API.conn(cid)["url"]
    live_site = S.looks_live(url, S.API.conn(cid))
    if live_site:
        S.say(cid, "This site does not look like a test or staging site, so creating data is BLOCKED by default: records made there are real and other people can see them.", "card",
            title="Test data · LIVE SITE · blocked", lines=[f"Site: {url}", "Read-only tests still run (looking, opening pages, API reads).", "Tests that save data are skipped unless you override this on purpose. The override is written to the audit log."],
            buttons=[S.btn("Keep it read-only", "write_no", "pri"), S.btn("This is our TEST site: allow ATLAS-TEST records and never warn about it again", "write_safe"),
                     S.btn("It is a real site, but I understand: allow ATLAS-TEST records this time", "write_live", "bad")])
        cmd = S._wait(cid).get("cmd")
        s["allow_write"] = cmd in ("write_live", "write_safe")
        if cmd == "write_live":                                        # this run only: cleared when it ends; the run record lets Continue take it over
            run = s.get("run") or {}
            s["write_once"] = run.get("id", "")
            if run.get("id"):
                run["write_once"] = True
                S._save_run(cid, run)
        if cmd == "write_safe":
            c2 = dict(S.API.conn(cid))
            c2["safe_hosts"] = sorted(set(c2.get("safe_hosts", [])) | {S._host(url)})
            S.API.save_conn(c2)
        S.audit(cid, {"write_safe": "site_marked_as_test_site", "write_live": "live_write_override"}.get(cmd, "live_write_blocked"), url, "tester")
    else:
        S.say(cid, "Some tests need data to exist first (for example an order before its details can be tested). May I create test records? They are named ATLAS-TEST-… "
                 "and I never delete anything. Approval buttons always ask you first.", "card", title="Test data",
            lines=["Yes: I create ATLAS-TEST records and upload sample files.", "No: read-only tests only; tests that need data are skipped and say so."],
            buttons=[S.btn("Yes, create test records", "write_yes", "pri"), S.btn("No, read-only", "write_no")])
        s["allow_write"] = S._wait(cid).get("cmd") == "write_yes"
        S.audit(cid, "test_data_allowed" if s["allow_write"] else "test_data_declined", url, "tester")
    S.save(cid)
    return s["allow_write"]


def _batch_result(bt, c):
    """Findings of priority P0-P2 make the item fail; P3 ones (a slow step, a heavy run) are only noted, so a long but working run is not stopped for them."""
    allf = [f for r in bt["runs"] for f in r["findings"]]
    stuck = [f for f in allf if f.get("test_problem")]                     # Atlas could not operate the page: no bug, and no pass
    allf = [f for f in allf if not f.get("test_problem")]
    major = [f for f in allf if f.get("priority") != "P3"]
    minor = len(allf) - len(major)
    cards = [explain.explain(f, base=c["url"]) for f in major]
    t = bt["totals"]
    return {"status": "failed" if cards else "test_problem" if stuck else "passed", "batch": bt["id"], "cards": cards[:3], "more": max(0, len(cards) - 3),
            "summary": (f"Atlas could not operate the page ({len(stuck)} of {t['runs']} runs), so this was not fully tested. Not reported as a bug: {stuck[0]['detail'][:160]}. " if stuck else "")
            + f"{t['runs']} runs, {t['seconds']}s, {t['calls']} API calls, {t['tokens']['total']} tokens" + (f", {minor} minor note{'s' if minor != 1 else ''} (see the report)" if minor else "")
            + (" - " + bt["notes"][0] if bt.get("notes") else "")}


def _exec_agent(cid, item, ctx, progress):
    e, d = S._entry(cid, item["entry"])
    if not e:
        return {"status": "skipped", "summary": "this entry point is gone - explore again"}
    bt = agentrun.run_batch(ctx["c"]["url"], ctx["email"], ctx["pw"], e, [dict(i) for i in agents.plan(e)["inputs"]], item["prompts"], 90, S.API.usage_paths(d), True, progress, cid)
    return S._batch_result(bt, ctx["c"])
