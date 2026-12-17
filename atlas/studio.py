"""Atlas Studio: one chat that creates a project, reads its documents, builds a full test suite and runs it one item at a time.

The chat is a small state machine (so it never gets lost); the AI (brain.py) is used for the thinking parts only:
reading the documents into scenarios, diagnosing a failed step in plain words and answering questions.
The server hands in the things it owns through `API` (see server.py).
"""
import queue
import re
import shutil
import threading
import time
import uuid

import agentrun
import agents
import atlas as atlas_mod
import brain
import docs as docs_mod
import explain
import flowrun
import testgen
from core import DATA, load_json, redact, save_json, slug

API = None            # set by the server: conn, creds, cdir, start_job, do_discover, usage_paths, resolve_inputs, save_conn, drop_conn
ST, CMDS, LOCK = {}, {}, threading.RLock()
FLOWS_MAX, PROMPTS_MAX = 12, 4
YES = re.compile(r"^(continue|go on|proceed|next|ok|okay|yes|haan|ha|aage|aage badho|chalo|theek hai|start|resume)\b", re.I)
NO = re.compile(r"^(stop|ruko|band|cancel|no|nahi|abort)\b", re.I)
VERDICT = {"product_bug": "Looks like a product bug", "test_problem": "Looks like a problem in the test", "data_missing": "Looks like data is missing on the site", "unclear": "Not sure"}


# ------------------------------------------------------------------ state
def _file(cid):
    return API.cdir(cid) / "studio.json"


def state(cid):
    with LOCK:
        if cid not in ST:
            s = load_json(_file(cid), None) or {"msgs": [], "suite": [], "brief": None, "run": {"state": "idle"}, "approved_agents": False}
            if s["run"].get("state") in ("running", "paused"):
                s["run"]["state"] = "stopped"                         # the server was restarted in the middle of a run
            ST[cid] = s
        return ST[cid]


def save(cid):
    with LOCK:
        save_json(_file(cid), ST[cid])


def say(cid, text="", kind="text", who="atlas", **data):
    s = state(cid)
    with LOCK:
        m = {"n": len(s["msgs"]), "who": who, "kind": kind, "text": text, "ts": int(time.time()), **data}
        s["msgs"].append(m)
        save(cid)
    return m


def btn(label, action, style="", **extra):
    return {"label": label, "action": action, "style": style, **extra}


def docs_of(cid):
    return load_json(API.cdir(cid) / "docs.json", [])


# ------------------------------------------------------------------ project creation
def new_project():
    cid = "draft-" + uuid.uuid4().hex[:6]
    API.save_conn({"id": cid, "name": "New project", "url": "", "email": "", "cred_prefix": "", "max_pages": 30, "draft": True})
    say(cid, "Hi! I build and run a complete test suite for a website. Tell me about the site first.", "form", name="create",
        fields=[{"name": "name", "label": "Project name", "placeholder": "ELV Tender AI"},
                {"name": "url", "label": "Website address", "placeholder": "https://tender.example.com"},
                {"name": "email", "label": "Login email (for the tests)", "placeholder": "tester@company.com"},
                {"name": "password", "label": "Login password", "type": "password", "note": "kept in memory only, never saved"}],
        submit="Create project")
    return cid


def create_project(cid, v):
    name, url = (v.get("name") or "").strip(), (v.get("url") or "").strip()
    if not name or not url.startswith(("http://", "https://")):
        say(cid, "I need a project name and the full address starting with https://", "text")
        return {"id": cid}
    new_id = slug(name) or cid
    if new_id != cid and API.conn(new_id):
        new_id = f"{new_id}-{uuid.uuid4().hex[:3]}"
    with LOCK:
        if new_id != cid:
            old, new = API.cdir(cid), DATA / new_id
            if new.exists():
                shutil.rmtree(new)
            shutil.move(str(old), str(new))
            API.drop_conn(cid)
            ST[new_id] = ST.pop(cid)
    c = {"id": new_id, "name": name, "url": url.rstrip("/"), "email": (v.get("email") or "").strip(), "cred_prefix": "", "max_pages": 30}
    API.save_conn(c, v.get("password") or "")
    s = state(new_id)
    s["msgs"] = [m for m in s["msgs"] if m["kind"] != "form"]
    say(new_id, f"{name}: {url}", "text", who="user")
    say(new_id, "Project created. Now give me whatever describes the site: the user guide, the technical document, API notes, test notes. "
                "I read them and write the tests from what they promise. You can add several files.", "upload",
        buttons=[btn("No documents, just explore the site", "no_docs")])
    return {"id": new_id}


def add_docs(cid, names):
    got, up = [], API.cdir(cid) / "uploads"
    have = docs_of(cid)
    for n in names:
        p = up / re.sub(r"[^A-Za-z0-9._-]", "_", n)
        try:
            text = docs_mod.read_doc(p)
        except Exception as exc:                                       # noqa: BLE001
            say(cid, f"I could not read {n}: {redact(str(exc), 120)}")
            continue
        have = [d for d in have if d["name"] != n] + [{"name": n, "text": text}]
        got.append((n, len(text)))
    save_json(API.cdir(cid) / "docs.json", have)
    if got:
        say(cid, "Read " + ", ".join(f"{n} ({max(1, c // 1000)}k characters)" for n, c in got) + ". Add more, or I can build the suite now.", "text",
            buttons=[btn("Build my test suite", "build", "pri")])


# ------------------------------------------------------------------ building the suite
BRIEF_SYSTEM = ("You are a senior QA lead. You turn product documents into a precise, READ-ONLY browser test plan. "
                "You never invent screens: you only use addresses and visible labels that appear in the SITE MAP.")


def _brief_prompt(c, d, tabs, docs, agent_entries):
    screens = "\n".join(f"- {s['name']}  {s['path']}" for s in d.get("screens", [])[:60])
    feats = "\n".join(f"- {t['name']}: " + ", ".join(f['name'] for f in t['features'][:8]) for t in tabs[:30])
    found = "\n".join(f"- {e['kind']}: {e['label']} (page {e['path']})" for e in agent_entries[:15])
    return f"""Product: {c['name']} ({c['url']}).

SITE MAP (pages the tester can open, found by exploring the logged-in site):
{screens}

API FEATURES SEEN BY TAB:
{feats}

AGENT ENTRY POINTS FOUND:
{found or '(none)'}

DOCUMENTS:
{docs_mod.pack(docs) or '(no documents were given: base everything on the site map)'}

Write the test plan as JSON:
{{"summary": "2-3 plain sentences: what this product does and who uses it",
 "scenarios": [   // at most {FLOWS_MAX}; the most important user journeys the documents promise
   {{"id": "S1", "title": "short plain title", "promise": "the sentence or feature in the documents this checks (short)",
     "steps": [ {{"do":"goto","value":"/path from the SITE MAP"}}, {{"do":"click","target":"visible label"}}, {{"do":"expect_text","value":"text a user would see"}} ]}} ],
 "agent_prompts": [ {{"text": "a realistic question a real user would ask the product's chat agent, taken from the documents", "expect": "what a good answer contains"}} ]   // at most {PROMPTS_MAX}
}}
Rules: steps use only do = goto, click, fill, press, expect_text, expect_no_text, expect_url, expect_visible, wait. 3 to 9 steps per scenario. Start with goto.
READ-ONLY: never click delete, remove, pay, send, approve, sign off, submit, publish, create, upload, invite or save. Only look, open, search and filter.
Every scenario must end with at least one expect_* step that proves the promise. Use labels exactly as a user sees them."""


def build_suite(cid, progress):
    c = API.conn(cid)
    email, pw = API.creds(c)
    if not email or not pw:
        raise RuntimeError("the login (email and password) is missing - the password is only kept until the server restarts, so create the project again")
    say(cid, "Starting. First I explore the site like a user would (read-only) so I know every page and API.", "text")
    progress("Exploring the site")
    API.do_discover(c, False, True)(progress)
    d = load_json(API.cdir(cid) / "discovery.json", None)
    tabs = atlas_mod.build(d["endpoints"], d["screens"], load_json(API.cdir(cid) / "overrides.json", {}))
    entries = agents.detect(d["screens"], d["endpoints"])
    say(cid, f"Explored: {len(d['screens'])} pages, {len(d['endpoints'])} API calls, {len(entries)} places an agent can be started.", "text")
    brief, docs = None, docs_of(cid)
    if brain.available():
        progress("Reading the documents and writing the scenarios")
        say(cid, "Now I read the documents and write step-by-step scenarios from what they promise. This takes a minute.", "text")
        try:
            brief = brain.ask_json(_brief_prompt(c, d, tabs, docs, entries), BRIEF_SYSTEM)
        except Exception as exc:                                      # noqa: BLE001
            say(cid, f"The AI part failed ({redact(str(exc), 160)}), so I will build the suite from the site only.", "text")
    else:
        say(cid, "The AI part is not available on this computer, so I build the suite from the site only.", "text")
    suite = []
    cases = testgen.make_cases(tabs)
    for t in tabs:
        ids = [x["id"] for x in cases if x["tab"] == t["name"]]
        if ids:
            suite.append({"id": f"API-{slug(t['name'])}", "type": "api", "title": f"API checks: {t['name']}", "cases": ids, "n": len(ids)})
    for sc in (brief or {}).get("scenarios", [])[:FLOWS_MAX]:
        steps = [x for x in sc.get("steps", []) if isinstance(x, dict) and x.get("do")]
        if steps:
            suite.append({"id": sc.get("id") or f"S{len(suite)}", "type": "flow", "title": sc.get("title") or "Scenario", "promise": sc.get("promise", ""), "steps": steps})
    chat = next((e for e in entries if e["kind"] == "chat"), None)
    if chat:
        pl = agents.plan(chat)
        mine = [{"key": f"doc{i}", "label": "From the documents", "text": p["text"], "expect": p.get("expect", "")}
                for i, p in enumerate((brief or {}).get("agent_prompts", [])[:PROMPTS_MAX])]
        base = [{"key": v["key"], "label": v["label"], "text": v["text"], "expect": v.get("expect", "")} for v in pl["variants"] if v.get("on")]
        prompts = (mine + base)[:8]
        suite.append({"id": "AGENT-chat", "type": "agent", "title": f"Agent chat: {chat['label']} ({len(prompts)} prompts)", "entry": chat["id"], "prompts": prompts})
    wf = next((e for e in entries if e["kind"] == "workflow"), None)
    if wf:
        suite.append({"id": "AGENT-workflow", "type": "workflow", "title": f"Workflow: {wf['label'][:70]}", "entry": wf["id"]})
    s = state(cid)
    s["suite"], s["brief"] = suite, brief
    save(cid)
    n = {k: sum(1 for i in suite if i["type"] == k) for k in ("api", "flow", "agent", "workflow")}
    checks = sum(i.get("n", 0) for i in suite if i["type"] == "api")
    say(cid, "Your suite is ready.", "card", title="Test suite",
        lines=([brief["summary"]] if brief and brief.get("summary") else [])
        + [f"{n['api']} API groups ({checks} checks), {n['flow']} step-by-step scenarios from the documents, {n['agent']} agent chat test, {n['workflow']} staged workflow"]
        + [f"{i + 1}. {x['title']}" for i, x in enumerate(suite)][:30],
        buttons=[btn("Run it, one by one", "run", "pri"), btn("Rebuild", "build")])
    return {"items": len(suite)}


# ------------------------------------------------------------------ running the suite
def _wait(cid, hours=6):
    q = CMDS.setdefault(cid, queue.Queue())
    try:
        return q.get(timeout=hours * 3600)
    except queue.Empty:
        return {"cmd": "stop"}


def _issue(cid, item, title, lines, buttons=None):
    say(cid, title, "issue", item=item["id"], lines=lines,
        buttons=buttons or [btn("Continue", "continue", "pri"), btn("Run this again", "retry"), btn("Skip it", "skip"), btn("Stop the run", "stop", "bad")])


def _diagnose(cid, item, res):
    """Plain-words reading of a failed scenario. None when the AI is not available."""
    f = next((x for x in res["steps"] if x["status"] == "failed"), None)
    if not f or not brain.available():
        return None
    try:
        return brain.ask_json(
            "A browser test failed. Decide if it is a PRODUCT bug or a TEST problem (the test used a wrong label or address).\n"
            f"Scenario: {item['title']}. It checks this promise from the documents: {item.get('promise') or '-'}\n"
            f"Steps so far: {[(x['do'], x.get('target') or x.get('value'), x['status']) for x in res['steps']]}\n"
            f"Failed step: {f['do']} {f.get('target') or f.get('value')} -> {f['detail']}\n"
            f"The page offered: {f.get('hint')}\n"
            'Return {"verdict":"product_bug|test_problem|data_missing|unclear","plain":"2 short sentences a non-technical tester understands",'
            '"for_developer":"1 sentence naming the screen or feature to check"}',
            "You are a precise QA engineer. Be honest when it is unclear.", timeout=120)
    except Exception:                                                  # noqa: BLE001
        return None


def _exec_api(cid, item, ctx, progress):
    c, d, email, pw = ctx["c"], ctx["d"], ctx["email"], ctx["pw"]
    tabs = atlas_mod.build(d["endpoints"], d["screens"], load_json(API.cdir(cid) / "overrides.json", {}))
    cases = [x for x in testgen.make_cases(tabs) if x["id"] in set(item["cases"])]
    shapes = {e["key"]: e["shape"] for t in tabs for f in t["features"] for e in f["endpoints"] if e.get("shape")}
    res = testgen.run_cases(c["url"], d["login"], email, pw, cases, shapes, progress)
    bad = [r for r in res if r["status"] == "failed"]
    n_ok, n_skip = sum(r["status"] == "passed" for r in res), sum(r["status"] == "skipped" for r in res)
    out = {"status": "failed" if bad else "passed", "summary": f"{n_ok} passed, {len(bad)} failed, {n_skip} skipped"}
    if bad:
        out["cards"] = [explain.explain(r, base=c["url"]) for r in bad[:3]]
        out["more"] = max(0, len(bad) - 3)
    return out


def _exec_flow(cid, item, ctx, progress):
    r = flowrun.run_flow(ctx["page"], ctx["c"]["url"], item["steps"], progress, progress.shot)
    done = sum(1 for x in r["steps"] if x["status"] == "passed")
    skipped = sum(1 for x in r["steps"] if x["status"] == "skipped")
    out = {"status": "passed" if r["ok"] else "failed", "steps": r["steps"], "api_errors": r["api_errors"],
           "summary": f"{done}/{len(item['steps'])} steps ok" + (f", {skipped} skipped (read-only)" if skipped else "")}
    if not r["ok"]:
        out["diagnosis"] = _diagnose(cid, item, r)
    return out


def _entry(cid, eid):
    d = load_json(API.cdir(cid) / "discovery.json", None)
    return next((x for x in agents.detect(d["screens"], d["endpoints"]) if x["id"] == eid), None), d


def _ok_agents(cid):
    s = state(cid)
    if s.get("approved_agents"):
        return True
    say(cid, "Next are the agent tests. They send REAL input to the site's agent. That can cost money there and create records. Shall I go ahead?", "card",
        title="Approval needed",
        lines=["Chat agent: a few prompts (from the documents, vague, off-topic, injection)", "Staged workflow: only on a test page you give me; I never approve or sign off"],
        buttons=[btn("Yes, run the agent tests", "approve", "pri"), btn("Skip the agent tests", "skip_agents")])
    cmd = _wait(cid)
    if cmd.get("cmd") == "approve":
        s["approved_agents"] = True
        save(cid)
        return True
    return False


def _batch_result(bt, c):
    cards = [explain.explain(f, base=c["url"]) for r in bt["runs"] for f in r["findings"]]
    t = bt["totals"]
    return {"status": "failed" if cards else "passed", "batch": bt["id"], "cards": cards[:3], "more": max(0, len(cards) - 3),
            "summary": f"{t['runs']} runs, {t['seconds']}s, {t['calls']} API calls, {t['tokens']['total']} tokens" + (" - " + bt["notes"][0] if bt.get("notes") else "")}


def _exec_agent(cid, item, ctx, progress):
    e, d = _entry(cid, item["entry"])
    if not e:
        return {"status": "skipped", "summary": "this entry point is gone - explore again"}
    bt = agentrun.run_batch(ctx["c"]["url"], ctx["email"], ctx["pw"], e, [dict(i) for i in agents.plan(e)["inputs"]], item["prompts"], 90, API.usage_paths(d), True, progress, cid)
    return _batch_result(bt, ctx["c"])


def _exec_workflow(cid, item, ctx, progress):
    e, d = _entry(cid, item["entry"])
    if not e:
        return {"status": "skipped", "summary": "the workflow page is gone - explore again"}
    say(cid, "Give me the address of a TEST page for this workflow (for example /tenders/123). It must be empty and made only for testing. "
             "I add sample files and run its stages. I never approve or sign off.", "form", name="target",
        fields=[{"name": "target", "label": "Test page address", "placeholder": "/tenders/123"}], submit="Run the workflow", buttons=[btn("Skip it", "skip")])
    cmd = _wait(cid)
    if cmd.get("cmd") != "target":
        return {"status": "skipped", "summary": "skipped by you"}
    ins = API.resolve_inputs(ctx["c"], agents.plan(e)["inputs"], {"target": {"value": cmd["value"]}})
    bt = agentrun.run_batch(ctx["c"]["url"], ctx["email"], ctx["pw"], e, ins, [], 90, API.usage_paths(d), True, progress, cid)
    return _batch_result(bt, ctx["c"])


EXEC = {"api": _exec_api, "flow": _exec_flow, "agent": _exec_agent, "workflow": _exec_workflow}


def _card_lines(res):
    out = []
    for x in res.get("cards", []):
        out += [x["tester"], f"Send to: {x['owner']}  |  {str(x['developer'].get('detail', ''))[:160]}"]
    if res.get("more"):
        out.append(f"... and {res['more']} more (see the report)")
    return out


def _flow_issue(cid, item, res):
    f = next((x for x in res["steps"] if x["status"] == "failed"), None)
    lines = []
    if f:
        lines.append(f"Step {f['n']}: {f['do']} {f.get('target') or f.get('value') or ''} -> {f['detail']}")
        if f.get("hint"):
            lines.append("The page showed: " + (", ".join(f["hint"]["buttons"][:8]) or "no buttons"))
    for e in res.get("api_errors", []):
        lines.append(f"The site's own API answered {e['status']} on {e['method']} {e['path']} while this ran")
    dg = res.get("diagnosis")
    if dg:
        lines.insert(0, f"{VERDICT.get(dg.get('verdict'), 'Not sure')}: {dg.get('plain', '')}")
        if dg.get("for_developer"):
            lines.append("For the developer: " + dg["for_developer"])
    _issue(cid, item, f"Problem in: {item['title']}", lines)


def _run_item(cid, item, ctx, progress):
    """Run one item. Agent items need their own browser, so they run in a fresh thread (sync Playwright cannot nest)."""
    box = {}

    def work():
        try:
            box["res"] = EXEC[item["type"]](cid, item, ctx, progress)
        except Exception as exc:                                      # noqa: BLE001
            box["res"] = {"status": "failed", "summary": "the test itself broke", "cards": [], "error": redact(str(exc).split("\n")[0], 200)}
    if item["type"] in ("agent", "workflow"):
        t = threading.Thread(target=work, daemon=True)
        t.start()
        t.join()
    else:
        work()
    return box["res"]


def run_suite(cid, progress):
    from playwright.sync_api import sync_playwright
    from discover import ui_login
    c = API.conn(cid)
    email, pw = API.creds(c)
    s = state(cid)
    items = s["suite"]
    d = load_json(API.cdir(cid) / "discovery.json", None)
    rid = uuid.uuid4().hex[:8]
    run = {"id": rid, "state": "running", "idx": 0, "total": len(items), "started": int(time.time()), "results": []}
    s["run"] = run
    CMDS[cid] = queue.Queue()
    save(cid)
    say(cid, f"Running {len(items)} items one by one. I stop at the first problem and ask you.", "text")
    ctx = {"c": c, "d": d, "email": email, "pw": pw}
    stopped, agents_ok, idx = False, None, 0
    with sync_playwright() as pw_:
        br = pw_.chromium.launch(headless=True)
        page = br.new_context(viewport={"width": 1366, "height": 800}).new_page()
        if not ui_login(page, c["url"], email, pw):
            br.close()
            raise RuntimeError("could not sign in through the login form")
        ctx["page"] = page
        while idx < len(items) and not stopped:
            item = items[idx]
            run["idx"] = idx
            progress(f"{idx + 1}/{len(items)} · {item['title']}")
            if hasattr(progress, "emit"):
                progress.emit({"kind": "item", "n": idx + 1, "of": len(items), "title": item["title"]})
            say(cid, f"{idx + 1}/{len(items)}  {item['title']}", "step")
            if item["type"] in ("agent", "workflow"):
                if agents_ok is None:
                    agents_ok = _ok_agents(cid)
                if not agents_ok:
                    run["results"].append({"item": item["id"], "title": item["title"], "status": "skipped", "summary": "agent tests not approved"})
                    say(cid, "Skipped (agent tests were not approved).", "result", status="skipped")
                    idx += 1
                    continue
            res = _run_item(cid, item, ctx, progress)
            if item["type"] == "flow" and res["status"] == "failed" and (res.get("diagnosis") or {}).get("verdict") == "test_problem" and not res.get("api_errors"):
                res["status"] = "test_problem"                        # the test is wrong, not the product: note it and keep going
                res["summary"] = "test problem (not a product bug): " + (res["diagnosis"].get("plain") or "")[:200]
            keep = {k: v for k, v in res.items() if k in ("status", "summary", "batch", "steps", "api_errors", "diagnosis", "error")}
            run["results"] = [r for r in run["results"] if r["item"] != item["id"]] + [{"item": item["id"], "title": item["title"], "type": item["type"], **keep}]
            if res["status"] == "failed":
                run["state"] = "paused"
                save(cid)
                if item["type"] == "flow":
                    _flow_issue(cid, item, res)
                else:
                    extra = [btn("Open the full report", "open_report", batch=res["batch"])] if res.get("batch") else []
                    _issue(cid, item, f"Problem in: {item['title']}", _card_lines(res) or [res.get("error") or res["summary"]],
                           [btn("Continue", "continue", "pri"), btn("Run this again", "retry"), btn("Skip it", "skip")] + extra + [btn("Stop the run", "stop", "bad")])
                while True:
                    k = _wait(cid).get("cmd")
                    if k in ("continue", "skip"):
                        run["state"] = "running"
                        idx += 1
                        break
                    if k == "retry":
                        run["state"] = "running"
                        break
                    if k == "stop":
                        stopped = True
                        break
                continue
            say(cid, res["summary"], "result", status=res["status"])
            run["state"] = "running"
            save(cid)
            idx += 1
        br.close()
    ok = sum(1 for r in run["results"] if r["status"] == "passed")
    bad = sum(1 for r in run["results"] if r["status"] == "failed")
    run["state"], run["ended"] = ("stopped" if stopped else "done"), int(time.time())
    (API.cdir(cid) / "studio_runs").mkdir(exist_ok=True)
    save_json(API.cdir(cid) / "studio_runs" / f"{rid}.json", run)
    ai = f"AI use in this session: {brain.USAGE['calls']} calls" if brain.USAGE["calls"] else "No AI calls used."
    say(cid, "Run stopped." if stopped else "Run finished.", "card", title="Result",
        lines=[f"{ok} items passed, {bad} had problems, {len(run['results']) - ok - bad} skipped", ai],
        buttons=[btn("See the reports", "open_runs"), btn("Run again", "run")])
    save(cid)
    return {"ok": ok, "failed": bad}


# ------------------------------------------------------------------ chat events
def _answer(cid, text):
    """A free question: answered by the AI with what Atlas knows about this project."""
    if not brain.available():
        return say(cid, "I can build and run the suite. For free questions the AI part must be available on this computer.")
    s, c = state(cid), API.conn(cid)
    recent = [f"{r['title']}: {r['status']} - {r.get('summary', '')}" for r in s["run"].get("results", [])][-8:]
    ctx = (f"Project {c['name']} ({c['url']}). Suite items: {[i['title'] for i in s['suite']][:20]}. Latest results: {recent}. "
           f"Brief: {(s.get('brief') or {}).get('summary', '-')}")
    try:
        a = brain.ask(f"{ctx}\n\nThe tester asks: {text}\nAnswer in the same language as the question (Hinglish is fine), short and concrete. "
                      "If they ask you to do something (build, run, continue, stop), tell them to press the button.",
                      "You are Atlas, a friendly QA assistant inside a testing tool.")
    except Exception as exc:                                       # noqa: BLE001
        a = f"I could not ask the AI: {redact(str(exc), 120)}"
    say(cid, a)


ACTION_TEXT = {"continue": "Continue", "retry": "Run this again", "skip": "Skip it", "stop": "Stop the run",
               "approve": "Yes, run the agent tests", "skip_agents": "Skip the agent tests"}


def handle(cid, ev):
    s = state(cid)
    t = ev.get("type")
    live = cid in CMDS and s["run"].get("state") in ("running", "paused")
    if t == "form":
        if ev.get("name") == "create":
            return create_project(cid, ev.get("values") or {})
        if ev.get("name") == "target" and live:
            v = (ev.get("values") or {}).get("target", "").strip()
            say(cid, v, "text", who="user")
            CMDS[cid].put({"cmd": "target", "value": v})
        return {"id": cid}
    if t == "docs":
        add_docs(cid, ev.get("files") or [])
        return {"id": cid}
    if t == "action":
        a = ev.get("action")
        if a == "no_docs":
            say(cid, "No documents. I will explore the site and build the suite from what I see.", "text", who="user")
            say(cid, "Ready when you are.", "text", buttons=[btn("Build my test suite", "build", "pri")])
        elif a == "build":
            say(cid, "Build my test suite", "text", who="user")
            _, err = API.start_job(cid, "studio", lambda p: build_suite(cid, p))
            if err:
                say(cid, err)
        elif a == "run":
            if not s["suite"]:
                say(cid, "There is no suite yet. Press Build first.", "text", buttons=[btn("Build my test suite", "build", "pri")])
            else:
                say(cid, "Run it, one by one", "text", who="user")
                _, err = API.start_job(cid, "studio", lambda p: run_suite(cid, p))
                if err:
                    say(cid, err)
        elif a in ACTION_TEXT and live:
            say(cid, ACTION_TEXT[a], "text", who="user")
            CMDS[cid].put({"cmd": "skip" if a == "skip_agents" else a})
        return {"id": cid}
    if t == "text":
        text = (ev.get("text") or "").strip()
        if not text:
            return {"id": cid}
        say(cid, text, "text", who="user")
        if s["run"].get("state") == "paused" and cid in CMDS and YES.match(text):
            CMDS[cid].put({"cmd": "continue"})
        elif s["run"].get("state") == "paused" and cid in CMDS and NO.match(text):
            CMDS[cid].put({"cmd": "stop"})
        elif not live and YES.match(text) and s["suite"]:
            return handle(cid, {"type": "action", "action": "run"})
        else:
            threading.Thread(target=_answer, args=(cid, text), daemon=True).start()
    return {"id": cid}


def view(cid, since=0):
    s = state(cid)
    return {"msgs": s["msgs"][since:], "total": len(s["msgs"]), "run": {k: s["run"].get(k) for k in ("state", "idx", "total")}, "suite": len(s["suite"]),
            "ai": {"available": brain.available(), **brain.USAGE}}
