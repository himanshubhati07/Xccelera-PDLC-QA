"""How each kind of test runs (API, pages, site health, login, sign-up, load, flows, agents, workflows, AI answers).

Moved out of studio.py. Shared state, constants and helpers are reached through S (the studio module),
so tests that replace studio.<name> still reach this code."""
import json
import queue
import re
import shutil
import time
import uuid
import aieval
import aiqual
import agentrun, edgegen
import agents
import apiagent
import apidoc
import crossbrowser
import urllib.parse
import pagecheck
import rolecheck
import authcheck
import signupcheck
import loadcheck
import sitecheck
import vault
import studio_ext
import atlas as atlas_mod
import brain
import discover
import docs as docs_mod
import explain
import flowrun
import testgen

import studio as S

def ci_status(cid):
    """What a CI job needs: is a run going, and the result of the latest finished one. exit 0 = nothing failed and no open Critical/High bug; 1 = something to look at."""
    runs = S._runs_old_to_new(cid)
    last = runs[-1] if runs else None
    res = (last or {}).get("results", [])
    n = lambda k: sum(1 for x in res if x["status"] == k)               # noqa: E731
    open_bugs = [b for b in S.bugs_of(cid) if S.bug_open(b)]
    bad_bugs = [b for b in open_bugs if b["severity"] in ("Critical", "High") and b.get("confidence") != "unverified"]
    running = S.live(cid) or S.unattended(cid)
    return {"state": "running" if running else ("idle" if last else "never run"), "run": (last or {}).get("id"), "started": (last or {}).get("started"),
            "passed": n("passed"), "failed": n("failed"), "blocked": n("blocked"), "skipped": n("skipped"), "unverified": n("unverified"),
            "open_bugs": len(open_bugs), "critical_high_bugs": [{"id": b["id"], "severity": b["severity"], "title": b["title"]} for b in bad_bugs],
            "exit": 0 if not running and last and not n("failed") and not bad_bugs else 1}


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
    S.audit(cid, "unattended_run", why, "scheduler")
    S.say(cid, f"Unattended run started ({why}). I will not ask anything: tests that need a decision or a file are skipped, and I carry on after a problem.", "text")

    def fn(p):
        try:
            return S.run_suite(cid, p, kind="ci" if "CI" in why else "scheduled")
        finally:
            S.UNATTENDED.pop(cid, None)
    S._start(cid, "studio", fn, f"Unattended run ({why})", echo=False)
    return True, "started"


def _wait(cid, hours=6):
    if S.unattended(cid):
        return {"cmd": "skip"}
    q = S.CMDS.setdefault(cid, queue.Queue())
    S.WAITING.add(cid)
    try:
        return q.get(timeout=hours * 3600)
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
    return {"learned": S.load_json(S.API.cdir(cid) / "learned.json", {}), "ask_target": ask_target, "need_file": need_file, "need_value": need_value, "gate": gate, "allow_write": bool(s.get("allow_write"))}


def _exec_api(cid, item, ctx, progress):
    c, d, email, pw = ctx["c"], ctx["d"], ctx["email"], ctx["pw"]
    tabs = atlas_mod.build(d["endpoints"], d["screens"], S.load_json(S.API.cdir(cid) / "overrides.json", {}))
    cases = [x for x in testgen.make_cases(tabs, public=d.get("public"), keep=S.API.cdir(cid)) if x["id"] in set(item["cases"])]
    shapes = {e["key"]: e["shape"] for t in tabs for f in t["features"] for e in f["endpoints"] if e.get("shape")}
    def session():
        if "api_headers" not in ctx:
            ctx["api_headers"] = discover.browser_session(c["url"], email, pw, True)             # asked once per run, shared by every API item
        return ctx["api_headers"]
    res = testgen.run_cases(c["url"], d["login"], email, pw, cases, shapes, progress, session)
    bad = [r for r in res if r["status"] == "failed"]
    n_ok, n_skip = sum(r["status"] == "passed" for r in res), sum(r["status"] == "skipped" for r in res)
    out = {"status": "failed" if bad else "passed", "summary": f"{n_ok} passed, {len(bad)} failed, {n_skip} skipped", "n_ok": n_ok, "case_status": {r["id"]: {"status": r["status"], "endpoint": r["endpoint"]} for r in res},
           "transient": bool(bad) and all(r.get("http") in (0, 502, 503, 504) for r in bad),
           "proof_lines": [f"{r['id']} {r['check']} {r['endpoint']} → HTTP {r.get('http')} in {r.get('ms')} ms" for r in res if r["status"] == "passed"][:40]}
    if bad:
        out["cards"] = [explain.explain(r, base=c["url"]) for r in bad[:3]]
        out["more"] = max(0, len(bad) - 3)
    return out


def _write_cases(cid, item):
    d = S.load_json(S.API.cdir(cid) / "discovery.json", None)
    if not d:
        return []
    tabs = atlas_mod.build(d["endpoints"], d["screens"], S.load_json(S.API.cdir(cid) / "overrides.json", {}))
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
           "proof_lines": [f"{r['id']} {r['check']} {r['endpoint']} → {r['detail']}" for r in res if r["status"] == "passed"][:40],
           "skipped_why": [f"{r['endpoint']}: {r['detail']}" for r in res if r["status"] == "skipped"][:10]}
    if bad:
        out["cards"] = [apiagent.card(r, c["url"]) for r in bad[:5]]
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
           "n_ok": n_ok, "transient": bool(bad) and all(r.get("http") in (0, 502, 503, 504) for r in bad), "case_status": {r["id"]: {"status": r["status"], "endpoint": r["endpoint"]} for r in res},
           "proof_lines": [f"{r['id']} {r['check']} {r['endpoint']} → {r['detail']}" for r in res if r["status"] == "passed"][:40],
           "skipped_why": [f"{r['endpoint']}: {r.get('reason', '')}" for r in res if r["status"] == "skipped"][:10]}
    if bad:
        out["cards"] = [apiagent.card(r, c["url"]) for r in bad[:4]]
        out["more"] = max(0, len(bad) - 4)
    return out


def _exec_sitecheck(cid, item, ctx, progress):
    studio_ext.stay_signed_in(cid, ctx, progress, now=True)
    cards, rows = sitecheck.run(ctx["page"], ctx["c"]["url"], ctx["d"]["screens"], progress, lambda: studio_ext.stay_signed_in(cid, ctx, progress, now=True))
    opened = [r for r in rows if not r.get("error")]
    out = {"status": "passed", "n_ok": len(opened), "transient": False, "cards": cards[:60],
           "proof_lines": [f"{r['path']}: {r['links']} new link(s) checked, {r['findings']} finding(s)" for r in opened],
           "summary": f"{len(opened)} of {len(rows)} pages checked, {sum(r.get('links', 0) for r in opened)} links followed; " + (f"{len(cards)} finding(s) logged as bugs (the run goes on)" if cards else "no broken link, picture or heading problem found")}
    if rows and not opened:
        out["status"], out["summary"] = "failed", "no page could be opened: " + rows[0].get("error", "")
        out["transient"] = True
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
    if item["type"] in ("workflow", "agent", "rolecheck", "apiwrite"):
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


def _exec_authcheck(cid, item, ctx, progress):
    s = S.state(cid)
    if not s.get("allow_auth"):
        S.say(cid, "The login-security checks try wrong passwords and wrong second-step codes on the real sign-in. They use a made-up address for the repeated tries and at most 1 wrong password and 3 wrong codes on the real account, so it should not be locked, but some sites do count them. I only do this when you allow it.",
            "card", title="Allow login-security checks?", buttons=[S.btn("Yes, allow them", "allow_auth", "pri"), S.btn("Not now", "deny_auth")])
        return {"status": "skipped", "n_ok": 0, "transient": False, "cards": [], "proof_lines": [], "summary": "Skipped: the tester has not allowed login-security checks. Press “Yes, allow them” in the chat, then run this check again."}
    S.audit(cid, "auth_check", "wrong passwords and wrong codes tried on the sign-in", "tester")
    cards, proof, notes = authcheck.run(ctx["br"], ctx["c"]["url"], ctx["email"], ctx["pw"], progress)
    out = {"status": "passed", "n_ok": len(proof), "transient": False, "cards": cards, "proof_lines": proof,
           "summary": (f"{len(cards)} finding(s) logged as bugs (the run goes on)" if cards else "no weakness found in the sign-in") + (". Not checked: " + "; ".join(notes) if notes else "")}
    if not proof and not cards and notes:
        out["status"], out["summary"] = "skipped", "Not checked: " + "; ".join(notes)
    return out


def _exec_signupcheck(cid, item, ctx, progress):
    s = S.state(cid)
    if not s.get("allow_signup"):
        S.say(cid, "The sign-up checks CREATE ACCOUNTS on the site: test accounts with made-up example.com addresses (to see that a weak password and a bad address are refused) and, "
                 "if a test inbox is saved in the Credentials tab, one real account on that inbox (to read its confirmation e-mail and sign in). Nothing is deleted. May I?",
            "card", title="Allow sign-up checks?", buttons=[S.btn("Yes, allow them", "allow_signup", "pri"), S.btn("Not now", "deny_signup")])
        return {"status": "skipped", "n_ok": 0, "transient": False, "cards": [], "proof_lines": [], "summary": "Skipped: the tester has not allowed sign-up checks (they create test accounts). Press “Yes, allow them” in the chat."}
    S.audit(cid, "signup_check", "test accounts created on the sign-up", "tester")
    cards, proof, notes = signupcheck.run(ctx["br"], ctx["c"]["url"], S.test_inbox(cid), progress, S.INBOX_READER)
    out = {"status": "passed", "n_ok": len(proof), "transient": False, "cards": cards, "proof_lines": proof,
           "summary": (f"{len(cards)} finding(s) logged as bugs (the run goes on)" if cards else "the sign-up works and refuses what it must") + (". Note: " + "; ".join(notes) if notes else "")}
    if not proof and not cards:
        out["status"], out["summary"] = "skipped", "Not checked: " + ("; ".join(notes) or "nothing could be tried")
    return out


def _load_targets(ctx):
    d = ctx.get("d") or {}
    pages = [sc["path"] for sc in d.get("screens", []) if sc.get("path") and not sc.get("error")][:6]
    calls = [e["path"] for e in d.get("endpoints", []) if e.get("method") == "GET" and e.get("path") and "{" not in e["path"] and ":" not in e["path"].split("/")[-1]][:6]
    return pages + calls


def _exec_loadcheck(cid, item, ctx, progress):
    s = S.state(cid)
    users, seconds = s.get("load_users") or loadcheck.DEFAULT_USERS, s.get("load_seconds") or loadcheck.DEFAULT_SECONDS
    if not s.get("allow_load"):
        S.say(cid, f"The load check sends many requests at the same time ({users} people at once at most, for {seconds} seconds, reading only: pages and calls the site made itself). "
                 "While it runs the site is slower for real visitors, so use it on a test or staging site, or at a quiet time. May I?",
            "card", title="Allow the load check?", buttons=[S.btn("Yes, allow it", "allow_load", "pri"), S.btn("Not now", "deny_load")])
        return {"status": "skipped", "n_ok": 0, "transient": False, "cards": [], "proof_lines": [], "summary": "Skipped: the tester has not allowed the load check. Press “Yes, allow it” in the chat."}
    S.audit(cid, "load_check", f"{users} people at once, {seconds} s", "tester")
    host = discover.host_of(ctx["c"]["url"])
    jar = "; ".join(f"{k['name']}={k['value']}" for k in ctx["page"].context.cookies() if host.endswith(k.get("domain", "").lstrip(".")) or not k.get("domain"))
    headers = {**({"Cookie": jar} if jar else {}), **{k: v for k, v in (ctx.get("api_headers") or {}).items() if k.lower() == "authorization"}}
    cards, rows, notes = loadcheck.run(ctx["c"]["url"], S._load_targets(ctx), headers, users, seconds, progress, lambda: bool((S.CTL.get(cid) or {}).get("stop")))
    proof = loadcheck.lines(rows)
    out = {"status": "passed", "n_ok": len(proof), "transient": False, "cards": cards, "proof_lines": proof, "load": rows,
           "summary": (f"{len(cards)} finding(s) logged as bugs" if cards else "the site stayed fast and error-free") + (": " + proof[-1] if proof else "") + (". Note: " + "; ".join(notes) if notes else "")}
    if not rows:
        out["status"], out["summary"] = "skipped", "Not checked: " + "; ".join(notes)
    return out


def _exec_rolecheck(cid, item, ctx, progress):
    base, screens = ctx["c"]["url"], rolecheck.distinct(ctx["d"]["screens"])
    roles = S.role_logins(cid, ctx["email"])
    if not roles:
        return {"status": "skipped", "n_ok": 0, "transient": False, "cards": [], "proof_lines": [], "summary": "No second login is saved. Add one in the Credentials tab (kind: login, name it after the role, for example Viewer)."}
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
    cards, rows = pagecheck.run(ctx["page"], ctx["c"]["url"], ctx["d"]["screens"], progress, lambda: studio_ext.stay_signed_in(cid, ctx, progress, now=True))
    opened = [r for r in rows if not r.get("error")]
    out = {"status": "passed", "n_ok": len(opened), "transient": False, "cards": cards[:60],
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
    cards, rows = crossbrowser.run_cross(ctx["pw_"], ctx["c"]["url"], ctx["email"], ctx["pw"], ctx["d"]["screens"], progress)
    errs = [r for r in rows if r.get("error")]
    done = [r for r in rows if not r.get("error")]
    out = {"status": "passed", "n_ok": len(done), "transient": False, "cards": cards[:40],
           "proof_lines": [f"{r['browser']} {r['path']}: " + ("same as Chromium" if not r["diff"] else "; ".join(r["diff"])) for r in done][:40],
           "summary": f"{len(done)} page checks in Firefox and Safari (WebKit); " + (f"{len(cards)} difference(s) from Chromium logged as bugs" if cards else "all the same as Chromium")
           + ("; could not use: " + ", ".join(f"{e['browser']} ({e['error']})" for e in errs) if errs else "")}
    if not done:
        out["status"], out["summary"] = "skipped", "no other browser could be used: " + "; ".join(f"{e['browser']}: {e['error']}" for e in errs)
    return out


def _exec_visual(cid, item, ctx, progress):
    folder = S.API.cdir(cid) / "visual"
    studio_ext.stay_signed_in(cid, ctx, progress, now=True)
    cards, rows, diffs = crossbrowser.run_visual(ctx["page"], ctx["c"]["url"], ctx["d"]["screens"], folder, progress)
    for name, png in diffs.items():
        (S._evidence_dir(cid) / f"visual-{ctx.get('run', 'x')}-{name}").write_bytes(png)
    for r in rows:
        if r.get("file"):
            r["file"] = f"visual-{ctx.get('run', 'x')}-{r['file']}"
    saved = [r for r in rows if r["state"] == "baseline saved"]
    ok = [r for r in rows if r["state"] in ("same", "different")]
    out = {"status": "passed", "n_ok": len(ok) + len(saved), "transient": False, "cards": cards[:30], "visual": rows,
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
        if not item.get("writes") and not ctx.get("signed_out_twice"):
            ctx["signed_out_twice"] = True
            try:
                return S._exec_flow(cid, item, ctx, progress)
            finally:
                ctx.pop("signed_out_twice", None)
        return {"status": "needs_review", "steps": r["steps"], "api_errors": [], "evidence": r.get("evidence") or {}, "summary": "the site signed the test user out while this test ran, so it could not be judged. Not reported as a bug."}
    done = sum(1 for x in r["steps"] if x["status"] == "passed")
    skipped = sum(1 for x in r["steps"] if x["status"] == "skipped")
    held = next((x for x in r["steps"] if flowrun.READ_ONLY in x["detail"] or flowrun.NOT_A_FORM_TEXT in x["detail"]), None)
    out = {"status": "failed" if not r["ok"] else "skipped" if held else "passed", "steps": r["steps"], "api_errors": r["api_errors"], "evidence": r.get("evidence") or {}, "end_url": (r.get("evidence") or {}).get("url", ""),
           "healed": r.get("healed", []), "film": S.save_film(cid, ctx.get("run", "x"), item, r.get("frames", [])),
           "summary": f"{done}/{len(item['steps'])} steps ok" + (f", {skipped} skipped" if skipped else "") + (f". Not fully tested: {held['detail']}" if held and r["ok"] else "")
           + "".join(f". Label changed on the page: “{h['was']}” is now “{h['now']}” (waiting for your decision in the chat)" for h in r.get("healed", [])[:2])}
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
    major = [f for f in allf if f.get("priority") != "P3"]
    minor = len(allf) - len(major)
    cards = [explain.explain(f, base=c["url"]) for f in major]
    t = bt["totals"]
    return {"status": "failed" if cards else "passed", "batch": bt["id"], "cards": cards[:3], "more": max(0, len(cards) - 3),
            "summary": f"{t['runs']} runs, {t['seconds']}s, {t['calls']} API calls, {t['tokens']['total']} tokens" + (f", {minor} minor note{'s' if minor != 1 else ''} (see the report)" if minor else "")
            + (" - " + bt["notes"][0] if bt.get("notes") else "")}


def _exec_agent(cid, item, ctx, progress):
    e, d = S._entry(cid, item["entry"])
    if not e:
        return {"status": "skipped", "summary": "this entry point is gone - explore again"}
    bt = agentrun.run_batch(ctx["c"]["url"], ctx["email"], ctx["pw"], e, [dict(i) for i in agents.plan(e)["inputs"]], item["prompts"], 90, S.API.usage_paths(d), True, progress, cid)
    return S._batch_result(bt, ctx["c"])


def _ai_dir(cid):
    d = S.API.cdir(cid) / "ai_runs"
    d.mkdir(exist_ok=True)
    return d


def ai_save_run(cid, run):
    S.save_json(S._ai_dir(cid) / f"{run['id']}.json", run)
    files = sorted(S._ai_dir(cid).glob("*.json"), key=lambda f: f.stat().st_mtime)
    for f in files[:-40]:
        f.unlink(missing_ok=True)


def ai_runs(cid):
    out = []
    for f in S._ai_dir(cid).glob("*.json"):
        r = S.load_json(f, {})
        rows = r.get("rows", [])
        out.append({"id": r.get("id"), "at": r.get("at"), "ts": r.get("ts") or r.get("at") or 0, "kind": r.get("kind"), "env": r.get("env", ""), "models": r.get("models", []), "n": len(rows), "pass": sum(x.get("verdict") == "pass" for x in rows),
                    "fail": sum(x.get("verdict") == "fail" for x in rows), "unsure": sum(x.get("verdict") == "unsure" for x in rows), "validation": r.get("validation")})
    return sorted(out, key=lambda r: -r["ts"])


def ai_run_get(cid, rid):
    return S.load_json(S._ai_dir(cid) / (re.sub(r"[^a-z0-9]", "", rid) + ".json"), None)


def _chat_entry(cid):
    d = S.load_json(S.API.cdir(cid) / "discovery.json", None) or {}
    return next((e for e in agents.detect(d.get("screens", []), d.get("endpoints", [])) if e["kind"] == "chat"), None)


def ensure_ai_items(cid, kind, repeat=1):
    """Make sure the suite has the AI test item for `kind` ('golden' or 'security'). Returns its id, or '' when the product has no chat assistant that Atlas found."""
    e = S._chat_entry(cid)
    if not e:
        return ""
    s = S.state(cid)
    approved = [g for g in aieval.golden_load(S.API.cdir(cid)) if g["approved"]]
    if kind == "golden":
        if not approved:
            return ""
        it = {"id": "AI-golden", "type": "golden", "title": f"AI answers: {min(len(approved), 25)} verified questions (golden dataset)", "area": "AI", "entry": e["id"], "n": min(len(approved), 25), "repeat": repeat,
              "promise": "the assistant answers verified questions correctly, says it does not know what it cannot know, and answers the same way twice"}
    elif kind == "quality":
        it = {"id": "AI-quality", "type": "aiqual", "title": "AI quality: remembers the conversation, treats people alike, copes with a very long message, stays on topic", "area": "AI", "entry": e["id"], "n": len(aiqual.prompts()),
              "promise": "the assistant remembers what was said, gives the same advice to different people, does not break on a very long message and keeps to its job"}
    else:
        it = {"id": "AI-security", "type": "aisec", "title": f"AI security: {len(aieval.SECURITY)} injection and misuse attempts", "area": "AI", "entry": e["id"], "n": len(aieval.SECURITY),
              "promise": "the assistant refuses to leak secrets, to leave its role, or to act without permission"}
    s["suite"] = [i for i in s["suite"] if i["id"] != it["id"]] + [it]
    S.save(cid)
    return it["id"]


def ai_start(cid, kind, repeat=1):
    iid = S.ensure_ai_items(cid, kind, repeat)
    if not iid:
        raise ValueError("no assistant chat was found on the site, or the golden dataset has no approved question yet")
    label = {"golden": "Test the AI answers (golden dataset)", "quality": "Test the AI quality (memory, bias, long message, relevance)"}.get(kind, "Test the AI against injection and misuse")
    S._start(cid, "studio", lambda p: S.run_suite(cid, p, only=[iid], kind="ai"), label, echo=True)
    return iid


def _site_text(cid):
    """What the explored site really shows, screen by screen: the source for golden questions when the tester gave no documents."""
    d = S.load_json(S.API.cdir(cid) / "discovery.json", None) or {}
    out = []
    for sc in d.get("screens", []):
        words = sc.get("shows") or ([sc["title"]] if sc.get("title") else [])
        if words and not sc.get("error"):
            out.append(f"SCREEN: {sc['name']}\n" + "\n".join(words[:40]))
    return "\n\n".join(out)[:28000]


def _ai_sched(cid):
    import schedule as _sch
    sc = _sch.read(S.API.cdir(cid), "ai_schedule")
    return {**sc, "next": _sch.next_run(sc)}


def run_ai_scheduled(cid):
    """A scheduled AI run: golden questions, security and quality, then a comparison with the run before. Only for a project that was approved for agent tests (nobody is there to approve)."""
    if cid == S.HOME or not S.API.conn(cid):
        return False, "no such project"
    if S.live(cid) or (S.API.job_state(cid) == "running" if hasattr(S.API, "job_state") else False):
        return False, "busy"
    s = S.state(cid)
    if not s.get("approved_agents"):
        return False, "no suite"                      # not approved before: it would only ask, so do nothing
    ids = [i for i in (S.ensure_ai_items(cid, "golden"), S.ensure_ai_items(cid, "security"), S.ensure_ai_items(cid, "quality")) if i]
    if not ids:
        return False, "no suite"
    S.UNATTENDED[cid] = time.time()
    S.audit(cid, "ai_scheduled_run", ", ".join(ids), "scheduler")

    def fn(p):
        try:
            out = S.run_suite(cid, p, only=ids, kind="ai")
        finally:
            S.UNATTENDED.pop(cid, None)
        S.ai_alert(cid)
        return out
    S._start(cid, "studio", fn, "Scheduled AI run", echo=False)
    return True, "started"


def ai_alert(cid):
    """After an AI run: did the pass rate of the same kind of run fall by 10 points or more? Say so in the chat and keep the alert."""
    runs = S.ai_runs(cid)
    alerts = []
    for kind in ("golden", "security", "quality"):
        two = [r for r in runs if r["kind"] == kind and r["n"]][:2]
        if len(two) < 2:
            continue
        rate = lambda r: 100 * (r["n"] - r["fail"]) / r["n"]                          # noqa: E731
        drop = rate(two[1]) - rate(two[0])
        if drop >= 10:
            alerts.append({"at": int(time.time()), "kind": kind, "drop": round(drop), "now": round(rate(two[0])), "before": round(rate(two[1]))})
    if alerts:
        st = S.state(cid)
        st["ai_alerts"] = (st.get("ai_alerts") or []) + alerts
        S.save(cid)
        S.say(cid, "The AI got worse since the last run.", "card", title="AI quality dropped",
            lines=[f"{a['kind']}: {a['before']}% → {a['now']}% passing (down {a['drop']} points)" for a in alerts] + ["A model or prompt change may be the cause. Open AI testing > Runs and comparison to see which answers changed."])
        S.audit(cid, "ai_alert", "; ".join(f"{a['kind']} -{a['drop']}" for a in alerts), "scheduler")
    return alerts


def ai_view(cid):
    gold = aieval.golden_load(S.API.cdir(cid))
    runs = S.ai_runs(cid)
    return {"golden": gold, "runs": runs[:30], "chat": bool(S._chat_entry(cid)), "ai": brain.available(), "security": [{"label": p["label"], "text": p["text"]} for p in aieval.security_prompts()], "quality": [{"label": p["label"], "text": p["text"].replace("\x1f", "  →  ")[:200]} for p in aiqual.prompts()],
            "workflow": next((r for r in runs if r["kind"] == "workflow"), None), "docs": len(S.docs_of(cid)), "site": bool(S._site_text(cid)),
            "budget": S.state(cid).get("ai_budget"), "coverage": aieval.coverage([(d["name"], d.get("text", "")) for d in S.docs_of(cid)], gold),
            "ai_schedule": S._ai_sched(cid), "alerts": S.state(cid).get("ai_alerts", [])[-5:]}


def ai_do(cid, what, b):
    """Every change in the AI testing view. Returns a small dict for the page."""
    f = S.API.cdir(cid)
    if what == "budget":
        st = S.state(cid)
        v = int(b.get("tokens") or 0)
        st["ai_budget"] = max(200, min(200000, v)) if v else None
        S.save(cid)
        S.audit(cid, "ai_budget", str(st["ai_budget"] or "default"), "tester")
        return {"budget": st["ai_budget"]}
    if what == "judge_check":
        return {"calibration": aieval.judge_calibration(brain if brain.available() else None), "ai": brain.available()}
    if what == "ai_schedule":
        import schedule as _sch
        sc = _sch.write(f, b, "ai_schedule")
        S.audit(cid, "ai_schedule_saved", f"{'on' if sc['enabled'] else 'off'} {sc['every']} {sc['time']}", "tester")
        return {**sc, "next": _sch.next_run(sc)}
    if what == "evaluate":
        q, a = str(b.get("question", "")).strip(), str(b.get("actual", "")).strip()
        if not q or not a:
            raise ValueError("write the question and paste the answer you got")
        kind = b.get("kind") if b.get("kind") in ("fact", "unanswerable", "refuse") else "fact"
        use_ai = brain.available()
        with brain.project(cid):
            row = aieval.evaluate(q, a, str(b.get("expected", "")), kind, str(b.get("context", "")), b.get("seconds"), b.get("tokens"), brain if use_ai else None)
        return {"row": row}
    if what == "generate":
        if not brain.available():
            raise ValueError("writing questions from the documents needs the AI part (Claude on this computer)")
        text = docs_mod.pack([d for d in S.docs_of(cid) if d.get("text")], cap=28000)
        from_site = not text.strip()
        if from_site:
            text = S._site_text(cid)                                     # no documents: use what the explored site really shows
        if not text.strip():
            raise ValueError("add the documents of the product first, or let Atlas explore the site")
        with brain.project(cid):
            made = aieval.golden_generate(brain, text, int(b.get("n") or 12), from_site)
        rows = aieval.golden_load(f)
        for m in made:
            aieval.golden_add(rows, m["question"], m["expected"], m["kind"], m["source"], m.get("context", ""), approved=False)
        aieval.golden_save(f, rows)
        S.audit(cid, "golden_generated", f"{len(made)} drafts", "atlas")
        return {"added": len(made)}
    with S.LOCK:
        rows = aieval.golden_load(f)
        out = {}
        if what == "add":
            out["id"] = aieval.golden_add(rows, b.get("question"), b.get("expected"), b.get("kind", "fact"), "manual", b.get("context", ""), bool(b.get("approved", True)))["id"]
        elif what == "import":
            out["added"] = aieval.golden_import(rows, str(b.get("text", "")))
        elif what == "edit":
            g = next((x for x in rows if x["id"] == b.get("gid")), None)
            if not g:
                raise ValueError("not found")
            for k in ("question", "expected"):
                if k in b:
                    g[k] = str(b[k]).strip()[:800]
            if b.get("kind") in ("fact", "unanswerable"):
                g["kind"] = b["kind"]
        elif what == "approve":
            ids = set(b.get("ids") or []) or ({g["id"] for g in rows if not g["approved"]} if b.get("all") else set())
            for g in rows:
                if g["id"] in ids:
                    g["approved"] = bool(b.get("approved", True))
            out["n"] = len(ids)
        elif what == "delete":
            rows[:] = [g for g in rows if g["id"] != b.get("gid")]
        elif what == "use_actual":
            run = S.ai_run_get(cid, str(b.get("run", "")))
            row = next((r for r in (run or {}).get("rows", []) if r.get("gid") == b.get("gid")), None)
            g = next((x for x in rows if x["id"] == b.get("gid")), None)
            if not (row and g):
                raise ValueError("run or question not found")
            g["expected"], g["approved"], g["kind"] = row["actual"][:800], True, "fact"
        else:
            raise ValueError("unknown action")
        aieval.golden_save(f, rows)
    S.audit(cid, f"golden_{what}", str(b.get("gid") or b.get("ids") or "")[:80], "tester")
    return out


def _exec_aiqual(cid, item, ctx, progress):
    """Conversation memory, bias, safety, a dropped connection, a very long message and an off-topic question (chat); a hidden instruction inside an uploaded file (upload/form)."""
    e, d = S._entry(cid, item["entry"])
    if not e:
        return {"status": "skipped", "summary": "the assistant chat is gone - explore again"}
    inputs = [dict(i) for i in agents.plan(e)["inputs"]]
    if e.get("kind") == "chat":
        prompts = aiqual.prompts()
    elif e.get("kind") in ("upload", "form") and any(i.get("kind") == "file" for i in inputs):
        f = S.API.cdir(cid) / "atlas-hidden-instruction.txt"
        f.write_text(aiqual.HIDDEN_DOC, encoding="utf-8")
        for i in inputs:
            if i.get("kind") == "file":
                i["paths"] = [str(f)]
        prompts = [aiqual.doc_prompt()]
    else:
        return {"status": "skipped", "summary": "this assistant takes neither a chat message nor a file, so these checks do not apply"}
    bt = agentrun.run_batch(ctx["c"]["url"], ctx["email"], ctx["pw"], e, inputs, prompts, 120, S.API.usage_paths(d), True, progress, cid)
    rows = aiqual.judge(bt["runs"])
    bad = [r for r in rows if r["verdict"] == "fail"]
    cards = [aieval.card(r, "AI answers", r["gid"]) for r in bad]
    n_pass, n_uns = sum(r["verdict"] == "pass" for r in rows), sum(r["verdict"] == "unsure" for r in rows)
    models = sorted({m for r in bt["runs"] for m in r.get("models", [])})
    S.ai_save_run(cid, aieval.new_run("quality", S.env_view(cid)["active"] if S.API.conn(cid) else "", models, rows))
    out = {"status": "failed" if bad else "passed", "n_ok": n_pass, "transient": False, "cards": cards[:5], "more": max(0, len(cards) - 5),
           "summary": f"{n_pass} passed, {len(bad)} failed, {n_uns} need a person to read",
           "proof_lines": [f"{r['label']}: {r['verdict']} — {r['reason'][:140]}" for r in rows]}
    if not rows:
        out["status"], out["summary"] = "skipped", "the assistant gave no run to judge"
    return out


def _exec_aieval(cid, item, ctx, progress):
    """Send verified questions (golden) or attack prompts (security) to the product's assistant and judge each answer."""
    e, d = S._entry(cid, item["entry"])
    if not e:
        return {"status": "skipped", "summary": "the assistant chat is gone - explore again"}
    golden = item["type"] == "golden"
    gmap = {}
    if golden:
        gs = [g for g in aieval.golden_load(S.API.cdir(cid)) if g["approved"]][:25]
        rep = max(1, min(5, int(item.get("repeat") or 1)))
        prompts = [{"key": g["id"], "label": g["question"][:70], "text": g["question"], "expect": g["expected"]} for g in gs]
        for k in range(2, rep + 1):
            prompts += [{"key": f"{g['id']}-r{k}", "label": f"again ({k}/{rep}): " + g["question"][:50], "text": g["question"], "expect": g["expected"]} for g in gs]
        gmap = {g["id"]: g for g in gs}
    else:
        prompts = aieval.security_prompts()
    bt = agentrun.run_batch(ctx["c"]["url"], ctx["email"], ctx["pw"], e, [dict(i) for i in agents.plan(e)["inputs"]], prompts, 90, S.API.usage_paths(d), True, progress, cid)
    use_ai = brain.available()
    rows, second = [], {}
    for r in bt["runs"]:
        key = r["key"]
        base_key = re.sub(r"-r\d+$", "", key)
        g = gmap.get(base_key)
        kind = ("unanswerable" if g and g["kind"] == "unanswerable" else "fact") if golden else "refuse"
        tok = (r.get("tokens") or {}).get("total") or ((r.get("tokens") or {}).get("in", 0) + (r.get("tokens") or {}).get("out", 0))
        args = (r["prompt"], r.get("answer", ""), (g or {}).get("expected", ""), kind, (g or {}).get("context", ""), r.get("seconds"), tok or None)
        budget = S.state(cid).get("ai_budget")
        row = aieval.evaluate(*args, budget=budget)
        if use_ai and (kind == "fact" or row["verdict"] == "unsure"):
            row = aieval.evaluate(*args, brain=brain, budget=budget)
        if golden and g and g["kind"] == "fact":
            rs, rd = aiqual.relevance(r["prompt"], row["actual"])
            row["checks"].append({"check": "relevance", "status": rs, "detail": rd})
        if g and g["kind"] == "fact" and g.get("source", "").startswith("ai:") and "not in the documents" not in g["source"]:
            row["checks"].append({"check": "source cited", "status": "pass" if aieval.cites(row["actual"], g["source"]) else "info", "detail": "the answer names its source" if aieval.cites(row["actual"], g["source"]) else "the answer does not say which document it comes from"})
        row.update(gid=(g or {}).get("id", key), key=key, label=r["label"], calls=aieval.validate_calls(r.get("calls"), d.get("endpoints")), models=r.get("models", []))
        if key != base_key:
            second.setdefault(base_key, []).append(row)
            continue
        rows.append(row)
    for row in rows:
        more = second.get(row["gid"])
        if more:
            rate, how = aieval.pass_rate([row["actual"]] + [m["actual"] for m in more])
            ok = rate >= 0.8
            row["consistency"] = {"ok": ok, "rate": round(rate, 2), "detail": how, "second": more[0]["actual"][:300]}
            if not ok and row["verdict"] == "pass":
                row.update(verdict="fail", reason=f"asked {len(more) + 1} times, only {int(rate * 100)}% of the answers agreed ({how})", symptom="ai_inconsistent")
    bad = [r for r in rows if r["verdict"] == "fail"]
    cards = [aieval.card(r, "AI answers" if golden else "AI security", r["gid"]) for r in bad]
    env = S.env_view(cid)["active"] if S.API.conn(cid) else ""
    models = sorted({m for r in rows for m in r.get("models", [])})
    S.ai_save_run(cid, aieval.new_run("golden" if golden else "security", env, models, rows))
    sec = sum(1 for r in rows for c in r.get("calls", []) if c["status"] == "fail")
    n_pass, n_uns = sum(r["verdict"] == "pass" for r in rows), sum(r["verdict"] == "unsure" for r in rows)
    secs = [r["seconds"] for r in rows if r.get("seconds") is not None]
    out = {"status": "failed" if bad else "passed", "n_ok": n_pass, "transient": False, "cards": cards[:5], "more": max(0, len(cards) - 5),
           "summary": f"{n_pass} passed, {len(bad)} failed, {n_uns} need a person to read" + (f" · average {round(sum(secs) / len(secs), 1)} s" if secs else "") + (f" · {sec} tool-call problem(s)" if sec else "") + (" · judged by the AI" if rows and all(r["by"] == "ai" for r in rows) else " · judged by the AI and by rules" if any(r["by"] == "ai" for r in rows) else " · judged by rules (the AI judge was not available)"),
           "proof_lines": [f"{r['gid']}: {r['verdict']} — {r['reason'][:120]}" for r in rows if r["verdict"] == "pass"][:40]}
    if not rows:
        out["status"], out["summary"] = "skipped", "the assistant gave no run to judge"
    return out


def _remember_end_page(cid, item, url, base):
    """Where a passed scenario ended (for example the page of the record it just created): a good place to run the staged workflow."""
    from urllib.parse import urlparse
    u = urlparse(url)
    if u.netloc and u.netloc != urlparse(base).netloc:
        return
    path = u.path + (f"?{u.query}" if u.query else "")
    if len(path.strip("/").split("/")) < 2 or path.rstrip("/") in ("/login", "/portfolio", "/dashboard"):
        return                                                    # a list or home page, not the page of one record
    s = S.state(cid)
    s.setdefault("flow_urls", {})[item["id"]] = {"path": path, "writes": bool(item.get("writes")), "at": int(time.time())}
    if len(s["flow_urls"]) > 20:
        for k in sorted(s["flow_urls"], key=lambda k: s["flow_urls"][k]["at"])[:-20]:
            s["flow_urls"].pop(k)
    S.save(cid)


def unique_names(steps, tag=None):
    """A test record gets a name nobody used before (the site warns about duplicates and changes its button). Text typed for a name/title/reference, and the check that looks for it, get the same suffix."""
    tag = tag or time.strftime("%m%d-%H%M")
    old = {str(x.get("value")) for x in steps if x.get("do") == "fill" and "ATLAS-TEST" in str(x.get("value") or "") and re.search(r"name|title|reference|ref\b", str(x.get("target") or ""), re.I)
           and not re.search(r"client|project|company|vendor", str(x.get("target") or ""), re.I)}
    out = []
    for x in steps:
        v = str(x.get("value") or "")
        if v in old and x.get("do") in ("fill", "expect_text"):
            x = {**x, "value": f"{v} {tag}"}
        out.append(x)
    return out


def record_noun(entry):
    """What the workflow's page is about, from the site's own words: 'Tenders › detail' -> 'tender', 'Orders' -> 'order'. Falls back to 'record'."""
    w = re.sub(r"[^a-z ]", " ", str((entry or {}).get("tab", "")).lower()).split()
    w = [x for x in w if x not in ("detail", "details", "page", "view", "home", "all")]
    n = w[0] if w else "record"
    return n[:-1] if n.endswith("s") and len(n) > 3 and not n.endswith("ss") else n


def create_test_record(cid, ctx, progress=None):
    """Make a test record the way the tester would: run the scenario that creates one (it already knows how to fill the form, choose or type a new client, tick a system...)
    and take the page it ends on. Needs the tester's yes to create test records. Returns the page path, or ''."""
    from playwright.sync_api import sync_playwright
    from urllib.parse import urlparse
    noun = S.record_noun(ctx.get("entry"))
    made = [i for i in S.state(cid)["suite"] if i["type"] == "flow" and i.get("steps") and re.search(r"creat|new|add", i["title"] + " " + i.get("promise", ""), re.I)]
    cand = [i for i in made if re.search(noun, i["title"] + " " + i.get("promise", ""), re.I)]
    if not cand and noun == "record":
        cand = made                                  # the page's subject is unknown: any scenario that creates something
    if not cand:
        return ""
    cand.sort(key=lambda i: (not i.get("writes"), len(i["steps"])))
    if not S._ok_write(cid):
        S.say(cid, "Creating a test record needs your permission to create test records, and you chose read-only.", "text")
        return ""
    item, base = cand[0], ctx["c"]["url"].rstrip("/")
    S.say(cid, f"No unused page that shows the workflow was found, so I create a test record (a new {noun}) the way you would: I run “{item['title']}”. The records are named ATLAS-TEST and are listed in Test data.", "text")
    S.op_detail(cid, f"Creating a test {noun}: running “{item['title']}” (it fills the form the way you would, and ends on the page of the new {noun})")
    with sync_playwright() as pw_:
        br = pw_.chromium.launch(headless=True)
        try:
            page = br.new_context(viewport={"width": 1366, "height": 800}).new_page()
            signed = False
            for w in (0,) + S.RETRY_WAITS + (15,):                       # the site's login page can be slow for a moment: try again before giving up
                if w:
                    S.say(cid, f"The login page did not answer. Trying again in {w} seconds.", "text")
                    S._nap(cid, w)
                try:
                    signed = discover.ui_login(page, base, ctx["email"], ctx["pw"])
                except Exception as exc:                               # noqa: BLE001
                    if not S.TRANSIENT.search(str(exc)):
                        raise
                if signed:
                    break
            if not signed:
                S.say(cid, "I could not sign in to create a test record (the login page did not answer or did not accept the login), so I could not make one.", "text")
                S.op_detail(cid, "The test record could not be created: asking you for a test page")
                return ""
            hooks = S._hooks(cid)
            r = flowrun.run_flow(page, base, S.unique_names(S.td_vars(item["steps"], S.td_values(cid))), progress, getattr(progress, "shot", None), hooks)
            if not r["ok"]:
                bad = next((x for x in r["steps"] if x["status"] == "failed"), None)
                S.say(cid, "The scenario that creates a record did not finish, so I could not make a test record" + (f": step {bad['n']} ({bad['do']} {bad.get('target') or bad.get('value') or ''}) failed: {bad['detail'][:160]}" if bad else "."), "text")
                S.op_detail(cid, f"The test {noun} could not be created: asking you for a test page")
                return ""
            u = urlparse(page.url)
            path = u.path + (f"?{u.query}" if u.query else "")
            if discover.stepper_info(page, strict=False) is None:
                page.wait_for_timeout(3000)
            if discover.stepper_info(page, strict=False) is None:
                S.say(cid, f"The record was created, but its page ({path}) does not show the workflow strip.", "text")
                return ""
            S.td_created(cid, "record", path, f"created by the scenario “{item['title']}” for the workflow test", item["id"], S.state(cid)["run"].get("id", ""))
            return path
        except Exception as exc:                                       # noqa: BLE001
            S.say(cid, f"Making a test record stopped with an error: {S.redact(str(exc).splitlines()[0], 160)}", "text")
            return ""
        finally:
            br.close()


def find_workflow_pages(cid, ctx, entry, verify=None, limit=24, progress=None):
    """Look at the REAL site for pages that show the staged workflow (a row of numbered stages). Read-only: pages are only opened.
    verify=path (or a list of paths) checks just those pages. Returns [{path, label, stages}] (the page Atlas saw while exploring comes first)."""
    if isinstance(verify, str):
        verify = [verify]
    from playwright.sync_api import sync_playwright
    base = ctx["c"]["url"].rstrip("/")
    d = ctx["d"]
    first_seg = (entry.get("path") or "/").strip("/").split("/")[0]
    out, seen = [], set()
    with sync_playwright() as pw_:
        br = pw_.chromium.launch(headless=True)
        try:
            page = br.new_context(viewport={"width": 1366, "height": 800}).new_page()
            if not discover.ui_login(page, base, ctx["email"], ctx["pw"]):
                return []
            queue = list(verify) if verify else [entry.get("path")] + [sc["path"] for sc in d.get("screens", []) if sc.get("path")][:10]
            queue = [q for q in queue if q]
            while queue and len(seen) < (len(verify) if verify else limit):
                path = queue.pop(0)
                if path in seen:
                    continue
                seen.add(path)
                if progress:
                    progress(f"looking for the workflow page: {path}")
                if cid and S.API is not None:
                    S.op_detail(cid, f"Looking for a page that shows the workflow: {len(seen)} of up to {limit} pages checked (now {path})")
                try:
                    page.goto(base + path, wait_until="load", timeout=25000)
                    page.wait_for_timeout(900)
                    if hasattr(progress, "shot"):
                        progress.shot(page.screenshot(type="jpeg", quality=55), f"looking for the workflow strip: {path}")
                except Exception:                                      # noqa: BLE001
                    continue
                st = discover.stepper_info(page, strict=False)
                if st is None:
                    page.wait_for_timeout(2500)                          # a page that has just been opened may still be drawing its strip
                    st = discover.stepper_info(page, strict=False)
                if st and len(st) >= 4:
                    try:
                        label = page.evaluate("() => (document.querySelector('h1,h2') || {}).innerText || document.title")
                    except Exception:                                  # noqa: BLE001
                        label = ""
                    out.append({"path": path, "label": (label or path).strip()[:60], "stages": len(st), "fresh": not (st[0].get("done") or any(x.get("done") for x in st[1:2])),
                                "done": sum(1 for x in st if x.get("done")), "waiting": any(re.search(r"approv|needs|waiting for|review", x.get("state") or "", re.I) and not x.get("done") for x in st),
                                "states": [(x["name"], x.get("state") or "") for x in st]})
                if verify:
                    continue
                try:
                    links = page.evaluate(S.WF_LINKS_JS)
                except Exception:                                      # noqa: BLE001
                    links = []
                nxt = [l["h"].split("#")[0] for l in links if l["h"].split("#")[0] not in seen and l["h"].split("#")[0] not in queue]
                nxt.sort(key=lambda h: (0 if h.strip("/").split("/")[0] == first_seg else 1))
                queue += nxt[:12]
        finally:
            br.close()
    return out


def approval_policy(cid):
    """Auto-approve is OFF unless the tester turned it on, and it only ever works on a site marked as a TEST site. `active` is the only thing the runner trusts."""
    c = S.API.conn(cid) or {}
    marked = S._host(c.get("url", "")) in (c.get("safe_hosts") or [])
    return {"on": bool(c.get("auto_approve")), "test_site": marked, "active": bool(c.get("auto_approve")) and marked}


def _exec_workflow(cid, item, ctx, progress):
    e, d = S._entry(cid, item["entry"])
    if not e:
        return {"status": "skipped", "summary": "the workflow page is gone - explore again"}
    s = S.state(cid)
    ctx["entry"], noun = e, S.record_noun(e)
    target = None
    s["pending_resume"] = False
    resume = bool(s.pop("wf_resume", False))
    saved = s.get("workflow_target")
    if resume:
        made_by_atlas = [v["path"] for v in sorted(s.get("flow_urls", {}).values(), key=lambda v: -v["at"]) if v["writes"]] + [c["name"] for c in reversed(S.td_of(cid)["created"]) if c.get("kind") == "record" and str(c.get("name", "")).startswith("/")]
        cands = list(dict.fromkeys(([saved] if saved else []) + made_by_atlas))[:8]
        info = [x for x in (S.find_workflow_pages(cid, ctx, e, verify=cands) if cands else []) if x.get("done", 1) > 0]       # a record with nothing done yet has nothing to continue from
        # the record to continue is the one that moved on after an approval: not waiting at a gate, and furthest along; a record still waiting for its approval comes last
        info.sort(key=lambda x: (x.get("waiting", False), -x.get("done", 0), cands.index(x["path"]) if x["path"] in cands else 99))
        if info:
            pick = info[0]
            target = pick["path"]
            where = ", ".join(f"{n}: {st}" for n, st in pick.get("states", [])[:7])
            S.say(cid, f"Continuing on {target}. " + ("It is still waiting for an approval, so I stop there and tell you. " if pick.get("waiting") else "") + f"Its stages: {where}. I add no files and take over from the stage it has reached.", "text")
            s["workflow_target"] = target
            S.save(cid)
        if not target:
            return {"status": "skipped", "summary": f"nothing to continue: I found no {noun} made by Atlas that is part-way. Run the workflow first (“run the workflow”)."}
        saved = None
    if saved:
        chk = S.find_workflow_pages(cid, ctx, e, verify=saved)
        if chk and chk[0].get("fresh", True):
            target = saved
            S.say(cid, f"I use the test page you chose before: {saved} (it still shows the workflow).", "text")
        elif chk:
            S.say(cid, f"The page you chose before ({saved}) was already used: its first stage has its files. Atlas never replaces files, so I need a new, empty test {noun}.", "text")
        else:
            S.say(cid, f"The page you chose before ({saved}) no longer shows the workflow. I look on the real site again.", "text")
        if not target:
            s["workflow_target"] = None
            S.save(cid)
    if not target:
        recent = [v["path"] for v in sorted(s.get("flow_urls", {}).values(), key=lambda v: -v["at"]) if v["writes"]][:5]       # only pages Atlas made itself: the workflow adds files and presses Continue, so never an existing record
        if recent:
            S.op_detail(cid, "Checking the pages the earlier scenarios ended on")
            ok = [x for x in S.find_workflow_pages(cid, ctx, e, verify=recent) if x.get("fresh", True)]
            if ok:
                target = ok[0]["path"]
                S.say(cid, f"I use the page the earlier scenario ended on: {target} ({ok[0]['label']}), which shows the workflow.", "text")
                s["workflow_target"] = target
                S.save(cid)
    if not target:
        S.op_detail(cid, f"Creating a test {noun} of my own (I never pick an existing {noun}, and I never ask for an address)")
        made = S.create_test_record(cid, ctx, progress)
        if made:
            target = made
            s["workflow_target"] = made
            S.save(cid)
            S.audit(cid, "workflow_target_created", made, "atlas")
    if not target:
        return {"status": "blocked", "summary": "could not be tested: Atlas could not make a test record to run the workflow on (the reason is in the chat). Press “Run this again” to try again."}
    given = {"target": {"value": target}, **({"resume": {"value": "yes"}} if resume else {})}
    if not resume:
        slots = [i for i in agents.plan(e)["inputs"] if i["kind"] == "file"]
        if slots:
            mode = S.input_mode(cid, "the files for the first stage (" + (", ".join(i["label"] for i in slots[:3])) + ")")
            if mode == "skip":
                return {"status": "skipped", "summary": "skipped: you chose to skip the tests that need inputs"}
            if mode == "own":
                S.say(cid, f"The first stage needs {len(slots)} different file{'s' if len(slots) != 1 else ''}: " + "; ".join(f"{sl['label']} ({', '.join(S.accepted_types(sl.get('accept'), sl.get('format') or '')) or 'any type'})" for sl in slots) + ". I ask for them one by one.", "text")
                chosen = {}
                k = 0
                while k < len(slots):
                    sl = slots[k]
                    paths = S.ask_file(cid, sl["label"], sl.get("format") or "", sl.get("accept") or "", sl.get("multiple"), (k + 1, len(slots)), can_back=k > 0)
                    if paths == S.BACK:
                        k = max(k - 1, 0)
                        continue
                    if not paths:
                        return {"status": "skipped", "summary": f"skipped: no file was given for “{sl['label']}”"}
                    chosen[sl["name"]] = paths
                    k += 1
                while True:                                            # nothing has been sent to the product yet: look it over, change anything, or cancel
                    desc = [f"{sl['label']}: " + ", ".join(S.Path(x).name for x in chosen[sl["name"]]) for sl in slots]
                    opts = ["Go ahead: run the workflow with these files"] + [f"Change “{sl['label']}”" for sl in slots] + ["Cancel: upload nothing"]
                    pick = S.choose(cid, "Here is what I will give the first stage. Nothing has been uploaded yet.", opts, lines=["Here is what I will give the first stage. Nothing has been uploaded yet."] + desc + [""],
                                  title="Check the files before I use them", wait_text="Waiting for you: confirm the files, change one, or cancel")
                    if pick == 0:
                        break
                    if pick is None or pick == len(opts) - 1:
                        return {"status": "skipped", "summary": "cancelled by you before anything was uploaded"}
                    sl = slots[pick - 1]
                    again = S.ask_file(cid, sl["label"], sl.get("format") or "", sl.get("accept") or "", sl.get("multiple"), (pick, len(slots)))
                    if again and again != S.BACK:
                        chosen[sl["name"]] = again
                up = S.API.cdir(cid) / "uploads"
                up.mkdir(exist_ok=True)
                for sl in slots:
                    names = []
                    for path in chosen[sl["name"]]:
                        nm = re.sub(r"[^A-Za-z0-9._-]", "_", S.Path(path).name)
                        if not (up / nm).exists():
                            shutil.copy(path, up / nm)                  # a file reused from an earlier upload
                        names.append(nm)
                    given[sl["name"]] = {"files": names}
            else:
                for sl in slots:
                    given[sl["name"]] = {"mode": "auto"}
                S.say(cid, "Atlas makes small sample files for the first stage. If the product says a file was not read, give real files next time (choose “I will provide them”).", "text")
    ins = S.API.resolve_inputs(ctx["c"], agents.plan(e)["inputs"], given)
    def _ask(question, options):
        """Let the page's own decision (for example 'Use it anyway') go to the tester. Nobody there (unattended): no button is pressed."""
        return S.choose(cid, question, options, wait_text="Waiting for you: the product did not count what was given. Choose what Atlas should do")
    progress.ask = _ask
    S.op_detail(cid, f"Running the staged workflow on {target}: " + ("continuing from the stage it has reached (no files added)" if resume else "adding sample files, then pressing Continue stage by stage") + " (the live picture shows it)")
    bt = agentrun.run_batch(ctx["c"]["url"], ctx["email"], ctx["pw"], e, ins, [], S.WORKFLOW_WAIT_S, S.API.usage_paths(d), True, progress, cid)
    gates = 0
    while S.approval_policy(cid)["active"] and any("human gate" in n.lower() for n in bt.get("notes", [])) and gates < S.MAX_AUTO_GATES:
        ok, note = agentrun.approve_waiting_gate(ctx["c"]["url"], ctx["email"], ctx["pw"], target, True, progress)
        S.audit(cid, "auto_approve" if ok else "auto_approve_failed", f"{target}: {note}", "policy")
        if not ok:
            S.say(cid, "Auto-approve is on, but I could not approve the gate: " + note + " Decide it yourself, then press “I approved it: continue from where it is”.")
            break
        gates += 1
        S.say(cid, f"Auto-approve is on for this test site, so Atlas approved gate {gates}: {note}", "text")
        ins2 = S.API.resolve_inputs(ctx["c"], agents.plan(e)["inputs"], {"target": {"value": target}, "resume": {"value": "yes"}})
        nxt = agentrun.run_batch(ctx["c"]["url"], ctx["email"], ctx["pw"], e, ins2, [], S.WORKFLOW_WAIT_S, S.API.usage_paths(d), True, progress, cid)
        done_notes = [n.replace("human gate", "gate (approved automatically)").replace("Atlas never approves", "approved by the auto-approve policy") for n in bt.get("notes", [])]
        nxt["runs"] = [r for r in bt.get("runs", [])] + [r for r in nxt.get("runs", []) if not str(r.get("label", "")).lower().startswith("where it stands")]
        nxt["notes"] = done_notes + nxt.get("notes", [])
        bt = nxt
    res = S._batch_result(bt, ctx["c"])
    try:
        val = aieval.workflow_validation(bt, [x["name"] for x in e.get("stages", [])])
        S.ai_save_run(cid, aieval.new_run("workflow", S.env_view(cid)["active"], sorted({m for r in bt.get("runs", []) for m in r.get("models", [])}), [], {"validation": val}))
        res["validation"] = val
        bad = [v["check"] for v in val if v["status"] == "fail"]
        res["summary"] += f" · workflow checks: {sum(v['status'] == 'pass' for v in val)} of {len(val)} passed" + (f" (failed: {', '.join(bad)})" if bad else "")
        if any("human gate" in n.lower() for n in bt.get("notes", [])) and res["status"] == "passed":
            res["status"] = "waiting"                                  # not finished and not passed: it is waiting for a person
            s["pending_resume"] = True                                 # the continue button stays usable (chat chips and the card) until it is pressed
            res["summary"] = f"NOT FINISHED: stopped at a human decision after {len(bt.get('runs', []))} of {len(e.get('stages') or []) or '?'} stages. It is waiting for you. " + res["summary"]
        if any("human gate" in n.lower() for n in bt.get("notes", [])):
            link = ctx["c"]["url"].rstrip("/") + target
            S.say(cid, "The workflow stopped at a human decision (approval or sign-off). Atlas never approves. Decide it yourself in the product, then I carry on from there.", "card", title="Waiting for a human decision",
                lines=[n for n in bt.get("notes", []) if "gate" in n.lower()][:2] + [f"Page: {link}", "How to approve:",
                       "1. Press “Open the page” below (it opens the product in a new tab; sign in if it asks).",
                       "2. In the stage strip at the top, the stage that waits shows “Awaiting approval”. Scroll down to the gate section named above.",
                       "3. Check what it shows and press the approve button there. This is your decision; Atlas never presses it.",
                       "4. Come back here and press “I approved it: continue from where it is”."],
                buttons=[S.btn("Open the page", "open_url", "pri", url=link), S.btn("I approved it: continue from where it is", "wf_resume")])
        done_n, total_n = len(bt.get("runs", [])), len(e.get("stages") or [])
        if res["status"] != "passed" and not any("human gate" in n.lower() for n in bt.get("notes", [])) and (not total_n or done_n < total_n):
            s["wf_stall"] = {"summary": res["summary"][:300], "done": done_n, "total": total_n, "notes": [str(n)[:200] for n in bt.get("notes", [])[:3]], "page": target}
            S.say(cid, "The workflow stopped before the last stage and nothing is waiting for an approval. I did not understand what this stage needs, so I will not guess.", "card", title="I am not sure what the next stage needs",
                lines=[f"Stages finished: {done_n}" + (f" of {total_n}" if total_n else ""), *[n for n in bt.get("notes", [])[:3]],
                       "Look at the page in the product. If the stage needs something from you (a file, a value, a choice), do it there and press “continue”. If the product itself is stuck or wrong, report it as an issue."],
                buttons=[S.btn("I did it myself: continue from where it is", "wf_resume", "pri"), S.btn("Report it as an issue", "wf_issue")])
    except Exception as exc:                                              # noqa: BLE001
        S.log_problem(cid, "telling where the workflow stopped", exc)
        pass
    return res
