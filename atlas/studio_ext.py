"""Playbooks, roles and bug confirmation, joined to the Studio chat.

studio.py calls install(studio) once. Everything here reaches the chat, the vault, the approval policy and the bug list through `S` (the studio module),
so there is one place for each of those. The logic without a chat lives in playbooks.py and rbac.py.
"""
import concurrent.futures
import json
import os
import re
import time
import urllib.parse

import brain
import discover
import flowtrace
import playbooks as pb_mod
import rbac
import vault
from core import NO_LOGIN, Http, load_json, redact, save_json, slug

S = None
BUDGET = float(os.environ.get("ATLAS_MAX_PLAYBOOK_USD", "10"))               # one playbook run is cancelled above this
MAX_MIN = float(os.environ.get("ATLAS_MAX_PLAYBOOK_MINUTES", "90"))
POLL_S = float(os.environ.get("ATLAS_PLAYBOOK_POLL", "10"))
TYPES = ("pbdef", "pbstart", "playbook", "rbac", "rbacrole")
LABELS = {"pbdef": "Playbook definitions", "pbstart": "Playbook start (wrong input)", "playbook": "Playbook run", "rbac": "Roles", "rbacrole": "Custom role"}
REPEATABLE = ("api", "apidoc", "flow", "pbdef", "rbac")                      # free and read-only: a failure is tried again before it is called a bug
SECRET_NO = pb_mod.WITHHELD + ". Skip the part that needs it, say clearly that it was NOT done, and continue. (Answered by the automated QA test.)"


def install(studio):
    global S
    S = studio
    S.EXEC.update({"pbdef": _exec_pbdef, "pbstart": _exec_pbstart, "playbook": _exec_playbook, "rbac": _exec_rbac, "rbacrole": _exec_rbacrole})


# ------------------------------------------------------------------ a failure must happen twice before it is a bug
def _signs(item, res):
    if item["type"] == "flow":
        out = {("api", e["method"], e["path"], e["status"]) for e in res.get("api_errors", [])}
        f = next((x for x in res.get("steps", []) if x["status"] == "failed"), None)
        return out | ({("step", f["n"], f["do"])} if f else set())
    return {(c["key"], c["where"].get("endpoint", "")) for c in res.get("cards", [])}


def confirm(cid, item, ctx, progress, res):
    """Run a failed read-only test a second time. Only what fails the same way both times is kept; the rest is 'unstable', which is told but never filed as a bug."""
    if res.get("status") != "failed":
        return res
    if item["type"] not in REPEATABLE or item.get("writes"):
        for c in res.get("cards", []):
            c.setdefault("seen", "seen once; not repeated because the test creates data or costs money")
        return res
    if not _signs(item, res) or (S.CTL.get(cid) or {}).get("stop"):
        return res
    S.op_detail(cid, f"“{item['title']}” failed: trying it once more before I call it a problem")
    ctx["confirming"] = True
    try:
        again = S._run_item_once(cid, item, ctx, progress)
    finally:
        ctx.pop("confirming", None)
    if again.get("status") == "skipped":
        return res
    both = _signs(item, res) & _signs(item, again) if again.get("status") == "failed" else set()
    if not both:
        S.audit(cid, "failure_not_confirmed", f"{item.get('tc') or item['id']}: failed once, not the second time", "atlas")
        return {**res, "status": "unstable", "cards": [], "summary": "failed once, then did not fail the same way when repeated. Not reported as a bug. First time: " + str(res.get("summary", ""))[:200]}
    if item["type"] != "flow":
        res["cards"] = [c for c in res.get("cards", []) if (c["key"], c["where"].get("endpoint", "")) in both]
    for c in res.get("cards", []):
        c["seen"] = "reproduced 2 of 2 times"
    res["seen"] = "reproduced 2 of 2 times"
    return res


# ------------------------------------------------------------------ sessions
SIGN_OUT = re.compile(r"^\s*(log|sign) ?-?(out|off)\s*$", re.I)
SIGN_OUT_JS = """() => [...document.querySelectorAll('a,button,[role=button],[role=menuitem]')].some(e => /^\\s*(log|sign) ?-?(out|off)\\s*$/i.test(e.textContent || ''))"""
CHECK_EVERY = 60                                                           # seconds between two looks at the session while tests pass


def remember_signed_in(ctx):
    """Right after the login: where it landed, and whether a "Log out" is there. Later this tells a signed-out browser from a signed-in one."""
    page = ctx["page"]
    ctx["signed"] = {"home": page.url, "out": bool(page.evaluate(SIGN_OUT_JS)), "at": S.time.time()}


def signed_out(ctx):
    """True only when it is clear: the page that was open after the login now shows a login form, or its "Log out" is gone."""
    page, was = ctx["page"], ctx["signed"]
    discover.go(page, was["home"], wait_until="domcontentloaded")
    calm = 0
    for _ in range(14):                                                    # a page draws itself in steps, and some show the menu with "Log out" first and only then the login form: a form decides at once, a menu only when it stays alone
        page.wait_for_timeout(300)
        try:
            if discover.is_login_page(page) or page.locator('input[type="password"]:visible').count() >= 1:      # the page after the login has no password box; a sign-up page has two
                return True
            calm += 1 if not was["out"] or page.evaluate(SIGN_OUT_JS) else 0
        except Exception:                                                  # noqa: BLE001  the page is changing right now
            pass
        if calm >= 5:
            return False
    return was["out"]


def stay_signed_in(cid, ctx, progress, now=False):
    """Sessions end: short lifetimes, one login per account, a test that signs out. Look now and then (or `now`), and sign in again. True when the browser WAS signed out."""
    was = ctx.get("signed")
    if not was or ctx.get("email") == S.NO_LOGIN or not (now or S.time.time() - was["at"] > CHECK_EVERY):
        return False
    try:
        out = signed_out(ctx)
    except Exception:                                                      # noqa: BLE001  the site does not answer: the test itself will say so
        return False
    was["at"] = S.time.time()
    if not out:
        return False
    progress("The site signed the test user out: signing in again")
    S.audit(cid, "signed_in_again", "the session had ended", "atlas")
    ctx["page"].context.clear_cookies()
    if discover.ui_login(ctx["page"], ctx["c"]["url"], ctx["email"], ctx["pw"]):
        was["at"] = S.time.time()
    return True


def accounts(cid):
    """The other logins the tester saved: [{'role','email','pw'}]. The project's own login is not in the list."""
    folder, main = S.API.cdir(cid), (S.API.creds(S.API.conn(cid))[0] or "").lower()
    out = []
    for e in vault.listing(cid, folder):
        if e["kind"] == "login" and e["username"] and e["has_secret"] and e["username"].lower() != main and e["source"] != "login form":
            out.append({"role": e["label"], "email": e["username"], "pw": vault.secret_of(cid, folder, e["id"])})
    return out


def _code_for(cid, email):
    """The second login step of one account: its own authenticator key, never another person's."""
    def fn(label, attempt=0):
        key = vault.find_kind(cid, S.API.cdir(cid), "authenticator key", email)
        if key and key.get("username") and attempt == 0:
            try:
                return vault.totp(vault.secret_of(cid, S.API.cdir(cid), key["id"]))
            except Exception as exc:                                                  # noqa: BLE001
                S.log_problem(cid, "making the code from the saved authenticator key", exc)
                pass
        return None if S.unattended(cid) else S.need_secret(cid, f"{label or '6-digit code'} for {email}")
    return fn


def session(cid, ctx, email, pw, main=False):
    """A signed-in session, or None. The API login first; the browser when the site has a second step."""
    c, d = ctx["c"], ctx["d"]
    http = Http(c["url"])
    ok, _ = http.login(d.get("login"), email, pw)
    tg = rbac.targets(d["endpoints"])
    test = next((p for _, p in tg if rbac.ME.search(p.split("?")[0])), tg[0][1] if tg else "")
    if ok and (not test or http.call("GET", test)["status"] != 401):
        return http
    if main and ctx.get("api_headers"):
        http.headers.update(ctx["api_headers"])
        return http
    host, old = discover.host_of(c["url"]), None
    if not main:
        old = discover.MFA_BY_HOST.get(host)
        discover.MFA_BY_HOST[host] = _code_for(cid, email)
    try:
        h = discover.browser_session(c["url"], email, pw, True)
    except Exception:                                                          # noqa: BLE001
        h = None
    finally:
        if not main and old:
            discover.MFA_BY_HOST[host] = old
    if not h:
        return None
    http.headers.update(h)
    if main:
        ctx["api_headers"] = h
    return http


def _main(cid, ctx):
    if not ctx.get("pb_http"):
        ctx["pb_http"] = session(cid, ctx, ctx["email"], ctx["pw"], True)
    return ctx["pb_http"]


# ------------------------------------------------------------------ the catalogue as test items
def _map(cid, d):
    """Which call does what. playbook_api.json in the project folder corrects a wrong guess: {"start": "POST /api/v2/launch", ...}."""
    m = pb_mod.api_map(d["endpoints"])
    by = {f"{e['method']} {e['path']}": e for e in d["endpoints"]}
    for k, v in load_json(S.API.cdir(cid) / "playbook_api.json", {}).items():
        if v in by:
            m[k] = by[v]
    return m


def _file(cid):
    return S.API.cdir(cid) / "playbooks.json"


def suite_items(cid, ctx, progress=lambda s: None):
    """Test items for every playbook and for the roles of this product. Read-only: nothing is started. Returns (items, sentence for the chat)."""
    d, out, said = ctx["d"], [], ""
    m = _map(cid, d)
    if "list" in m:
        http = _main(cid, ctx)
        pbs, bad = pb_mod.catalogue(http, m, progress) if http else ([], [{"path": m["list"]["path"], "http": 0, "text": "could not sign in"}])
        save_json(_file(cid), {"playbooks": pbs, "problems": bad})
        use = [p for p in pbs if p["usable"]]
        runnable = "start" in m and "run" in m
        said = (f"I found {len(pbs)} playbooks ({len(use)} ready to use)" if pbs else f"The product lists playbooks at {m['list']['path']}, but I could not read any") + (f"; {len(bad)} call(s) did not answer as expected" if bad else "") + "."
        if pbs:
            out.append({"id": "PB-definitions", "type": "pbdef", "title": f"Playbook definitions: all {len(pbs)} can run as they are drawn", "area": "Playbooks", "n": len(pbs), "priority": "P1",
                        "promise": "steps, connections, approvers and reject paths of every playbook exist"})
        if use and runnable:
            out.append({"id": "PB-start-negative", "type": "pbstart", "title": "Starting a playbook with wrong input is refused", "area": "Playbooks", "writes": True, "variant": "negative", "priority": "P1", "playbook": use[0]["key"],
                        "promise": "no run starts without a login, with a missing field or for a playbook that does not exist"})
            for p in use:
                base = {"type": "playbook", "area": "Playbooks", "writes": True, "playbook": p["key"], "n": len(p["steps"]) or 1}
                out.append({**base, "id": f"PB-{slug(p['key'])}", "title": f"Playbook: {p['name']}", "mode": "approve", "variant": "positive", "priority": "P1", "promise": "every agent gets the right input, gives the right output, and the cost is known"})
                if "decision" in m and any(s["human"] for s in p["steps"]):
                    out.append({**base, "id": f"PB-{slug(p['key'])}-reject", "title": f"Playbook: {p['name']}, first approval rejected", "mode": "reject", "variant": "negative", "priority": "P2", "promise": "a rejected gate sends the work back or stops it"})
        elif use:
            said += " I found no API call that starts one, so I can check their definitions but not run them (chat agents and staged workflows are still tested through the screen)."
    if accounts(cid) or rbac.role_calls(d["endpoints"]):
        out.append({"id": "RBAC-logins", "type": "rbac", "title": "Roles: what each login may read", "area": "Roles and permissions", "priority": "P1", "variant": "negative", "promise": "each role sees what it should and nothing more"})
    if rbac.role_calls(d["endpoints"]):
        out.append({"id": "RBAC-custom-role", "type": "rbacrole", "title": "Roles: a new role gets exactly its permissions and cannot go beyond them", "area": "Roles and permissions", "writes": True, "priority": "P1", "variant": "negative",
                    "promise": "a role made in the product is saved as chosen, and its user cannot give out rights"})
    return out, said


def refresh(cid, progress):
    """Look for playbooks and roles again and put them in the suite (the chat action; the rest of the suite is untouched)."""
    d = load_json(S.API.cdir(cid) / "discovery.json", None)
    if not d:
        S.say(cid, "I have not explored this site yet. Build the suite first.", "text", buttons=[S.btn("Build my test suite", "build", "pri")])
        return []
    c = S.API.conn(cid)
    email, pw = S.login_or_ask(cid, c)
    items, said = suite_items(cid, {"c": c, "d": d, "email": email, "pw": pw}, progress)
    s = S.state(cid)
    s["suite"] = [i for i in s["suite"] if i["type"] not in TYPES] + items
    S.save(cid)
    if not items:
        S.say(cid, "I found no playbook list and no role management in this product's API calls. If it has them, explore again after opening those pages, or add the API document.", "text")
        return []
    S.say(cid, said or "I found the product's role management.", "card", title="Playbooks and roles", lines=[f"{i['title']}" for i in items][:45] + (["…"] if len(items) > 45 else []),
          buttons=[S.btn("Run the free checks now", "run_items", "pri", ids=[i["id"] for i in items if not i.get("writes")]), S.btn("Run playbooks (asks first: costs money)", "run_items", ids=[i["id"] for i in items if i["type"] in ("playbook", "pbstart")]),
                   S.btn("Add a login for another role", "add_role_login")])
    return items


def _result(cards, review, ok_text, **more):
    st = "failed" if cards else "needs_review" if review else "passed"
    return {"status": st, "cards": cards, "review": review, "n_ok": 1, "summary": ok_text + (f"; {len(cards)} problem(s)" if cards else "") + (f"; {len(review)} point(s) need a look (not reported as bugs)" if review else ""), **more}


def _tell_review(cid, title, review):
    if review:
        S.say(cid, "These are not proven, so I do not report them as bugs. Please look at them.", "card", title=title, lines=review[:12] + ([f"and {len(review) - 12} more in the report"] if len(review) > 12 else []))


def _blocked(why):
    return {"status": "blocked", "summary": why}


# ------------------------------------------------------------------ playbook items
def _exec_pbdef(cid, item, ctx, progress):
    m, http = _map(cid, ctx["d"]), _main(cid, ctx)
    if not http:
        return _blocked("could not sign in to read the playbooks")
    pbs, bad = pb_mod.catalogue(http, m, progress)
    save_json(_file(cid), {"playbooks": pbs, "problems": bad})
    if not pbs:
        return _blocked("the playbooks could not be read: " + "; ".join(f"{b['path']} HTTP {b['http']}" for b in bad[:3]))
    cards = [x for p in pbs for x in pb_mod.definition_checks(p, pb_mod.fill(m["detail"]["path"], p["key"]) if "detail" in m else "")]
    cards += [pb_mod.finding("pb_detail_crash", f"The details of playbook “{b['key']}” cannot be opened: the server crashes", b["path"], ["Sign in", f"Send GET {b['path']}"], "The playbook", f"HTTP {b['http']}", http=b["http"], path=b["path"], response=b["text"])
              for b in bad if b.get("key") and b["http"] == 500]
    blind = [p["name"] for p in pbs if p["usable"] and not p["known"]]
    mute = [f"{p['name']} › {s['label']}" for p in pbs if p["usable"] for s in p["steps"] if s["human"] and not s["role_known"]]
    return _result(cards, ([f"the product does not show the steps of: {', '.join(blind[:8])}"] if blind else []) + ([f"the product does not say who approves: {', '.join(mute[:8])}"] if mute else []), f"{len(pbs)} playbooks read, {len(pbs) - len(blind)} checked step by step",
                   proof_lines=[f"{p['name']}: {len(p['steps'])} steps, {sum(s['human'] for s in p['steps'])} human gates" for p in pbs][:40])


def _type(cid, label, question):
    """Let the tester type one value. None when they gave nothing."""
    S.say(cid, question, "form", name="answer", fields=[{"name": "value", "label": label}], submit="Use this")
    S.op_detail(cid, f"Waiting for you: {label}")
    r = S._wait(cid)
    return (str(r.get("value") or "").strip() or None) if r.get("cmd") == "answer" else None


def _parent(cid, http, path):
    """The start address with real ids in it. The tester chooses the project ONCE: Atlas never picks somebody's project by itself."""
    s, segs = S.state(cid), path.split("/")
    chosen = s.setdefault("pb_parent", {})
    while "{id}" in segs:
        i = segs.index("{id}")
        coll = "/".join(segs[:i])
        if coll not in chosen:
            rows = [r for r in pb_mod.rows_of(http.call("GET", coll)["json"]) if r.get("id")][:9]
            if not rows:
                return None
            k = S.choose(cid, f"A playbook run belongs to one of the {segs[i - 1]}. Which one may I use for tests?", [f"{r.get('name') or r.get('title') or r.get('key') or r['id']}" for r in rows], title="Where may I run it?")
            if k is None or k >= len(rows):
                return None
            chosen[coll] = str(rows[k]["id"])
            S.save(cid)
        segs[i] = chosen[coll]
    return "/".join(segs)


def _consent(cid, ctx):
    """Which playbooks may really run (this costs money), asked once per run. Returns the allowed item ids."""
    if "pb_ok" in ctx:
        return ctx["pb_ok"]
    ids = set((S.CTL.get(cid) or {}).get("ids") or [])
    items = [i for i in S.state(cid)["suite"] if i["type"] in ("playbook", "pbstart") and i["id"] in ids]
    runs = [i for i in items if i["type"] == "playbook"]
    if S.unattended(cid) or not items:
        ctx["pb_ok"] = set()
        return ctx["pb_ok"]
    first = runs[0] if runs else None
    opts = ["No real runs: free checks only"] + ([f"Run only “{first['title'][10:]}”"] if len(runs) > 1 else []) + [f"Run all {len(runs)}" if len(runs) > 1 else "Yes, run it" if runs else "Yes: send the wrong requests"]
    k = S.choose(cid, "A playbook run is real work by the product's agents: it costs money there and creates records.", opts, title="Playbook runs: may I spend money?",
                 lines=[f"I cancel a run when the product reports more than ${BUDGET:g} for it, or after {MAX_MIN:g} minutes of work. A step reports its cost when it ends, so a run can go somewhat over." if runs else "Wrong requests should start nothing. If one does start a run, I cancel it at once.",
                        *([f"Roughly the most it should cost: {len(runs)} × ${BUDGET:g} = ${len(runs) * BUDGET:g}."] if len(runs) > 1 else []), *(["If the product does not report its cost, I cannot stop it by cost, only by time."] if runs else []), ""])
    ok = set() if not k else {first["id"]} if len(runs) > 1 and k == 1 else {i["id"] for i in items}
    if ok:
        ok |= {i["id"] for i in items if i["type"] == "pbstart"}
    S.audit(cid, "playbook_runs_allowed" if ok else "playbook_runs_declined", f"{len(ok)} item(s), at most ${BUDGET:g} each", "tester")
    ctx["pb_ok"] = ok
    return ok


def _find_pb(cid, key):
    return next((p for p in load_json(_file(cid), {}).get("playbooks", []) if p["key"] == key), None)


def _exec_pbstart(cid, item, ctx, progress):
    m, pb = _map(cid, ctx["d"]), _find_pb(cid, item["playbook"])
    if item["id"] not in _consent(cid, ctx):
        return {"status": "skipped", "summary": "you did not allow playbook runs"}
    http = _main(cid, ctx)
    if not (pb and http and "start" in m):
        return _blocked("the playbook, the login or the start call is gone: look for playbooks again")
    path = _parent(cid, http, m["start"]["path"])
    if not path:
        return {"status": "skipped", "summary": "no project was chosen to run in"}
    body, _ = pb_mod.start_body(m["start"], pb, "ATLAS-TEST wrong start request", {})
    rows, bugs = pb_mod.run_negatives(http, http if ctx["email"] == NO_LOGIN else Http(ctx["c"]["url"]), m, pb, body, path, progress)
    return _result(bugs, [f"{r['name']}: no answer from the server" for r in rows if r["ok"] is None], f"{sum(bool(r['ok']) for r in rows)} of {len(rows)} wrong requests were refused", proof_lines=[f"start {r['name']} → HTTP {r['http']}" for r in rows])


def _request_for(cid, pb):
    """A realistic request for this playbook, written from its own description and the documents. None when there is no AI to write it."""
    if not brain.available():
        return None
    docs = "\n\n".join(f"[{d['name']}]\n{d.get('text', '')[:6000]}" for d in S.docs_of(cid)[:3])[:14000]
    try:
        r = brain.ask_json(f"""Write the input for ONE test run of this agent workflow, as a real user would.
WORKFLOW: {pb['name']}. {pb['summary']}
WHEN IT IS USED: {pb['when']}
STEPS: {[s['label'] for s in pb['steps']]}
FIELDS IT TAKES: {pb['inputs']}
PRODUCT DOCUMENTS: {docs or '(none)'}
Make it small and cheap to run, but complete: concrete names, numbers and clear acceptance points that a tester can check in the result. Start the text with "ATLAS-TEST".
Never invent a password, key or token: leave such a field out.
Return JSON: {{"request": "the text the user types", "inputs": {{"field name": "value, only for the fields above"}}}}""", "You write precise, realistic test input.", timeout=180)
        if isinstance(r, dict) and str(r.get("request") or "").strip():
            return {"request": str(r["request"])[:4000], "inputs": r.get("inputs") if isinstance(r.get("inputs"), dict) else {}}
    except Exception as exc:                                                   # noqa: BLE001
        S.say(cid, f"The AI could not write a test input ({redact(str(exc).splitlines()[0], 120)}).", "text")
    return None


def _inputs_for(cid, ctx, pb):
    """(request, inputs) agreed with the tester, or None to skip."""
    got = _request_for(cid, pb)
    if got and not ctx.get("pb_inputs_ok"):
        k = S.choose(cid, f"This is the input I would give “{pb['name']}”. Is it right?", ["Use it", "Use it, and do not ask again in this run", "I will type my own request", "Skip this playbook"], title="Input for the playbook",
                     lines=[got["request"][:1200]] + [f"{a}: {b}" for a, b in got["inputs"].items() if not pb_mod.SECRET.search(a)] + [""])
        if k is None or k == 3:
            return None
        ctx["pb_inputs_ok"] = k == 1
        if k == 2:
            got = None
    if not got:
        text = _type(cid, "Request", f"What should “{pb['name']}” work on? " + (pb["when"] or pb["summary"])[:300])
        if not text:
            return None
        got = {"request": text, "inputs": {}}
    for f in pb["inputs"]:
        if not f["required"] or got["inputs"].get(f["name"]) not in (None, ""):
            continue
        if pb_mod.SECRET.search(f"{f['name']} {f['label']}"):
            v = S.need_secret(cid, f["label"])
        elif f["enum"]:
            k = S.choose(cid, f"“{pb['name']}” needs “{f['label']}”.", [str(x) for x in f["enum"][:9]])
            v = None if k is None else f["enum"][k]
        elif not pb_mod.TEXT.match(f["name"]):
            v = _type(cid, f["label"], f"“{pb['name']}” also needs “{f['label']}” ({f['type']}).")
        else:
            continue
        if v is None:
            return None
        got["inputs"][f["name"]] = v
    return got["request"], got["inputs"]


def _hooks(cid, ctx, item, pb, request, http):
    auto = {"answers": False}

    def ask(q):
        if q["secret"]:
            return S.need_secret(cid, q["question"][:160]) or SECRET_NO
        idea = ""
        if brain.available():
            try:
                idea = brain.ask(f"An agent workflow (“{pb['name']}”) asks its user a question. Answer as that user, in one or two sentences, using only the request; where it is silent choose the simplest sensible option and say so.\n"
                                 f"REQUEST: {request[:3000]}\nQUESTION: {q['question'][:1500]}\nOPTIONS: {q['options']}\nAnswer with the text only.", "You are a decisive business user.", timeout=120).strip()[:1500]
            except Exception:                                                  # noqa: BLE001
                idea = ""
        if idea and auto["answers"]:
            S.say(cid, f"“{q['step']}” asked: {q['question'][:300]}\n\nI answered: {idea}", "text")
            return idea
        if idea:
            k = S.choose(cid, f"The agent of step “{q['step']}” asks a question.", ["Send this answer", "Send it, and answer the next ones yourself", "I will type the answer", "Stop this playbook (cancels the run)"], title="An agent asks", lines=[q["question"][:900], f"My answer would be: {idea}", ""])
            if k in (0, 1):
                auto["answers"] = k == 1
                return idea
            if k != 2:
                return None
        return _type(cid, "Your answer", f"The agent of step “{q['step']}” asks: {q['question'][:900]}")

    def decide(g):
        want = "reject" if item.get("mode") == "reject" and not g["times"] and not auto.get("rejected") else "approve"
        if S.approval_policy(cid)["active"]:
            S.audit(cid, "auto_approve" if want == "approve" else "auto_reject", f"{pb['name']}: {g['label']}", "policy")
            S.say(cid, f"Gate “{g['label']}”: I chose {want} (auto-approve is on for this test site" + (", and this test rejects the first gate" if want == "reject" else "") + ").", "text")
            auto["rejected"] = auto.get("rejected") or want == "reject"
            return want
        order = ["Reject (this test is about a rejected gate)", "Approve"] if want == "reject" else ["Approve", "Reject"]
        k = S.choose(cid, f"The run waits at the gate “{g['label']}”" + (f" (for {', '.join(g['roles'])})" if g["roles"] else "") + ". What do you decide?", order + ["I decide it in the product", "Stop here (cancels the run)"], title="Needs a decision")
        if k is None or k == 3:
            return None
        if k == 2:
            S.say(cid, "OK. Decide it in the product, then press Done and I carry on.", "card", title="Waiting for you", lines=[f"Decide “{g['label']}” yourself."], buttons=[S.btn("Done", "hitl_done", "pri")])
            S._wait(cid)
            return "tester"
        word = "reject" if order[k].startswith("Reject") else "approve"
        auto["rejected"] = auto.get("rejected") or word == "reject"
        S.audit(cid, "approval_point", f"{pb['name']}: “{g['label']}”: {word}, chosen by the tester", "tester")
        return word

    def relogin():
        ctx.pop("api_headers", None)                                            # the kept browser session is the one that just ended
        fresh = session(cid, ctx, ctx["email"], ctx["pw"], True)
        if not fresh:
            return False
        http.headers, http.jar, http.opener = fresh.headers, fresh.jar, fresh.opener
        return True
    return {"ask": ask, "decide": decide, "relogin": relogin, "stopped": lambda: bool((S.CTL.get(cid) or {}).get("stop"))}


def _exec_playbook(cid, item, ctx, progress):
    if item["id"] not in _consent(cid, ctx):
        return {"status": "skipped", "summary": "not run: you did not allow a real run of this playbook"}
    m, pb = _map(cid, ctx["d"]), _find_pb(cid, item["playbook"])
    http = _main(cid, ctx)
    if not (pb and http and "start" in m and "run" in m):
        return _blocked("the playbook, the login or the start call is gone: look for playbooks again")
    path = _parent(cid, http, m["start"]["path"])
    if not path:
        return {"status": "skipped", "summary": "no project was chosen to run in"}
    given = _inputs_for(cid, ctx, pb)
    if not given:
        return {"status": "skipped", "summary": "no input was given for this playbook"}
    request, inputs = given
    body, missing = pb_mod.start_body(m["start"], pb, request, inputs)
    extra = {}
    for n in missing:
        extra[n] = S.need_secret(cid, n) if pb_mod.SECRET.search(n) else _type(cid, n, f"The start of “{pb['name']}” also needs “{n}”.")
        if extra[n] is None:
            return {"status": "skipped", "summary": f"“{n}” is needed to start and was not given"}
    if extra:
        body, _ = pb_mod.start_body(m["start"], pb, request, inputs, extra)
    S.op_detail(cid, f"Running “{pb['name']}”: I follow every agent, answer questions and stop at approvals")
    try:                                                                  # the agent flow is drawn alongside; a problem drawing it never stops the test
        live = flowtrace.Live(S.API.cdir(cid), flowtrace.from_playbook(cid, item.get("id", ""), pb, {"steps": [], "started": time.time()}, ctx.get("run", "")))
    except Exception as exc:                                              # noqa: BLE001
        S.log_problem(cid, "starting the agent flow of the playbook run", exc)
        live = None
    hooks = _hooks(cid, ctx, item, pb, request, http)
    if live:
        hooks["tick"] = lambda r: live.replace(flowtrace.from_playbook(cid, item.get("id", ""), pb, r, ctx.get("run", "")))
    rec = pb_mod.execute(http, m, pb, path, body, hooks, progress, BUDGET, MAX_MIN * 60, POLL_S)
    rec["body"] = _hide(rec["body"])
    if rec["run_id"]:
        S.td_created(cid, "playbook run", rec["run_id"], f"run of “{pb['name']}”", item["id"], ctx.get("run", ""))
    bugs, review = pb_mod.rule_findings(pb, rec)
    if rec["steps"] and brain.available():
        pb_mod.judge_steps(brain, pb, rec, request + ("\n" + json.dumps(_hide(inputs), ensure_ascii=False) if inputs else ""), progress)
        b2, r2 = pb_mod.judge_findings(pb, rec)
        bugs, review = bugs + b2, review + r2
    elif any(s["output"] for s in rec["steps"]):
        review.append("the outputs were not judged: the AI part is not available on this computer")
    rec["review"] = review
    try:
        if not live:
            raise RuntimeError("the agent flow was not started")
        final = flowtrace.from_playbook(cid, item.get("id", ""), pb, rec, ctx.get("run", ""))
        final["atlas_ai"] = flowtrace.atlas_ai(S.API.cdir(cid), live.tr["started"], time.time())
        live.replace(flowtrace.finish(final, final["status"]))
    except Exception as exc:                                              # noqa: BLE001
        S.log_problem(cid, "drawing the agent flow of the playbook run", exc)
    if rec["run_id"]:
        save_json(S.API.cdir(cid) / "playbook_runs" / f"{slug(rec['run_id'])}.json", {**rec, "name": pb["name"]})
    c = [pb_mod.total(rec["steps"], k) for k in ("cost", "in", "out")]
    judged = [s["judge"]["verdict"] for s in rec["steps"] if s.get("judge")]
    text = f"{pb['name']}: {rec['status'] or rec['end']}, {len(rec['steps'])} steps in {rec.get('seconds', 0):g} s, {pb_mod.money(c[0])}, {pb_mod.tokens({'in': c[1], 'out': c[2]})}" + (f", {judged.count('pass')} of {len(judged)} outputs judged correct" if judged else "")
    if rec["steps"]:
        S.say(cid, text, "card", title="What each agent did", lines=pb_mod.lines_of(rec) + rec["notes"],
              buttons=([S.btn("Open the agent flow", "open_tab", "pri", tab="flows", trace=live.tr["id"])] if live else []) + [
                       S.btn("Open inputs and outputs", "open_url", url=f"/api/studio/playbook_run?id={urllib.parse.quote(cid)}&run={urllib.parse.quote(slug(rec['run_id']))}")])
    _tell_review(cid, f"Needs a look: {pb['name']}", review)
    out = _result(bugs, review, text, proof_lines=pb_mod.lines_of(rec))
    if not bugs and rec["end"] == "waiting for you":
        out["status"], out["summary"] = "waiting", "NOT FINISHED: " + "; ".join(rec["notes"]) + ". " + text
    elif not bugs and rec["end"] in ("stopped by you", "over budget", "lost", "cannot follow", "stuck", "timed out", "stalled"):
        out["status"], out["summary"] = "blocked", f"not finished ({rec['end']}): " + "; ".join(rec["notes"])
    return out


def _hide(o, name=""):
    if isinstance(o, dict):
        return {k: _hide(v, k) for k, v in o.items()}
    return "[hidden]" if name and isinstance(o, str) and pb_mod.SECRET.search(name) else o


def run_page(cid, run):
    rec = load_json(S.API.cdir(cid) / "playbook_runs" / f"{slug(run)}.json", None)
    return pb_mod.report_html(rec["name"], rec) if rec else None


# ------------------------------------------------------------------ roles
def _rules(cid):
    return load_json(S.API.cdir(cid) / "rbac.json", {}).get("rules", {})


def _menu(cid, ctx, a, progress):
    """The pages one role finds in its menu (its own browser, read-only)."""
    host = discover.host_of(ctx["c"]["url"])
    old = discover.MFA_BY_HOST.get(host)
    discover.MFA_BY_HOST[host] = _code_for(cid, a["email"])
    try:
        with concurrent.futures.ThreadPoolExecutor(1) as ex:
            b = ex.submit(discover.browse, ctx["c"]["url"], a["email"], a["pw"], 15, lambda t: progress(f"{a['role']}: {t}"), True, False).result(timeout=420)
        return {x["name"] for x in b["screens"] if not x.get("error") and not x.get("denied")} if b["signed_in"] else None
    except Exception as exc:                                                          # noqa: BLE001
        S.log_problem(cid, "opening the site as another role", exc)
        return None
    finally:
        if old:
            discover.MFA_BY_HOST[host] = old


def _exec_rbac(cid, item, ctx, progress):
    others = accounts(cid)
    if not others:
        S.say(cid, "To compare roles I need a login for each role (for example Viewer, Approver, Admin). The login you gave me is only one of them.", "text", buttons=[S.btn("Add a login for another role", "add_role_login", "pri")])
        return {"status": "skipped", "summary": "only one login is known: add a login for each role"}
    http = _main(cid, ctx)
    if not http:
        return _blocked("could not sign in with the main login")
    spec, tg = ctx["d"].get("login"), rbac.targets(ctx["d"]["endpoints"])
    main, seen, cards, review, lines = rbac.probe(http, tg, progress, "main login"), {}, [], [], []
    pages = {s["name"] for s in ctx["d"].get("screens", []) if not s.get("error") and not s.get("denied")}
    for a in others:
        progress(f"Signing in as {a['role']}")
        h = session(cid, ctx, a["email"], a["pw"])
        if not h:
            review.append(f"could not sign in as {a['role']} ({a['email']}): check this login in the Credentials tab")
            continue
        mine = rbac.probe(h, tg, progress, a["role"])
        seen[a["role"]] = mine
        cards += rbac.sure_findings(a["role"], a["email"], main, mine, rbac.identity(h, tg))
        bad = rbac.wrong_password(Http(ctx["c"]["url"]), spec, a["email"], tg) if spec else None
        cards += [bad] if bad else []
        less = [k for k in main if main[k]["is"] == "allow" and mine[k]["is"] == "deny"]
        priv = [k[4:] for k, v in mine.items() if v["is"] == "allow" and rbac.SENSITIVE.search(v["path"])]
        lines.append(f"{a['role']}: may read {sum(v['is'] == 'allow' for v in mine.values())} of {len(tg)}, refused {len(less)} that the main login can read. Sensitive ones it can read: {', '.join(priv[:8]) or 'none'}")
        if not ctx.get("confirming"):
            m = _menu(cid, ctx, a, progress)
            if m is not None and pages - m:
                lines.append(f"{a['role']} does not find these pages in its menu: {', '.join(sorted(pages - m)[:10])}")
    if not seen:
        return {**_blocked("no other role could sign in"), "review": review}
    rules = _rules(cid)
    open_roles = [r for r in seen if r not in rules]
    if open_roles and not S.unattended(cid) and not ctx.get("confirming"):
        k = S.choose(cid, "This is what each role can read. Only you know if it is right.", ["It is right: save it as the access rule", "A role can read too much: I will say what", "Decide later"], title="Who may read what?", lines=lines + [""])
        if k in (0, 1):
            new = {r: {q: v["is"] for q, v in seen[r].items() if v["is"] != "error"} for r in open_roles}
            if k == 1:
                text = _type(cid, "Must be refused", "Which role must NOT read what? Write it like  Viewer: /users, /audit; QA: /billing")
                deny, lost = rbac.parse_denied(text, {r: seen[r] for r in open_roles})
                for r, x in deny.items():
                    new[r].update(x)
                if lost or not deny:
                    S.say(cid, "I did not understand: " + ("; ".join(lost) or "nothing was given") + ". Nothing was saved for these; run the test again to correct it.", "text")
                    new = {r: v for r, v in new.items() if r in deny}
            rules = {**rules, **new}
            save_json(S.API.cdir(cid) / "rbac.json", {"rules": rules})
            S.audit(cid, "access_rules_confirmed", ", ".join(new), "tester")
    for r, mine in seen.items():
        cards += rbac.against_rules(r, rules.get(r), mine, main)
    review += [f"the access of “{r}” is not confirmed yet, so differences cannot be judged" for r in seen if r not in rules]
    if not ctx.get("confirming"):
        S.say(cid, "What each role can do", "card", title="Roles compared", lines=lines)
        _tell_review(cid, "Roles: needs a look", review)
    return _result(cards, review, f"{len(seen)} role(s) compared on {len(tg)} calls", proof_lines=lines)


def _exec_rbacrole(cid, item, ctx, progress):
    calls = rbac.role_calls(ctx["d"]["endpoints"])
    http = _main(cid, ctx)
    if not (calls and http):
        return _blocked("the role calls or the login are gone: look for roles again")
    k = S.choose(cid, "To test custom roles I create one role and one user in the product.", ["Yes, create them", "No, skip this test"], title="May I create a test role and a test user?",
                 lines=["Both are named atlas-test-… and the user's address is at example.com, so no real person gets mail.", "I never delete anything: afterwards deactivate that user yourself (it is in the clean-up list).", ""])
    if k != 0:
        return {"status": "skipped", "summary": "no test role was created: you did not allow it"}
    S.audit(cid, "custom_role_allowed", "", "tester")
    rows, bugs, review, matrix = rbac.custom_role(http, lambda: Http(ctx["c"]["url"]), ctx["d"].get("login"), calls, rbac.targets(ctx["d"]["endpoints"]), lambda kind, name, note: S.td_created(cid, kind, name, note, item["id"], ctx.get("run", "")), progress)
    lines = [f"A role {r['name']}: HTTP {r['http']}, {'as expected' if r['ok'] else 'not as expected'}" for r in rows]
    if matrix:
        priv = [q[4:] for q, v in matrix.items() if v["is"] == "allow" and rbac.SENSITIVE.search(v["path"])]
        lines.append(f"The new user may read {sum(v['is'] == 'allow' for v in matrix.values())} of {len(matrix)} calls" + (f"; sensitive ones: {', '.join(priv[:8])}" if priv else ""))
    S.say(cid, "What happened with the test role", "card", title="Custom role", lines=lines)
    _tell_review(cid, "Custom role: needs a look", review)
    return _result(bugs, review, f"{sum(bool(r['ok']) for r in rows)} of {len(rows)} role checks as expected", proof_lines=lines)


def case_row(cid, it):
    """One test case line for the test case list and its exports."""
    pb = _find_pb(cid, it.get("playbook", "")) or {}
    steps = {"pbdef": ["Sign in", "Open every playbook", "Check that its steps, connections, approvers and reject paths exist"], "pbstart": ["Send the start request without a login, without each required field, and for a playbook that does not exist"],
             "playbook": ["Sign in", f"Start “{pb.get('name', '')}” with the agreed input"] + [f"{'Gate' if s['type'] == 'gate' else 'Agent'}: {s['label']}" for s in pb.get("steps", [])] + ["Compare each output with the request and the step's own definition; add up tokens and cost"],
             "rbac": ["Sign in as each role", "Read the same calls as each role", "Compare with the confirmed access rules", "Try a wrong password once"], "rbacrole": ["Create a role with one permission", "Try a duplicate and an unknown permission", "Create a user with the role and sign in", "As that user try to create a role"]}[it["type"]]
    if it.get("mode") == "reject":
        steps.insert(2, "Reject the first gate, approve it when it comes back")
    return {"id": it["id"], "item": it["id"], "module": it.get("area", ""), "scenario": it["title"], "preconditions": {"playbook": "Real runs allowed (costs money)", "rbac": "A login for each role"}.get(it["type"], "Signed in as an administrator"), "steps": steps,
            "expected": it.get("promise", ""), "priority": it.get("priority", "P1"), "test_data": "ATLAS-TEST input", "kind": LABELS[it["type"]], "variant": it.get("variant") or "positive", "new": bool(it.get("new"))}


# ------------------------------------------------------------------ chat
def ask_role_login(cid):
    S.say(cid, "Give me a login for one more role. Name it after the role (Viewer, Approver, …). It is kept in the Credentials tab; the password goes into the .env file on this computer, which git ignores.", "form", name="role_login",
          fields=[{"name": "role", "label": "Role", "placeholder": "Viewer"}, {"name": "email", "label": "Login e-mail"}, {"name": "password", "label": "Password", "type": "password"}], submit="Save this login")


def role_login(cid, v):
    role, email, pw = (str(v.get(k) or "").strip() for k in ("role", "email", "password"))
    for m in S.state(cid)["msgs"]:
        if m["kind"] == "form" and m.get("name") == "role_login":
            m.update(kind="text", text=f"(login for “{role}”: {'saved' if role and email and pw else 'not complete'})", fields=[], buttons=[])
    if not (role and email and pw):
        S.say(cid, "I need the role, the e-mail and the password.", "text")
        return ask_role_login(cid)
    have = next((e for e in S.vault_list(cid) if e["kind"] == "login" and e["username"].lower() == email.lower() and e["source"] != "login form"), None)
    out = S.vault_save(cid, {"id": have["id"] if have else "", "label": role, "kind": "login", "username": email, "secret": pw, "source": "role login"})
    s = S.state(cid)
    if s["suite"] and not any(i["id"] == "RBAC-logins" for i in s["suite"]):
        s["suite"].append({"id": "RBAC-logins", "type": "rbac", "title": "Roles: what each login may read", "area": "Roles and permissions", "priority": "P1", "variant": "negative", "promise": "each role sees what it should and nothing more"})
    S.save(cid)
    S.say(cid, f"Saved the login of “{role}”. {out.get('note', '')}".strip(), "text", buttons=[S.btn("Add another role", "add_role_login"), S.btn("Compare the roles now", "run_items", "pri", ids=["RBAC-logins"])])


def route(cid, t):
    """'run the bugfix playbook', 'find playbooks', 'test the roles'. True when the message was meant for this module."""
    s, go = S.state(cid), re.search(r"\b(run|test|start|check|chalao|chala)\b", t)
    if re.search(r"\b(add|save|give)\b", t) and re.search(r"\b(login|account|user)\b", t) and re.search(r"\brole\b", t):
        ask_role_login(cid)
        return True
    if re.search(r"\bplaybooks?\b", t):
        named = [i["id"] for i in s["suite"] if i["type"] == "playbook" and i.get("mode") != "reject" and (i["title"][10:].lower() in t or re.search(rf"\b{re.escape(i['playbook'].lower())}\b", t))]
        ids = named or [i["id"] for i in s["suite"] if i["type"] in ("pbdef", "pbstart", "playbook")]
        if go and ids:
            S.handle(cid, {"type": "action", "action": "run_items", "ids": ids}, quiet=True)
            return True
        if go or re.search(r"\b(find|detect|list|show|look)\b", t):
            S.handle(cid, {"type": "action", "action": "find_playbooks"}, quiet=True)
            return True
    if go and re.search(r"\b(roles?|rbac|permissions?)\b", t) and not re.search(r"\b(tab|page|screen)\b", t):          # "test the Roles page" means that page
        ids = [i["id"] for i in s["suite"] if i["type"] in ("rbac", "rbacrole")]
        S.handle(cid, {"type": "action", "action": "run_items", "ids": ids} if ids else {"type": "action", "action": "find_playbooks"}, quiet=True)
        return True
    return False
