"""Atlas Studio: ONE chat that creates a project, reads its documents, builds a test suite and tests it step by step.

The chat is a small state machine (it never gets lost); the AI (brain.py) is used for the thinking parts only:
reading the documents into scenarios, understanding what the tester asks for, diagnosing a failed step, finding what is new on the site.
Cid "_home" is the chat with no project selected: it asks for a project name and creates the project.
"""
import json
import os
import queue
import re
import shutil
import sys
import threading
import time
import uuid
from pathlib import Path

import aieval
import aiqual
import agentrun, edgegen
import quality as gen_quality
import agents
import apiagent
import apidoc
import covlist
import crossbrowser
import manual as manual_mod
import urllib.parse
import pagecheck
import rolecheck
import authcheck
import sitecheck
import testdatagen
import vault
import codegen
import explorer_ext, studio_ext
import atlas as atlas_mod
import brain
import discover
import docs as docs_mod
import explain
import impact
import flowrun
import testgen
from core import NO_LOGIN, DATA, full_url, load_json, norm_path, redact, save_json, slug
from core import write_env as core_write_env
from core import JobStopped

API = None            # set by the server: conn, creds, cdir, start_job, do_discover, usage_paths, resolve_inputs, save_conn, drop_conn
ST, CMDS, LOCK = {}, {}, threading.RLock()
CTL = {}              # per project, while a run is alive: {"pause": bool, "stop": bool, "skip": set(item ids), "go": Event}
HOME = "_home"
FLOWS_MAX, PROMPTS_MAX = 24, 4
VARIANTS = ("positive", "negative", "edge")
NEGATIVE_WORDS = re.compile(r"refus|reject|invalid|without|empty|missing|wrong|bad input|not signed in|forbidden|unauthori[sz]ed|cannot|must not|denied", re.I)
EDGE_WORDS = re.compile(r"boundary|very long|special char|maximum|minimum|unicode|duplicate|large|zero|limit", re.I)


def variant_of(text, given=""):
    g = str(given or "").lower().strip()
    if g in VARIANTS:
        return g
    t = str(text or "")
    return "negative" if NEGATIVE_WORDS.search(t) else "edge" if EDGE_WORDS.search(t) else "positive"

DOC_KINDS = {"user_guide": "User guide", "technical": "Technical document", "architecture": "Architecture document", "api": "API document", "other": "Other document"}
YES = re.compile(r"^(continue|go on|proceed|next|ok|okay|yes|haan|ha|aage|aage badho|chalo|theek hai|resume)\b", re.I)
NO = re.compile(r"^(stop|ruko|band|cancel|no|nahi|abort)\b", re.I)
VERDICT = {"product_bug": "Looks like a product bug", "test_problem": "Looks like a problem in the test", "data_missing": "Looks like data is missing on the site", "unclear": "Not sure"}


# ------------------------------------------------------------------ retry intelligence and proof
TRANSIENT = re.compile(r"ERR_(CONNECTION|NAME_NOT_RESOLVED|INTERNET|NETWORK|TIMED_OUT|EMPTY_RESPONSE|SSL|PROXY|ADDRESS)|net::|NS_ERROR|connection (error|reset|refused|aborted)|\b50[234]\b|Bad Gateway|Service Unavailable|"
                       r"Gateway Time|Target (page|closed)|Page\.goto: Timeout", re.I)
RETRY_WAITS = (3, 8)
BLOCKED_STOP = 3                    # this many blocked tests in a row: the site is down, stop instead of reporting nonsense


def transient_failure(item, res):
    """True only for a failure that looks like the network or a gateway, never for a wrong answer or a missing element."""
    if res.get("status") != "failed":
        return False
    if item["type"] == "flow":
        bad = [x for x in res.get("steps", []) if x["status"] == "failed"]
        api5 = [e["status"] for e in res.get("api_errors", [])]
        if any(x not in (502, 503, 504) for x in api5):
            return False
        if bad:
            return all(TRANSIENT.search(x.get("detail", "")) for x in bad)
        return bool(api5)
    if item["type"] in ("api", "apiwrite", "apidoc", "pagecheck", "sitecheck", "authcheck"):
        return bool(res.get("transient"))
    return bool(res.get("error") and TRANSIENT.search(res["error"]))


def verified(item, res):
    """A test only counts as passed with proof: something was really checked and (for screens) the final screen was captured."""
    if res.get("status") != "passed":
        return res
    why = ""
    if item["type"] == "flow":
        if not any(x["status"] == "passed" and str(x["do"]).startswith("expect_") for x in res.get("steps", [])):
            why = "no check (expect_…) step actually passed: parts were skipped, so nothing was proven"
        elif not (res.get("evidence") or {}).get("screenshot"):
            why = "no screenshot of the final screen could be taken"
    elif item["type"] in ("api", "apiwrite", "apidoc", "golden", "aisec", "aiqual", "explore", *studio_ext.TYPES) and not res.get("n_ok"):
        why = "no check actually ran"
    if why:
        res["status"], res["summary"] = "unverified", f"ran, but it is not counted as passed: {why}"
    return res


def save_proof(cid, rid, item, res):
    """Keep the evidence of a pass: the final screenshot of a screen test, the passed checks of an API test."""
    if res.get("status") != "passed":
        return
    ev = res.get("evidence") or {}
    proof = {}
    if ev.get("screenshot"):
        fn = f"proof-{rid}-{slug(item['id'])}.jpg"
        (_evidence_dir(cid) / fn).write_bytes(ev["screenshot"])
        proof = {"screenshot": fn, "url": ev.get("url", ""), "checks": [f"{x['do']} {x.get('target') or x.get('value') or ''}: {x['detail']}" for x in res.get("steps", []) if x["status"] == "passed" and str(x["do"]).startswith("expect_")][:8]}
    if res.get("proof_lines"):
        proof["lines"] = res["proof_lines"][:40]
    if proof:
        res["proof"] = proof


def _nap(cid, seconds):
    for _ in range(int(seconds * 2)):
        if (CTL.get(cid) or {}).get("stop"):
            return
        time.sleep(0.5)


# ------------------------------------------------------------------ guardrails: AI budget, time limit, live-site care, audit log
import modelcfg
MAX_AI_CALLS = int(os.environ.get("ATLAS_MAX_AI_CALLS", "400"))           # per project, all time (the tester can change it in Model configuration)


def max_ai_calls():
    return modelcfg.calls_limit() if modelcfg.CFG.exists() else MAX_AI_CALLS
WORKFLOW_WAIT_S = int(os.environ.get("ATLAS_WORKFLOW_WAIT", "300"))      # how long one workflow stage may take (real AI stages are slow)
MAX_RUN_MINUTES = int(os.environ.get("ATLAS_MAX_RUN_MINUTES", "240"))     # one run (a whole suite on a real site takes well over an hour)
SAFE_HOST = re.compile(r"(localhost|127\.|\.local\b|staging|stage|test|dev|qa|uat|demo|preview|sandbox)", re.I)


def _host(url):
    return re.sub(r"^https?://", "", url or "").split("/")[0].lower()


def looks_live(url, conn=None):
    """True when the address does not look like a test/staging place: writing there touches real people's data. A host the tester said is a test site is never 'live'."""
    host = _host(url)
    if conn and host in (conn.get("safe_hosts") or []):
        return False
    return bool(host) and not SAFE_HOST.search(host)


def _usage_file(cid):
    return API.cdir(cid) / "ai_usage.json"


def ai_usage(cid):
    u = load_json(_usage_file(cid), {"calls": 0, "cost_usd": 0.0, "tokens_in": 0, "tokens_out": 0})
    return {**u, "limit": max_ai_calls()}


def _ai_check(cid):
    if cid == HOME:
        return
    if ai_usage(cid)["calls"] >= max_ai_calls():
        audit(cid, "ai_limit", f"stopped at {max_ai_calls()} AI calls")
        raise brain.BrainError(f"this project used its limit of {max_ai_calls()} AI calls. Raise it in Model configuration to allow more")


def _ai_record(cid, usage):
    if cid == HOME:
        return
    with LOCK:
        u = ai_usage(cid)
        u.pop("limit", None)
        for k in ("cost_usd", "tokens_in", "tokens_out"):
            u[k] = u.get(k, 0) + usage.get(k, 0)
        u["calls"] += 1
        u["last_model"] = usage.get("model") or u.get("last_model", "")
        save_json(_usage_file(cid), u)
        try:
            with open(API.cdir(cid) / "ai_log.jsonl", "a", encoding="utf-8") as f:                 # one line per AI call: what it was for, which model, how many tokens, what it cost
                f.write(json.dumps({"at": int(time.time()), "what": str(usage.get("what", ""))[:90], "model": usage.get("model", ""), "models": usage.get("models", []), "ms": usage.get("ms", 0),
                                    "api_ms": usage.get("api_ms", 0), "turns": usage.get("turns", 0), "stop": usage.get("stop", ""), "session": usage.get("session", ""), "asked_model": usage.get("asked_model", ""), "job": usage.get("job", ""), "provider": usage.get("provider", ""),
                                    "prompt": redact(str(usage.get("prompt", "")), 600), "tokens_in": usage.get("tokens_in", 0), "tokens_out": usage.get("tokens_out", 0),
                                    "cost_usd": round(usage.get("cost_usd", 0), 5)}) + "\n")
        except OSError:
            pass
        o = state(cid).get("op")
        if o and o.get("ended") is None:                                                     # what the job on screen has used so far
            t = o.setdefault("ai", {"calls": 0, "tokens_in": 0, "tokens_out": 0, "cost_usd": 0.0})
            t["calls"] += 1
            t["tokens_in"] += usage.get("tokens_in", 0)
            t["tokens_out"] += usage.get("tokens_out", 0)
            t["cost_usd"] = round(t["cost_usd"] + usage.get("cost_usd", 0), 5)


def ai_log(cid, limit=120):
    """The latest AI calls of a project (newest first) and the totals per model."""
    f = API.cdir(cid) / "ai_log.jsonl"
    rows = []
    if f.exists():
        for ln in f.read_text(encoding="utf-8").splitlines()[-1500:]:
            try:
                rows.append(json.loads(ln))
            except ValueError:
                continue
    by = {}
    for r in rows:
        parts = r.get("models") or [{"model": r.get("model") or "unknown", "in": r.get("tokens_in", 0), "out": r.get("tokens_out", 0), "cost_usd": r.get("cost_usd", 0)}]
        main = max(parts, key=lambda x: x.get("cost_usd", 0))["model"]
        r["main_model"], r["helpers"] = main, [x["model"] for x in parts if x["model"] != main]       # the model that did most of the work, and the ones that only helped
        for x in parts:
            m = by.setdefault(x["model"], {"model": x["model"], "calls": 0, "tokens_in": 0, "tokens_out": 0, "cost_usd": 0.0, "role": "helper"})
            m["calls"] += 1
            m["tokens_in"] += x.get("in", 0) + x.get("cache_read", 0) + x.get("cache_write", 0)
            m["tokens_out"] += x.get("out", 0)
            m["cost_usd"] = round(m["cost_usd"] + x.get("cost_usd", 0), 5)
            if x["model"] == main:
                m["role"] = "main"
    return {"calls": list(reversed(rows))[:limit], "models": sorted(by.values(), key=lambda m: -m["cost_usd"]), "usage": ai_usage(cid)}


def audit(cid, action, detail="", who="atlas"):
    """One line per important thing: who approved what, when a run started or stopped, when a limit was hit."""
    try:
        with LOCK, open(API.cdir(cid) / "audit.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps({"at": int(time.time()), "who": who, "action": action, "detail": str(detail)[:300]}) + "\n")
    except Exception:                                                  # noqa: BLE001
        pass


def audit_of(cid, limit=60):
    f = API.cdir(cid) / "audit.jsonl"
    if not f.exists():
        return []
    rows = [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines() if x.strip()]
    return rows[-limit:][::-1]


brain.LIMIT_CHECK, brain.RECORD = _ai_check, _ai_record

def _ai_blocked(cid, prov, job, kind, msg):
    """The AI provider cannot be used right now (no credit left, or the key was refused). The job does NOT fail and does NOT start over: it waits here, the tester fixes it
    (adds credit, or picks another provider), and the very same AI call is tried again. Returns 'retry' or 'stop'."""
    label = modelcfg.PROVIDERS[prov]["label"]
    alts = modelcfg.alternatives(job, prov)
    want = (modelcfg._load()["jobs"].get(job) or {}).get("provider", "auto")
    if want == "auto" and alts:                                               # nobody picked this provider for the job: carry on with the next one that works
        say(cid, f"{label}: {msg} I carry on with {alts[0][1]}. Nothing is lost.", "text")
        audit(cid, "ai_provider_switched", f"{prov} -> {alts[0][0]} ({kind})", "atlas")
        return "retry"
    if unattended(cid):
        return "stop"
    for _try in range(4):
        opts = [("again", "I fixed it, try again")] + [(a_id, f"Continue with {a_lab}") for a_id, a_lab in alts] + [("stop", "Stop here")]
        why = "has no credit left" if kind == "credit" else "was refused"
        say(cid, f"The AI provider {label} {why}. The work is paused right here and nothing is lost: nothing has to start from the beginning.", "card", title="The AI provider needs attention",
            lines=[msg, "Add credit to the key (or fix the key in Model configuration), then press “try again”." if kind == "credit" else "Fix the key in Model configuration, then press “try again”.",
                   *( [f"Or continue with {alts[0][1]} for now."] if alts else ["Or add the key of another provider in Model configuration and press “try again”."] )],
            buttons=[btn(lab, f"opt_{i}", "pri" if i == 0 else "") for i, (_k, lab) in enumerate(opts)])
        ans = _wait(cid).get("cmd", "stop")
        choice = opts[int(ans[4:])][0] if re.fullmatch(r"opt_\d+", ans) and int(ans[4:]) < len(opts) else "stop"
        if choice == "stop":
            audit(cid, "ai_provider_stop", prov, "tester")
            return "stop"
        if choice == "again":
            try:
                modelcfg.recheck(prov)
            except ValueError:
                pass
            if (modelcfg._load()["status"].get(prov) or {}).get("ok"):
                say(cid, f"{label} works again. Carrying on.", "text")
                return "retry"
            say(cid, f"{label} still does not work: {(modelcfg._load()['status'].get(prov) or {}).get('label', msg)}", "text")
            continue
        modelcfg.save_settings({"jobs": {job: {"provider": choice, "model": ""}}})
        say(cid, f"Carrying on with {modelcfg.PROVIDERS[choice]['label']} for this kind of work. You can change it in Model configuration.", "text")
        audit(cid, "ai_provider_switched", f"{prov} -> {choice} (chosen by the tester)", "tester")
        return "retry"
    return "stop"


brain.BLOCK_HOOK = _ai_blocked



# ------------------------------------------------------------------ what is happening right now (the status banner)
def op_start(cid, title, steps=None, detail=""):
    state(cid)["op"] = {"title": title, "steps": [{"label": x, "state": "todo", "detail": "", "t": None} for x in (steps or [])], "started": time.time(), "ended": None, "ok": None, "detail": detail, "summary": ""}


def op_step(cid, i, detail=""):
    o = state(cid).get("op")
    if not o or i >= len(o["steps"]):
        return
    for k, st in enumerate(o["steps"]):
        if k < i and st["state"] != "done":
            st["state"] = "done"
    st = o["steps"][i]
    if st["state"] != "doing":
        st["state"], st["t"] = "doing", time.time()
    if detail:
        st["detail"] = detail


def op_detail(cid, text):
    o = state(cid).get("op")
    if o:
        o["detail"] = text


def op_end(cid, ok=True, summary=""):
    o = state(cid).get("op")
    if not o or o.get("ended"):
        return
    for st in o["steps"]:
        if st["state"] in ("todo", "doing"):
            st["state"] = "done" if ok else ("failed" if st["state"] == "doing" else "todo")
    o["ended"], o["ok"], o["summary"] = time.time(), ok, summary


# ------------------------------------------------------------------ state
def _file(cid):
    return API.cdir(cid) / "studio.json"


def state(cid):
    with LOCK:
        if cid not in ST:
            s = load_json(_file(cid), None) or {"msgs": [], "suite": [], "brief": None, "run": {"state": "idle"}, "approved_agents": False, "allow_write": None}
            if s["run"].get("state") in ("running", "paused", "paused_by_user"):
                s["run"]["state"] = "stopped"                         # the server was restarted in the middle of a run
            s.pop("op", None)
            separate_ids(cid, s)
            ST[cid] = s
        return ST[cid]


def save(cid):
    with LOCK:
        separate_ids(cid, ST[cid])
        save_json(_file(cid), ST[cid])


ID_SEEN = {}                                                 # project -> what the ids were worked out from, so a chat message does not do it again


def separate_ids(cid, s):
    """No two tests of a project share an id. API checks use three letters of their page; a screen scenario whose letters are already used by a page's API checks gets four (TC-DASH-001 beside TC-DAS-001).
    Suites saved before this rule are put right here too. What a person recorded under the old id is copied to the new one."""
    if not s.get("suite"):
        return
    f = API.cdir(cid) / "discovery.json"
    sig = (f.stat().st_mtime if f.exists() else 0, tuple((i["id"], i.get("tc"), (i.get("cases") or [""])[0]) for i in s["suite"]))
    if ID_SEEN.get(cid) == sig:
        return
    d = load_json(f, None) or {}
    tabs = atlas_mod.build(d.get("endpoints", []), d.get("screens", []), load_json(API.cdir(cid) / "overrides.json", {}))
    codes = testgen.tab_codes(tabs)
    kept = set(load_json(API.cdir(cid) / "case_ids.json", {}).get("read", {}).values())          # ids tests already have: never moved
    used, moved = {i["tc"] for i in s["suite"] if i.get("tc")} | kept, []
    seen = set()
    for i in s["suite"]:
        code = codes.get(i.get("area")) if i["type"] == "api" and i["id"] == f"API-{slug(i.get('area') or '')}" else None
        if code:
            new = [x if x in kept else re.sub(r"^TC-[A-Z]{3}-", f"TC-{code}-", x) for x in i["cases"]]
            moved += [(a, b) for a, b in zip(i["cases"], new) if a != b]
            i["cases"] = new
        m = re.fullmatch(r"((?:NEW-)?TC-)([A-Z0-9]+)-(\d+)", i.get("tc") or "")
        if not m:
            continue
        head, code = m[1], m[2]
        clash = not str(i["id"]).startswith("EDGE-") and code in codes.values()
        if clash:
            word = re.sub(r"[^A-Z]", "", (i.get("area") or "").upper())
            code = (word if len(word) > 3 else code + "XXXX")[:4]
        if clash or i["tc"] in seen:
            old, n = i["tc"], int(m[3]) if clash else 1
            while f"{head}{code}-{n:03d}" in used | seen:
                n += 1
            i["tc"] = f"{head}{code}-{n:03d}"
            moved.append((old, i["tc"]))
        seen.add(i["tc"])
    if moved and (API.cdir(cid) / "manual.json").exists():
        man = manual_mod.load(API.cdir(cid))
        for part in ("cases", "results"):
            for old, new in moved:
                if old in man[part]:
                    man[part].setdefault(new, json.loads(json.dumps(man[part][old])))
        manual_mod.save(API.cdir(cid), man)
    ID_SEEN[cid] = (sig[0], tuple((i["id"], i.get("tc"), (i.get("cases") or [""])[0]) for i in s["suite"]))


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


def live(cid):
    """A job of this project is alive and may be waiting for an answer: a test run, or building the suite / exploring the site (which also asks questions, for example the 6-digit login code)."""
    if cid not in CMDS:
        return False
    if state(cid)["run"].get("state") in ("running", "paused", "paused_by_user"):
        return True
    op = state(cid).get("op")
    return bool(op and op.get("ended") is None)


# ------------------------------------------------------------------ project + documents
def greet_home():
    s = state(HOME)
    if not s["msgs"]:
        say(HOME, "Hi! I am Atlas. I test websites by chatting. No project is selected yet.\n\nWhat is the project called? (for example: My web shop)\n"
                  "Or pick an existing project from the box at the top.", "text")


def start_project(name):
    name = re.sub(r"\s+", " ", name).strip()[:60]
    cid = slug(name) or "project"
    if API.conn(cid):
        cid = f"{cid}-{uuid.uuid4().hex[:3]}"
    API.save_conn({"id": cid, "name": name, "url": "", "email": "", "cred_prefix": "", "max_pages": 40})
    say(cid, f"Project “{name}” is created and selected (see the box at the top).", "text")
    ask_access(cid)
    return cid


def access_pending(cid):
    """True when the address-and-login form is already waiting in the chat (so it is not asked twice)."""
    return any(m["kind"] == "form" and m.get("name") == "access" for m in state(cid)["msgs"][-12:])


def need_access(cid, password_only=False):
    """A job needs the address or login. A form that is still waiting (an old one the tester could not submit, for example because the server restarted) is replaced by a fresh one at the bottom of the chat."""
    c0 = API.conn(cid) or {}
    if c0.get("url") and not c0.get("email") and c0.get("auth") != "none" and not access_pending(cid):
        return decide_access(cid, c0["url"])                          # an address but no login decision yet: look at the site, ask for a login only if it needs one
    if access_pending(cid):
        with LOCK:
            for m in state(cid)["msgs"]:
                if m["kind"] == "form" and m.get("name") == "access":
                    m.update(kind="text", text="(an older address and login form: replaced by the new one below)", fields=[], buttons=[])
        save(cid)
        say(cid, "I still do not have the website address and login: nothing was saved yet (an earlier Save may not have reached me). Please fill in this form and press Save.", "text")
    ask_access(cid, password_only=password_only)


def ask_access(cid, password_only=False, login_only=False):
    c = API.conn(cid)
    if not password_only and not login_only and not c.get("url"):
        say(cid, "What is the website address? I will look at the site myself and ask for a login only if it needs one.", "form", name="access",
            fields=[{"name": "url", "label": "Website address", "placeholder": "https://www.example.com", "value": ""}], submit="Check the site")
        return
    fields = [{"name": "url", "label": "Website address", "placeholder": "https://www.example.com", "value": c.get("url", "")},
              {"name": "email", "label": "Test login: email or user name", "placeholder": "tester@company.com", "value": c.get("email", "")},
              {"name": "password", "label": "Test login password", "type": "password", "note": "By default kept in memory only: after a restart I ask again."},
              {"name": "remember", "label": "Remember it on this computer, so I never ask again (saved in the .env file, which git never uploads)", "type": "checkbox"},
              {"name": "public", "label": "This site has no login: test what every visitor sees (leave the login empty)", "type": "checkbox"},
              {"name": "allowed", "label": "For a site without a login: I own it, or I have permission to test it", "type": "checkbox"}]
    if login_only:
        fields = [f for f in fields if f["name"] not in ("public", "allowed")]
    say(cid, "To test the site I need its address and a login I may use." if not password_only and not login_only else "Please give me a login I may use on this site." if login_only else "The server was restarted, so I need the password again. Tick “Remember it” and I will not ask again.",
        "form", name="access", fields=fields, submit="Save")


def _close_access_forms(cid):
    with LOCK:
        for m in state(cid)["msgs"]:                                   # never delete a message: the browser counts them, so the list may only grow
            if m["kind"] == "form" and m.get("name") == "access":
                m.update(kind="text", text="(the address and login form: done)", fields=[], buttons=[])
    save(cid)


def decide_access(cid, url):
    """Only the address is known. Open the front page like a visitor and tell the tester what I found: no login needed, a login that is optional, or a login that is required."""
    import loginprobe
    c = dict(API.conn(cid))
    c.update(url=url, auth="")
    API.save_conn(c, "")
    _close_access_forms(cid)
    say(cid, f"Looking at {discover.host_of(url)} like a visitor to see whether it has a login…", "text")
    res = loginprobe.probe(url)
    audit(cid, "login_probe", f"{url} -> {res['verdict']}: {res['reason']}", "atlas")
    if res["verdict"] == "unreachable":
        c.update(url="")
        API.save_conn(c, "")
        say(cid, f"I could not open {url}: {res['reason']}. Please check the address and try again.", "text")
        return ask_access(cid)
    yes = "Test it as a visitor (I own it or have permission)"
    if res["verdict"] == "required":
        say(cid, f"This site asks for a login before it shows its pages ({res['reason']}). Give me a login I may use.", "text")
        return ask_access(cid, login_only=True)
    if res["verdict"] == "optional":
        say(cid, f"{res['reason'].capitalize()}. I can test everything a visitor sees without any login. Add a login only if you also want the signed-in part tested.", "text",
            buttons=[btn(yes, "access_public", "pri"), btn("I have a login to add", "access_login")])
    else:
        say(cid, f"I found no login on {discover.host_of(url)}: {res['reason']}. I will test what every visitor sees.", "text",
            buttons=[btn(yes, "access_public", "pri"), btn("It does have a login: I will add one", "access_login")])


def access_public(cid):
    """The tester confirmed (by pressing the button) that the site is theirs or tested with permission: test it as a visitor."""
    c = dict(API.conn(cid))
    c.update(email="", auth="none")
    API.save_conn(c, "")
    audit(cid, "public_site_allowed", c["url"], "tester")
    say(cid, f"Address saved for {c['name']}: tested as a visitor, no login.", "text", who="user")
    if state(cid)["suite"] or docs_of(cid):
        say(cid, "Ready. Tell me what to test, or press a button below.", "text")
    else:
        ask_docs(cid)


def submit_access(cid, v):
    url = re.sub(r"\s+", "", v.get("url") or "")
    if url and not url.startswith(("http://", "https://")) and re.match(r"^[A-Za-z0-9][A-Za-z0-9.-]*\.[A-Za-z]{2,}(:\d+)?(/|$)", url):
        url = "https://" + url                                         # a bare address like my-site.example.com is enough: https:// is added
    if not url.startswith(("http://", "https://")):
        say(cid, "That does not look like a website address. Type it like https://your-site.example.com")
        return ask_access(cid)
    if not any(k in v for k in ("email", "password", "public")):          # only the address was given: find out myself whether the site has a login
        return decide_access(cid, url.rstrip("/"))
    on, c = lambda k: v.get(k) in (True, "true", "on", 1, "1"), dict(API.conn(cid))
    public = on("public") and not (v.get("email") or v.get("password"))
    if public and not on("allowed"):
        say(cid, "Testing sends many requests to a site. For a site without a login, please tick that you own it or have permission to test it.")
        return ask_access(cid)
    c.update(url=url.rstrip("/"), email=(v.get("email") or "").strip(), auth="none" if public else "")
    if public:
        audit(cid, "public_site_allowed", c["url"], "tester")
    remembered = ""
    if v.get("remember") in (True, "true", "on", 1, "1") and v.get("password") and c["email"]:
        pref = "PROJ_" + re.sub(r"[^A-Z0-9]+", "_", c["id"].upper()).strip("_")
        try:
            core_write_env({f"{pref}_ADMIN_EMAIL": c["email"], f"{pref}_ADMIN_PASSWORD": v["password"]})
            c["cred_prefix"] = pref
            remembered = f" Remembered on this computer ({pref}_ADMIN_… in the git-ignored .env): I will not ask again after a restart."
        except (ValueError, OSError) as exc:
            remembered = f" I could not save it ({exc}); it stays in memory until the server restarts."
    API.save_conn(c, v.get("password") or "")
    try:
        if c["email"] and v.get("password") and remembered.startswith(" Remembered"):
            hit = next((e for e in vault_list(cid) if e["source"] == "login form"), None)
            vault.save(cid, API.cdir(cid), {"id": hit["id"] if hit else "", "label": "Test login", "kind": "login", "username": c["email"], "secret": v["password"], "source": "login form"})
        elif c["email"]:
            hit = next((e for e in vault_list(cid) if e["source"] == "login form"), None)
            vault.save(cid, API.cdir(cid), {"id": hit["id"] if hit else "", "label": "Test login", "kind": "login", "username": c["email"], "secret": "", "source": "login form"})
    except (ValueError, OSError):
        pass
    s = state(cid)
    with LOCK:
        for m in s["msgs"]:                                            # never delete a message: the browser counts them, so the list may only grow
            if m["kind"] == "form" and m.get("name") == "access":
                m.update(kind="text", text="(the address and login form: done)", fields=[], buttons=[])
    save(cid)
    say(cid, f"Address saved for {c['name']}: a site without a login." if public else f"Address and login saved for {c['name']}.{remembered}", "text", who="user")
    if state(cid)["suite"] or docs_of(cid):
        say(cid, "Ready. Tell me what to test, or press a button below.", "text")      # a project that already has a suite or documents is never taken back to the first question
    else:
        ask_docs(cid)


def _code_ctx(cid):
    d = load_json(API.cdir(cid) / "discovery.json", {})
    pages = []
    for sc in d.get("screens", []):
        pth = norm_path(sc.get("path", "")) if sc.get("path") else ""
        if pth and pth not in pages and "{" not in pth:
            pages.append(pth)
    return (API.conn(cid) or {}).get("url", ""), td_values(cid), pages[:10]


def code_for(cid, item_id):
    """Playwright code of one suite item: {code, helpers, note}."""
    item = next((i for i in state(cid)["suite"] if i["id"] == item_id), None)
    if not item:
        raise ValueError("no such test")
    base, vals, pages = _code_ctx(cid)
    rows = [r for r in structured(cid) if r.get("item") == item_id] if item["type"] in ("api", "apiwrite", "apidoc") else None
    code, note = codegen.item_code(item, rows, pages)
    cases = rows if rows is not None else [r for r in structured(cid) if r.get("item") == item_id]
    summary = {"title": item.get("title", ""), "type": item.get("type", ""), "promise": item.get("promise", ""), "priority": item.get("priority", ""), "variant": item.get("variant", ""),
               "preconditions": item.get("preconditions", ""), "expected": item.get("expected", ""), "test_data": item.get("test_data", ""),
               "steps": item.get("steps_text") or (steps_text(item.get("steps", [])) if item.get("steps") else []), "writes": bool(item.get("writes")),
               "cases": [{"id": r["id"], "scenario": r.get("scenario", ""), "expected": r.get("expected", ""), "variant": r.get("variant", "")} for r in cases[:60]] if item["type"] != "flow" else []}
    return {"code": code, "helpers": codegen.helpers(base, vals), "note": note, "summary": summary}


def code_file(cid):
    """One runnable pytest file with every browser scenario, API check and page check of the project."""
    base, vals, pages = _code_ctx(cid)
    parts, names = [codegen.helpers(base, vals)], set()
    for item in state(cid)["suite"]:
        rows = [r for r in structured(cid) if r.get("item") == item["id"]] if item["type"] in ("api", "apiwrite", "apidoc") else None
        code, _ = codegen.item_code(item, rows, pages)
        code = re.sub(r"^PAGES = .*\n", "", code, flags=re.M) if "PAGES =" in "".join(parts[1:]) else code
        if code.strip() and code not in names:
            names.add(code)
            parts.append(f"# ---- {item['id']}: {item['title']}\n{code}")
    return "\n\n".join(parts) + "\n"


def vault_list(cid):
    return vault.listing(cid, API.cdir(cid))


def vault_save(cid, e):
    out = vault.save(cid, API.cdir(cid), e)
    audit(cid, "credential_saved", f"“{out['label']}” ({out['kind']})", "tester")
    return out


def vault_delete(cid, eid):
    vault.remove(cid, API.cdir(cid), eid)
    audit(cid, "credential_removed", eid, "tester")
    return {"ok": True}


def vault_reveal(cid, eid):
    audit(cid, "credential_revealed", eid, "tester")
    return {"secret": vault.secret_of(cid, API.cdir(cid), eid)}


def need_secret(cid, label):
    """A step needs a secret value (password, key, code). Look in the vault first and ask whether to use what is saved; otherwise ask the tester to type it. Returns the value or None (skip)."""
    if unattended(cid):
        m = vault.match(cid, API.cdir(cid), label)
        return vault.secret_of(cid, API.cdir(cid), m["id"]) if m else None
    m = vault.match(cid, API.cdir(cid), label)
    if m:
        who = f" ({m['username']})" if m.get("username") else ""
        k = choose(cid, f"This step needs “{label}”. I have “{m['label']}”{who} saved in the Credentials tab. Use it?",
                   [f"Yes, use “{m['label']}”", "No, I will type another one", "Skip this test"], title="A saved credential matches")
        if k == 0:
            vault.touch(API.cdir(cid), m["id"])
            audit(cid, "credential_used", f"“{m['label']}” for “{label}”", "tester")
            return vault.secret_of(cid, API.cdir(cid), m["id"])
        if k != 1:
            return None
    say(cid, f"This step needs “{label}” and I have nothing saved for it. Type it here (it is never shown in the chat).", "form", name="secret",
        fields=[{"name": "value", "label": label, "type": "password"}, {"name": "save", "label": "Save it in the Credentials tab so I can offer it next time (kept in the git-ignored .env)", "type": "checkbox"}],
        submit="Use it")
    op_detail(cid, f"Waiting for you: type “{label}”")
    cmd = _wait(cid)
    if cmd.get("cmd") != "secret" or not cmd.get("value"):
        return None
    if cmd.get("save"):
        vault.save(cid, API.cdir(cid), {"label": label, "kind": vault.kind_of(label), "secret": cmd["value"], "source": "asked during a test"})
        audit(cid, "credential_saved", f"“{label}” (asked during a test)", "tester")
    return cmd["value"]


def need_code(cid, label, attempt=0):
    """The site wants a 6-digit code after the password. Order: an authenticator key saved in the Credentials tab (Atlas makes the code itself), a fixed code saved there, then ask the tester."""
    folder = API.cdir(cid)
    if attempt == 0:
        key = vault.find_kind(cid, folder, "authenticator key", (API.creds(API.conn(cid) or {"id": cid}) or ("",))[0])
        if key:
            try:
                code = vault.totp(vault.secret_of(cid, folder, key["id"]))
                vault.touch(folder, key["id"])
                say(cid, f"The site asked for a 6-digit code. I made it from the authenticator key saved as “{key['label']}” (the Credentials tab).", "text")
                return code
            except Exception:                                          # noqa: BLE001
                say(cid, "The authenticator key saved in the Credentials tab is not a valid key, so I ask you for the code.", "text")
    if unattended(cid):
        return None
    fixed = vault.find_kind(cid, folder, "otp / pin")
    if fixed and attempt == 0:
        k = choose(cid, f"The site asks for a 6-digit code after the password. I have a code saved as “{fixed['label']}”. Use it?", [f"Yes, use “{fixed['label']}”", "No, I will type the code", "Skip"], title="The site wants a second step")
        if k == 0:
            vault.touch(folder, fixed["id"])
            return vault.secret_of(cid, folder, fixed["id"])
        if k != 1:
            return None
    say(cid, ("That code was not accepted. " if attempt else "") + "The site now asks for the 6-digit code of the second step (your authenticator app). Type the code you see now: it changes every 30 seconds, so be quick. "
        "If it is a fixed demo code, tick the box and I keep it in the Credentials tab. (You can also save the authenticator KEY there, and I make the codes myself.)", "form", name="secret",
        fields=[{"name": "value", "label": label or "6-digit code"}, {"name": "save", "label": "This code never changes (a demo code): save it in the Credentials tab", "type": "checkbox"}], submit="Use this code")
    op_detail(cid, "Waiting for you: type the 6-digit code from your authenticator app")
    cmd = _wait(cid)
    if cmd.get("cmd") != "secret" or not cmd.get("value"):
        return None
    if cmd.get("save"):
        vault.save(cid, folder, {"label": "Login code (fixed)", "kind": "otp / pin", "secret": cmd["value"], "source": "asked at login"})
        audit(cid, "credential_saved", "a fixed login code", "tester")
    return cmd["value"]


def ask_docs(cid):
    say(cid, "Now give me the documents. The more complete they are, the stronger the test suite I can build.\n\n"
             "• User guide: the whole system, 1-to-1 flow, every screen and step (most important)\n"
             "• Technical document, architecture document, API document: anything else that describes how it should behave", "upload",
        kinds=list(DOC_KINDS.items()), buttons=[btn("No documents, just explore the site", "no_docs")])


def remove_doc(cid, name):
    """Take one document out of the project (its text and the uploaded file). The suite already built is not changed: rebuild it to drop what came from this document."""
    if live(cid):
        return False, "A test run is going on. Stop it first."
    have = docs_of(cid)
    if not any(d["name"] == name for d in have):
        return False, "That document is not in this project."
    save_json(API.cdir(cid) / "docs.json", [d for d in have if d["name"] != name])
    f = API.cdir(cid) / "uploads" / re.sub(r"[^A-Za-z0-9._-]", "_", name)
    if f.is_file():
        f.unlink()
    audit(cid, "document_removed", name, "tester")
    return True, f"Removed {name}. The tests already built stay as they are: press “Rebuild the suite” to build them again without this document."


def add_docs(cid, names, kind="user_guide"):
    got, up, have = [], API.cdir(cid) / "uploads", docs_of(cid)
    op_start(cid, f"Reading {len(names)} document{'s' if len(names) != 1 else ''}", [f"Read {n}" for n in names])
    for i, n in enumerate(names):
        op_step(cid, i, "extracting the text")
        p = up / re.sub(r"[^A-Za-z0-9._-]", "_", n)
        try:
            text = docs_mod.read_doc(p)
            info = docs_mod.describe(p, text)
        except Exception as exc:                                       # noqa: BLE001
            say(cid, f"I could not read {n}: {redact(str(exc), 120)}. Is it a damaged or password-protected file?")
            continue
        have = [d for d in have if d["name"] != n] + [{"name": n, "kind": kind, "text": text, "info": info}]
        got.append((n, info))
    save_json(API.cdir(cid) / "docs.json", have)
    op_end(cid, bool(got), f"{len(got)} of {len(names)} read")
    if got:
        kinds = {d.get("kind", "other") for d in have}
        tips = []
        if "user_guide" not in kinds:
            tips.append("No user guide yet: it is the most important one (the whole flow, 1-to-1).")
        for k in ("technical", "architecture", "api"):
            if k not in kinds:
                tips.append(f"Optional: {DOC_KINDS[k].lower()} (makes the suite stronger).")
        lines = []
        for n, info in got:
            lines.append(("⚠ " if info["warn"] else "✓ ") + f"{n}: " + (f"{info['pages']} pages, " if info["pages"] else "") + f"{info['chars']:,} characters read as {DOC_KINDS.get(kind, kind).lower()}")
            if info["headings"]:
                lines.append("   It covers: " + "; ".join(info["headings"][:6]))
            if info["warn"]:
                lines.append("   " + info["warn"])
        lines += [f"{DOC_KINDS.get(d.get('kind'), 'Document')}: {d['name']}" for d in have if d["name"] not in {n for n, _ in got}]
        say(cid, f"Read {', '.join(n for n, _ in got)}.", "card", title=f"{len(got)} document{'s' if len(got) != 1 else ''} uploaded and read · {len(have)} in total", lines=lines + tips,
            buttons=[btn("Build my test suite", "build", "pri")], kinds=list(DOC_KINDS.items()))


# ------------------------------------------------------------------ building the suite
BRIEF_SYSTEM = ("You are a senior QA lead. You turn product documents into a precise browser test plan. "
                "You never invent screens: you only use addresses and visible labels that appear in the SITE MAP.")
STEPS_HELP = """Steps use only: goto (value=/path), click (target=visible label), fill (target=label/placeholder, value), press (value), expect_text (value), expect_no_text (value),
expect_url (value), expect_visible (target), upload (target=label of a file field, file=pdf|xlsx|docx|csv|txt|png|dxf|dwg), wait (value=seconds).
3 to 10 steps per scenario. Start with goto. Every scenario ends with at least one expect_* step that proves the promise. Use labels exactly as a user sees them.
Never click delete, remove, pay, purchase, send, publish, archive, transfer or invite.
If the guide says a feature needs data first (for example: an order must exist before it can be tracked), the scenario may CREATE test data: use names that start with ATLAS-TEST,
set "writes": true on that scenario, and use upload steps for files. Scenarios that only look, open, search or filter have "writes": false.
Approval or sign-off buttons (Approve, Sign off) may be used in a scenario when the guide describes them: the tester is asked before each such click."""


GAP_JUNK = re.compile(r"no (user guide|documents?|docs?)\b.*(suppl|provid|given)|promised behaviou?rs are inferred|documents? (were|was) not (given|provided)", re.I)


def real_gaps(cid, brief):
    """The 'not covered yet' lines worth showing, and where they come from (documents, or only the AI's own look at the site)."""
    lines = [g for g in (brief or {}).get("gaps", []) if isinstance(g, str) and g.strip() and not GAP_JUNK.search(g)][:8]
    return lines, bool([d for d in docs_of(cid) if d.get("text")])


def _brief_prompt(c, d, tabs, docs, entries, focus=None):
    gap_what = "important things the documents describe that you did NOT write a scenario for" if any(x.get("text") for x in docs or []) else "important parts of the site (pages, forms, features) that you did NOT write a scenario for"
    screens = "\n".join(f"- {s['name']}  {s['path']}" + (f"  (the address does not change: open it by clicking “{s['via']}” in the menu)" if s.get("via") else "") + (f"\n    the page really shows these words (use ONLY these for checks): {' | '.join(s['shows'][:25])}" if s.get("shows") else "") for s in d.get("screens", [])[:70])
    feats = "\n".join(f"- {t['name']}: " + ", ".join(f['name'] for f in t['features'][:8]) for t in tabs[:30])
    found = "\n".join(f"- {e['kind']}: {e['label']} (page {e['path']})" for e in entries[:15])
    head = (f"Write scenarios ONLY for these NEW things on the site (everything else is already tested):\n{focus}\n\n" if focus else "")
    return f"""{head}Product: {c['name']} ({c['url']}).

SITE MAP (pages the tester can open, found by exploring the {"site as a visitor: it has NO login, so never write a sign-in step or a “logged in” precondition" if d.get("public") else "logged-in site"}):
{screens}

API FEATURES SEEN BY TAB:
{feats}

AGENT ENTRY POINTS FOUND:
{found or '(none)'}

{known_bugs_text(c['id'])}{td_block(c['id'])}FORMS (found by OPENING each form read-only, never submitting; use these exact labels):
{forms_text(d) or '(none)'}
TABS (clicked read-only, to see what each one shows):
{tabs_text(d) or '(none)'}
A scenario that creates something must fill EVERY field its form needs (a Client or Project field usually has to be chosen or typed: write {{"do":"fill","target":"Client","value":"ATLAS-TEST Client"}}), then press the form's OWN submit button by its exact label, then check the result on the page that follows.

DOCUMENTS (the user guide is the main source; the others add detail):
{docs_mod.pack(docs) or '(no documents were given: base everything on the site map)'}

Write the test plan as JSON:
{{"summary": "2-3 plain sentences: what this product does and who uses it",
 "scenarios": [   // at most {max(FLOWS_MAX, min(60, 2 * len(d.get("screens", []))))}; the user journeys and screens the documents promise, in the order a user meets them
   {{"id": "S1", "title": "short plain title", "area": "tab or section name = the module", "promise": "the sentence or feature in the documents this checks (short)", "writes": false,
     "priority": "P0 (login, data loss, security) | P1 (core flow) | P2 (normal) | P3 (cosmetic)", "preconditions": "what must be true before (logged in as ..., an order exists ...)",
     "test_data": "data used, or none", "expected": "the expected result in one plain sentence",
     "kind": "positive (the normal, correct use) | negative (wrong or missing input, something not allowed: the product must refuse politely) | edge (very long text, special characters, boundary values, duplicates)",
     "steps": [ {{"do":"goto","value":"/path from the SITE MAP"}}, {{"do":"click","target":"visible label"}}, {{"do":"expect_text","value":"text a user would see"}} ]}} ],
 "gaps": ["{gap_what} (one short line each, at most 8; never write a line about missing documents)"],
 "agent_prompts": [ {{"text": "a realistic question a real user would ask the product's chat agent, taken from the documents", "expect": "what a good answer contains"}} ]   // at most {PROMPTS_MAX}
}}
{STEPS_HELP}
Other people use this site too. Never check a record, a name, a price, a count or a date that is only there today (a guest's booking, "December 2026", "Messages 18"): check headings, labels, column names, buttons and messages, or a record the scenario itself creates.
Coverage rule: for every important form or feature write the normal use (positive). For a form with required fields or limits ALSO write at least one negative scenario (a required field left empty, an invalid value, something the user may not do) and, where it makes sense, one edge scenario (a very long name, special characters like <>&\" and accents, a duplicate name). A negative or edge scenario passes when the product refuses or handles it politely: end it with an expect_text of the error message a user would see, or an expect_no_text of the success message. Mark each scenario with its "kind"."""


def known_bugs_text(cid):
    """Bugs found before, so the next suite re-checks them (a fixed bug that comes back is the most common regression)."""
    try:
        bugs = bugs_of(cid)
    except Exception:                                              # noqa: BLE001
        return ""
    rows = [f"- {b['id']} ({b['status']}, {b['severity']}): {b['title']}" + (f" [{b.get('module')}]" if b.get("module") else "") for b in bugs[-12:] if b.get("confidence") != "unverified"]
    return ("BUGS FOUND BEFORE ON THIS SITE (write one scenario that re-checks each fixed or open bug on its page, so a return of the problem is caught):\n" + "\n".join(rows) + "\n\n") if rows else ""


def forms_text(d):
    """The forms Atlas opened on the site (read-only, never submitted), as text for the AI: exact labels, what is required, the form's own buttons."""
    out = []
    for sc in d.get("screens", []):
        for x in sc.get("deep") or []:
            fields = []
            for b in x.get("boxes", []):
                lab = b.get("label") or b.get("placeholder") or b.get("name")
                fields.append(f"{lab}" + (" (required)" if b.get("required") else "") + (f" [choose one of: {', '.join(b['options'][:5])}]" if b.get("options") else (f" [placeholder: {b['placeholder']}]" if b.get("placeholder") and b.get("placeholder") != lab else "")))
            fields += [f"{c['label']} ({c.get('kind') or 'option'})" for c in x.get("checks", [])]
            btns = [b["text"] for b in x.get("btns", []) if b.get("inDialog") and b["text"] and not re.search(r"^close", b["text"], re.I)]
            files = [f.get("label") or f.get("name") or "file" for f in x.get("files", [])]
            out.append(f"- On {sc['path']}, the button “{x['via']}” opens a form. Fields: {'; '.join(fields[:15]) or 'none'}{' and more' if len(fields) > 15 else ''}." + (f" File fields: {', '.join(files)}." if files else "") + (f" The form's own buttons: {', '.join(btns)}." if btns else ""))
    return "\n".join(out[:25])


def tabs_text(d):
    out = []
    for sc in d.get("screens", []):
        if sc.get("tabs"):
            out.append(f"- On {sc['path']} there are tabs: " + "; ".join(f"“{t['name']}”" + (f" (shows: {', '.join(t['buttons'][:4] + t['fields'][:3])})" if (t["buttons"] or t["fields"]) else "") for t in sc["tabs"]))
    return "\n".join(out[:20])


def td_block(cid):
    v = td_values(cid)
    return ("TEST DATA the tester wants used (write {{name}} in a fill step's value to use one; never invent other data for these):\n" + "\n".join(f"- {k}" for k in v) + "\n\n") if v else ""


def steps_text(steps):
    """The steps as a tester would read them."""
    out = []
    for x in steps:
        d, t, v = x.get("do"), x.get("target"), x.get("value")
        out.append({"goto": f"Open the page {v}", "click": f"Click “{t or v}”", "fill": f"Type “{v}” into {t}", "press": f"Press {v}", "expect_text": f"Check that “{v}” is shown",
                    "expect_no_text": f"Check that “{v}” is NOT shown", "expect_url": f"Check that the address contains {v}", "expect_visible": f"Check that “{t or v}” is visible", "expect_healthy": "Check that the page still works (no crash message, not blank)", "submit_form": "Press the form's main button without filling anything", "expect_refused": "Check that the product refused the empty form (disabled button, an invalid field or a message)", "expect_invalid": f"Check that “{t}” refuses the value (the browser marks it invalid)", "expect_valid": f"Check that “{t}” accepts this value (it is exactly at the allowed limit)",
                    "upload": f"Add a {x.get('file') or ''} file to “{t}”", "wait": f"Wait {v} seconds"}.get(d, f"{d} {t or v or ''}".strip()))
    return out


def _module_code(name):
    w = re.sub(r"[^A-Za-z0-9 ]", "", name or "GEN").split()
    return ("".join(x[0] for x in w[:3]) if len(w) > 1 else (w[0][:3] if w else "GEN")).upper()


def _items_from_brief(brief, prefix="", discovery=None):
    out, counters, g_total, sigs = [], {}, {}, []
    cap = max(FLOWS_MAX, min(60, 2 * len((discovery or {}).get("screens", []))))          # a bigger site gets more scenarios
    for i, sc in enumerate((brief or {}).get("scenarios", [])[:cap]):
        steps = [x for x in sc.get("steps", []) if isinstance(x, dict) and x.get("do") and not (x.get("do") == "goto" and str(x.get("value", "")).startswith("/api/"))]      # an API address is not a page a person can open
        sig = gen_quality.signature(steps)
        if any(gen_quality.similar(sig, old) for old in sigs):             # the AI often writes the same journey twice with new words
            g_total["duplicates"] = g_total.get("duplicates", 0) + 1
            continue
        sigs.append(sig)
        if discovery:
            steps, g = gen_quality.ground(steps, discovery)                  # a check may only name words the real page shows (the AI writes some from memory)
            steps = gen_quality.with_a_check(steps, discovery)
            for k, v in g.items():
                if isinstance(v, int):
                    g_total[k] = g_total.get(k, 0) + v
        if not steps:
            continue
        mod = sc.get("area") or "General"
        code = _module_code(mod)
        counters[code] = counters.get(code, 0) + 1
        pr = str(sc.get("priority") or "P2")[:2].upper()
        out.append({"id": f"{prefix}{sc.get('id') or 'S' + str(i + 1)}", "tc": f"{'NEW-' if prefix else ''}TC-{code}-{counters[code]:03d}", "type": "flow",
                    "title": sc.get("title") or "Scenario", "area": mod, "promise": sc.get("promise", ""), "writes": bool(sc.get("writes")), "steps": steps,
                    "priority": pr if pr in ("P0", "P1", "P2", "P3") else "P2", "preconditions": sc.get("preconditions") or "Logged in with the test account",
                    "test_data": sc.get("test_data") or "none", "expected": sc.get("expected") or sc.get("promise") or "The checks in the last steps pass",
                    "steps_text": steps_text(steps), "new": bool(prefix),
                    "variant": variant_of(f"{sc.get('title', '')} {sc.get('promise', '')}", sc.get("kind"))})
    if isinstance(brief, dict) and g_total:
        brief["grounding"] = g_total
    return out


def reground_suite(cid):
    """Clean the scenarios already in the suite: every expected word is compared with the real pages (no AI, nothing is run). Returns the counts."""
    d = load_json(API.cdir(cid) / "discovery.json", None) or {}
    s = state(cid)
    before = gen_quality.metrics(s["suite"], d)
    total = {}
    for it in s["suite"]:
        if it.get("type") != "flow" or not it.get("steps"):
            continue
        steps, g = gen_quality.ground(it["steps"], d)
        steps = gen_quality.with_a_check(steps, d)
        for k, v in g.items():
            if isinstance(v, int):
                total[k] = total.get(k, 0) + v
        if steps != it["steps"]:
            it["steps"], it["steps_text"] = steps, steps_text(steps)
            it["regrounded"] = int(time.time())
    save(cid)
    return {"before": before, "after": gen_quality.metrics(s["suite"], d), "changes": total, "no_ground_truth": not gen_quality.has_ground_truth(d)}


def edge_items(cid, d, have):
    """Edge and boundary scenarios from the fields the explorer saw (no AI). `have` = items already in the suite, so nothing is added twice."""
    seen = {i.get("title") for i in have}
    n = sum(1 for i in have if str(i.get("id", "")).startswith("EDGE-"))
    out = []
    for it in edgegen.make_items(d) + edgegen.make_role_items(d) + edgegen.make_negative_items(d):
        if it["title"] in seen:
            continue
        n += 1
        out.append({"id": f"EDGE-{n}", "tc": f"TC-EDG-{n:03d}", **it, "steps_text": steps_text(it["steps"]), "new": False})
    return out


def build_suite(cid, progress):
    c = API.conn(cid)
    email, pw = API.creds(c)
    if not (c.get("url") and email and pw):
        need_access(cid, password_only=bool(c.get("url")))
        raise RuntimeError("the address and login are needed first - fill the form in the chat")
    docs0 = docs_of(cid)
    op_start(cid, "Building your test suite", ["Explore the site like a user (read-only)", f"Read {len(docs0)} document{'s' if len(docs0) != 1 else ''}", "Write test cases from the documents (the AI part)", "Put the test suite together"])
    say(cid, "Starting. First I explore the site like a user would (read-only) so I know every page and API.", "text")
    progress("Exploring the site")
    op_step(cid, 0, "opening pages and watching which APIs they call")
    _plain = progress

    def progress(m, _p=_plain):                                       # noqa: F811  (keeps the job log AND the banner up to date)
        _p(m)
        op_step(cid, 0, str(m)[:90])
    progress.emit, progress.shot = _plain.emit, _plain.shot
    _explore(cid, c, progress)
    d = load_json(API.cdir(cid) / "discovery.json", None)
    tabs = atlas_mod.build(d["endpoints"], d["screens"], load_json(API.cdir(cid) / "overrides.json", {}))
    entries = agents.detect(d["screens"], d["endpoints"])
    one_page = len(d["screens"]) <= 1
    menu_site = any(x.get("via") for x in d["screens"])                 # pages opened by clicking the menu: such sites often load all data in one call, so few calls is normal
    thin = (len(d["screens"]) >= 6 and len(d["endpoints"]) < len(d["screens"]) and not menu_site) or one_page
    say(cid, f"Explored: {len(d['screens'])} pages, {len(d['endpoints'])} API calls, {len(entries)} places an agent can be started."
        + (" Only ONE page was found, and its calls look like the login page's own. The login may not have worked, or the site shows no menu. Check the login in the Credentials tab, then explore again. I will not trust this map." if one_page else
           " That is fewer API calls than pages, which usually means the site loaded slowly while I looked. Say “rebuild the suite” to explore again before you rely on this map." if thin else
           (" The pages open by clicking the menu (their address does not change) and share very few API calls, which is normal for a single-page app that loads its data once." if menu_site and len(d["endpoints"]) < len(d["screens"]) else "")), "text",
        **({"buttons": [btn("Explore again (rebuild the suite)", "build", "pri")]} if thin else {}))
    ask_other_hosts(cid, d)
    brief, docs = None, docs_of(cid)
    op_step(cid, 0, f"done: {len(d['screens'])} pages, {len(d['endpoints'])} API calls")
    op_step(cid, 1, ", ".join(f"{x['name']} ({max(1, len(x['text']) // 1000)}k characters)" for x in docs) or "no documents: the suite is built from the site only")
    if brain.available():
        progress("Reading the documents and writing the scenarios")
        op_step(cid, 2, "the AI is reading your documents and writing scenarios. This usually takes 1 to 5 minutes: nothing is stuck")
        say(cid, f"Now I read {len(docs)} document{'s' if len(docs) != 1 else ''} and write step-by-step scenarios from what they promise. This takes a few minutes: the banner above shows what I am doing.", "text")
        try:
            brief = brain.ask_json(_brief_prompt(c, d, tabs, docs, entries), BRIEF_SYSTEM)
        except Exception as exc:                                      # noqa: BLE001
            say(cid, f"The AI part failed ({redact(str(exc), 160)}), so I will build the suite from the site only.", "text")
    else:
        say(cid, "The AI part is not available on this computer, so I build the suite from the site only.", "text")
    op_step(cid, 3, "grouping API checks and adding the scenarios")
    suite = []
    cases = testgen.make_cases(tabs, public=d.get("public"), keep=API.cdir(cid))
    for t in tabs:
        ids = [x["id"] for x in cases if x["tab"] == t["name"]]
        if ids:
            suite.append({"id": f"API-{slug(t['name'])}", "type": "api", "title": f"API checks: {t['name']}", "area": t["name"], "cases": ids, "n": len(ids)})
    for t in tabs:
        eps = [e["key"] for f in t["features"] for e in f["endpoints"] if apiagent.testable(e) == ""]
        if eps:
            wc = apiagent.make_cases([e for f in t["features"] for e in f["endpoints"] if e["key"] in eps])
            suite.append({"id": f"APIW-{slug(t['name'])}", "type": "apiwrite", "title": f"API create/update tests: {t['name']}", "area": t["name"], "endpoints": eps, "n": len(wc),
                          "writes": True, "promise": "calls that save data refuse bad input politely" + ("" if d.get("public") else " and need a login")})
    shown = [sc for sc in d["screens"] if not sc.get("error") and sc.get("path")]
    if shown:
        suite.append({"id": "PAGE-quality", "type": "pagecheck", "title": "Page quality: fits phone and tablet, accessibility (axe-core), Core Web Vitals, load time, console errors", "area": "Whole site",
                      "n": min(len(shown), pagecheck.MAX_PAGES), "promise": "every page works on small screens and for screen readers, loads fast and has a clean console"})
    if shown:
        suite.append({"id": "SITE-health", "type": "sitecheck", "title": "Site health and browser security: broken links, pictures, headings, email fields, phone menu, https, security headers, cookies", "area": "Whole site",
                      "n": min(len(shown), sitecheck.MAX_PAGES), "promise": "no link leads nowhere, every picture loads, pages have a heading and a description, and the menu works on a phone; the site uses https, sends the browser-protection headers and keeps its cookies safe"})
    if shown:
        suite.append({"id": "AUTH-security", "type": "authcheck", "title": "Login security: wrong passwords again and again, and wrong second-step codes", "area": "Whole site",
                      "n": authcheck.MAX_WRONG + authcheck.MAX_CODES + 4, "promise": "a wrong password or a wrong code never lets anybody in, never crashes the sign-in, and repeated guessing gets slowed down or blocked"})
    if shown and role_logins(cid, API.creds(API.conn(cid))[0]):
        suite.append({"id": "ROLES-compare", "type": "rolecheck", "title": "Role comparison: every saved user opens the same screens, and nobody sees more than they should", "area": "Whole site",
                      "n": min(len(shown), rolecheck.MAX_SCREENS), "promise": "a lower role cannot open admin screens, and no role gains or loses a screen without anyone noticing"})
    if shown:
        suite.append({"id": "XB-compare", "type": "crossbrowser", "title": "Cross-browser: pages look and behave the same in Firefox and Safari (WebKit)", "area": "Whole site", "n": min(len(shown), crossbrowser.MAX_PAGES) * 2,
                      "promise": "no page works only in Chrome"})
        suite.append({"id": "VIS-compare", "type": "visual", "title": "Visual comparison: pages look the same as last time", "area": "Whole site", "n": min(len(shown), crossbrowser.MAX_PAGES),
                      "promise": "an unplanned change in how a page looks is caught"})
    suite += _items_from_brief(brief, "", d)
    suite += edge_items(cid, d, suite)
    chat = next((e for e in entries if e["kind"] == "chat"), None)
    if chat:
        pl = agents.plan(chat)
        mine = [{"key": f"doc{i}", "label": "From the documents", "text": p["text"], "expect": p.get("expect", "")} for i, p in enumerate((brief or {}).get("agent_prompts", [])[:PROMPTS_MAX])]
        base = [{"key": v["key"], "label": v["label"], "text": v["text"], "expect": v.get("expect", "")} for v in pl["variants"] if v.get("on")]
        prompts = (mine + base)[:8]
        suite.append({"id": "AGENT-chat", "type": "agent", "title": f"Agent chat: {chat['label']} ({len(prompts)} prompts)", "area": chat["tab"], "entry": chat["id"], "prompts": prompts})
    for n, wf in enumerate([e for e in entries if e["kind"] == "workflow"][:6]):               # every staged workflow of the site is its own test, not only the first
        suite.append({"id": "AGENT-workflow" if n == 0 else f"AGENT-workflow-{n + 1}", "type": "workflow", "title": f"Workflow: {wf['label'][:70]}", "area": wf["tab"], "entry": wf["id"]})
    try:
        more, said = studio_ext.suite_items(cid, {"c": c, "d": d, "email": email, "pw": pw}, progress)
        suite += more
        if said:
            say(cid, said, "text")
    except Exception as exc:                                       # noqa: BLE001
        say(cid, f"I could not read the playbooks and roles ({redact(str(exc).splitlines()[0] if str(exc) else type(exc).__name__, 140)}). The rest of the suite is ready; say “find playbooks” to try again.", "text")
    s = state(cid)
    s["suite"], s["brief"] = suite + explorer_ext.kept(s["suite"]), brief
    s["doc_sig"], s["updates"] = _doc_sig(cid), 0
    save(cid)
    try:
        build_doc_api_items(cid)                                   # API calls the technical document names and the site map does not know
        suite = state(cid)["suite"]
    except Exception:                                              # noqa: BLE001
        pass
    _suite_card(cid, suite, brief)
    return {"items": len(suite)}


def ask_other_hosts(cid, d):
    """The pages use an API on an address of another owner (shop.com asks xyz.onrender.com). It is listed, and tested only after the tester says that it is theirs."""
    c = API.conn(cid) or {}
    asked = set(c.get("api_hosts") or []) | set(c.get("not_api_hosts") or [])
    new = [(h, o) for h, o in (d.get("other_hosts") or {}).items() if h not in asked][:4]
    for h, o in new:
        say(cid, f"The pages also get data from {h} ({o['calls']} call{'s' if o['calls'] != 1 else ''}, for example {o['example']}). I have not tested it, because its address does not belong to this site. Is it this product's own API, and may I test it?",
            "card", title="An API on another address", lines=[f"Address: {h}", "Yes: I explore the site again and test those calls too (reading only, unless you allow test records).", "No: I leave it alone and never ask again."],
            buttons=[btn("Yes, it is ours: test it", "api_host_yes", "pri", host=h), btn("No, leave it alone", "api_host_no", host=h)])


def answer_other_host(cid, host, yes):
    c, d = dict(API.conn(cid) or {}), load_json(API.cdir(cid) / "discovery.json", None) or {}
    if host not in (d.get("other_hosts") or {}):
        return False
    key, drop = ("api_hosts", "not_api_hosts") if yes else ("not_api_hosts", "api_hosts")
    c[key] = sorted(set(c.get(key) or []) | {host})
    c[drop] = [h for h in c.get(drop) or [] if h != host]
    API.save_conn(c)
    audit(cid, "api_host_allowed" if yes else "api_host_refused", host, "tester")
    say(cid, f"OK: {host} belongs to this product. Press “Rebuild the suite” and I test its calls too." if yes else f"OK: I leave {host} alone.", "text", **({"buttons": [btn("Rebuild the suite", "build", "pri")]} if yes else {}))
    return True


def _explore(cid, c, progress):
    """Look at the site (read-only). A temporary network problem is retried; a wrong password is not."""
    for w in (0,) + RETRY_WAITS:
        if w:
            say(cid, f"The site did not answer. Trying again in {w} seconds.", "text")
            _nap(cid, w)
        try:
            return API.do_discover(c, False, True)(progress)
        except Exception as exc:                                       # noqa: BLE001
            if not TRANSIENT.search(str(exc)) or w == RETRY_WAITS[-1]:
                raise


def _api_note(cid, api_groups):
    """'0 API groups' alone reads like 'no API found'. When exploring did see calls, say what they were and why none became a check."""
    eps = load_json(API.cdir(cid) / "discovery.json", {}).get("endpoints") or []
    if api_groups or not eps:
        return []
    names = ", ".join(sorted({e["path"].split("?")[0].rstrip("/").rsplit("/", 1)[-1] or e["path"] for e in eps})[:6])
    if all(str(e.get("method", "GET")).upper() != "GET" for e in eps):
        why = "all of them are POST calls (the page sending something in the background, such as tracking or cookie consent). Testing them would write data on the site, so I made no API check. Add the API document and I write them with care"
    else:
        why = "none of them could be turned into a safe check. Add the API document and I write them from it"
    return [f"APIs: while exploring I saw {len(eps)} call{'s' if len(eps) != 1 else ''} ({names}); {why}."]


def _suite_card(cid, suite, brief):
    n = {k: sum(1 for i in suite if i["type"] == k) for k in ("api", "flow", "agent", "workflow")}
    checks = sum(i.get("n", 0) for i in suite if i["type"] == "api")
    gaps, has_docs = real_gaps(cid, brief)
    say(cid, "Your test suite is ready.", "card", title="Test suite",
        lines=([brief["summary"]] if brief and brief.get("summary") else [])
        + _api_note(cid, n["api"])
        + [f"{n['api']} API groups ({checks} checks), {n['flow']} step-by-step scenarios, {n['agent']} agent chat test, {n['workflow']} staged workflow" + (f", {sum(1 for i in suite if i['type'] == 'playbook')} playbook runs (each asks before it spends money)" if any(i["type"] == "playbook" for i in suite) else "")]
        + ([f"Checked every expected word against the real pages: {brief['grounding'].get('kept', 0)} confirmed, {brief['grounding'].get('converted', 0) + brief['grounding'].get('fixed', 0)} corrected, {brief['grounding'].get('dropped', 0)} removed because the page never shows them"]
           if brief and brief.get("grounding", {}).get("checked") else [])
        + [f"{i + 1}. {x['title']}" for i, x in enumerate(suite)][:40]
        + ([f"Not covered yet ({'from the documents' if has_docs else 'my own list from exploring the site; no documents were given'}): {g}" for g in gaps] if brief else [])
        + ["You can start everything, or tell me what to test, for example: “test the Rules tab” or “check the new features”."],
        buttons=[btn("Start testing everything", "run", "pri"), btn("Documents versus the application", "gap_report"), btn("Rebuild the suite", "build")])


# ------------------------------------------------------------------ what is new on the site
def _screen_keys(d):
    return {s["path"]: s["name"] for s in d.get("screens", [])}


def _ep_keys(d):
    return {f"{e['method']} {e['path']}" for e in d.get("endpoints", [])}


def check_changes(cid, progress):
    c = API.conn(cid)
    email, pw = API.creds(c)
    if not (email and pw):
        need_access(cid, password_only=True)
        raise RuntimeError("the login is needed first")
    f = API.cdir(cid) / "discovery.json"
    old = load_json(f, None)
    if not old:
        say(cid, "I have no earlier picture of this site to compare with. Build the test suite first.", "text", buttons=[btn("Build my test suite", "build", "pri")])
        return {}
    say(cid, "Looking at the site again (read-only) to see what changed since the suite was built.", "text")
    save_json(API.cdir(cid) / "discovery.prev.json", old)
    _explore(cid, c, progress)
    new = load_json(f, None)
    dff = impact.diff(old, new)
    if not impact.total(dff):
        say(cid, "Nothing new: the pages and APIs are the same as when the suite was built.", "text")
        return {"changes": 0}
    tabs = atlas_mod.build(new["endpoints"], new["screens"], load_json(API.cdir(cid) / "overrides.json", {}))
    cmap = {x["id"]: x["endpoint"] for x in testgen.make_cases(tabs, public=d.get("public"), keep=API.cdir(cid))}
    hit = impact.impacted(state(cid)["suite"], dff, cmap)
    lines = ([f"New page: {n} ({p})" for p, n in dff["added_pages"].items()] + [f"Page not found anymore: {n} ({p})" for p, n in dff["gone_pages"].items()]
             + [f"Page changed: {v['name']} ({p}): " + impact._page_reason(v)[9:-1] for p, v in dff["changed_pages"].items()]
             + [f"New API call: {k}" for k in dff["added_eps"][:25]] + [f"API call removed: {k}" for k in dff["gone_eps"][:15]] + [f"API call changed: {k}: " + impact._ep_reason(v)[9:-1] for k, v in list(dff["changed_eps"].items())[:15]])
    if hit:
        lines += [f"Existing test affected: {h['title']}: {h['reasons'][0]}" for h in hit[:12]]
    new_n = len(dff["added_pages"]) + len(dff["added_eps"])
    say(cid, "I found changes.", "card", title=f"{new_n} new things, {len(dff['gone_pages']) + len(dff['gone_eps'])} gone, {len(dff['changed_pages']) + len(dff['changed_eps'])} changed · {len(hit)} existing tests affected", lines=lines,
        buttons=([btn("Test the new things" + (" and the affected tests" if hit else ""), "test_new", "pri")] if new_n else []) + ([btn("Re-test the affected tests", "retest_impacted", "" if new_n else "pri")] if hit else []) + [btn("Not now", "not_now")])
    s = state(cid)
    s["pending_new"] = {"pages": dff["added_pages"], "eps": dff["added_eps"], "gone": dff["gone_pages"], "impacted": [h["id"] for h in hit]}
    save(cid)
    return {"changes": impact.total(dff), "impacted": len(hit)}


def build_new_items(cid, progress, new_docs=()):
    """Scenarios and API checks for only what is new, appended to the suite for good (earlier additions stay as normal tests). Each update gets its own id prefix (U1-, U2-, …)."""
    s = state(cid)
    pend = s.get("pending_new") or {}
    c = API.conn(cid)
    d = load_json(API.cdir(cid) / "discovery.json", None)
    tabs = atlas_mod.build(d["endpoints"], d["screens"], load_json(API.cdir(cid) / "overrides.json", {}))
    entries = agents.detect(d["screens"], d["endpoints"])
    n = s["updates"] = s.get("updates", 0) + 1
    prefix = f"U{n}-"
    for i in s["suite"]:
        i["new"] = False                                              # what an earlier update added is a normal test now
    new_items = []
    eps = set(pend.get("eps", []))
    cases = [x for x in testgen.make_cases(tabs, public=d.get("public"), keep=API.cdir(cid)) if any(x["endpoint"] == k for k in eps)]
    if cases:
        new_items.append({"id": f"{prefix}API", "type": "api", "title": f"API checks: {len(cases)} new calls", "area": "new", "cases": [x["id"] for x in cases], "n": len(cases), "new": True})
    focus = "\n".join([f"- new page {n_} at {p}" for p, n_ in pend.get("pages", {}).items()] + [f"- new API call {k}" for k in sorted(eps)[:20]] + [f"- new document {x}" for x in new_docs])
    if focus and brain.available():
        progress("Writing scenarios for the new things")
        try:
            docs = [x for x in docs_of(cid) if x["name"] in set(new_docs)]          # only a NEW document is sent to the AI again: the old ones were read when the suite was built
            brief = brain.ask_json(_brief_prompt(c, d, tabs, docs, entries, focus), BRIEF_SYSTEM)
            have = [gen_quality.signature(i.get("steps", [])) for i in s["suite"] if i["type"] == "flow"]
            titles = {str(i["title"]).strip().lower() for i in s["suite"]}
            for it in _items_from_brief(brief, prefix, d):
                if str(it["title"]).strip().lower() in titles or any(gen_quality.similar(gen_quality.signature(it.get("steps", [])), h) for h in have):
                    continue                                              # the AI wrote a journey the suite already has
                new_items.append({**it, "new": True})
        except Exception as exc:                                      # noqa: BLE001
            say(cid, f"The AI part could not write scenarios for the new things ({redact(str(exc), 120)}); I test their APIs only.")
    s["suite"] += new_items
    s["pending_new"] = None
    save(cid)
    say(cid, f"I added {len(new_items)} new test item{'s' if len(new_items) != 1 else ''} for the new things and start them now.", "text")
    return [i["id"] for i in new_items]


def _doc_sig(cid):
    import hashlib
    return {d["name"]: hashlib.md5(str(d.get("text", "")).encode("utf-8", "ignore")).hexdigest()[:12] for d in docs_of(cid)}


def _best_label(was, added):
    import difflib
    if len(added) == 1:
        return added[0]
    best = max(added, key=lambda a: difflib.SequenceMatcher(None, was.lower(), a.lower()).ratio(), default="")
    return best if best and difflib.SequenceMatcher(None, was.lower(), best.lower()).ratio() >= 0.6 else ""


def apply_site_changes(suite, dff):
    """No AI. A button or label that was renamed on a page is renamed in the steps of the existing tests that use it on that page; a test that opens a page that is gone is
    flagged. Returns (changed, stale): changed = [{item, was, now}], stale = [item ids]."""
    changed, stale = [], []
    renames = {p: {w: _best_label(w, v["added"]) for w in v["removed"] if v["added"]} for p, v in dff["changed_pages"].items()}
    renames = {p: {w: n for w, n in m.items() if n} for p, m in renames.items()}
    gone = {norm_path(p) for p in dff["gone_pages"]}
    for it in suite:
        if it.get("type") != "flow":
            continue
        cur, hit, was_stale = "", [], None
        for st in it.get("steps", []):
            if st.get("do") == "goto":
                cur = norm_path(str(st.get("value") or ""))
                if cur in gone:
                    was_stale = cur
            m = renames.get(cur) or {}
            for f in ("target", "value"):
                v = st.get(f)
                if isinstance(v, str) and v in m and st.get("do") in ("click", "expect_text", "expect_visible", "fill", "expect_no_text"):
                    hit.append({"item": it["id"], "was": v, "now": m[v], "title": it["title"]})
                    st[f] = m[v]
        if hit:
            it["steps_text"] = steps_text(it["steps"])
            it["updated"] = True
            changed += hit
        it["stale"] = f"The page {was_stale} is not on the site any more." if was_stale else ""
        if was_stale:
            stale.append(it["id"])
    return changed, stale


def _ran_before(cid):
    return any(r.get("scope") == "all" for r in _runs_old_to_new(cid))


def update_suite(cid, progress):
    """“Rebuild” without starting again: look at the site again (no AI), keep every test, rename what was renamed, flag what points to a page that is gone, and write tests
    (AI) only for what is new on the site or in a new document. Nothing new = no AI call at all."""
    s = state(cid)
    old = load_json(API.cdir(cid) / "discovery.json", None)
    if not s["suite"] or not old:
        return build_suite(cid, progress)                              # nothing to update yet: the first build is the full one
    c = API.conn(cid)
    email, pw = API.creds(c)
    if not (email and pw):
        need_access(cid, password_only=bool(c.get("url")))
        raise RuntimeError("the address and login are needed first - fill the form in the chat")
    op_start(cid, "Updating your test suite", ["Look at the site again (read-only)", "Compare it with the suite", "Write tests only for what is new"])
    say(cid, "I look at the site again, read-only, and compare it with what I already know. Every test you have stays; I only add what is new and fix what changed.", "text")
    op_step(cid, 0, "opening pages and watching which APIs they call")
    save_json(API.cdir(cid) / "discovery.prev.json", old)
    _explore(cid, c, progress)
    new = load_json(API.cdir(cid) / "discovery.json", None) or old
    op_step(cid, 1, "comparing")
    dff = impact.diff(old, new)
    sig = _doc_sig(cid)
    new_docs = sorted(n for n, h in sig.items() if (s.get("doc_sig") or {}).get(n) != h)
    changed, stale = apply_site_changes(s["suite"], dff)
    prune_generated(cid)
    new_n = len(dff["added_pages"]) + len(dff["added_eps"])
    added = []
    ai_before = brain.USAGE["calls"]
    if new_n or new_docs:
        op_step(cid, 2, f"{new_n} new thing(s)" + (f", {len(new_docs)} new document(s)" if new_docs else ""))
        s["pending_new"] = {"pages": dff["added_pages"], "eps": dff["added_eps"], "gone": dff["gone_pages"], "impacted": []}
        added = build_new_items(cid, progress, new_docs)
    if not any(x.get("id") == "AUTH-security" for x in s["suite"]) and any(x["type"] in ("pagecheck", "sitecheck") for x in s["suite"]):       # a check added after this suite was built: no AI needed
        s["suite"].append({"id": "AUTH-security", "type": "authcheck", "title": "Login security: wrong passwords again and again, and wrong second-step codes", "area": "Whole site",
                           "n": authcheck.MAX_WRONG + authcheck.MAX_CODES + 4, "promise": "a wrong password or a wrong code never lets anybody in, never crashes the sign-in, and repeated guessing gets slowed down or blocked", "new": True})
    s["doc_sig"] = sig
    touched = sorted({x["item"] for x in changed})
    s["last_update"] = {"at": int(time.time()), "added": added, "changed": touched, "stale": stale}
    save(cid)
    op_end(cid, True)
    ai = brain.USAGE["calls"] - ai_before
    lines = []
    if added:
        lines.append(f"{len(added)} new test item{'s' if len(added) != 1 else ''} added for {new_n} new thing{'s' if new_n != 1 else ''} on the site" + (f" and {len(new_docs)} new document{'s' if len(new_docs) != 1 else ''}" if new_docs else "") + ".")
    for x in changed[:8]:
        lines.append(f"Updated: {x['title'][:60]}: “{x['was']}” is now called “{x['now']}” on the page.")
    if len(changed) > 8:
        lines.append(f"…and {len(changed) - 8} more renamed labels.")
    if stale:
        lines.append(f"{len(stale)} test{'s' if len(stale) != 1 else ''} open a page that is not on the site any more: {', '.join(stale[:6])}. They are kept; look at them before the next run.")
    if dff["gone_eps"]:
        lines.append(f"{len(dff['gone_eps'])} API call{'s' if len(dff['gone_eps']) != 1 else ''} not seen any more (their checks will say so).")
    if not lines:
        lines = ["Nothing is new or changed: the suite is up to date."]
    lines.append(f"{len(s['suite'])} test items in the suite now. AI use: {ai} call{'s' if ai != 1 else ''}" + (" (nothing new to write)." if not ai else "."))
    ids = added + [i for i in touched if i not in added]
    say(cid, "The suite is updated.", "card", title="Suite updated", lines=lines,
        buttons=([btn("Run the new and changed tests", "run_updated", "pri")] if ids else []) + [btn("Re-run the whole suite", "run", "" if ids else "pri"), btn("Start over (rebuild everything)", "build_fresh")])
    return {"added": len(added), "changed": len(changed), "stale": len(stale), "ai_calls": ai}


# ------------------------------------------------------------------ documents versus the real application
GAP_SYSTEM = ("You are a senior QA lead who compares product documents with the real application. "
              "You only use pages that appear in the SITE MAP and test items that appear in the TEST ITEMS list. You never invent either.")


def _gap_file(cid):
    return API.cdir(cid) / "gap_report.json"


def gap_report_of(cid):
    return load_json(_gap_file(cid), None)


def _gap_prompt(c, d, suite, docs):
    screens = "\n".join(f"- {x['name']}  {x['path']}" for x in d.get("screens", [])[:80])
    items = "\n".join(f"- {i['id']} | {i.get('tc', '')} | {i['title']} | area: {i.get('area', '')} | checks: {i.get('promise', '')}" for i in suite[:90])
    return f"""Product: {c['name']} ({c['url']}).

SITE MAP (pages found by exploring the {"site as a visitor: it has NO login, so never write a sign-in step or a “logged in” precondition" if d.get("public") else "logged-in site"}):
{screens}

TEST ITEMS (what the suite tests today):
{items or '(none)'}

DOCUMENTS:
{docs_mod.pack(docs)}

List every feature, page or flow the DOCUMENTS describe, and compare each with the site. Return JSON:
{{"features": [   // at most 40, in the order of the documents
   {{"name": "short plain name", "document": "which document or section describes it", "screen": "the exact path from the SITE MAP that shows this feature, or null if no page matches",
     "covered_by": ["ids of TEST ITEMS that really test this feature; empty list if none"], "note": "one short plain sentence"}} ]}}"""


def docs_vs_app(cid, progress):
    c = API.conn(cid)
    d = load_json(API.cdir(cid) / "discovery.json", None)
    docs = docs_of(cid)
    if not d:
        say(cid, "I have no picture of the site yet. Build the test suite first.", "text", buttons=[btn("Build my test suite", "build", "pri")])
        return {}
    suite = state(cid)["suite"]
    paths = {x["path"]: x["name"] for x in d.get("screens", [])}
    feats = []
    if docs and brain.available():
        progress("Comparing the documents with the application")
        r = brain.ask_json(_gap_prompt(c, d, suite, docs), GAP_SYSTEM, timeout=300)
        ids = {i["id"] for i in suite}
        for f in (r.get("features") or [])[:40]:
            name = (f.get("name") or "").strip()
            if not name:
                continue
            scr = f.get("screen") if f.get("screen") in paths else None
            cov = [i for i in (f.get("covered_by") or []) if i in ids]
            feats.append({"name": name, "document": f.get("document", ""), "screen": scr, "screen_name": paths.get(scr, ""), "covered_by": cov, "note": f.get("note", ""),
                          "status": "missing_in_app" if not scr else ("tested" if cov else "not_tested")})
    used = {f["screen"] for f in feats if f["screen"]}
    if feats:
        undocumented = [{"path": p, "name": n} for p, n in paths.items() if p not in used and p not in ("/", "/login")]
    else:                                                   # no AI or no documents: a plain word check only
        text = " ".join(x.get("text", "") for x in docs).lower()
        undocumented = [{"path": p, "name": n} for p, n in paths.items() if docs and not any(w in text for w in re.findall(r"[a-z]{4,}", n.lower()))]
    rep = {"at": int(time.time()), "features": feats, "undocumented": undocumented, "docs": [x["name"] for x in docs], "pages": len(paths),
           "counts": {k: sum(1 for f in feats if f["status"] == k) for k in ("tested", "not_tested", "missing_in_app")}}
    save_json(_gap_file(cid), rep)
    n = rep["counts"]
    if not feats:
        why = "There are no documents yet, so there is nothing to compare." if not docs else "The AI part is not available on this computer, so I could only do a word check."
        say(cid, why, "card", title="Documents versus the application", lines=[f"{len(undocumented)} page(s) of the site are not mentioned in the documents: " + ", ".join(u["name"] for u in undocumented[:10])] if undocumented else [why])
        return rep
    lines = [f"The documents describe {len(feats)} features: {n['tested']} are tested, {n['not_tested']} exist on the site but have no test, {n['missing_in_app']} were not found on the site."]
    lines += [f"No test yet: {f['name']} ({f['screen_name']})" for f in feats if f["status"] == "not_tested"][:10]
    lines += [f"In the documents but not found on the site: {f['name']}. Ask the team: removed, renamed, or not built?" for f in feats if f["status"] == "missing_in_app"][:10]
    lines += [f"On the site but not in the documents: {u['name']} ({u['path']})" for u in undocumented[:8]]
    say(cid, "Here is how the documents and the real application compare.", "card", title="Documents versus the application", lines=lines,
        buttons=([btn("Write tests for the untested features", "gap_tests", "pri")] if n["not_tested"] else []) + [btn("Start testing everything", "run")])
    return rep


def build_gap_items(cid, progress):
    """Scenarios only for the documented features that exist on the site but have no test yet; appended to the suite."""
    s = state(cid)
    rep = gap_report_of(cid) or {}
    todo = [f for f in rep.get("features", []) if f["status"] == "not_tested"]
    if not todo:
        say(cid, "Every documented feature that exists on the site already has a test.", "text")
        return []
    c = API.conn(cid)
    d = load_json(API.cdir(cid) / "discovery.json", None)
    tabs = atlas_mod.build(d["endpoints"], d["screens"], load_json(API.cdir(cid) / "overrides.json", {}))
    entries = agents.detect(d["screens"], d["endpoints"])
    focus = "\n".join(f"- {f['name']} (page {f['screen']}; the documents say: {f['note'] or f['document']})" for f in todo[:20])
    progress("Writing tests for the untested features")
    brief = brain.ask_json(_brief_prompt(c, d, tabs, docs_of(cid), entries, focus), BRIEF_SYSTEM)
    new_items = _items_from_brief(brief, "GAP-", d)
    for i in new_items:
        i["new"] = True
    s["suite"] = [i for i in s["suite"] if not str(i["id"]).startswith("GAP-")] + new_items
    save(cid)
    say(cid, f"I wrote {len(new_items)} new test case{'s' if len(new_items) != 1 else ''} for the untested features and start them now.", "text")
    return [i["id"] for i in new_items]



def build_negative_items(cid, progress):
    """A second AI round only for NEGATIVE scenarios (bad, missing or oversized input, wrong order, wrong user) on the forms and pages the explorer found."""
    s = state(cid)
    c = API.conn(cid)
    d = load_json(API.cdir(cid) / "discovery.json", None) or {}
    tabs = atlas_mod.build(d.get("endpoints", []), d.get("screens", []), load_json(API.cdir(cid) / "overrides.json", {}))
    entries = agents.detect(d.get("screens", []), d.get("endpoints", []))
    forms = forms_text(d) or "(no forms were seen: use the pages and their buttons)"
    focus = ("Write ONLY negative scenarios (kind: negative), at least 12, about what should be REFUSED: a required field left empty, a value in the wrong format, a value that is too long or too short, "
             "a duplicate name, an action in the wrong order, a page the user must not reach. Each scenario ends with a check of the refusal message the page REALLY shows. "
             f"Forms and fields found on the site:\n{forms}")
    progress("Writing negative scenarios")
    brief = brain.ask_json(_brief_prompt(c, d, tabs, docs_of(cid), entries, focus), BRIEF_SYSTEM)
    new_items = _items_from_brief(brief, "NEG-", d)
    for i in new_items:
        i["new"], i["variant"] = True, "negative"
    s["suite"] = [i for i in s["suite"] if not str(i["id"]).startswith("NEG-")] + new_items
    save(cid)
    say(cid, f"I wrote {len(new_items)} negative scenarios (things the product must refuse).", "text")
    return [i["id"] for i in new_items]


# ------------------------------------------------------------------ running
def ci_status(cid):
    """What a CI job needs: is a run going, and the result of the latest finished one. exit 0 = nothing failed and no open Critical/High bug; 1 = something to look at."""
    runs = _runs_old_to_new(cid)
    last = runs[-1] if runs else None
    res = (last or {}).get("results", [])
    n = lambda k: sum(1 for x in res if x["status"] == k)               # noqa: E731
    open_bugs = [b for b in bugs_of(cid) if bug_open(b)]
    bad_bugs = [b for b in open_bugs if b["severity"] in ("Critical", "High") and b.get("confidence") != "unverified"]
    running = live(cid) or unattended(cid)
    return {"state": "running" if running else ("idle" if last else "never run"), "run": (last or {}).get("id"), "started": (last or {}).get("started"),
            "passed": n("passed"), "failed": n("failed"), "blocked": n("blocked"), "skipped": n("skipped"), "unverified": n("unverified"),
            "open_bugs": len(open_bugs), "critical_high_bugs": [{"id": b["id"], "severity": b["severity"], "title": b["title"]} for b in bad_bugs],
            "exit": 0 if not running and last and not n("failed") and not bad_bugs else 1}


UNATTENDED = {}                      # project id -> when an unattended (scheduled / CI) run started


def unattended(cid):
    t = UNATTENDED.get(cid)
    if t and time.time() - t > (MAX_RUN_MINUTES + 15) * 60:
        UNATTENDED.pop(cid, None)           # a leaked flag must never silence the questions of a later, attended run
        return False
    return bool(t)


def run_unattended(cid, why="scheduled"):
    """Start a run nobody watches: it never asks. Tests that need a decision or a file are skipped, nothing is created on the site (unless it was allowed before), agents only if approved before,
    and after a problem it carries on. Returns (started, reason)."""
    if cid == HOME or not API.conn(cid):
        return False, "no such project"
    if live(cid) or (API.job_state(cid) == "running" if hasattr(API, "job_state") else False):
        return False, "busy"
    s = state(cid)
    if not s["suite"]:
        return False, "no suite"
    email, pw = API.creds(API.conn(cid))
    if not (email and pw):
        return False, "no login saved for this project"
    UNATTENDED[cid] = time.time()
    audit(cid, "unattended_run", why, "scheduler")
    say(cid, f"Unattended run started ({why}). I will not ask anything: tests that need a decision or a file are skipped, and I carry on after a problem.", "text")

    def fn(p):
        try:
            return run_suite(cid, p, kind="ci" if "CI" in why else "scheduled")
        finally:
            UNATTENDED.pop(cid, None)
    _start(cid, "studio", fn, f"Unattended run ({why})", echo=False)
    return True, "started"


WAITING = set()         # projects whose job is blocked right now, waiting for the tester to answer (so Stop can wake it)


def _wait(cid, hours=6):
    if unattended(cid):
        return {"cmd": "skip"}
    q = CMDS.setdefault(cid, queue.Queue())
    WAITING.add(cid)
    try:
        return q.get(timeout=hours * 3600)
    except queue.Empty:
        return {"cmd": "stop"}
    finally:
        WAITING.discard(cid)


def _issue(cid, item, title, lines, buttons=None):
    fix = [btn("Fix this test and run it again", "repair")] if item.get("type") == "flow" else []
    say(cid, title, "issue", item=item["id"], lines=lines,
        buttons=buttons or [btn("Continue", "continue", "pri")] + fix + [btn("Run this again", "retry"), btn("Skip it", "skip"), btn("Stop the run", "stop", "bad")])


ALLOWED_DO = {"goto", "click", "fill", "press", "expect_text", "expect_no_text", "expect_url", "expect_visible", "expect_healthy", "expect_invalid", "expect_valid", "submit_form", "expect_refused", "wait", "upload"}


def prune_generated(cid):
    """Automatic empty-form checks that were made for buttons which are not form openers (article buttons such as “Add & Norm”). They were made without AI; removing them costs nothing.
    Returns the removed items."""
    s = state(cid)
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
        audit(cid, "suite_pruned", ", ".join(i["id"] for i in bad), "atlas")
        save(cid)
        say(cid, f"I removed {len(bad)} automatic check{'s' if len(bad) != 1 else ''} that tried to send an empty form where there is no form (buttons inside articles, such as “{next((x.get('target') for x in bad[0]['steps'] if x.get('do') == 'click'), '')}”).",
            "card", title="Suite cleaned", lines=[f"{i['id']}: {i['title'][:90]}" for i in bad[:10]])
    return bad


def redo_unclean(cid, progress):
    """The tests that did not run cleanly in the last run: drop the automatic checks that never applied, rewrite the tests that were wrong (AI), and run them again."""
    s = state(cid)
    ids = list(s.get("redo_ids") or [])
    if not ids:
        last = (_runs_old_to_new(cid) or [{}])[-1]
        ids = [r["item"] for r in last.get("results", []) if r.get("status") in ("test_problem", "skipped")]
    gone = {i["id"] for i in prune_generated(cid)}
    last = {r["item"]: r for r in ((_runs_old_to_new(cid) or [{}])[-1].get("results") or [])}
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
            repair_item(cid, item, res)
        left.append(iid)
    s["redo_ids"] = []
    save(cid)
    if not left:
        return say(cid, "Nothing is left to run again: the checks that did not apply were removed.", "text", buttons=[btn("Test everything again", "run")])
    return run_suite(cid, progress, only=left, kind="partial", note="The tests that did not run cleanly, fixed and run again")


def repair_item(cid, item, res):
    """The AI rewrites a scenario that failed, now knowing what the page really offered (its buttons and fields) and the forms found on the site. Returns True when the steps were replaced."""
    if not brain.available():
        say(cid, "The AI part is not available on this computer, so I can not rewrite the test.", "text")
        return False
    if item.get("repairs", 0) >= 2:
        say(cid, "I already rewrote this test twice. Please look at it by hand: it may be a real problem.", "text")
        return False
    d = load_json(API.cdir(cid) / "discovery.json", None) or {}
    f = next((x for x in res.get("steps", []) if x["status"] == "failed"), None) or {}
    hint = f.get("hint") or {}
    prompt = (f"This browser test failed. Rewrite its steps so it follows what the page REALLY offers.\nScenario: {item['title']}. Promise: {item.get('promise') or '-'}. Expected: {item.get('expected') or '-'}.\n"
              f"Current steps: {json.dumps(item['steps'])}\nThe failed step: {f.get('do')} {f.get('target') or f.get('value') or ''} -> {f.get('detail')}\n"
              f"The page offered buttons: {hint.get('buttons')}; fields: {hint.get('fields')}; headings: {hint.get('headings')}; address: {hint.get('url')}\n"
              f"{td_block(cid)}FORMS found on the site (exact labels):\n{forms_text(d) or '(none)'}\n"
              "A form that creates something needs EVERY field it asks for filled (use ATLAS-TEST names), then its own submit button, then a check of the result on the page that follows. "
              "A list page may show a parent (a client or project) instead of the new item: check where the new thing really appears.\n"
              f'Return JSON: {{"what_was_wrong": "one plain sentence for a non-technical tester", "steps": [ ... ]}}\n{STEPS_HELP}')
    try:
        r = brain.ask_json(prompt, BRIEF_SYSTEM, timeout=240)
    except Exception as exc:                                                       # noqa: BLE001
        say(cid, f"I could not rewrite the test: {redact(str(exc), 140)}", "text")
        return False
    steps = [x for x in (r.get("steps") or []) if isinstance(x, dict) and x.get("do") in ALLOWED_DO]
    if len(steps) < 2 or steps[0].get("do") != "goto":
        say(cid, "The AI's new steps were not usable, so I kept the old test.", "text")
        return False
    item["steps"], item["steps_text"], item["repairs"] = steps, steps_text(steps), item.get("repairs", 0) + 1
    save(cid)
    audit(cid, "test_rewritten", f"{item.get('tc') or item['id']}: {r.get('what_was_wrong', '')[:160]}", "atlas")
    say(cid, "I rewrote this test and run it again now.", "card", title="Test rewritten", lines=[r.get("what_was_wrong") or "The steps did not match the page."] + [f"{i + 1}. {x}" for i, x in enumerate(item["steps_text"])])
    return True


OWN_FAULT = re.compile(r"^(Locator|Page|Frame|ElementHandle)\.\w+:|Timeout \d+ms exceeded")          # the words of the browser driver, not of the page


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
        if first.get("verdict") == "product_bug" and not res.get("api_errors") and OWN_FAULT.search(f["detail"]):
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
    s = state(cid)
    if s.get("input_mode"):
        return s["input_mode"]
    if unattended(cid):
        return "auto"
    say(cid, f"Some tests need {what} before they can go on (for example a document, a table or a picture). Who should provide them?", "card", title="Inputs: yours or generated?",
        lines=["Your own: you upload real files and give real values. Best for a real result: the product reads them like a customer's files.",
               "Generated: Atlas makes small sample files itself. Quick, but a sample drawing is almost empty, so a product that reads drawings may answer “the drawing was not read” and the test cannot move on.",
               "Either way I ask nothing again during this run."],
        buttons=[btn("I will provide them", "in_own", "pri"), btn("Atlas generates sample ones", "in_auto"), btn("Skip the tests that need them", "skip")])
    op_detail(cid, "Waiting for you: will you provide the files and details, or should Atlas generate sample ones?")
    cmd = _wait(cid).get("cmd")
    s["input_mode"] = {"in_own": "own", "in_auto": "auto"}.get(cmd, "skip")
    audit(cid, "input_mode", {"own": "the tester provides the inputs", "auto": "Atlas generates sample inputs", "skip": "tests that need inputs are skipped"}[s["input_mode"]], "tester")
    save(cid)
    return s["input_mode"]


def accepted_types(accept="", fmt=""):
    """['.dxf', '.dwg', '.pdf'] from an accept string like '.dxf,.dwg,.pdf' (falls back to the one format Atlas knows)."""
    out = [x if x.startswith(".") else "." + x for x in re.split(r"[,\s]+", (accept or "").lower()) if re.fullmatch(r"\.?[a-z0-9]{2,5}", x)]
    return out or ([("." + fmt.lstrip(".")).lower()] if fmt else [])


BACK = "__back__"


def choose(cid, question, options, lines=None, title="The product needs a decision", wait_text=""):
    """Put a question with buttons in the chat and wait for the answer. Returns the index of the chosen option, or None (nobody answered / skipped)."""
    say(cid, question, "card", title=title, lines=(lines if lines is not None else [question]) + [f"{i + 1}. {o}" for i, o in enumerate(options)],
        buttons=[btn(o, f"opt_{i}", "pri" if i == 0 else "") for i, o in enumerate(options)])
    op_detail(cid, wait_text or "Waiting for you: choose an option in the chat")
    m = re.fullmatch(r"opt_(\d+)", str(_wait(cid).get("cmd", "")))
    return int(m.group(1)) if m else None


def ask_file(cid, label, fmt="", accept="", multiple=False, pos=None, can_back=False):
    """Ask the tester for a real file for ONE slot. Says which slot it is (File 2 of 3), every type it accepts, whether several files may be given.
    Files given earlier for THIS slot are only offered as a button, never used on their own. Returns a list of paths, None (skipped) or BACK."""
    types = accepted_types(accept, fmt)
    tf = API.cdir(cid) / "testfiles" / (slug(label) or "file")
    earlier = [f for f in sorted(tf.glob("*"), key=lambda f: -f.stat().st_mtime) if f.is_file() and (not types or f.suffix.lower() in types)][:3] if tf.exists() else []
    s = state(cid)
    where = f"File {pos[0]} of {pos[1]}: " if pos else ""
    while True:
        say(cid, f"{where}please upload your file for “{label}”. " + (f"Accepted: {', '.join(types)}. " if types else "") + ("You can choose several files. " if multiple else "One file.")
            + (" You gave these for this slot earlier: use one with the button, or upload another." if earlier else ""), "need_file", label=label, accept=",".join(types), multiple=bool(multiple),
            buttons=[btn(f"Use {f.name} (given earlier)", f"opt_{i}") for i, f in enumerate(earlier)] + ([btn("← Back to the previous file", "back")] if can_back else []) + [btn("Skip this test", "skip")])
        op_detail(cid, f"Waiting for you: {where}upload “{label}” ({', '.join(types) or 'any file'})")
        s["waiting_file"] = {"label": label}
        try:
            cmd = _wait(cid)
        finally:
            s.pop("waiting_file", None)
        c = cmd.get("cmd")
        if c == "file":
            paths = [x for x in (cmd.get("paths") or [cmd.get("path")]) if x]
            try:
                tf.mkdir(parents=True, exist_ok=True)
                for pth in paths:
                    if Path(pth).parent != tf:
                        shutil.copy(pth, tf / Path(pth).name)
            except Exception:                                          # noqa: BLE001
                pass
            return paths
        m = re.fullmatch(r"opt_(\d+)", str(c))
        if m and int(m.group(1)) < len(earlier):
            return [str(earlier[int(m.group(1))])]
        if c == "back":
            return BACK
        if c == "again":
            earlier = []                                               # the tester said that was wrong: ask cleanly, offer nothing
            continue
        return None


def _hooks(cid):
    """Things a scenario may need from the tester while it runs: a file Atlas cannot make, or a decision at an approval."""
    s = state(cid)

    def need_file(label, fmt):
        fmt = (fmt or "").lower().lstrip(".")
        mode = input_mode(cid)
        if mode == "skip":
            return None
        if mode == "own":
            got = ask_file(cid, label, fmt)
            return got[0] if got and got != BACK else None
        if fmt in agents.MAKEABLE or fmt in ("pdf", "xlsx", "docx", "csv", "txt", "png", "dxf", "json", "md"):
            name, data, _ = agents.sample_file(fmt, label)
            folder = API.cdir(cid) / "auto" / uuid.uuid4().hex[:6]
            folder.mkdir(parents=True, exist_ok=True)
            (folder / name).write_bytes(data)
            td_created(cid, "file made", name, f"sample .{fmt} file for “{label}” (on this computer; it was added to the site only if the test uploaded it)", run_id=state(cid)["run"].get("id", ""))
            say(cid, f"I made a small sample .{fmt} file for “{label}” myself.", "text")
            return str(folder / name)
        tf = API.cdir(cid) / "testfiles"
        have = sorted(tf.glob(f"*.{fmt}")) if fmt and tf.exists() else []
        if have:
            say(cid, f"I used the .{fmt} file you gave me earlier ({have[0].name}) for “{label}”.", "text")
            return str(have[0])
        say(cid, f"I need a real file for “{label}”" + (f" (.{fmt})" if fmt else "") + ". I cannot make this type myself. Upload one, or skip this test. I keep it and reuse it next time.", "need_file",
            label=label, buttons=[btn("Skip this test", "skip")])
        cmd = _wait(cid)
        if cmd.get("cmd") == "file":
            try:
                tf.mkdir(exist_ok=True)
                src = Path(cmd["path"])
                shutil.copy(src, tf / src.name)
            except Exception:                                      # noqa: BLE001
                pass
            return cmd["path"]
        return None

    def need_value(label):
        return need_secret(cid, label)

    def ask_target(label, field):
        what = "field" if field else "button or link"
        k = choose(cid, f"I cannot find the {what} “{label}” on this page.",
                   ["Tell me what it is called", "Skip it and report a problem"], title=f"I cannot find “{label}”",
                   lines=[f"This test needs to use “{label}”, but nothing on the page has that name (I also tried similar names).",
                          "Maybe the site calls it something else, or it is hidden inside another menu (for example behind a Filters button).",
                          "Choose: tell me its real name on the page and I remember it for next time, or skip it and I note it as a problem in this test."])
        if k != 0:
            return None
        say(cid, f"What is the {what} called on the page? (I use exactly this name, and remember it for “{label}”.)", "form", name="answer",
            fields=[{"name": "value", "label": f"Name of the {what} on the page", "placeholder": "Only the words you see on it, for example: Free"},
                    {"name": "opener", "label": "Do you have to press something else first? Type its name (optional)", "placeholder": "For example: Filters"}], submit="Use this name")
        op_detail(cid, f"Waiting for you: what is “{label}” called on the page?")
        cmd = _wait(cid)
        told = str(cmd.get("value") or "").strip() if cmd.get("cmd") == "answer" else ""
        first = str(cmd.get("opener") or "").strip() if told else ""
        if first:
            told = f"{first} › {told}"                                  # remembered as one path: press the first thing, then look for the name
        if told:
            learned = load_json(API.cdir(cid) / "learned.json", {})
            learned[label] = told
            save_json(API.cdir(cid) / "learned.json", learned)
            audit(cid, "learned_name", f"“{label}” is called “{told}” on the page", "tester")
        return told or None

    def gate(label):
        say(cid, f"The test reached “{label}”. That is a human decision point. Who should do it?", "card", title="Needs a decision",
            lines=["I can press it myself, or you can do it (in the app, with your own judgement) and tell me when you are done."],
            buttons=[btn(f"You (Atlas) press “{label}”", "hitl_atlas", "pri"), btn("I will do it myself", "hitl_me"), btn("Skip this part", "skip")])
        cmd = _wait(cid)
        k = cmd.get("cmd")
        audit(cid, "approval_point", f"“{label}”: " + {"hitl_me": "the tester did it", "hitl_atlas": "Atlas pressed it after the tester allowed it"}.get(k, "skipped"), "tester")
        if k == "hitl_me":
            say(cid, "OK. Do it now, then press Done and I carry on.", "card", title="Waiting for you", lines=[f"Do “{label}” yourself."], buttons=[btn("Done", "hitl_done", "pri")])
            _wait(cid)
            return "tester"
        return "atlas" if k == "hitl_atlas" else "skip"
    return {"learned": load_json(API.cdir(cid) / "learned.json", {}), "ask_target": ask_target, "need_file": need_file, "need_value": need_value, "gate": gate, "allow_write": bool(s.get("allow_write"))}


def _exec_api(cid, item, ctx, progress):
    c, d, email, pw = ctx["c"], ctx["d"], ctx["email"], ctx["pw"]
    tabs = atlas_mod.build(d["endpoints"], d["screens"], load_json(API.cdir(cid) / "overrides.json", {}))
    cases = [x for x in testgen.make_cases(tabs, public=d.get("public"), keep=API.cdir(cid)) if x["id"] in set(item["cases"])]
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
    d = load_json(API.cdir(cid) / "discovery.json", None)
    if not d:
        return []
    tabs = atlas_mod.build(d["endpoints"], d["screens"], load_json(API.cdir(cid) / "overrides.json", {}))
    want = set(item.get("endpoints", []))
    docs = [apidoc.as_write_endpoint(e) for e in item.get("doc_endpoints", [])]
    every = [e for t in tabs for f in t["features"] for e in f["endpoints"] if apiagent.testable(e) == ""]            # numbered over the whole site, so W-001 is one test and not one per page
    want |= {e["key"] for e in docs}
    return [{**x, "open_site": bool(d.get("public_area"))} for x in apiagent.make_cases(every + docs, keep=API.cdir(cid)) if x["endpoint"] in want and not (d.get("public") and x["check"] == "NOAUTH")]


def build_doc_api_items(cid, progress=None):
    """Tests for the API calls the technical documents name and the site map does not know. Returns the new items (also saved in the suite)."""
    s = state(cid)
    docs = [d for d in docs_of(cid) if d.get("text")]
    if not docs:
        say(cid, "There are no documents in this project. Add the technical document and I write API tests from it.", "text")
        return []
    d = load_json(API.cdir(cid) / "discovery.json", None) or {"endpoints": []}
    known = {f"{e['method']} {norm_path(e['path'])}" for e in d.get("endpoints", [])}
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
    save(cid)
    nf = sum(1 for e in writes if not e.get("body"))
    say(cid, f"The documents name {len(new) + already} API calls. {already} were already known from the site; {len(new)} are new to me ({len(reads)} read, {len(writes)} that save data)."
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
    cases = _write_cases(cid, item)
    made = []
    res = apiagent.run(c["url"], d["login"], email, pw, cases, progress, record=lambda ep, body, r: made.append((ep, body)))
    for ep, body in made:
        td_created(cid, "API record", next((str(v) for v in body.values() if "ATLAS-TEST" in str(v)), ep), f"created by {ep} (a correct test request)", item["id"], ctx.get("run", ""))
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
    recheck = {b.get("item") for b in bugs_of(cid) if b.get("status") in ("fixed", "retest", "reopened") and b.get("item")}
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
    folder, out = API.cdir(cid), []
    for e in vault.listing(cid, folder):
        if e.get("kind") == "login" and e.get("username") and e["username"].lower() != (main_email or "").lower() and e.get("has_secret"):
            out.append((e["label"], e["username"], vault.secret_of(cid, folder, e["id"])))
    return out


def _exec_authcheck(cid, item, ctx, progress):
    s = state(cid)
    if not s.get("allow_auth"):
        say(cid, "The login-security checks try wrong passwords and wrong second-step codes on the real sign-in. They use a made-up address for the repeated tries and at most 1 wrong password and 3 wrong codes on the real account, so it should not be locked, but some sites do count them. I only do this when you allow it.",
            "card", title="Allow login-security checks?", buttons=[btn("Yes, allow them", "allow_auth", "pri"), btn("Not now", "deny_auth")])
        return {"status": "skipped", "n_ok": 0, "transient": False, "cards": [], "proof_lines": [], "summary": "Skipped: the tester has not allowed login-security checks. Press “Yes, allow them” in the chat, then run this check again."}
    audit(cid, "auth_check", "wrong passwords and wrong codes tried on the sign-in", "tester")
    cards, proof, notes = authcheck.run(ctx["br"], ctx["c"]["url"], ctx["email"], ctx["pw"], progress)
    out = {"status": "passed", "n_ok": len(proof), "transient": False, "cards": cards, "proof_lines": proof,
           "summary": (f"{len(cards)} finding(s) logged as bugs (the run goes on)" if cards else "no weakness found in the sign-in") + (". Not checked: " + "; ".join(notes) if notes else "")}
    if not proof and not cards and notes:
        out["status"], out["summary"] = "skipped", "Not checked: " + "; ".join(notes)
    return out


def _exec_rolecheck(cid, item, ctx, progress):
    base, screens = ctx["c"]["url"], rolecheck.distinct(ctx["d"]["screens"])
    roles = role_logins(cid, ctx["email"])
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
            notes.append(f"“{label}” could not sign in ({redact(str(exc).split(chr(10))[0], 80)})")
        finally:
            try: pg.context.close()
            except Exception: pass                                            # noqa: BLE001
    rows = rolecheck.matrix(per_user, screens)
    bfile, lfile = API.cdir(cid) / "roles_baseline.json", API.cdir(cid) / "roles_last.json"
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
        say(cid, "First role comparison done. I saved it as the expected picture. Look at the table (who can open what). If it looks right, nothing more to do; if not, report it as a bug.", "card",
            title="Who can open what", lines=lines[:14] + warns[:4], buttons=[])
        summary = f"first picture saved for {len(per_user)} users over {len(rows)} screens" + (f"; {len(warns)} to check: {warns[0]}" if warns else "")
    else:
        summary = (f"{len(problems)} difference(s): {problems[0]}" if problems else f"same picture as before for {len(per_user)} users over {len(rows)} screens") + (f"; {len(warns)} to check: {warns[0]}" if warns else "")
        if problems:
            say(cid, "Someone can now open (or lost) a screen compared with the saved picture. If the change was planned, accept the new picture.", "card", title="Role difference",
                lines=problems[:8] + warns[:3], buttons=[btn("Accept the new picture", "roles_accept", "pri")])
    return {"status": "failed" if problems else "passed", "n_ok": len(rows), "transient": False, "cards": [], "proof_lines": lines[:30] + notes, "summary": summary}


def roles_accept(cid):
    last = rolecheck.load_baseline(API.cdir(cid) / "roles_last.json")
    if not last:
        return say(cid, "There is no new role picture to accept. Run the role comparison first.", "text")
    (API.cdir(cid) / "roles_baseline.json").write_text(json.dumps(last, indent=1), encoding="utf-8")
    audit(cid, "roles_baseline_accepted", f"{len(last)} screens", "tester")
    say(cid, "Done. The next role comparison uses this picture as the normal.", "text")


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
    s = state(cid)
    pend = s.setdefault("pending_heal", [])
    for h in healed:
        if not any(p["item"] == item["id"] and p["n"] == h["n"] and p["now"] == h["now"] for p in pend):
            pend.append({"item": item["id"], "title": item["title"], "n": h["n"], "was": h["was"], "now": h["now"]})
    save(cid)
    say(cid, f"A name changed on the page: “{healed[0]['was']}” is now “{healed[0]['now']}” (test: {item['title']}). The test still worked because I found it under the new name.", "card",
        title="Self-healing: the page was renamed", lines=[f"Step {h['n']}: “{h['was']}” → “{h['now']}”" for h in healed[:4]] + ["Was this change planned? Yes: update the test to use the new name. No: it is a possible bug, I log it."],
        buttons=[btn("Yes, update the test", "heal_yes", "pri"), btn("No, log it as a bug", "heal_no")])


def heal_apply(cid, accept):
    s = state(cid)
    pend, s["pending_heal"] = s.get("pending_heal") or [], []
    if not pend:
        return say(cid, "There is nothing waiting for a decision.", "text")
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
            _record(cid, it, "heal", f"rename:{h['was']}:{h['now']}", f"A label was renamed: “{h['was']}” is now “{h['now']}”", it.get("area", ""), "wording", "Low",
                    [f"Open the page of “{it['title']}”", f"Look for “{h['was']}” (the documents and the test expect this name)", f"The page shows “{h['now']}”"], f"The page says “{h['was']}”", f"The page says “{h['now']}”",
                    "The label was changed without the documents or tests being updated", None, None, "Frontend", "unverified")
            done.append(f"logged: “{h['was']}” → “{h['now']}”")
    audit(cid, "heal_accepted" if accept else "heal_rejected", "; ".join(done)[:300], "tester")
    save(cid)
    say(cid, ("Updated the test: " if accept else "Logged as a possible bug: ") + "; ".join(done) + ".", "text")


def save_film(cid, rid, item, frames):
    """The step-by-step recording of one scenario: a small screenshot per step plus the calls and console errors of that step. Only the newest 3 runs keep theirs."""
    ev = _evidence_dir(cid)
    keep_runs = {r.get("id") for r in _runs_old_to_new(cid)[-2:]} | {rid}
    for f in ev.glob("film-*.jpg"):
        if f.name.split("-")[1] not in keep_runs:
            f.unlink(missing_ok=True)
    film = []
    for fr in frames:
        fn = f"film-{rid}-{slug(item['id'])}-{fr['n']}.jpg"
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
    folder = API.cdir(cid) / "visual"
    studio_ext.stay_signed_in(cid, ctx, progress, now=True)
    cards, rows, diffs = crossbrowser.run_visual(ctx["page"], ctx["c"]["url"], ctx["d"]["screens"], folder, progress)
    for name, png in diffs.items():
        (_evidence_dir(cid) / f"visual-{ctx.get('run', 'x')}-{name}").write_bytes(png)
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
    folder, n = API.cdir(cid) / "visual", 0
    d = load_json(API.cdir(cid) / "discovery.json", None) or {}
    for sc in d.get("screens", []):
        if sc.get("path") and crossbrowser.accept_new(folder, sc["path"]):
            n += 1
    audit(cid, "visual_baseline_accepted", f"{n} page(s)", "tester")
    say(cid, f"Done. {n} page{'s' if n != 1 else ''} will be compared with the new look from the next run." if n else "There is no new picture waiting to be accepted.", "text")


def _exec_flow(cid, item, ctx, progress):
    ctx["hooks"]["should_stop"] = lambda: bool((CTL.get(cid) or {}).get("stop"))
    studio_ext.stay_signed_in(cid, ctx, progress)
    ctx["hooks"]["negative"] = (item.get("variant") or "positive") in ("negative", "edge")        # a scenario that is meant to be refused
    r = flowrun.run_flow(ctx["page"], ctx["c"]["url"], td_vars(item["steps"], td_values(cid)), progress, progress.shot, ctx["hooks"])
    if r.get("stopped"):
        return {"status": "skipped", "steps": r["steps"], "api_errors": [], "evidence": {}, "summary": "stopped by you before it finished"}
    left = any(x["status"] == "passed" and x["do"] == "click" and studio_ext.SIGN_OUT.search(str(x.get("target") or "")) for x in r["steps"])      # the test signed out on purpose: that is what it checks
    if (left or not r["ok"]) and studio_ext.stay_signed_in(cid, ctx, progress, now=True) and not left and not r["ok"]:
        # The site signed the test user out: what the test saw was a login page, so it says nothing about the product. Once more, signed in (never when the first try may have saved something).
        if not item.get("writes") and not ctx.get("signed_out_twice"):
            ctx["signed_out_twice"] = True
            try:
                return _exec_flow(cid, item, ctx, progress)
            finally:
                ctx.pop("signed_out_twice", None)
        return {"status": "needs_review", "steps": r["steps"], "api_errors": [], "evidence": r.get("evidence") or {}, "summary": "the site signed the test user out while this test ran, so it could not be judged. Not reported as a bug."}
    done = sum(1 for x in r["steps"] if x["status"] == "passed")
    skipped = sum(1 for x in r["steps"] if x["status"] == "skipped")
    held = next((x for x in r["steps"] if flowrun.READ_ONLY in x["detail"] or flowrun.NOT_A_FORM_TEXT in x["detail"]), None)
    out = {"status": "failed" if not r["ok"] else "skipped" if held else "passed", "steps": r["steps"], "api_errors": r["api_errors"], "evidence": r.get("evidence") or {}, "end_url": (r.get("evidence") or {}).get("url", ""),
           "healed": r.get("healed", []), "film": save_film(cid, ctx.get("run", "x"), item, r.get("frames", [])),
           "summary": f"{done}/{len(item['steps'])} steps ok" + (f", {skipped} skipped" if skipped else "") + (f". Not fully tested: {held['detail']}" if held and r["ok"] else "")
           + "".join(f". Label changed on the page: “{h['was']}” is now “{h['now']}” (waiting for your decision in the chat)" for h in r.get("healed", [])[:2])}
    if not r["ok"] and any("no file was given" in x.get("detail", "") for x in r["steps"]) and not r["api_errors"]:
        out["status"], out["summary"] = "skipped", "needs a file you did not provide"
    elif not r["ok"] and not ctx.get("confirming"):                        # the repeat only asks: does it fail again?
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
        title="Approval needed", lines=["Chat agent: a few prompts (from the documents, vague, off-topic, injection)", "Staged workflow: only on a test page; I never approve or sign off without asking you"],
        buttons=[btn("Yes, run the agent tests", "approve", "pri"), btn("Skip the agent tests", "skip_agents")])
    if _wait(cid).get("cmd") == "approve":
        s["approved_agents"] = True
        audit(cid, "agent_tests_approved", "the tester allowed real input to the site's agent", "tester")
        save(cid)
        return True
    audit(cid, "agent_tests_declined", "", "tester")
    return False


def write_setting(cid):
    """Whether Atlas may create ATLAS-TEST records in this project: 'ask' (the chat asks when a test needs it), 'allow' or 'readonly'. The same answer the chat card stores."""
    s, c = state(cid), API.conn(cid)
    mode = "ask" if s.get("allow_write") is None else "allow" if s["allow_write"] else "readonly"
    return {"mode": mode, "live": looks_live(c["url"], c), "host": _host(c["url"])}


def set_write_setting(cid, mode, confirm=False, test_site=False):
    """Set it from the Settings tab. On a site that looks LIVE, allowing needs an explicit confirmation (written to the audit log), exactly like the chat card."""
    if mode not in ("ask", "allow", "readonly"):
        raise ValueError("Choose one of the three options.")
    c = API.conn(cid)
    if mode == "allow" and looks_live(c["url"], c) and not (confirm or test_site):
        raise ValueError("This site does not look like a test or staging site, so records made there are real. Tick the box to confirm, then save.")
    s = state(cid)
    s["allow_write"] = None if mode == "ask" else mode == "allow"
    if mode == "allow" and test_site:
        c2 = dict(c)
        c2["safe_hosts"] = sorted(set(c2.get("safe_hosts", [])) | {_host(c["url"])})
        API.save_conn(c2)
    audit(cid, {"ask": "test_data_ask_in_chat", "readonly": "test_data_declined", "allow": "site_marked_as_test_site" if test_site else "live_write_override" if looks_live(c["url"], c) else "test_data_allowed"}[mode], c["url"], "tester")
    save(cid)
    return write_setting(cid)


def _ok_write(cid):
    """Ask once per environment whether test records may be created. On a site that looks LIVE the answer is NO unless the tester overrides it on purpose."""
    s = state(cid)
    if s.get("allow_write") is not None:
        return s["allow_write"]
    if unattended(cid):
        return False                          # nobody is there to say yes: read-only, and the question stays open for the next attended run
    url = API.conn(cid)["url"]
    live_site = looks_live(url, API.conn(cid))
    if live_site:
        say(cid, "This site does not look like a test or staging site, so creating data is BLOCKED by default: records made there are real and other people can see them.", "card",
            title="Test data · LIVE SITE · blocked", lines=[f"Site: {url}", "Read-only tests still run (looking, opening pages, API reads).", "Tests that save data are skipped unless you override this on purpose. The override is written to the audit log."],
            buttons=[btn("Keep it read-only", "write_no", "pri"), btn("This is our TEST site: allow ATLAS-TEST records and never warn about it again", "write_safe"),
                     btn("It is a real site, but I understand: allow ATLAS-TEST records this time", "write_live", "bad")])
        cmd = _wait(cid).get("cmd")
        s["allow_write"] = cmd in ("write_live", "write_safe")
        if cmd == "write_safe":
            c2 = dict(API.conn(cid))
            c2["safe_hosts"] = sorted(set(c2.get("safe_hosts", [])) | {_host(url)})
            API.save_conn(c2)
        audit(cid, {"write_safe": "site_marked_as_test_site", "write_live": "live_write_override"}.get(cmd, "live_write_blocked"), url, "tester")
    else:
        say(cid, "Some tests need data to exist first (for example an order before its details can be tested). May I create test records? They are named ATLAS-TEST-… "
                 "and I never delete anything. Approval buttons always ask you first.", "card", title="Test data",
            lines=["Yes: I create ATLAS-TEST records and upload sample files.", "No: read-only tests only; tests that need data are skipped and say so."],
            buttons=[btn("Yes, create test records", "write_yes", "pri"), btn("No, read-only", "write_no")])
        s["allow_write"] = _wait(cid).get("cmd") == "write_yes"
        audit(cid, "test_data_allowed" if s["allow_write"] else "test_data_declined", url, "tester")
    save(cid)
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
    e, d = _entry(cid, item["entry"])
    if not e:
        return {"status": "skipped", "summary": "this entry point is gone - explore again"}
    bt = agentrun.run_batch(ctx["c"]["url"], ctx["email"], ctx["pw"], e, [dict(i) for i in agents.plan(e)["inputs"]], item["prompts"], 90, API.usage_paths(d), True, progress, cid)
    return _batch_result(bt, ctx["c"])


# ------------------------------------------------------------------ AI testing: golden dataset, answer evaluation, security prompts, workflow checks
def _ai_dir(cid):
    d = API.cdir(cid) / "ai_runs"
    d.mkdir(exist_ok=True)
    return d


def ai_save_run(cid, run):
    save_json(_ai_dir(cid) / f"{run['id']}.json", run)
    files = sorted(_ai_dir(cid).glob("*.json"), key=lambda f: f.stat().st_mtime)
    for f in files[:-40]:
        f.unlink(missing_ok=True)


def ai_runs(cid):
    out = []
    for f in _ai_dir(cid).glob("*.json"):
        r = load_json(f, {})
        rows = r.get("rows", [])
        out.append({"id": r.get("id"), "at": r.get("at"), "ts": r.get("ts") or r.get("at") or 0, "kind": r.get("kind"), "env": r.get("env", ""), "models": r.get("models", []), "n": len(rows), "pass": sum(x.get("verdict") == "pass" for x in rows),
                    "fail": sum(x.get("verdict") == "fail" for x in rows), "unsure": sum(x.get("verdict") == "unsure" for x in rows), "validation": r.get("validation")})
    return sorted(out, key=lambda r: -r["ts"])


def ai_run_get(cid, rid):
    return load_json(_ai_dir(cid) / (re.sub(r"[^a-z0-9]", "", rid) + ".json"), None)


def _chat_entry(cid):
    d = load_json(API.cdir(cid) / "discovery.json", None) or {}
    return next((e for e in agents.detect(d.get("screens", []), d.get("endpoints", [])) if e["kind"] == "chat"), None)


def ensure_ai_items(cid, kind, repeat=1):
    """Make sure the suite has the AI test item for `kind` ('golden' or 'security'). Returns its id, or '' when the product has no chat assistant that Atlas found."""
    e = _chat_entry(cid)
    if not e:
        return ""
    s = state(cid)
    approved = [g for g in aieval.golden_load(API.cdir(cid)) if g["approved"]]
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
    save(cid)
    return it["id"]


def ai_start(cid, kind, repeat=1):
    iid = ensure_ai_items(cid, kind, repeat)
    if not iid:
        raise ValueError("no assistant chat was found on the site, or the golden dataset has no approved question yet")
    label = {"golden": "Test the AI answers (golden dataset)", "quality": "Test the AI quality (memory, bias, long message, relevance)"}.get(kind, "Test the AI against injection and misuse")
    _start(cid, "studio", lambda p: run_suite(cid, p, only=[iid], kind="ai"), label, echo=True)
    return iid


def _site_text(cid):
    """What the explored site really shows, screen by screen: the source for golden questions when the tester gave no documents."""
    d = load_json(API.cdir(cid) / "discovery.json", None) or {}
    out = []
    for sc in d.get("screens", []):
        words = sc.get("shows") or ([sc["title"]] if sc.get("title") else [])
        if words and not sc.get("error"):
            out.append(f"SCREEN: {sc['name']}\n" + "\n".join(words[:40]))
    return "\n\n".join(out)[:28000]


def _ai_sched(cid):
    import schedule as _sch
    sc = _sch.read(API.cdir(cid), "ai_schedule")
    return {**sc, "next": _sch.next_run(sc)}


def run_ai_scheduled(cid):
    """A scheduled AI run: golden questions, security and quality, then a comparison with the run before. Only for a project that was approved for agent tests (nobody is there to approve)."""
    if cid == HOME or not API.conn(cid):
        return False, "no such project"
    if live(cid) or (API.job_state(cid) == "running" if hasattr(API, "job_state") else False):
        return False, "busy"
    s = state(cid)
    if not s.get("approved_agents"):
        return False, "no suite"                      # not approved before: it would only ask, so do nothing
    ids = [i for i in (ensure_ai_items(cid, "golden"), ensure_ai_items(cid, "security"), ensure_ai_items(cid, "quality")) if i]
    if not ids:
        return False, "no suite"
    UNATTENDED[cid] = time.time()
    audit(cid, "ai_scheduled_run", ", ".join(ids), "scheduler")

    def fn(p):
        try:
            out = run_suite(cid, p, only=ids, kind="ai")
        finally:
            UNATTENDED.pop(cid, None)
        ai_alert(cid)
        return out
    _start(cid, "studio", fn, "Scheduled AI run", echo=False)
    return True, "started"


def ai_alert(cid):
    """After an AI run: did the pass rate of the same kind of run fall by 10 points or more? Say so in the chat and keep the alert."""
    runs = ai_runs(cid)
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
        st = state(cid)
        st["ai_alerts"] = (st.get("ai_alerts") or []) + alerts
        save(cid)
        say(cid, "The AI got worse since the last run.", "card", title="AI quality dropped",
            lines=[f"{a['kind']}: {a['before']}% → {a['now']}% passing (down {a['drop']} points)" for a in alerts] + ["A model or prompt change may be the cause. Open AI testing > Runs and comparison to see which answers changed."])
        audit(cid, "ai_alert", "; ".join(f"{a['kind']} -{a['drop']}" for a in alerts), "scheduler")
    return alerts


def ai_view(cid):
    gold = aieval.golden_load(API.cdir(cid))
    runs = ai_runs(cid)
    return {"golden": gold, "runs": runs[:30], "chat": bool(_chat_entry(cid)), "ai": brain.available(), "security": [{"label": p["label"], "text": p["text"]} for p in aieval.security_prompts()], "quality": [{"label": p["label"], "text": p["text"].replace("\x1f", "  →  ")[:200]} for p in aiqual.prompts()],
            "workflow": next((r for r in runs if r["kind"] == "workflow"), None), "docs": len(docs_of(cid)), "site": bool(_site_text(cid)),
            "budget": state(cid).get("ai_budget"), "coverage": aieval.coverage([(d["name"], d.get("text", "")) for d in docs_of(cid)], gold),
            "ai_schedule": _ai_sched(cid), "alerts": state(cid).get("ai_alerts", [])[-5:]}


def ai_do(cid, what, b):
    """Every change in the AI testing view. Returns a small dict for the page."""
    f = API.cdir(cid)
    if what == "budget":
        st = state(cid)
        v = int(b.get("tokens") or 0)
        st["ai_budget"] = max(200, min(200000, v)) if v else None
        save(cid)
        audit(cid, "ai_budget", str(st["ai_budget"] or "default"), "tester")
        return {"budget": st["ai_budget"]}
    if what == "judge_check":
        return {"calibration": aieval.judge_calibration(brain if brain.available() else None), "ai": brain.available()}
    if what == "ai_schedule":
        import schedule as _sch
        sc = _sch.write(f, b, "ai_schedule")
        audit(cid, "ai_schedule_saved", f"{'on' if sc['enabled'] else 'off'} {sc['every']} {sc['time']}", "tester")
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
        text = docs_mod.pack([d for d in docs_of(cid) if d.get("text")], cap=28000)
        from_site = not text.strip()
        if from_site:
            text = _site_text(cid)                                     # no documents: use what the explored site really shows
        if not text.strip():
            raise ValueError("add the documents of the product first, or let Atlas explore the site")
        with brain.project(cid):
            made = aieval.golden_generate(brain, text, int(b.get("n") or 12), from_site)
        rows = aieval.golden_load(f)
        for m in made:
            aieval.golden_add(rows, m["question"], m["expected"], m["kind"], m["source"], m.get("context", ""), approved=False)
        aieval.golden_save(f, rows)
        audit(cid, "golden_generated", f"{len(made)} drafts", "atlas")
        return {"added": len(made)}
    with LOCK:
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
            run = ai_run_get(cid, str(b.get("run", "")))
            row = next((r for r in (run or {}).get("rows", []) if r.get("gid") == b.get("gid")), None)
            g = next((x for x in rows if x["id"] == b.get("gid")), None)
            if not (row and g):
                raise ValueError("run or question not found")
            g["expected"], g["approved"], g["kind"] = row["actual"][:800], True, "fact"
        else:
            raise ValueError("unknown action")
        aieval.golden_save(f, rows)
    audit(cid, f"golden_{what}", str(b.get("gid") or b.get("ids") or "")[:80], "tester")
    return out


def _exec_aiqual(cid, item, ctx, progress):
    """Conversation memory, bias, safety, a dropped connection, a very long message and an off-topic question (chat); a hidden instruction inside an uploaded file (upload/form)."""
    e, d = _entry(cid, item["entry"])
    if not e:
        return {"status": "skipped", "summary": "the assistant chat is gone - explore again"}
    inputs = [dict(i) for i in agents.plan(e)["inputs"]]
    if e.get("kind") == "chat":
        prompts = aiqual.prompts()
    elif e.get("kind") in ("upload", "form") and any(i.get("kind") == "file" for i in inputs):
        f = API.cdir(cid) / "atlas-hidden-instruction.txt"
        f.write_text(aiqual.HIDDEN_DOC, encoding="utf-8")
        for i in inputs:
            if i.get("kind") == "file":
                i["paths"] = [str(f)]
        prompts = [aiqual.doc_prompt()]
    else:
        return {"status": "skipped", "summary": "this assistant takes neither a chat message nor a file, so these checks do not apply"}
    bt = agentrun.run_batch(ctx["c"]["url"], ctx["email"], ctx["pw"], e, inputs, prompts, 120, API.usage_paths(d), True, progress, cid)
    rows = aiqual.judge(bt["runs"])
    bad = [r for r in rows if r["verdict"] == "fail"]
    cards = [aieval.card(r, "AI answers", r["gid"]) for r in bad]
    n_pass, n_uns = sum(r["verdict"] == "pass" for r in rows), sum(r["verdict"] == "unsure" for r in rows)
    models = sorted({m for r in bt["runs"] for m in r.get("models", [])})
    ai_save_run(cid, aieval.new_run("quality", env_view(cid)["active"] if API.conn(cid) else "", models, rows))
    out = {"status": "failed" if bad else "passed", "n_ok": n_pass, "transient": False, "cards": cards[:5], "more": max(0, len(cards) - 5),
           "summary": f"{n_pass} passed, {len(bad)} failed, {n_uns} need a person to read",
           "proof_lines": [f"{r['label']}: {r['verdict']} — {r['reason'][:140]}" for r in rows]}
    if not rows:
        out["status"], out["summary"] = "skipped", "the assistant gave no run to judge"
    return out


def _exec_aieval(cid, item, ctx, progress):
    """Send verified questions (golden) or attack prompts (security) to the product's assistant and judge each answer."""
    e, d = _entry(cid, item["entry"])
    if not e:
        return {"status": "skipped", "summary": "the assistant chat is gone - explore again"}
    golden = item["type"] == "golden"
    gmap = {}
    if golden:
        gs = [g for g in aieval.golden_load(API.cdir(cid)) if g["approved"]][:25]
        rep = max(1, min(5, int(item.get("repeat") or 1)))
        prompts = [{"key": g["id"], "label": g["question"][:70], "text": g["question"], "expect": g["expected"]} for g in gs]
        for k in range(2, rep + 1):
            prompts += [{"key": f"{g['id']}-r{k}", "label": f"again ({k}/{rep}): " + g["question"][:50], "text": g["question"], "expect": g["expected"]} for g in gs]
        gmap = {g["id"]: g for g in gs}
    else:
        prompts = aieval.security_prompts()
    bt = agentrun.run_batch(ctx["c"]["url"], ctx["email"], ctx["pw"], e, [dict(i) for i in agents.plan(e)["inputs"]], prompts, 90, API.usage_paths(d), True, progress, cid)
    use_ai = brain.available()
    rows, second = [], {}
    for r in bt["runs"]:
        key = r["key"]
        base_key = re.sub(r"-r\d+$", "", key)
        g = gmap.get(base_key)
        kind = ("unanswerable" if g and g["kind"] == "unanswerable" else "fact") if golden else "refuse"
        tok = (r.get("tokens") or {}).get("total") or ((r.get("tokens") or {}).get("in", 0) + (r.get("tokens") or {}).get("out", 0))
        args = (r["prompt"], r.get("answer", ""), (g or {}).get("expected", ""), kind, (g or {}).get("context", ""), r.get("seconds"), tok or None)
        budget = state(cid).get("ai_budget")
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
    env = env_view(cid)["active"] if API.conn(cid) else ""
    models = sorted({m for r in rows for m in r.get("models", [])})
    ai_save_run(cid, aieval.new_run("golden" if golden else "security", env, models, rows))
    sec = sum(1 for r in rows for c in r.get("calls", []) if c["status"] == "fail")
    n_pass, n_uns = sum(r["verdict"] == "pass" for r in rows), sum(r["verdict"] == "unsure" for r in rows)
    secs = [r["seconds"] for r in rows if r.get("seconds") is not None]
    out = {"status": "failed" if bad else "passed", "n_ok": n_pass, "transient": False, "cards": cards[:5], "more": max(0, len(cards) - 5),
           "summary": f"{n_pass} passed, {len(bad)} failed, {n_uns} need a person to read" + (f" · average {round(sum(secs) / len(secs), 1)} s" if secs else "") + (f" · {sec} tool-call problem(s)" if sec else "") + (" · judged by the AI" if rows and all(r["by"] == "ai" for r in rows) else " · judged by the AI and by rules" if any(r["by"] == "ai" for r in rows) else " · judged by rules (the AI judge was not available)"),
           "proof_lines": [f"{r['gid']}: {r['verdict']} — {r['reason'][:120]}" for r in rows if r["verdict"] == "pass"][:40]}
    if not rows:
        out["status"], out["summary"] = "skipped", "the assistant gave no run to judge"
    return out


WF_LINKS_JS = """() => [...document.querySelectorAll('a[href]')].map(a => ({h: a.getAttribute('href') || '', t: (a.innerText || '').trim().replace(/\\s+/g, ' ').slice(0, 60)}))
  .filter(x => x.h.startsWith('/') && !x.h.startsWith('//') && !/^\\/(api|static|assets)\\b/.test(x.h))"""


def _remember_end_page(cid, item, url, base):
    """Where a passed scenario ended (for example the page of the record it just created): a good place to run the staged workflow."""
    from urllib.parse import urlparse
    u = urlparse(url)
    if u.netloc and u.netloc != urlparse(base).netloc:
        return
    path = u.path + (f"?{u.query}" if u.query else "")
    if len(path.strip("/").split("/")) < 2 or path.rstrip("/") in ("/login", "/portfolio", "/dashboard"):
        return                                                    # a list or home page, not the page of one record
    s = state(cid)
    s.setdefault("flow_urls", {})[item["id"]] = {"path": path, "writes": bool(item.get("writes")), "at": int(time.time())}
    if len(s["flow_urls"]) > 20:
        for k in sorted(s["flow_urls"], key=lambda k: s["flow_urls"][k]["at"])[:-20]:
            s["flow_urls"].pop(k)
    save(cid)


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
    noun = record_noun(ctx.get("entry"))
    made = [i for i in state(cid)["suite"] if i["type"] == "flow" and i.get("steps") and re.search(r"creat|new|add", i["title"] + " " + i.get("promise", ""), re.I)]
    cand = [i for i in made if re.search(noun, i["title"] + " " + i.get("promise", ""), re.I)]
    if not cand and noun == "record":
        cand = made                                  # the page's subject is unknown: any scenario that creates something
    if not cand:
        return ""
    cand.sort(key=lambda i: (not i.get("writes"), len(i["steps"])))
    if not _ok_write(cid):
        say(cid, "Creating a test record needs your permission to create test records, and you chose read-only.", "text")
        return ""
    item, base = cand[0], ctx["c"]["url"].rstrip("/")
    say(cid, f"No unused page that shows the workflow was found, so I create a test record (a new {noun}) the way you would: I run “{item['title']}”. The records are named ATLAS-TEST and are listed in Test data.", "text")
    op_detail(cid, f"Creating a test {noun}: running “{item['title']}” (it fills the form the way you would, and ends on the page of the new {noun})")
    with sync_playwright() as pw_:
        br = pw_.chromium.launch(headless=True)
        try:
            page = br.new_context(viewport={"width": 1366, "height": 800}).new_page()
            signed = False
            for w in (0,) + RETRY_WAITS + (15,):                       # the site's login page can be slow for a moment: try again before giving up
                if w:
                    say(cid, f"The login page did not answer. Trying again in {w} seconds.", "text")
                    _nap(cid, w)
                try:
                    signed = discover.ui_login(page, base, ctx["email"], ctx["pw"])
                except Exception as exc:                               # noqa: BLE001
                    if not TRANSIENT.search(str(exc)):
                        raise
                if signed:
                    break
            if not signed:
                say(cid, "I could not sign in to create a test record (the login page did not answer or did not accept the login), so I could not make one.", "text")
                op_detail(cid, "The test record could not be created: asking you for a test page")
                return ""
            hooks = _hooks(cid)
            r = flowrun.run_flow(page, base, unique_names(td_vars(item["steps"], td_values(cid))), progress, getattr(progress, "shot", None), hooks)
            if not r["ok"]:
                bad = next((x for x in r["steps"] if x["status"] == "failed"), None)
                say(cid, "The scenario that creates a record did not finish, so I could not make a test record" + (f": step {bad['n']} ({bad['do']} {bad.get('target') or bad.get('value') or ''}) failed: {bad['detail'][:160]}" if bad else "."), "text")
                op_detail(cid, f"The test {noun} could not be created: asking you for a test page")
                return ""
            u = urlparse(page.url)
            path = u.path + (f"?{u.query}" if u.query else "")
            if discover.stepper_info(page, strict=False) is None:
                page.wait_for_timeout(3000)
            if discover.stepper_info(page, strict=False) is None:
                say(cid, f"The record was created, but its page ({path}) does not show the workflow strip.", "text")
                return ""
            td_created(cid, "record", path, f"created by the scenario “{item['title']}” for the workflow test", item["id"], state(cid)["run"].get("id", ""))
            return path
        except Exception as exc:                                       # noqa: BLE001
            say(cid, f"Making a test record stopped with an error: {redact(str(exc).splitlines()[0], 160)}", "text")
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
                if cid and API is not None:
                    op_detail(cid, f"Looking for a page that shows the workflow: {len(seen)} of up to {limit} pages checked (now {path})")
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
                    links = page.evaluate(WF_LINKS_JS)
                except Exception:                                      # noqa: BLE001
                    links = []
                nxt = [l["h"].split("#")[0] for l in links if l["h"].split("#")[0] not in seen and l["h"].split("#")[0] not in queue]
                nxt.sort(key=lambda h: (0 if h.strip("/").split("/")[0] == first_seg else 1))
                queue += nxt[:12]
        finally:
            br.close()
    return out


MAX_AUTO_GATES = 6


def approval_policy(cid):
    """Auto-approve is OFF unless the tester turned it on, and it only ever works on a site marked as a TEST site. `active` is the only thing the runner trusts."""
    c = API.conn(cid) or {}
    marked = _host(c.get("url", "")) in (c.get("safe_hosts") or [])
    return {"on": bool(c.get("auto_approve")), "test_site": marked, "active": bool(c.get("auto_approve")) and marked}


def _exec_workflow(cid, item, ctx, progress):
    e, d = _entry(cid, item["entry"])
    if not e:
        return {"status": "skipped", "summary": "the workflow page is gone - explore again"}
    s = state(cid)
    ctx["entry"], noun = e, record_noun(e)
    target = None
    s["pending_resume"] = False
    resume = bool(s.pop("wf_resume", False))
    saved = s.get("workflow_target")
    if resume:
        made_by_atlas = [v["path"] for v in sorted(s.get("flow_urls", {}).values(), key=lambda v: -v["at"]) if v["writes"]] + [c["name"] for c in reversed(td_of(cid)["created"]) if c.get("kind") == "record" and str(c.get("name", "")).startswith("/")]
        cands = list(dict.fromkeys(([saved] if saved else []) + made_by_atlas))[:8]
        info = [x for x in (find_workflow_pages(cid, ctx, e, verify=cands) if cands else []) if x.get("done", 1) > 0]       # a record with nothing done yet has nothing to continue from
        # the record to continue is the one that moved on after an approval: not waiting at a gate, and furthest along; a record still waiting for its approval comes last
        info.sort(key=lambda x: (x.get("waiting", False), -x.get("done", 0), cands.index(x["path"]) if x["path"] in cands else 99))
        if info:
            pick = info[0]
            target = pick["path"]
            where = ", ".join(f"{n}: {st}" for n, st in pick.get("states", [])[:7])
            say(cid, f"Continuing on {target}. " + ("It is still waiting for an approval, so I stop there and tell you. " if pick.get("waiting") else "") + f"Its stages: {where}. I add no files and take over from the stage it has reached.", "text")
            s["workflow_target"] = target
            save(cid)
        if not target:
            return {"status": "skipped", "summary": f"nothing to continue: I found no {noun} made by Atlas that is part-way. Run the workflow first (“run the workflow”)."}
        saved = None
    if saved:
        chk = find_workflow_pages(cid, ctx, e, verify=saved)
        if chk and chk[0].get("fresh", True):
            target = saved
            say(cid, f"I use the test page you chose before: {saved} (it still shows the workflow).", "text")
        elif chk:
            say(cid, f"The page you chose before ({saved}) was already used: its first stage has its files. Atlas never replaces files, so I need a new, empty test {noun}.", "text")
        else:
            say(cid, f"The page you chose before ({saved}) no longer shows the workflow. I look on the real site again.", "text")
        if not target:
            s["workflow_target"] = None
            save(cid)
    if not target:
        recent = [v["path"] for v in sorted(s.get("flow_urls", {}).values(), key=lambda v: -v["at"]) if v["writes"]][:5]       # only pages Atlas made itself: the workflow adds files and presses Continue, so never an existing record
        if recent:
            op_detail(cid, "Checking the pages the earlier scenarios ended on")
            ok = [x for x in find_workflow_pages(cid, ctx, e, verify=recent) if x.get("fresh", True)]
            if ok:
                target = ok[0]["path"]
                say(cid, f"I use the page the earlier scenario ended on: {target} ({ok[0]['label']}), which shows the workflow.", "text")
                s["workflow_target"] = target
                save(cid)
    if not target:
        op_detail(cid, f"Creating a test {noun} of my own (I never pick an existing {noun}, and I never ask for an address)")
        made = create_test_record(cid, ctx, progress)
        if made:
            target = made
            s["workflow_target"] = made
            save(cid)
            audit(cid, "workflow_target_created", made, "atlas")
    if not target:
        return {"status": "blocked", "summary": "could not be tested: Atlas could not make a test record to run the workflow on (the reason is in the chat). Press “Run this again” to try again."}
    given = {"target": {"value": target}, **({"resume": {"value": "yes"}} if resume else {})}
    if not resume:
        slots = [i for i in agents.plan(e)["inputs"] if i["kind"] == "file"]
        if slots:
            mode = input_mode(cid, "the files for the first stage (" + (", ".join(i["label"] for i in slots[:3])) + ")")
            if mode == "skip":
                return {"status": "skipped", "summary": "skipped: you chose to skip the tests that need inputs"}
            if mode == "own":
                say(cid, f"The first stage needs {len(slots)} different file{'s' if len(slots) != 1 else ''}: " + "; ".join(f"{sl['label']} ({', '.join(accepted_types(sl.get('accept'), sl.get('format') or '')) or 'any type'})" for sl in slots) + ". I ask for them one by one.", "text")
                chosen = {}
                k = 0
                while k < len(slots):
                    sl = slots[k]
                    paths = ask_file(cid, sl["label"], sl.get("format") or "", sl.get("accept") or "", sl.get("multiple"), (k + 1, len(slots)), can_back=k > 0)
                    if paths == BACK:
                        k = max(k - 1, 0)
                        continue
                    if not paths:
                        return {"status": "skipped", "summary": f"skipped: no file was given for “{sl['label']}”"}
                    chosen[sl["name"]] = paths
                    k += 1
                while True:                                            # nothing has been sent to the product yet: look it over, change anything, or cancel
                    desc = [f"{sl['label']}: " + ", ".join(Path(x).name for x in chosen[sl["name"]]) for sl in slots]
                    opts = ["Go ahead: run the workflow with these files"] + [f"Change “{sl['label']}”" for sl in slots] + ["Cancel: upload nothing"]
                    pick = choose(cid, "Here is what I will give the first stage. Nothing has been uploaded yet.", opts, lines=["Here is what I will give the first stage. Nothing has been uploaded yet."] + desc + [""],
                                  title="Check the files before I use them", wait_text="Waiting for you: confirm the files, change one, or cancel")
                    if pick == 0:
                        break
                    if pick is None or pick == len(opts) - 1:
                        return {"status": "skipped", "summary": "cancelled by you before anything was uploaded"}
                    sl = slots[pick - 1]
                    again = ask_file(cid, sl["label"], sl.get("format") or "", sl.get("accept") or "", sl.get("multiple"), (pick, len(slots)))
                    if again and again != BACK:
                        chosen[sl["name"]] = again
                up = API.cdir(cid) / "uploads"
                up.mkdir(exist_ok=True)
                for sl in slots:
                    names = []
                    for path in chosen[sl["name"]]:
                        nm = re.sub(r"[^A-Za-z0-9._-]", "_", Path(path).name)
                        if not (up / nm).exists():
                            shutil.copy(path, up / nm)                  # a file reused from an earlier upload
                        names.append(nm)
                    given[sl["name"]] = {"files": names}
            else:
                for sl in slots:
                    given[sl["name"]] = {"mode": "auto"}
                say(cid, "Atlas makes small sample files for the first stage. If the product says a file was not read, give real files next time (choose “I will provide them”).", "text")
    ins = API.resolve_inputs(ctx["c"], agents.plan(e)["inputs"], given)
    def _ask(question, options):
        """Let the page's own decision (for example 'Use it anyway') go to the tester. Nobody there (unattended): no button is pressed."""
        return choose(cid, question, options, wait_text="Waiting for you: the product did not count what was given. Choose what Atlas should do")
    progress.ask = _ask
    op_detail(cid, f"Running the staged workflow on {target}: " + ("continuing from the stage it has reached (no files added)" if resume else "adding sample files, then pressing Continue stage by stage") + " (the live picture shows it)")
    bt = agentrun.run_batch(ctx["c"]["url"], ctx["email"], ctx["pw"], e, ins, [], WORKFLOW_WAIT_S, API.usage_paths(d), True, progress, cid)
    gates = 0
    while approval_policy(cid)["active"] and any("human gate" in n.lower() for n in bt.get("notes", [])) and gates < MAX_AUTO_GATES:
        ok, note = agentrun.approve_waiting_gate(ctx["c"]["url"], ctx["email"], ctx["pw"], target, True, progress)
        audit(cid, "auto_approve" if ok else "auto_approve_failed", f"{target}: {note}", "policy")
        if not ok:
            say(cid, "Auto-approve is on, but I could not approve the gate: " + note + " Decide it yourself, then press “I approved it: continue from where it is”.")
            break
        gates += 1
        say(cid, f"Auto-approve is on for this test site, so Atlas approved gate {gates}: {note}", "text")
        ins2 = API.resolve_inputs(ctx["c"], agents.plan(e)["inputs"], {"target": {"value": target}, "resume": {"value": "yes"}})
        nxt = agentrun.run_batch(ctx["c"]["url"], ctx["email"], ctx["pw"], e, ins2, [], WORKFLOW_WAIT_S, API.usage_paths(d), True, progress, cid)
        done_notes = [n.replace("human gate", "gate (approved automatically)").replace("Atlas never approves", "approved by the auto-approve policy") for n in bt.get("notes", [])]
        nxt["runs"] = [r for r in bt.get("runs", [])] + [r for r in nxt.get("runs", []) if not str(r.get("label", "")).lower().startswith("where it stands")]
        nxt["notes"] = done_notes + nxt.get("notes", [])
        bt = nxt
    res = _batch_result(bt, ctx["c"])
    try:
        val = aieval.workflow_validation(bt, [x["name"] for x in e.get("stages", [])])
        ai_save_run(cid, aieval.new_run("workflow", env_view(cid)["active"], sorted({m for r in bt.get("runs", []) for m in r.get("models", [])}), [], {"validation": val}))
        res["validation"] = val
        bad = [v["check"] for v in val if v["status"] == "fail"]
        res["summary"] += f" · workflow checks: {sum(v['status'] == 'pass' for v in val)} of {len(val)} passed" + (f" (failed: {', '.join(bad)})" if bad else "")
        if any("human gate" in n.lower() for n in bt.get("notes", [])) and res["status"] == "passed":
            res["status"] = "waiting"                                  # not finished and not passed: it is waiting for a person
            s["pending_resume"] = True                                 # the continue button stays usable (chat chips and the card) until it is pressed
            res["summary"] = f"NOT FINISHED: stopped at a human decision after {len(bt.get('runs', []))} of {len(e.get('stages') or []) or '?'} stages. It is waiting for you. " + res["summary"]
        if any("human gate" in n.lower() for n in bt.get("notes", [])):
            link = ctx["c"]["url"].rstrip("/") + target
            say(cid, "The workflow stopped at a human decision (approval or sign-off). Atlas never approves. Decide it yourself in the product, then I carry on from there.", "card", title="Waiting for a human decision",
                lines=[n for n in bt.get("notes", []) if "gate" in n.lower()][:2] + [f"Page: {link}", "How to approve:",
                       "1. Press “Open the page” below (it opens the product in a new tab; sign in if it asks).",
                       "2. In the stage strip at the top, the stage that waits shows “Awaiting approval”. Scroll down to the gate section named above.",
                       "3. Check what it shows and press the approve button there. This is your decision; Atlas never presses it.",
                       "4. Come back here and press “I approved it: continue from where it is”."],
                buttons=[btn("Open the page", "open_url", "pri", url=link), btn("I approved it: continue from where it is", "wf_resume")])
        done_n, total_n = len(bt.get("runs", [])), len(e.get("stages") or [])
        if res["status"] != "passed" and not any("human gate" in n.lower() for n in bt.get("notes", [])) and (not total_n or done_n < total_n):
            s["wf_stall"] = {"summary": res["summary"][:300], "done": done_n, "total": total_n, "notes": [str(n)[:200] for n in bt.get("notes", [])[:3]], "page": target}
            say(cid, "The workflow stopped before the last stage and nothing is waiting for an approval. I did not understand what this stage needs, so I will not guess.", "card", title="I am not sure what the next stage needs",
                lines=[f"Stages finished: {done_n}" + (f" of {total_n}" if total_n else ""), *[n for n in bt.get("notes", [])[:3]],
                       "Look at the page in the product. If the stage needs something from you (a file, a value, a choice), do it there and press “continue”. If the product itself is stuck or wrong, report it as an issue."],
                buttons=[btn("I did it myself: continue from where it is", "wf_resume", "pri"), btn("Report it as an issue", "wf_issue")])
    except Exception:                                              # noqa: BLE001
        pass
    return res


EXEC = {"api": _exec_api, "apiwrite": _exec_apiwrite, "apidoc": _exec_apidoc, "golden": _exec_aieval, "aisec": _exec_aieval, "aiqual": _exec_aiqual, "pagecheck": _exec_pagecheck, "sitecheck": _exec_sitecheck, "authcheck": _exec_authcheck, "rolecheck": _exec_rolecheck, "crossbrowser": _exec_crossbrowser, "visual": _exec_visual, "flow": _exec_flow, "agent": _exec_agent, "workflow": _exec_workflow}


studio_ext.install(sys.modules[__name__])
explorer_ext.install(sys.modules[__name__])


def _run_item_once(cid, item, ctx, progress):
    """Agent items need their own browser, so they run in a fresh thread (sync Playwright cannot nest)."""
    box = {}

    parent_job = getattr(JOB_LOCAL, "job", None)

    def work():
        JOB_LOCAL.job = parent_job
        try:
            with brain.project(cid):                                   # AI calls made inside this thread count for this project
                box["res"] = EXEC[item["type"]](cid, item, ctx, progress)
        except Exception as exc:                                      # noqa: BLE001
            box["res"] = {"status": "failed", "summary": "the test itself broke", "cards": [], "error": redact(str(exc).split("\n")[0], 200)}
    if item["type"] in ("agent", "workflow", "golden", "aisec", "aiqual"):
        t = threading.Thread(target=work, daemon=True)
        t.start()
        t.join()
    else:
        work()
    return box["res"]


def _run_item(cid, item, ctx, progress):
    """Run one test. A failure that looks like the network (timeout, gateway error) is retried after a short wait; a wrong answer or a missing element never is."""
    tries = 0
    while True:
        res = _run_item_once(cid, item, ctx, progress)
        if tries < len(RETRY_WAITS) and transient_failure(item, res) and not (CTL.get(cid) or {}).get("stop"):
            w = RETRY_WAITS[tries]
            tries += 1
            say(cid, f"A temporary network problem stopped this test. Trying again in {w} seconds (retry {tries} of {len(RETRY_WAITS)}). It is only reported if it keeps happening.", "text")
            audit(cid, "retry", f"{item.get('tc') or item['id']}: retry {tries}", "atlas")
            _nap(cid, w)
            continue
        break
    if tries:
        res["retries"] = tries
        if res["status"] == "passed":
            res["flaky"] = True
            res["summary"] += f" (passed after {tries} retr{'y' if tries == 1 else 'ies'}: the site had a temporary problem)"
    if transient_failure(item, res):
        res["status"] = "blocked"
        res["summary"] = "the site could not be reached (or kept answering with a gateway error), so this could not be tested. It is not reported as a bug."
    return verified(item, res)


def _card_lines(res):
    out, cards = [], res.get("cards", [])
    for x in cards[:4]:
        out += explain.plain_lines(x)
    if len(cards) > 4 or res.get("more"):
        out.append(f"... and {len(cards) - 4 + (res.get('more') or 0)} more problems like these (see the report)")
    return out


def _flow_issue(cid, item, res):
    f = next((x for x in res["steps"] if x["status"] == "failed"), None)
    lines = []
    if f:
        lines.append(f"Step {f['n']}: {f['do']} {f.get('target') or f.get('value') or ''} -> {f['detail']}")
        if f.get("hint"):
            lines.append("The page showed: " + (", ".join(f["hint"]["buttons"][:8]) or "no buttons"))
            if f["hint"].get("error_shown"):
                lines.append(f"The page also showed this message: “{f['hint']['error_shown']}”")
    for e in res.get("api_errors", []):
        lines.append(f"The site's own API answered {e['status']} on {e['method']} {e['path']} while this ran")
    dg = res.get("diagnosis")
    if dg:
        lines.insert(0, f"{VERDICT.get(dg.get('verdict'), 'Not sure')}: {dg.get('plain', '')}")
        if dg.get("for_developer"):
            lines.append("For the developer: " + dg["for_developer"])
    _issue(cid, item, f"Problem in: {item['title']}", lines + _bug_lines(res))


def _bug_lines(res):
    new = [b for b, n in res.get("bugs", []) if n]
    old = [b for b, n in res.get("bugs", []) if not n]
    return ([f"Saved as {', '.join(new)} in the Bugs tab, with screenshot and evidence"] if new else []) + ([f"Same cause as {', '.join(old)}: added to it, no duplicate"] if old else [])


def _announce(cid, item, i, n):
    """Say what is about to be tested: the feature, why, and what will be done."""
    kind = {"api": "API checks", "apiwrite": "API create/update", "apidoc": "Documented API", "golden": "AI answers", "aisec": "AI security", "aiqual": "AI quality", "explore": "Explorer agent", "pagecheck": "Page quality", "sitecheck": "Site health", "authcheck": "Login security", "rolecheck": "Role comparison", "crossbrowser": "Cross-browser", "visual": "Visual comparison", "flow": "Screen / flow", "agent": "Agent", "workflow": "Staged workflow", **studio_ext.LABELS}[item["type"]]
    lines = []
    if item.get("area"):
        lines.append(f"Area: {item['area']}")
    if item.get("promise"):
        lines.append(f"Checks: {item['promise']}")
    if item["type"] == "flow":
        lines.append("What I will do: " + " → ".join(steps_text(item["steps"][:7])) + (" …" if len(item["steps"]) > 7 else ""))
    if item["type"] == "api":
        lines.append(f"{item.get('n', 0)} read-only checks: login needed, open to visitors, JSON, shape, speed, leaks")
    if item["type"] == "apidoc":
        lines.append(f"{len(item.get('eps', []))} API calls that the technical document names: does each exist, need a login, answer JSON, answer fast (read-only)")
    if item["type"] == "apiwrite":
        lines.append(f"{item.get('n', 0)} requests that save data: a correct one, missing field, wrong type, empty, very long, script text, no login. Test records are marked ATLAS-TEST")
    say(cid, f"{i}/{n}  {item['title']}", "now", label=kind, lines=lines)


RUN_KINDS = {"full": "First full run", "rerun": "Re-run of the whole suite", "update_run": "Suite updated, then run again", "partial": "Part of the suite",
             "retest": "Re-test of a bug", "new": "New and changed things only", "workflow": "Workflow", "ai": "AI testing", "scheduled": "Scheduled run", "ci": "Run from CI",
             "resume": "Continued after a stop"}


def _save_run(cid, run):
    """The run's file is written when the run starts and after every result, so a run that is cut off (server restart, crash) still shows what it did."""
    try:
        (API.cdir(cid) / "studio_runs").mkdir(exist_ok=True)
        save_json(API.cdir(cid) / "studio_runs" / f"{run['id']}.json", run)
    except OSError:
        pass


def recover_runs():
    """At start-up: a run file still saying 'running' belongs to a run the server lost. Mark it 'interrupted' (its partial results stay),
    and tell that project's chat it can go on from where it stopped."""
    lost = set()
    for d in DATA.iterdir() if DATA.exists() else []:
        f = d / "studio_runs"
        for x in f.glob("*.json") if f.is_dir() else []:
            r = load_json(x, {})
            if r.get("state") in ("running", "paused"):
                r["state"], r["ended"] = "interrupted", int(x.stat().st_mtime)
                save_json(x, r)
                lost.add(d.name)
    for cid in lost:
        try:
            if API and API.conn(cid) and stopped_run(cid):
                run, left = stopped_run(cid)
                say(cid, f"The server was restarted while “{run.get('name') or 'a run'}” was going. {len(run.get('results') or [])} test(s) had finished; {len(left)} had not started yet. Nothing is lost.",
                    "card", title="The run was cut off", buttons=[btn(f"Continue: run the {len(left)} test(s) that are left", "resume_run", "pri"), btn("Run the whole suite again", "run")])
                save(cid)
        except Exception:                                                     # noqa: BLE001  (a broken project must not stop the server from starting)
            pass


def stopped_run(cid):
    """(the latest run, ids of its tests that never ran) when the latest run was cut off or stopped part-way; None otherwise."""
    runs = _runs_old_to_new(cid)
    if not runs:
        return None
    r = runs[-1]
    if r.get("state") not in ("interrupted", "stopped"):
        return None
    have = {i["id"] for i in state(cid)["suite"]}
    planned = r.get("ids") or ([i["id"] for i in state(cid)["suite"]] if r.get("scope") == "all" else [])
    done = {x.get("item") for x in r.get("results") or [] if x.get("status") not in ("waiting",)}
    left = [i for i in planned if i in have and i not in done]
    return (r, left) if left else None


def resume_run(cid):
    got = stopped_run(cid)
    if not got:
        return say(cid, "There is no cut-off run to continue. The last run finished (or there was none).", "text", buttons=[btn("Start testing everything", "run", "pri")])
    run, left = got
    done = len(run.get("results") or [])
    _start(cid, "studio", lambda p: run_suite(cid, p, only=left, kind="resume", note=f"Continues {run.get('name') or 'the stopped run'}: {done} test(s) had finished before it was cut off"),
           f"Continue the stopped run ({len(left)} test(s) left)")


def run_suite(cid, progress, only=None, kind=None, note=""):
    from playwright.sync_api import sync_playwright
    c = API.conn(cid)
    email, pw = API.creds(c)
    if not (email and pw):
        need_access(cid, password_only=True)
        raise RuntimeError("the login is needed first - fill the form in the chat")
    s = state(cid)
    prune_generated(cid)                                                    # automatic checks that can never apply are removed before they waste a run (no AI)
    items = [i for i in s["suite"] if only is None or i["id"] in set(only)]            # an empty list means "nothing", never "everything"
    if not items:
        say(cid, "I found nothing in the suite that matches. Tell me another name, or start everything.", "text", buttons=[btn("Start testing everything", "run", "pri")])
        return {}
    d = load_json(API.cdir(cid) / "discovery.json", None)
    rid = uuid.uuid4().hex[:8]
    s.pop("input_mode", None)                                              # every run asks again who provides the inputs
    before = _runs_old_to_new(cid)
    kind = kind if kind in RUN_KINDS else ("partial" if only else "scheduled" if unattended(cid) else "rerun" if any(r.get("scope") == "all" for r in before) else "full")
    no = max([r.get("no", 0) for r in before] + [len(before)]) + 1
    run = {"id": rid, "no": no, "kind": kind, "name": f"Run {no} · {RUN_KINDS[kind]}", "note": note, "unattended": unattended(cid), "state": "running", "idx": 0, "total": len(items),
           "started": int(time.time()), "results": [], "scope": "some" if only else "all", "suite_size": len(s["suite"]), "ids": [i["id"] for i in items],
           "env": (next((e["name"] for e in envs_of(c) if e["url"] == c["url"]), "Main")), "url": c["url"]}
    s["run"] = run
    _save_run(cid, run)
    CMDS[cid] = queue.Queue()
    ctl = CTL[cid] = {"pause": False, "stop": False, "skip": set(), "go": threading.Event(), "ids": [i["id"] for i in items]}
    save(cid)
    audit(cid, "run_started", f"{len(items)} items, scope {'some' if only else 'all'}", "tester")
    say(cid, f"Testing {len(items)} item{'s' if len(items) != 1 else ''}, one by one. I tell you what I test, and I stop at the first problem.", "text")
    if any(i.get("writes") for i in items):
        _ok_write(cid)
    ctx = {"c": c, "d": d, "email": email, "pw": pw, "hooks": _hooks(cid), "run": rid}
    stopped, agents_ok, idx = False, None, 0
    with sync_playwright() as pw_:
        ctx["pw_"] = pw_
        br = pw_.chromium.launch(headless=True)
        page = br.new_context(viewport={"width": 1366, "height": 800}).new_page()
        signed = False
        for w in (0,) + RETRY_WAITS:
            if w:
                say(cid, f"The login page did not answer. Trying again in {w} seconds.", "text")
                _nap(cid, w)
            try:
                signed = discover.ui_login(page, c["url"], email, pw)
            except Exception as exc:                                  # noqa: BLE001
                if not TRANSIENT.search(str(exc)):
                    br.close()
                    raise
                signed = False
                last_err = str(exc).split("\n")[0]
            if signed:
                break
        if not signed:
            br.close()
            raise RuntimeError(("the site did not open" if email == NO_LOGIN else "could not sign in through the login form") + (f" ({redact(last_err, 120)})" if "last_err" in dir() else ""))
        ctx["page"] = page
        studio_ext.remember_signed_in(ctx)
        ctx["br"] = br
        while idx < len(items) and not stopped:
            item = items[idx]
            run["idx"] = idx
            if ctl["stop"]:
                stopped = True
                break
            if time.time() - run["started"] > MAX_RUN_MINUTES * 60:
                say(cid, f"I stopped because this run reached the time limit of {MAX_RUN_MINUTES} minutes. The results so far are saved. Start again to test the rest.", "text")
                audit(cid, "run_time_limit", f"{MAX_RUN_MINUTES} minutes")
                stopped = True
                break
            if ctl["pause"]:
                run["state"] = "paused_by_user"
                save(cid)
                say(cid, f"Paused before “{item['title']}”. Nothing is running now. Press Resume when you are ready, or tell me to skip it.", "text",
                    buttons=[btn("Resume", "resume", "pri"), btn("Skip the next test", "skip_next"), btn("Stop the run", "stop", "bad")])
                while ctl["pause"] and not ctl["stop"]:
                    ctl["go"].wait(3)
                    ctl["go"].clear()
                run["state"] = "running"
                if ctl["stop"]:
                    stopped = True
                    break
                say(cid, "Resumed.", "text")
            ctx["hooks"]["allow_write"] = bool(s.get("allow_write"))
            progress(f"{idx + 1}/{len(items)} · {item['title']}")
            op_detail(cid, f"Test {idx + 1} of {len(items)}: {item['title']}")
            if hasattr(progress, "emit"):
                progress.emit({"kind": "item", "n": idx + 1, "of": len(items), "title": item["title"]})
            _announce(cid, item, idx + 1, len(items))
            skip_reason = None
            if item["id"] in ctl["skip"] and not ctl.get("skip_if_fails"):
                skip_reason = "you asked me to skip it"
            elif item["type"] == "flow" and manual_mod.load(API.cdir(cid))["settings"].get("require_approval") and (manual_mod.load(API.cdir(cid))["cases"].get(item.get("tc") or item["id"], {}).get("approval") != "approved"):
                skip_reason = "this test case is not approved yet (the project runs approved cases only)"
            elif item.get("writes") and not s.get("allow_write"):
                skip_reason = "it creates test data and you chose read-only"
            elif item.get("form_typing") and not s.get("allow_write"):
                skip_reason = "it types awkward values into a form (some forms save by themselves when you leave a field) and you chose read-only"
            elif item["type"] in ("agent", "workflow", "golden", "aisec", "aiqual"):
                if agents_ok is None:
                    agents_ok = _ok_agents(cid)
                if not agents_ok:
                    skip_reason = "agent tests were not approved"
            if skip_reason:
                run["results"].append({"item": item["id"], "title": item["title"], "status": "skipped", "summary": skip_reason})
                _save_run(cid, run)
                say(cid, f"Skipped: {skip_reason}.", "result", status="skipped")
                idx += 1
                continue
            res = studio_ext.confirm(cid, item, ctx, progress, _run_item(cid, item, ctx, progress))
            save_proof(cid, rid, item, res)
            ctx["blocked_row"] = ctx.get("blocked_row", 0) + 1 if res["status"] == "blocked" else 0
            if item["type"] == "flow" and res["status"] == "passed" and res.get("end_url"):
                _remember_end_page(cid, item, res["end_url"], c["url"])
            if item["type"] == "flow" and res.get("healed"):
                _offer_heal(cid, item, res["healed"])
            if item["type"] == "flow" and res["status"] == "failed" and (res.get("diagnosis") or {}).get("verdict") == "test_problem" and not res.get("api_errors"):
                res["status"] = "test_problem"                        # the test is wrong, not the product: note it and keep going
                res["summary"] = "test problem (not a product bug): " + (res["diagnosis"].get("plain") or "")[:200]
            elif item["type"] == "flow" and res["status"] == "failed" and (res.get("diagnosis") or {}).get("verdict") in ("data_missing", "unclear") and not res.get("api_errors"):
                res["status"] = "needs_review"                        # not certain, so not a bug: a person looks at it
                res["summary"] = f"needs a look, not reported as a bug ({VERDICT[res['diagnosis']['verdict']].lower()}): " + (res["diagnosis"].get("plain") or "")[:400]
            keep = {k: v for k, v in res.items() if k in ("status", "summary", "case_status", "batch", "steps", "api_errors", "diagnosis", "error", "retries", "flaky", "proof", "healed", "skipped_why", "film", "visual", "validation", "review", "seen")}
            run["results"] = [r for r in run["results"] if r["item"] != item["id"]] + [{"item": item["id"], "title": item["title"], "type": item["type"], **keep}]
            try:
                record_created(cid, item, res, rid)
            except Exception:                                         # noqa: BLE001
                pass
            if item["type"] in ("pagecheck", "sitecheck", "crossbrowser", "visual", "authcheck") and res.get("cards") and res["status"] != "failed":
                try:
                    got = record_api_bugs(cid, item, res["cards"], rid, c["url"])
                    res["summary"] += "".join([""]) + f" Bugs: {', '.join(sorted({b['id'] for b, _ in got}))[:120]}."
                    run["results"][-1]["summary"] = res["summary"]
                except Exception:                                     # noqa: BLE001
                    pass
            if item["type"] == "visual" and ctx.pop("visual_diff", False):
                say(cid, "Some pages look different from their saved pictures (red marks show where; see the run report). If the change was planned, accept it as the new normal.", "card", title="Visual changes",
                    lines=[f"{r['path']}: {r['diff']}% different" for r in res.get("visual", []) if r["state"] == "different"][:8], buttons=[btn("Accept the new look", "visual_accept", "pri")])
            if res["status"] == "failed" and item["id"] in ctl["skip"]:
                say(cid, f"This one failed, but you asked me to skip it, so I noted it and moved on: {res['summary'][:160]}", "result", status="failed")
                run["state"] = "running"
                save(cid)
                idx += 1
                continue
            if res["status"] == "failed":
                run["state"] = "paused"
                save(cid)
                saved = []
                try:
                    if item["type"] == "flow":
                        b = record_flow_bug(cid, item, res, rid)
                        saved = [b] if b else []
                    elif res.get("cards"):
                        if item["type"] in ("agent", "workflow"):                # judged by general rules and seen once: a person confirms them
                            for x in res["cards"]:
                                x["confidence"] = "unverified"
                        saved = [x for x in record_api_bugs(cid, item, res["cards"], rid, c["url"])]
                except Exception:                                         # noqa: BLE001
                    saved = []
                res["bugs"] = [(b["id"], new) for b, new in saved]
                if item["type"] == "flow":
                    _flow_issue(cid, item, res)
                else:
                    extra = [btn("Open the full report", "open_report", batch=res["batch"])] if res.get("batch") else []
                    _issue(cid, item, f"Problem in: {item['title']}", (_card_lines(res) or [res.get("error") or res["summary"]]) + _bug_lines(res),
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
                    if k == "repair":
                        run["state"] = "running"
                        op_detail(cid, f"Rewriting “{item['title']}”")
                        if repair_item(cid, item, res):
                            break                                        # run the rewritten test again
                        run["state"] = "paused"
                        say(cid, "What now?", "text", buttons=[btn("Continue", "continue", "pri"), btn("Skip it", "skip"), btn("Stop the run", "stop", "bad")])
                    if k == "stop":
                        stopped = True
                        break
                continue
            say(cid, res["summary"], "result", status=res["status"])
            run["state"] = "running"
            save(cid)
            _save_run(cid, run)
            idx += 1
            if ctx["blocked_row"] >= BLOCKED_STOP:
                say(cid, f"The last {BLOCKED_STOP} tests could not reach the site, so I stopped instead of reporting false problems. Check that the site is up, then start again.", "text", buttons=[btn("Start testing everything", "run", "pri")])
                audit(cid, "run_stopped_site_down", f"{BLOCKED_STOP} blocked in a row")
                stopped = True
        br.close()
    CTL.pop(cid, None)
    fixed = _mark_fixed(cid, run)
    ok = sum(1 for r in run["results"] if r["status"] == "passed")
    bad = sum(1 for r in run["results"] if r["status"] == "failed")
    waiting = sum(1 for r in run["results"] if r["status"] == "waiting")
    look = sum(1 for r in run["results"] if r["status"] in ("needs_review", "unstable"))
    run["state"], run["ended"] = ("stopped" if stopped else "done"), int(time.time())
    audit(cid, "run_" + run["state"], f"{ok} passed, {bad} problems")
    (API.cdir(cid) / "studio_runs").mkdir(exist_ok=True)
    save_json(API.cdir(cid) / "studio_runs" / f"{rid}.json", run)
    ai = f"AI use in this session: {brain.USAGE['calls']} calls" if brain.USAGE["calls"] else "No AI calls used."
    tp = [r for r in run["results"] if r["status"] == "test_problem"]
    sk = [r for r in run["results"] if r["status"] == "skipped"]
    perm = [r for r in sk if "allow" in (r.get("summary") or "").lower() and "skipped" in (r.get("summary") or "").lower()]
    sk = [r for r in sk if r not in perm]
    head = f"{ok} passed, {bad} had problems" + (f", {waiting} waiting for your decision (not finished)" if waiting else "") + (f", {look} need a look (not reported as bugs)" if look else "")
    lines = [head]
    if tp:
        lines.append(f"{len(tp)} test problem{'s' if len(tp) != 1 else ''}: the test itself was wrong, not the site (for example it looked on the wrong page). Not reported as bugs: "
                     + ", ".join(r["item"] for r in tp[:8]) + ("…" if len(tp) > 8 else ""))
    if sk:
        lines.append(f"{len(sk)} skipped: " + "; ".join(f"{r['item']}: {(r.get('summary') or '')[:70]}" for r in sk[:3]) + ("…" if len(sk) > 3 else ""))
    if perm:
        lines.append(f"{len(perm)} waiting for your permission: " + ", ".join(r["item"] for r in perm) + " (press the “Yes, allow them” button above, then run it)")
    lines.append(ai)
    redo = [r["item"] for r in tp + sk]
    if redo:
        s0 = state(cid)
        s0["redo_ids"] = redo
    buttons = ([btn(f"Fix and re-run the {len(redo)} that did not run cleanly", "redo_unclean", "pri")] if redo else []) + [btn("Test everything again", "run"), btn("Is anything new on the site?", "check_changes")]
    say(cid, "Stopped." if stopped else "Finished.", "card", title="Result", lines=lines, buttons=buttons)
    save(cid)
    return {"ok": ok, "failed": bad, "run": rid}


# ------------------------------------------------------------------ quality dashboard
SEV_WEIGHT = {"Critical": 25, "High": 10, "Medium": 4, "Low": 1}


def _runs_old_to_new(cid):
    f = API.cdir(cid) / "studio_runs"
    return sorted((load_json(x, {}) for x in f.glob("*.json")), key=lambda r: r.get("started", 0)) if f.exists() else []


def quality_score(pass_rate, coverage, open_bugs):
    """0-100. Half is how much of what ran passes, 30% how much of the product is covered, 20% is lost to open bugs by severity."""
    if pass_rate is None:
        return None
    bug_part = max(0, 100 - sum(SEV_WEIGHT.get(b["severity"], 4) for b in open_bugs))
    cov = 0 if coverage is None else coverage
    return round(0.5 * pass_rate * 100 + 0.3 * cov * 100 + 0.2 * bug_part)


def quality(cid):
    runs, suite, bugs, gap = _runs_old_to_new(cid), state(cid)["suite"], bugs_of(cid), gap_report_of(cid)
    status = last_status(cid)
    ids = {i["id"] for i in suite}
    latest = {k: v for k, v in status.items() if k in ids}
    done = [v for v in latest.values() if v["status"] in ("passed", "failed")]
    pass_rate = (sum(1 for v in done if v["status"] == "passed") / len(done)) if done else None
    if gap and gap.get("features"):
        coverage = gap["counts"]["tested"] / len(gap["features"])
        cov_note = f"{gap['counts']['tested']} of {len(gap['features'])} documented features are tested"
    else:
        coverage = (len(latest) / len(ids)) if ids else None
        cov_note = f"{len(latest)} of {len(ids)} test items have been run (run “Documents versus the application” for a better number)"
    open_bugs = [b for b in bugs if bug_open(b) and b.get("confidence") != "unverified"]          # an unconfirmed finding is a question, not a defect
    trend = []
    for r in runs[-10:]:
        ex = [x for x in r.get("results", []) if x["status"] in ("passed", "failed")]
        trend.append({"at": r.get("started"), "passed": sum(1 for x in ex if x["status"] == "passed"), "failed": sum(1 for x in ex if x["status"] == "failed"), "env": r.get("env", ""),
                      "rate": round(100 * sum(1 for x in ex if x["status"] == "passed") / len(ex)) if ex else None})
    flips = {}
    for r in runs:
        for x in r.get("results", []):
            if x["status"] in ("passed", "failed"):
                flips.setdefault(x["item"], []).append(x["status"])
    unstable = [{"item": k, "title": next((i["title"] for i in suite if i["id"] == k), k), "changes": sum(1 for a, b in zip(v, v[1:]) if a != b)} for k, v in flips.items() if sum(1 for a, b in zip(v, v[1:]) if a != b) >= 2]
    sev = {k: sum(1 for b in open_bugs if b["severity"] == k) for k in SEV_WEIGHT}
    mods = {}
    for i in suite:
        v = latest.get(i["id"])
        m = mods.setdefault(i.get("area") or "Other", {"name": i.get("area") or "Other", "passed": 0, "failed": 0, "other": 0, "not_run": 0})
        if not v:
            m["not_run"] += 1
        elif v["status"] in ("passed", "failed"):
            m[v["status"]] += 1
        else:
            m["other"] += 1
    modules = sorted(({**m, "rate": round(100 * m["passed"] / (m["passed"] + m["failed"])) if m["passed"] + m["failed"] else None} for m in mods.values()), key=lambda m: (m["rate"] is None, m["rate"] or 0))
    return {"modules": modules, "blocked": sum(1 for v in latest.values() if v["status"] == "blocked"), "unverified": sum(1 for v in latest.values() if v["status"] == "unverified"),
            "automated": len(ids), "score": quality_score(pass_rate, coverage, open_bugs), "pass_rate": None if pass_rate is None else round(pass_rate * 100), "coverage": None if coverage is None else round(coverage * 100), "coverage_note": cov_note,
            "open_bugs": len(open_bugs), "fixed_bugs": sum(1 for b in bugs if b["status"] in DONE_STATES), "to_retest": sum(1 for b in bugs if b["status"] in ("fixed", "retest")), "severity": sev, "trend": trend, "unstable": unstable[:6], "items": len(suite), "cases": len(structured(cid)),
            "never_run": sum(1 for i in ids if i not in latest), "ai": ai_usage(cid), "last_run": runs[-1].get("started") if runs else None,
            "how": "Score = 50% of what ran passes + 30% coverage of the documented features + 20% minus open bugs (Critical 25, High 10, Medium 4, Low 1 points each)."}


# ------------------------------------------------------------------ shareable report (one HTML file, optional PDF)
def mail_draft(cid):
    """A short plain-text e-mail for the team: what ran, what is wrong (one line per distinct problem), and where the full report is. Nothing is sent."""
    import urllib.parse
    c, runs = API.conn(cid), _runs_old_to_new(cid)
    run = runs[-1] if runs else None
    bugs = sorted((b for b in bugs_view(cid) if bug_open(b)), key=lambda b: (SEV_WEIGHT.get(b["severity"], 9) * -1, b["id"]))
    res = (run or {}).get("results", [])
    n = {k: sum(1 for x in res if x["status"] == k) for k in ("passed", "failed", "waiting", "skipped", "blocked", "unverified")}
    when = time.strftime("%d %b %Y, %H:%M", time.localtime((run or {}).get("started") or time.time()))
    subject = f"[QA] {len(bugs)} open problem(s) on {c['name']} - {when}" if bugs else f"[QA] No open problems on {c['name']} - {when}"
    L = ["Hi team,", "", f"We ran automated tests on {c['name']} ({c.get('url', '')}) on {when}."]
    if res:
        L.append(f"Result: {n['passed']} passed, {n['failed']} failed, {n['skipped'] + n['blocked'] + n['unverified']} not finished or skipped, {n['waiting']} waiting for a person (out of {len(res)} checks).")
    L.append("")
    if bugs:
        L.append(f"Open problems ({len(bugs)}), worst first:")
        for i, b in enumerate(bugs[:8], 1):
            pages = (b.get("evidence") or {}).get("pages") or []
            L.append(f"{i}. [{b['severity']}] {b['title']}" + (f" - affects {len(pages)} pages" if len(pages) > 1 else ""))
            if b.get("actual"):
                L.append("   Seen: " + str(b["actual"]).replace("\n", " ")[:140])
        if len(bugs) > 8:
            L.append(f"...and {len(bugs) - 8} more (see the report).")
        L += ["", "The full report has the steps to see each problem, the expected result and screenshots."]
    else:
        L.append("No problems are open.")
    L += ["", "Regards,", "QA"]
    body = "\n".join(L)
    return {"subject": subject, "body": body, "mailto": "mailto:?subject=" + urllib.parse.quote(subject) + "&body=" + urllib.parse.quote(body[:1500])}


def report_html(cid, run_id=None):
    """A single self-contained HTML page: score, results of one run (the latest by default), proof screenshots and the open bugs. Opens anywhere, prints to PDF."""
    import base64
    import html as H
    c, q = API.conn(cid), quality(cid)
    runs = _runs_old_to_new(cid)
    run = next((r for r in runs if r.get("id") == run_id), None) if run_id else (runs[-1] if runs else None)
    allb = bugs_of(cid)
    found_here = [b for b in allb if run and (b.get("runs") or [""])[0] == run.get("id")]
    bugs = found_here + [b for b in allb if bug_open(b) and b not in found_here]            # what this run found, then everything else still open
    ev = _evidence_dir(cid)

    def img(fn):
        f = ev / str(fn or "")
        return f'<img src="data:image/jpeg;base64,{base64.b64encode(f.read_bytes()).decode()}" style="max-width:520px;border:1px solid #cbd5e1;border-radius:6px">' if fn and f.is_file() and f.parent == ev else ""
    col = {"passed": "#16a34a", "failed": "#dc2626", "waiting": "#d97706", "skipped": "#64748b", "blocked": "#475569", "unverified": "#d97706"}
    rows = ""
    for x in (run or {}).get("results", []):
        pr = x.get("proof") or {}
        rows += (f'<tr><td>{H.escape(x.get("title", ""))}</td><td style="color:{col.get(x["status"], "#000")};font-weight:600">{H.escape(x["status"])}</td><td>{H.escape(x.get("summary", ""))}'
                 + (f'<br>{img(pr.get("screenshot"))}' if pr.get("screenshot") else "") + "</td></tr>")
    brows = "".join(f'<div style="border:1px solid #fecaca;background:#fef2f2;border-radius:8px;padding:10px;margin:8px 0"><b>{H.escape(b["id"])} · {H.escape(b["severity"])}</b> {H.escape(b["title"])}<br>'
                    f'<small>Module: {H.escape(str(b.get("module", "")))} · Owner: {H.escape(str(b.get("owner", "")))}</small><ol>' + "".join(f"<li>{H.escape(str(st))}</li>" for st in b.get("steps", [])) + "</ol>"
                    f'<div><b>Expected:</b> {H.escape(str(b.get("expected", "")))}<br><b>Actual:</b> {H.escape(str(b.get("actual", "")))}</div></div>' for b in bugs)
    mods = "".join(f'<tr><td>{H.escape(m["name"])}</td><td>{"-" if m["rate"] is None else str(m["rate"]) + "%"}</td><td>{m["passed"]}</td><td>{m["failed"]}</td><td>{m["not_run"]}</td></tr>' for m in q["modules"])
    rr, man, rt = release_readiness(cid), manual_mod.summary(structured(cid, with_api=False)), rtm(cid)
    colr = {"pass": "#16a34a", "fail": "#dc2626", "warn": "#d97706"}
    rr_rows = "".join(f'<tr><td>{H.escape(c["name"])}</td><td style="color:{colr[c["status"]]};font-weight:600">{c["status"]}</td><td>{H.escape(c["detail"])}</td></tr>' for c in rr["checks"])
    rt_rows = "<table><tr><th>Requirement</th><th>Test cases</th><th>Coverage</th></tr>" + "".join(f'<tr><td>{H.escape(x["id"])} {H.escape(x["text"][:120])}</td><td>{H.escape(", ".join(c["id"] for c in x["cases"]) or "none")}</td><td>{H.escape(x["state"].replace("_", " "))}</td></tr>' for x in rt["rows"][:60]) + "</table>" if rt["rows"] else ""
    ai_rows = "".join(f'<p><b>{H.escape(a["kind"])}</b> {time.strftime("%Y-%m-%d %H:%M", time.localtime(a["at"]))} ({H.escape(a["env"])}): {a["pass"]} pass · {a["fail"]} fail · {a["unsure"]} need a person</p>' for a in ai_runs(cid)[:4] if a["kind"] != "workflow") or "<p>No AI test run yet.</p>"
    when = time.strftime("%Y-%m-%d %H:%M", time.localtime((run or {}).get("started") or time.time()))
    return f"""<!doctype html><html><head><meta charset="utf-8"><title>QA report: {H.escape(c['name'])}</title><style>
body{{font-family:Segoe UI,Arial,sans-serif;max-width:980px;margin:24px auto;padding:0 16px;color:#0f172a}}table{{border-collapse:collapse;width:100%}}td,th{{border:1px solid #e2e8f0;padding:6px 8px;text-align:left;vertical-align:top}}
th{{background:#f1f5f9}}.k{{display:inline-block;margin:4px 10px 4px 0;padding:8px 14px;background:#f1f5f9;border-radius:8px}}</style></head><body>
<h1>QA report: {H.escape(c['name'])}</h1><p>{H.escape((run or {}).get('name') or '')}{(' · ' + H.escape(str(run.get('note')))) if run and run.get('note') else ''}</p><p>{H.escape(c['url'])} · run on {when}{(' · environment ' + H.escape(str(run.get('env', '')))) if run and run.get('env') else ''}</p>
<div><span class="k">Quality score <b>{'-' if q['score'] is None else q['score']}</b></span><span class="k">Passing <b>{'-' if q['pass_rate'] is None else str(q['pass_rate']) + '%'}</b></span>
<span class="k">Open bugs <b>{q['open_bugs']}</b></span><span class="k">Blocked <b>{q['blocked']}</b></span><span class="k">Unverified <b>{q['unverified']}</b></span></div>
<h2>Pass rate by module</h2><table><tr><th>Module</th><th>Pass rate</th><th>Passed</th><th>Failed</th><th>Not run</th></tr>{mods}</table>
<h2>Release readiness: {H.escape(rr['verdict'].replace('_', ' ').upper())}</h2><table><tr><th>Check</th><th>Status</th><th>Detail</th></tr>{rr_rows}</table>
<h2>Manual testing</h2><p>{man['pass']} passed · {man['fail']} failed · {man['blocked']} blocked · {man['na']} not applicable · {man['not_run']} not run by hand · {man['approved']} of {man['total']} cases approved</p>
<h2>Requirements</h2><p>{rt['summary']['covered']} of {rt['summary']['total']} covered · {rt['summary']['pass']} passing · {rt['summary']['fail']} failing · {rt['summary']['untested']} not tested</p>{rt_rows}
<h2>AI testing</h2>{ai_rows}
<h2>Results of this run</h2><table><tr><th>Test</th><th>Result</th><th>What happened / proof</th></tr>{rows or '<tr><td colspan=3>No run yet.</td></tr>'}</table>
<h2>Bugs ({len(found_here)} found in this run, {len([b for b in bugs if b not in found_here])} others still open)</h2>{brows or '<p>None.</p>'}<p style="color:#64748b;font-size:12px">Made by QA Atlas. Evidence is from the real run; nothing was changed on the site except records named ATLAS-TEST.</p></body></html>"""


# ------------------------------------------------------------------ test data manager
SECRETISH = re.compile(r"pass(word)?|secret|token|api.?key|otp|pin\b", re.I)


def _td_file(cid):
    return API.cdir(cid) / "testdata.json"


def td_of(cid):
    d = load_json(_td_file(cid), {"values": [], "created": []})
    return {"values": d.get("values", []), "created": d.get("created", [])}


def td_values(cid):
    return {v["key"]: v["value"] for v in td_of(cid)["values"]}


def td_save(cid, values):
    """The tester's own test data (names, emails, numbers). Passwords and keys are refused: they must never be saved in files."""
    clean = []
    for v in (values or [])[:30]:
        k, val = str(v.get("key", "")).strip()[:60], str(v.get("value", "")).strip()[:200]
        if not k or not val:
            continue
        if SECRETISH.search(k):
            raise ValueError(f"“{k}” looks like a secret. Passwords and keys are never saved here: put them in the project's login or in the .env file.")
        clean.append({"key": k, "value": val})
    with LOCK:
        d = td_of(cid)
        d["values"] = clean
        save_json(_td_file(cid), d)
    audit(cid, "test_data_saved", f"{len(clean)} value(s)", "tester")
    return clean


def td_vars(steps, vals):
    """Copy of the steps with {{key}} replaced by the tester's value, so one scenario can run with the tester's own data."""
    if not vals:
        return steps
    def sub(x):
        return re.sub(r"\{\{\s*([^}]+?)\s*\}\}", lambda m: vals.get(m.group(1), m.group(0)), x) if isinstance(x, str) else x
    return [{k: sub(v) for k, v in st.items()} for st in steps]


def td_generate(cid, n=10):
    """Generated good/bad values and sample records for every form found, plus what the tester still has to provide."""
    d = load_json(API.cdir(cid) / "discovery.json", None) or {}
    forms = testdatagen.forms_of(d)
    tf = API.cdir(cid) / "testfiles"
    have = sorted({f.suffix.lstrip(".").lower() for f in tf.glob("*")}) if tf.exists() else []
    return {"forms": testdatagen.dataset(forms, max(1, min(int(n or 10), 50))), "missing": testdatagen.missing(forms, [v["key"] for v in td_of(cid)["values"]], have), "have_files": have}


def td_records_csv(cid, idx, n=10):
    g = td_generate(cid, n)["forms"]
    return testdatagen.records_csv(g[idx]) if 0 <= idx < len(g) else ""


def td_created(cid, kind, name, note="", item="", run_id=""):
    with LOCK:
        d = td_of(cid)
        d["created"].append({"at": int(time.time()), "run": run_id, "item": item, "kind": kind, "name": str(name)[:160], "note": note[:200]})
        d["created"] = d["created"][-300:]
        save_json(_td_file(cid), d)


def record_created(cid, item, res, run_id):
    """What a run that was allowed to write left behind on the site. Atlas never deletes, so this is the clean-up list for the team."""
    if not state(cid).get("allow_write"):
        return
    if item["type"] == "flow":
        for st in res.get("steps", []):
            if st["status"] != "passed":
                continue
            if st["do"] == "fill" and "ATLAS-TEST" in str(st.get("value") or ""):
                td_created(cid, "text typed", st["value"], f"typed into “{st.get('target')}”", item["id"], run_id)
            elif st["do"] == "upload":
                td_created(cid, "file added", st.get("target") or "file", "a sample file", item["id"], run_id)
            elif st["do"] == "click" and flowrun.WRITE.search(str(st.get("target") or "")):
                td_created(cid, "button pressed", st["target"], "may have created or changed a record", item["id"], run_id)
    elif item["type"] in ("agent", "workflow", "golden", "aisec", "aiqual") and res.get("status") != "skipped":
        td_created(cid, item["type"] + " run", item["title"], "may have created records named ATLAS-TEST-… on the site", item["id"], run_id)


def td_csv(cid):
    import csv
    import io
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["When", "Kind", "Name", "Note", "Test item", "Run"])
    for c in td_of(cid)["created"]:
        w.writerow([time.strftime("%Y-%m-%d %H:%M", time.localtime(c["at"])), c["kind"], c["name"], c["note"], c.get("item", ""), c.get("run", "")])
    return "﻿" + out.getvalue()


# ------------------------------------------------------------------ environments (staging / production ...)
def envs_of(c):
    envs = list(c.get("envs") or [])
    if not any(e["url"] == c.get("url") for e in envs):
        envs.insert(0, {"name": c.get("env") or "Main", "url": c.get("url", "")})
    return envs


def env_view(cid):
    c = API.conn(cid)
    envs = envs_of(c)
    act = next((e["name"] for e in envs if e["url"] == c.get("url")), envs[0]["name"])
    return {"active": act, "envs": [{**e, "live": looks_live(e["url"], c)} for e in envs]}


def env_change(cid, action, name="", url=""):
    c = API.conn(cid)
    if not c:
        raise ValueError("project not found")
    envs, name = envs_of(c), re.sub(r"\s+", " ", name or "").strip()[:30]
    if action == "add":
        url = (url or "").strip().rstrip("/")
        if url and not url.startswith(("http://", "https://")):
            url = "https://" + url
        if not name or not re.match(r"^https?://[^/\s]+\.[^/\s]+|^https?://localhost|^https?://127\.", url):
            raise ValueError("a name and a full address are needed, for example Staging and https://staging.example.com")
        if any(e["name"].lower() == name.lower() for e in envs):
            raise ValueError(f"there is already an environment called {name}")
        if len(envs) >= 6:
            raise ValueError("at most 6 environments per project")
        envs.append({"name": name, "url": url})
        c["envs"] = envs
        API.save_conn(c)
        audit(cid, "environment_added", f"{name}: {url}", "tester")
    elif action == "use":
        if live(cid):
            raise ValueError("a run is in progress. Stop it first, then switch the environment")
        e = next((x for x in envs if x["name"] == name), None)
        if not e:
            raise ValueError("no such environment")
        c["envs"], c["url"], c["env"] = envs, e["url"], e["name"]
        API.save_conn(c)
        s = state(cid)
        s["allow_write"], s["approved_agents"] = None, False                 # every environment asks again
        save(cid)
        audit(cid, "environment_switched", f"{e['name']}: {e['url']}", "tester")
        say(cid, f"Now testing {e['name']} ({e['url']}).", "card", title="Environment changed",
            lines=([f"CARE: this does not look like a test or staging site. I will ask again before creating any test records."] if looks_live(e["url"], API.conn(cid)) else [])
            + ["The test suite stays the same. If the two sites differ, press “Is anything new on the site?”.", "Approvals for test records and agent tests are asked again for this environment."],
            buttons=[btn("Is anything new on the site?", "check_changes"), btn("Start testing everything", "run", "pri")])
    elif action == "remove":
        cur = next((e["name"] for e in envs if e["url"] == c.get("url")), "")
        if name == cur:
            raise ValueError("this is the environment in use: switch to another one first")
        c["envs"] = [e for e in envs if e["name"] != name]
        API.save_conn(c)
        audit(cid, "environment_removed", name, "tester")
    return env_view(cid)


# ------------------------------------------------------------------ replay: run an old run again and compare
def compare_runs(old, new):
    ns = {r["item"]: r for r in new}
    out = []
    for o in old:
        n = ns.get(o["item"])
        if not n:
            continue
        bad = ("failed", "test_problem")
        change = ("fixed" if o["status"] in bad and n["status"] == "passed" else "new_failure" if o["status"] == "passed" and n["status"] == "failed"
                  else "still_failing" if o["status"] in bad and n["status"] in bad else "same")
        out.append({"item": o["item"], "title": o.get("title", ""), "was": o["status"], "now": n["status"], "change": change})
    return out


def replay(cid, progress, run_id):
    f = API.cdir(cid) / "studio_runs" / f"{re.sub(r'[^A-Za-z0-9_-]', '', run_id)}.json"
    old = load_json(f, None)
    if not old:
        say(cid, "I could not find that run anymore.", "text")
        return {}
    have = {i["id"] for i in state(cid)["suite"]}
    ids = [r["item"] for r in old.get("results", []) if r["item"] in have]
    if not ids:
        say(cid, "None of the tests of that run exist in the suite anymore.", "text")
        return {}
    audit(cid, "run_replayed", f"{run_id}: {len(ids)} items", "tester")
    out = run_suite(cid, progress, only=ids, kind="partial", note=f"Replay of {run_id}")
    new = load_json(API.cdir(cid) / "studio_runs" / f"{out.get('run', '')}.json", None) if out.get("run") else None
    if not new:
        return out
    cmp_ = compare_runs(old.get("results", []), new.get("results", []))
    lab = {"fixed": "Fixed", "new_failure": "Newly failing", "still_failing": "Still failing", "same": "Same"}
    n = {k: sum(1 for x in cmp_ if x["change"] == k) for k in lab}
    say(cid, "Here is the replay compared with the earlier run.", "card", title=f"Replay: {n['fixed']} fixed, {n['new_failure']} newly failing, {n['still_failing']} still failing",
        lines=[f"{lab[x['change']]}: {x['title']} ({x['was']} → {x['now']})" for x in cmp_ if x["change"] != "same"][:14] or ["Every test gave the same result as before."])
    return out


# ------------------------------------------------------------------ the application map: what Atlas learned by exploring
def app_map(cid):
    """Everything the exploration found, page by page, with what is tested and what the documents say. Pure data: nothing is opened."""
    d = load_json(API.cdir(cid) / "discovery.json", None)
    if not d:
        return {"pages": [], "totals": {}}
    suite, gap = state(cid)["suite"], gap_report_of(cid) or {}
    documented = {f["screen"]: f for f in gap.get("features", []) if f.get("screen")}
    undocumented = {u["path"] for u in gap.get("undocumented", [])}
    by_page = {}
    for e in d.get("endpoints", []):
        for sc in e.get("screens", []) or []:
            by_page.setdefault(sc, []).append(f"{e['method']} {e['path']}")
    pages = []
    for sc in d.get("screens", []):
        sf = sc.get("surfaces") or {}
        btns = []
        for b in sf.get("btns", []):
            if not b.get("inNav") and b["text"] and b["text"] not in btns and not b.get("inDialog"):
                btns.append(b["text"])
        tests = [i for i in suite if (i["type"] == "flow" and any(st.get("do") == "goto" and str(st.get("value", "")).split("?")[0].rstrip("/") == sc["path"].rstrip("/") for st in i.get("steps", [])))
                 or (i["type"] == "api" and i.get("area") == sc["name"])]
        forms = [{"opener": x["via"], "fields": [b.get("label") or b.get("placeholder") for b in x.get("boxes", [])] + [c["label"] for c in x.get("checks", [])],
                  "required": [b.get("label") for b in x.get("boxes", []) if b.get("required")], "buttons": [b["text"] for b in x.get("btns", []) if b.get("inDialog") and not re.match(r"close", b["text"], re.I)],
                  "files": [f.get("label") or "file" for f in x.get("files", [])]} for x in sc.get("deep") or []]
        pages.append({"path": sc["path"], "name": sc["name"], "title": sc.get("title", ""), "error": sc.get("error", ""), "buttons": btns[:14], "fields": [b.get("label") or b.get("placeholder") for b in sf.get("boxes", [])][:10],
                      "uploads": [f.get("label") or "file" for f in sf.get("files", [])], "forms": forms, "tabs": sc.get("tabs") or [],
                      "stages": [{"name": g["name"], "actions": g.get("actions", [])} for g in sc.get("stages") or []], "apis": sorted(set(by_page.get(sc["name"], [])))[:12],
                      "tests": [{"id": i["id"], "title": i["title"]} for i in tests][:6], "documented": (documented.get(sc["path"]) or {}).get("name", ""), "undocumented": sc["path"] in undocumented})
    return {"at": d.get("at"), "pages": pages, "login": bool(d.get("login")), "totals": {
        "pages": len(pages), "apis": len(d.get("endpoints", [])), "forms": sum(len(p["forms"]) for p in pages), "tabs": sum(len(p["tabs"]) for p in pages),
        "workflows": sum(1 for p in pages if p["stages"]), "uploads": sum(1 for p in pages if p["uploads"] or any(f["files"] for f in p["forms"])), "untested": sum(1 for p in pages if not p["tests"] and not p["error"])}}


def coverage_of(cid):
    """What exploring found against what was really tested (see coverage.py)."""
    d = load_json(API.cdir(cid) / "discovery.json", None)
    if not d:
        return covlist.build({}, [])
    suite = state(cid)["suite"]
    runs = [dict(r) for r in _runs_old_to_new(cid)]
    cases = {}
    if any(i["type"] in ("api", "apiwrite") for i in suite):
        for i in suite:
            if i["type"] == "api":
                cases.update({x["id"]: x["endpoint"] for x in _api_cases(cid, i)})
            elif i["type"] == "apiwrite":
                cases.update({x["id"]: x["endpoint"] for x in _write_cases(cid, i)})
    return covlist.build(d, suite, runs, bool(state(cid).get("allow_write")), cases)


# ------------------------------------------------------------------ bugs (evidence-based, grouped by root cause)
SEVERITY = {"P0": "Critical", "P1": "High", "P2": "Medium", "P3": "Low"}


def _bugs_file(cid):
    return API.cdir(cid) / "bugs.json"


# ------------------------------------------------------------------ manual testing
def manual_view(cid, with_api=False):
    """All test cases for a person to review and execute (API checks only on request: there are hundreds)."""
    rows = structured(cid, with_api=with_api)
    ls = last_status(cid)
    for r in rows:
        r["auto"] = ls.get(r.get("item") or "-")
    d = manual_mod.load(API.cdir(cid))
    return {"cases": rows, "settings": d["settings"], "summary": manual_mod.summary(rows), "bugs": {b["id"]: b["status"] for b in bugs_of(cid)}, "sessions": d["sessions"]}


def _save_shot(cid, prefix, b64):
    import base64
    if not b64:
        return ""
    raw = base64.b64decode(b64.split(",")[-1])
    if not raw or len(raw) > 6_000_000 or not raw.startswith((b"\x89PNG", b"\xff\xd8")):
        raise ValueError("the screenshot must be a PNG or JPEG under 6 MB")
    fn = f"{prefix}-{int(time.time())}.{'png' if raw.startswith(b'\x89PNG') else 'jpg'}"
    (_evidence_dir(cid) / fn).write_bytes(raw)
    return fn


def manual_do(cid, what, b):
    """Every change a person makes in the manual testing view. Returns a small dict for the page."""
    state(cid)                                                  # see structured()
    with LOCK:
        d = manual_mod.load(API.cdir(cid))
        by = str(b.get("by", ""))[:60]
        out = {}
        if what == "own":
            out["id"] = manual_mod.add_own(d, b, by)
        elif what == "result":
            case = str(b.get("case", ""))
            shot = _save_shot(cid, f"manual-{slug(case)}", b.get("shot_b64", ""))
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
            out["note"] = manual_mod.add_note(d, str(b.get("session", "")), str(b.get("kind", "note")), b.get("text", ""), _save_shot(cid, "explore", b.get("shot_b64", "")))
            if not out["note"]:
                raise ValueError("write a note, in a session that is still running")
        elif what == "session_end":
            out["session"] = manual_mod.end_session(d, str(b.get("session", "")))
        else:
            raise ValueError("unknown action")
        manual_mod.save(API.cdir(cid), d)
    audit(cid, f"manual_{what}", str(b.get("case") or b.get("session") or "")[:80], by or "tester")
    return out


def session_summary(cid, sid):
    """What an exploratory session found: bug drafts (from the 'bug' notes) and test case ideas (from the 'idea' notes), written up by the AI when it is there."""
    d = manual_mod.load(API.cdir(cid))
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
                      "severity": x.get("severity") if x.get("severity") in SEVERITIES else "Medium", "shot": shots[i] if i < len(shots) else ""} for i, x in enumerate((r.get("bugs") or [])[:15]) if isinstance(x, dict)],
            "cases": [{"scenario": str(x.get("scenario", ""))[:140], "steps": [str(y)[:300] for y in (x.get("steps") or [])][:15], "expected": str(x.get("expected", ""))[:400], "priority": x.get("priority") if x.get("priority") in manual_mod.PRIORITIES else "P2"}
                      for x in (r.get("cases") or [])[:15] if isinstance(x, dict)]}


# ------------------------------------------------------------------ release readiness
def release_readiness(cid):
    """Is this build fit to release? Every check says why. 'fail' on a blocker means do not release; 'warn' means release only knowing the risk."""
    q, bugs = quality(cid), bugs_of(cid)
    runs = _runs_old_to_new(cid)
    last = runs[-1] if runs else None
    r = rtm(cid)
    man = manual_mod.summary(structured(cid, with_api=False))
    ai = ai_runs(cid)
    ai_gold = next((x for x in ai if x["kind"] == "golden"), None)
    ai_sec = next((x for x in ai if x["kind"] == "security"), None)
    op = [b for b in bugs if bug_open(b) and b.get("confidence") != "unverified"]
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


# ------------------------------------------------------------------ requirement traceability matrix
STOP = set("this that with from have will shall must should user users page when then than into each only also does done make made able allow allows system application"
           " their there which about using used show shown only the and for are not can all any new one".split())


def _words(t):
    """Words that carry meaning, with a plural 's' removed so 'members' meets 'member'."""
    return {w[:-1] if w.endswith("s") and len(w) > 4 else w for w in re.findall(r"[a-z]{4,}", (t or "").lower()) if w not in STOP}


def rtm(cid):
    """Requirements (from the documents and from the tester) against test cases, their latest results and bugs. Shows what is not tested at all."""
    import hashlib
    d = manual_mod.load(API.cdir(cid))
    gap = gap_report_of(cid) or {}
    reqs = [{"id": "REQ-" + hashlib.md5(f["name"].encode()).hexdigest()[:6].upper(), "text": f["name"] + (f": {f['document'][:140]}" if f.get("document") else ""), "source": "documents" + (f" · page {f['screen']}" if f.get("screen") else ""),
             "name": f["name"], "screen": f.get("screen", ""), "missing": f.get("status") == "missing"} for f in gap.get("features", [])]
    reqs += [{"id": r["id"], "text": r["text"], "source": r.get("source", "added by hand"), "name": r["text"], "screen": "", "missing": False} for r in d["requirements"]]
    rows_ = structured(cid, with_api=False)
    ls = last_status(cid)
    items = {i["id"]: i for i in state(cid)["suite"]}
    links = {r["id"]: (d["cases"].get(r["id"], {}).get("req") or []) for r in rows_}
    bugs = bugs_of(cid)
    out, summ = [], {"total": 0, "covered": 0, "pass": 0, "fail": 0, "untested": 0}
    for rq in reqs:
        rw = _words(rq["text"])
        found = []
        for c in rows_:
            hand = rq["id"] in links.get(c["id"], [])
            it = items.get(c.get("item") or "-") or {}
            on_page = bool(rq["screen"]) and any(st.get("do") == "goto" and str(st.get("value", "")).split("?")[0].rstrip("/") == rq["screen"].rstrip("/") for st in it.get("steps", []))
            score = len(rw & _words(f"{c['scenario']} {c['module']} {c.get('expected', '')}"))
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
    for r in rtm(cid)["rows"]:
        w.writerow([r["id"], r["text"], r["source"], ", ".join(c["id"] for c in r["cases"]), ", ".join(f"{c['id']}: {c['status']}" for c in r["cases"]), names[r["state"]], ", ".join(f"{b['id']} ({b['status']})" for b in r["bugs"])])
    return "\ufeff" + out.getvalue()


SEVERITIES = ("Critical", "High", "Medium", "Low")


def bug_draft(cid, case, note):
    """A bug report written from the tester's few words and the test case. Uses the AI when it is there, a plain template when it is not."""
    row = next((r for r in structured(cid) if r["id"] == case), None) or {}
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
            "actual": str(r.get("actual") or base["actual"])[:600], "severity": r.get("severity") if r.get("severity") in SEVERITIES else "Medium", "module": base["module"], "by": "ai"}


def bug_new(cid, b):
    """A bug a person reports (usually from a failed manual test), with an annotated screenshot."""
    title = str(b.get("title", "")).strip()[:140]
    if not title:
        raise ValueError("the bug needs a title")
    steps = [str(x).strip()[:300] for x in (b["steps"] if isinstance(b.get("steps"), list) else str(b.get("steps") or "").splitlines()) if str(x).strip()][:25]
    sev = b.get("severity") if b.get("severity") in SEVERITIES else "Medium"
    case = str(b.get("case") or "manual")[:30]
    shot = _save_shot(cid, "bug", b.get("shot_b64", ""))
    raw = (_evidence_dir(cid) / shot).read_bytes() if shot else None
    item = {"id": case, "tc": case, "title": title, "area": str(b.get("module") or "Manual")[:80]}
    bug, _new = _record(cid, item, "manual", f"manual:{slug(title)[:60]}", title, item["area"], str(b.get("feature") or ""), sev, steps or ["(not written)"], str(b.get("expected", ""))[:500],
                        str(b.get("actual", ""))[:600], "Found by a person while testing by hand", {}, raw, "", "")
    with LOCK:
        bugs = bugs_of(cid)
        for x in bugs:
            if x["id"] == bug["id"]:
                x["source"], x["reporter"] = "manual", str(b.get("by", ""))[:60]
        save_json(_bugs_file(cid), bugs)
    audit(cid, "bug_reported_by_hand", f"{bug['id']} {title[:80]}", str(b.get("by", "")) or "tester")
    return bug


# ------------------------------------------------------------------ bug lifecycle
BUG_STATES = ("new", "open", "assigned", "fixed", "retest", "verified", "reopened", "closed")
OPEN_STATES = ("new", "open", "assigned", "reopened")                     # the team still has work to do
DONE_STATES = ("fixed", "verified", "closed")
BUG_NEXT = {"new": ["open", "assigned", "closed"], "open": ["assigned", "fixed", "closed"], "assigned": ["fixed", "open", "closed"], "fixed": ["retest", "reopened", "closed"],
            "retest": ["verified", "reopened"], "verified": ["closed", "reopened"], "reopened": ["assigned", "fixed", "closed"], "closed": ["reopened"]}


def bug_open(b):
    return b.get("status") in OPEN_STATES


def _to(b, to, by, note=""):
    """Move a bug to a new state and keep who did it and why."""
    b.setdefault("history", []).append({"at": int(time.time()), "from": b.get("status", ""), "to": to, "by": by, "note": str(note)[:300]})
    b["status"] = to


def bug_set(cid, bug_id, to, note="", assignee=None, by="tester"):
    """A person moves a bug along its life: New, Open, Assigned, Fixed, Retest, Verified, Reopened, Closed. Returns (bug, error)."""
    if to not in BUG_STATES:
        return None, f"unknown status “{to}”"
    with LOCK:
        bugs = bugs_of(cid)
        b = next((x for x in bugs if x["id"] == bug_id), None)
        if not b:
            return None, "bug not found"
        if to not in BUG_NEXT.get(b["status"], []) and to != b["status"]:
            return None, f"a bug that is “{b['status']}” can move to: {', '.join(BUG_NEXT.get(b['status'], []))}"
        if assignee is not None:
            b["assignee"] = str(assignee)[:60]
        if to != b["status"]:
            _to(b, to, by, note)
        if to == "reopened":
            b["last_seen"] = int(time.time())
        save_json(_bugs_file(cid), bugs)
    audit(cid, "bug_status", f"{bug_id} → {to}" + (f" ({note[:80]})" if note else ""), by)
    return b, None


def bug_comment(cid, bug_id, text, by="tester"):
    with LOCK:
        bugs = bugs_of(cid)
        b = next((x for x in bugs if x["id"] == bug_id), None)
        if not b or not str(text).strip():
            return None
        b.setdefault("comments", []).append({"at": int(time.time()), "by": by, "text": str(text).strip()[:1000]})
        save_json(_bugs_file(cid), bugs)
    return b


def _mark_fixed(cid, run):
    """A bug whose test item passes in this run is verified by this run. If the same problem shows up again later, the SAME bug is reopened (a regression)."""
    passed = {r["item"] for r in run.get("results", []) if r["status"] == "passed"}
    done = []
    with LOCK:
        bugs = bugs_of(cid)
        for b in bugs:
            if str(b.get("key", "")).startswith("page:") and run.get("id") in b.get("runs", []):
                continue                                                 # a page quality test "passes" although it found something: this very run saw the bug
            if b["status"] in OPEN_STATES + ("fixed", "retest") and b.get("item") in passed:
                _to(b, "verified", "atlas", f"the test passed in run {run.get('id', '')}")
                b["fixed_at"], b["fixed_in_run"] = int(time.time()), run.get("id", "")
                done.append(b["id"])
        if done:
            save_json(_bugs_file(cid), bugs)
    for x in done:
        audit(cid, "bug_fixed", f"{x} passed again in run {run.get('id', '')}", "atlas")
    return done


def bugs_view(cid):
    """The bugs as a person reads them: plain title, “in simple words”, steps with the real link or browser, technical words kept apart."""
    import plainbug
    try:
        base = (API.conn(cid) or {}).get("url", "")
    except Exception:                                   # noqa: BLE001  no project details: the steps keep the page path only
        base = ""
    return [plainbug.view(b, base) for b in bugs_of(cid)]


def bugs_of(cid):
    return load_json(_bugs_file(cid), [])


def retest_bug(cid, bug_id):
    """Run only the test that found this bug, in the background, without opening the chat. The tester watches the result on the bug card (see retest_status)."""
    b = next((x for x in bugs_of(cid) if x["id"] == bug_id), None)
    if not b:
        raise ValueError("There is no such bug.")
    item = b.get("item")
    if not item or not any(i["id"] == item for i in state(cid)["suite"]):
        raise ValueError("The test that found this bug is not in the suite any more, so it cannot be re-tested.")
    if live(cid) or (API.job_state(cid) == "running" if hasattr(API, "job_state") else False):
        raise ValueError("A test run is going on. Wait for it to finish, or stop it, then try again.")
    audit(cid, "bug_retest", f"{bug_id} (test {item})", "tester")
    _start(cid, "studio", lambda p: run_suite(cid, p, only=[item], kind="retest", note=f"Re-test of {bug_id}"), f"Re-test {bug_id}", echo=False)
    return {"started": True, "item": item}


def retest_status(cid, bug_id):
    """What the bug card shows while and after a re-test: still running, waiting for the tester, or the result."""
    b = next((x for x in bugs_of(cid) if x["id"] == bug_id), None)
    if not b:
        raise ValueError("There is no such bug.")
    op = state(cid).get("op") or {}
    running = live(cid)
    detail = str(op.get("detail") or "")
    return {"running": running, "waiting": running and ("Waiting for you" in detail or state(cid)["run"].get("state") == "paused"), "detail": detail if running else "",
            "status": b["status"], "result": last_status(cid).get(b.get("item") or "-")}


def _evidence_dir(cid):
    d = API.cdir(cid) / "evidence"
    d.mkdir(exist_ok=True)
    return d


def _tc_steps(item, upto=None):
    st = item.get("steps_text") or steps_text(item.get("steps", []))
    return st[:upto] if upto else st


def _record(cid, item, run_id, key, title, module, feature, severity, steps, expected, actual, cause, evidence=None, shot=None, owner="", confidence=""):
    """Save one bug. The same root cause (same `key`) in one project becomes ONE bug with several affected test cases."""
    with LOCK:
        bugs = bugs_of(cid)
        hit = next((b for b in bugs if b["key"] == key and bug_open(b)), None)
        tc = item.get("tc") or item["id"]
        back = next((b for b in bugs if b["key"] == key and b["status"] in ("fixed", "retest", "verified", "closed")), None) if not hit else None
        if back:
            _to(back, "reopened", "atlas", f"the same problem came back in run {run_id}")
            back["last_seen"], back["runs"] = int(time.time()), sorted(set(back.get("runs", []) + [run_id]))
            if tc not in back["affected"]:
                back["affected"].append(tc)
            save_json(_bugs_file(cid), bugs)
            audit(cid, "bug_reopened", f"{back['id']} came back in run {run_id}", "atlas")
            return back, False
        if hit:
            if tc not in hit["affected"]:
                hit["affected"].append(tc)
            hit["last_seen"] = int(time.time())
            hit["runs"] = sorted(set(hit.get("runs", []) + [run_id]))
            save_json(_bugs_file(cid), bugs)
            return hit, False
        bid = f"BUG-{len(bugs) + 1:03d}"
        b = {"id": bid, "key": key, "title": title, "module": module, "feature": feature, "severity": severity, "priority": {"Critical": "P0", "High": "P1", "Medium": "P2", "Low": "P3"}.get(severity, "P2"),
             "steps": steps, "expected": expected, "actual": actual, "suspected_cause": cause, "owner": owner, "evidence": evidence or {}, "affected": [tc], "item": item["id"], "runs": [run_id],
             "status": "new", "first_seen": int(time.time()), "last_seen": int(time.time()), "screenshot": "", "confidence": confidence, "assignee": "", "history": [], "comments": []}
        b["history"].append({"at": int(time.time()), "from": "", "to": "new", "by": "atlas", "note": f"found in run {run_id}"})
        if shot:
            fn = f"{bid}.jpg"
            (_evidence_dir(cid) / fn).write_bytes(shot)
            b["screenshot"] = fn
        bugs.append(b)
        save_json(_bugs_file(cid), bugs)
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
    steps = _tc_steps(item, f["n"] if f else None)
    evd = {"url": ev.get("url", ""), "console": ev.get("console", []), "network": ev.get("network", [])}
    return _record(cid, item, run_id, key, title, item.get("area", ""), item["title"], sev, steps, item.get("expected") or item.get("promise") or "The step works",
                   actual, cause, evd, ev.get("screenshot"), "Developer (screen/feature)", "" if (api or dg.get("verdict") == "product_bug") else "unverified")


EXPECTED = {"auth_open": "The server refuses (401 or 403), or gives no data", "missing_5xx": "“Not found” (404), not a crash", "missing_data": "“Not found” (404), not somebody's data", "slow": "An answer in a few seconds, every time",
            "bad_5xx": "A clean answer or a clear “bad request” (400), not a crash", "junk_5xx": "The odd values are ignored or refused, not a crash", "open_5xx": "A normal answer (200)", "leak": "No passwords, keys or internal error details in the reply"}


def record_api_bugs(cid, item, cards, run_id, base):
    out = []
    for x in cards:
        w, dev = x["where"], x["developer"]
        page_q = w.get("feature") in ("page quality", "site health")
        key = f"page:{x['key']}" + (":" + str(dev.get("detail", ""))[:80] if x["key"] in ("s_link", "s_ext") else ":" + re.sub(r"\d+", "#", str(dev.get("detail", "")))[:80] if x["key"] == "p_console" else "") if page_q else f"api:{x['key']}:{w.get('endpoint', '')}"      # the same page problem on 8 pages is ONE bug
        sev = x.get("severity") or ("Critical" if "security" in x["owner"].lower() else ("Low" if x["class"] == "flaky" else "High"))
        method = dev.get("method") or "GET"
        nobody = x["key"] in ("auth_open", "w_noauth") or "AUTH" in x["key"]
        steps = ["Do not sign in (use a private window, or a tool that sends no login)" if nobody else "Sign in as the test user", f"Send {method} {full_url(base, dev.get('path'))}" + (f" with the body {dev['body']}" if dev.get("body") else ""),
                 "Compare the reply with the expected result"]
        b = _record(cid, item, run_id, key, x["tester"], w.get("tab", ""), w.get("feature", ""), sev, x.get("steps") or steps, x.get("expected") or EXPECTED.get(x["key"]) or "A clean, correct answer without internal details",
                    (x.get("actual") or f"HTTP {dev.get('http')}: {dev.get('detail')}") + (f" ({x['seen']})" if x.get("seen") else ""), "; ".join(x["causes"][:2]), {"response": dev.get("response", ""), "ms": dev.get("ms"), "http": dev.get("http"), "endpoint": w.get("endpoint", "")},
                    None, x["owner"], x.get("confidence", ""))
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
                with LOCK:
                    allb = bugs_of(cid)
                    for o in allb:
                        if o["id"] == bug["id"]:
                            o["evidence"], o["actual"] = bug["evidence"], bug["actual"]
                    save_json(_bugs_file(cid), allb)
        out.append(b)
    return out


# ------------------------------------------------------------------ understanding the tester
def _match_items(cid, text):
    """Suite item ids that the words in `text` point at (title, area, scenario words)."""
    words = {w for w in re.findall(r"[a-z0-9]{3,}", text.lower()) if w not in {"test", "check", "the", "tab", "page", "feature", "section", "form", "and", "only", "karo", "sirf", "ko", "ka", "ki", "for"}}
    scored = []
    for it in state(cid)["suite"]:
        hay = f"{it['title']} {it.get('area', '')} {it.get('promise', '')}".lower()
        sc = sum(1 for w in words if w in hay)
        if sc:
            scored.append((sc, it["id"]))
    scored.sort(reverse=True)
    return [i for sc, i in scored if sc == scored[0][0]] if scored else []


def _route(cid, text):
    """Free text from the tester: decide what they want (test all / a part / what is new / a question) and do it."""
    s, c = state(cid), API.conn(cid)
    t = text.lower()
    if re.search(r"\b(coverage|untested|not (yet )?tested|what (is|was|has been) tested)\b", t) and not re.search(r"\b(gap|gaps|docs?|documents?|guide)\b", t):
        cov = coverage_of(cid)
        return say(cid, (covlist.summary(cov) + " The full list is in the Coverage tab.") if cov["items"] else "Nothing is explored yet. Build the test suite first.", "text")
    if re.search(r"\b(gap|gaps|coverage|not covered|documents? (vs|versus|against)|compare (the )?(docs|documents|guide)|guide (vs|versus|against))\b", t):
        return handle(cid, {"type": "action", "action": "gap_report"}, quiet=True)
    if explorer_ext.route(cid, text) or studio_ext.route(cid, t):
        return None
    if re.search(r"auto.?approv|approve (the )?gates? (for me|automatically|by itself)|approvals? (on|off|policy)", t):
        return handle(cid, {"type": "action", "action": "autoapprove_info"}, quiet=True)
    if re.search(r"\be-?mail\b|\bmail\b", t) and re.search(r"\b(report|draft|bugs?|problems?|results?|write|team|send|bhej)\b", t):
        return handle(cid, {"type": "action", "action": "mail_draft"}, quiet=True)
    if re.search(r"\b(new feature|what.?s new|anything new|any new|changes?|updates?|updated|naya|naye)\b", t):
        return handle(cid, {"type": "action", "action": "check_changes"}, quiet=True)
    if re.search(r"\b(continue|resume|carry on|aage)\b", t) and re.search(r"\b(workflow|stages?|record|" + "|".join({re.escape(record_noun({"tab": i.get("area")})) for i in s["suite"] if i["type"] == "workflow"} or {"workflow"}) + r")\b", t) and re.search(r"\b(where|from|stage|approved|baaki|rest)\b", t) and s["suite"]:
        return handle(cid, {"type": "action", "action": "wf_resume"}, quiet=True)
    wfs = [i["id"] for i in s["suite"] if i["type"] == "workflow"]
    if wfs and re.search(r"\b(workflow|stages)\b", t) and re.search(r"\b(run|start|test|chalao|chala)\b", t) and not re.search(r"\b(all|everything|whole)\b", t):
        return handle(cid, {"type": "action", "action": "run_items", "ids": wfs}, quiet=True)           # "run the workflow" means the staged workflow, nothing else
    if re.search(r"\bapis?\b", t) and re.search(r"\b(documents?|docs?|technical|tech doc|architecture|from the (guide|spec))\b", t) and re.search(r"\b(test|write|make|banao|check|generate)\b", t):
        return handle(cid, {"type": "action", "action": "doc_api_tests"}, quiet=True)
    if re.search(r"\bapis?\b", t) and re.search(r"\b(create|post|put|patch|negative|invalid|bad input|write|add|update)\b", t) and re.search(r"\b(test|run|check|chalao)\b", t):
        ids = [i["id"] for i in s["suite"] if i["type"] == "apiwrite"]
        if ids:
            return handle(cid, {"type": "action", "action": "run_items", "ids": ids}, quiet=True)
        return say(cid, "There are no create/update API tests in this suite yet. Build the suite first; I add them for every call that saves data and takes a JSON body.", buttons=[btn("Build my suite", "build", "pri")])
    if re.search(r"\b(all|whole|entire|everything|poora|saara|sab)\b", t) and re.search(r"\b(test|run|start|check|chalao)\b", t) and s["suite"]:
        return handle(cid, {"type": "action", "action": "run"}, quiet=True)
    if not brain.available():
        ids = _match_items(cid, text) if re.search(r"\b(test|run|check|chalao)\b", t) else []
        if ids:
            return handle(cid, {"type": "action", "action": "run_items", "ids": ids}, quiet=True)
        return say(cid, "I can build and run the suite. Free questions need the AI part, which is not available on this computer.")
    ctx = _chat_context(cid)
    items = [{"id": i["id"], "title": i["title"], "area": i.get("area", "")} for i in s["suite"]][:80]
    try:
        r = brain.ask_json(
            f"Project {c['name']} ({c['url']}). Documents: {[d.get('name') for d in docs_of(cid)]}. Suite items: {items}.\n{ctx}"
            f"The tester wrote: {text!r}\nRead it together with THE CONVERSATION SO FAR: it usually refers to what Atlas just said (a count, a card, a list). Use the same numbers and words as THE LAST RUN; "
            "never contradict a count Atlas already showed. Decide what they want. Return JSON: "
            '{"intent":"run_all|run_some|redo_unclean|whats_new|build|answer","ids":["item ids that match, for run_some"],"reply":"short friendly answer in English; for answer give the real answer"} '
            "(redo_unclean = fix and run again the tests of the last run that were skipped or were test problems).",
            "You are Atlas, a QA assistant inside a testing tool. You route requests and answer briefly.", timeout=120)
    except Exception as exc:                                       # noqa: BLE001
        return say(cid, f"I could not ask the AI: {redact(str(exc), 120)}")
    it = r.get("intent")
    if it == "run_all" and s["suite"]:
        return handle(cid, {"type": "action", "action": "run"}, quiet=True)
    if it == "run_some" and r.get("ids"):
        ids = [i for i in r["ids"] if any(x["id"] == i for x in s["suite"])]
        if ids:
            return handle(cid, {"type": "action", "action": "run_items", "ids": ids}, quiet=True)
    if it == "redo_unclean":
        return handle(cid, {"type": "action", "action": "redo_unclean"}, quiet=True)
    if it == "whats_new":
        return handle(cid, {"type": "action", "action": "check_changes"}, quiet=True)
    if it == "build":
        return handle(cid, {"type": "action", "action": "build"}, quiet=True)
    say(cid, r.get("reply") or "Tell me what to test, or press a button.")


# ------------------------------------------------------------------ talking to Atlas while it works
def control(cid, what):
    """pause / resume / stop / skip_next / skip_current from a button or from free text. Returns True when there was a run to control."""
    s, ctl = state(cid), CTL.get(cid)
    if not (live(cid) and ctl):
        return False
    run, items = s["run"], s["suite"]
    audit(cid, "run_" + what, "", "tester")
    if what == "pause":
        ctl["pause"] = True
        say(cid, "I will pause as soon as the test in progress finishes. Nothing new starts after that.", "text", buttons=[btn("Resume", "resume", "pri"), btn("Stop the run", "stop", "bad")])
    elif what == "resume":
        ctl["pause"] = False
        ctl["go"].set()
        if run.get("state") == "paused":
            CMDS[cid].put({"cmd": "continue"})
    elif what == "stop":
        ctl["stop"], ctl["pause"] = True, False
        ctl["go"].set()
        if run.get("state") == "paused" or cid in WAITING:                # waiting at a problem or at a question: Stop must end the wait
            CMDS[cid].put({"cmd": "stop"})
        else:
            say(cid, "Stopping after the test in progress. The report is saved.", "text")
    elif what in ("skip_next", "skip_current"):
        if run.get("state") == "paused":                              # waiting at a problem: skipping means "go on"
            CMDS[cid].put({"cmd": "skip"})
            return True
        idx = run.get("idx", 0) + (1 if run.get("state") == "running" else 0)    # running: the next test; paused by the user: the one it waits before
        if run.get("state") == "paused_by_user":
            idx = run.get("idx", 0)
        ids = ctl["ids"]
        if idx < len(ids):
            ctl["skip"].add(ids[idx])
            say(cid, f"OK, I will skip “{next((x['title'] for x in items if x['id'] == ids[idx]), ids[idx])}”.", "text")
        else:
            say(cid, "There is no next test to skip, that was the last one.", "text")
    return True


def _last_problem(cid):
    """The latest failed result of this run with its bug report (if one was saved)."""
    run = state(cid)["run"]
    bad = [r for r in run.get("results", []) if r["status"] in ("failed", "test_problem")]
    if not bad:
        return None, None
    r = bad[-1]
    b = next((x for x in reversed(bugs_of(cid)) if x.get("item") == r["item"]), None)
    return r, b


def explain_last(cid):
    r, b = _last_problem(cid)
    if not r:
        return say(cid, "Nothing has failed in this run so far.")
    lines = [r.get("summary", "")]
    dg = r.get("diagnosis") or {}
    if dg.get("plain"):
        lines.append(dg["plain"])
    if b:
        lines += [f"{b['id']} · {b['severity']} · likely cause: {b['suspected_cause']}", f"Expected: {b['expected']}", f"Actual: {b['actual']}"]
    say(cid, "", "card", title=f"Why “{r['title']}” failed", lines=[x for x in lines if x][:6])


def show_screenshot(cid):
    _, b = _last_problem(cid)
    if not (b and b.get("screenshot")):
        return say(cid, "There is no saved screenshot yet. A screenshot is saved when a screen test fails. You can also watch the live picture on the right.")
    say(cid, "", "card", title=f"Screenshot of {b['id']}", lines=[b["title"]], image=b["screenshot"])


def tell_status(cid):
    say(cid, status_now(cid), "text")
    return True


def retry_now(cid):
    """'retry' typed while a run waits at a problem: run that test again (same as the button)."""
    if live(cid) and state(cid)["run"].get("state") == "paused" and cid in CMDS:
        say(cid, "Running it again.", "text")
        CMDS[cid].put({"cmd": "retry"})
        return True
    say(cid, "Nothing is waiting to be run again. Retry works when the run has stopped at a problem.", "text")
    return False


LIVE_TALK = [
    (re.compile(r"\b(what (are|r) you doing|what is (it|atlas) doing|what('s| is) happening|what('s| is) going on|run status|progress|how long|how much (is )?left|kya (kar|ho) (rahe|raha)|abhi kya|kitna (time|baaki)|kahan (tak|pahunch)|where are you|are you (stuck|running|working))\b", re.I), tell_status),
    (re.compile(r"^(retry|try again|run (it|this) again|dobara|phir se|fir se)\b", re.I), retry_now),
    (re.compile(r"\b(pause|hold on|wait a (moment|sec)|ruko|thehro|rok do)\b", re.I), lambda c: control(c, "pause")),
    (re.compile(r"^(resume|continue|go on|carry on|chalu karo|aage badho)\b", re.I), lambda c: control(c, "resume")),
    (re.compile(r"\b(stop|cancel|abort|band karo|bas karo)\b", re.I), lambda c: control(c, "stop")),
    (re.compile(r"\b(skip|chhod do|chod do|ignore)\b.*\b(this|it|next|yeh|ye|isko)\b|\b(skip this|skip it|skip next)\b", re.I), lambda c: control(c, "skip_next")),
    (re.compile(r"\b(why|kyun|kyu|reason|explain)\b.*\b(fail|failed|problem|issue|bug|error)\b|\bwhy did (this|it)\b", re.I), explain_last),
    (re.compile(r"\b(screenshot|screen shot|dikhao|show me the (screen|page))\b", re.I), show_screenshot),
]


def stop_work(cid):
    """Stop a job that is not a test run (building, updating, exploring). True when there was one to stop."""
    if live(cid) and CTL.get(cid):
        return False
    if API.job_stop(cid):
        audit(cid, "job_stop", "", "tester")
        say(cid, "Stopping. I will stop at the next step, so it can take a few seconds.", "text")
        return True
    return False


def talk_live(cid, text):
    """Handle a sentence that is about the run that is happening right now. True if it was handled."""
    if not (live(cid) and CTL.get(cid)):
        return bool(re.search(r"\b(stop|cancel|abort|band karo|bas karo)\b", text, re.I)) and stop_work(cid)
    for rx, fn in LIVE_TALK:
        if rx.search(text):
            fn(cid)
            return True
    return False


def status_now(cid):
    """The truth about what Atlas is doing this moment, from the run itself (never from a guess): which test, how far, how long, what it is waiting for, what just finished."""
    s = state(cid)
    run, op = s.get("run") or {}, s.get("op")
    st = run.get("state")
    if st not in ("running", "paused", "paused_by_user"):
        last = (run.get("results") or [])[-1:] or []
        return "Nothing is running right now." + (f" The last test I ran was “{last[0]['title']}”: {last[0]['status']}." if last else "") + " Say what you want me to do, or press a button below."
    ids = (CTL.get(cid) or {}).get("ids") or []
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


STATUS_WORDS = {"passed": "passed", "failed": "had problems (product bugs)", "test_problem": "test problems (the test was wrong, not the site)", "skipped": "skipped",
                "needs_review": "need a look", "unstable": "unstable", "waiting": "waiting for the tester"}


def _run_summary(cid):
    """The last run in full: its name, every count, and which tests (with the reason) did not simply pass. The Result card counts “skipped or test problems” together."""
    s = state(cid)
    run = s["run"] if s["run"].get("results") else ((_runs_old_to_new(cid) or [{}])[-1])
    res = run.get("results") or []
    if not res:
        return "THE LAST RUN: none yet."
    by = {}
    for r in res:
        by.setdefault(r.get("status", "?"), []).append(r)
    head = f"THE LAST RUN ({run.get('name') or 'run'}, {run.get('state') or ''}, {len(res)} of {run.get('total') or len(res)} tests): " + ", ".join(
        f"{len(v)} {STATUS_WORDS.get(k, k)}" for k, v in sorted(by.items(), key=lambda kv: kv[0] != "passed"))
    other = len(by.get("skipped", [])) + len(by.get("test_problem", []))
    if other:
        head += f". The Result card shown to the tester called {other} of them “skipped or test problems” (skipped + test problems together)."
    lines = [head]
    for k in ("failed", "test_problem", "skipped", "needs_review", "unstable", "waiting"):
        for r in by.get(k, [])[:14]:
            lines.append(f"- {r.get('item') or r.get('id', '?')} [{STATUS_WORDS.get(k, k)}] {r.get('title', '')[:70]}: {(r.get('summary') or '')[:160]}")
    return "\n".join(lines)


def _conversation(cid, n=16, cap=4500):
    """The last messages of this chat, oldest first, so a question like “run the 12 skipped ones” is read with what was just said."""
    out = []
    for m in state(cid)["msgs"][-n:]:
        who = "Tester" if m.get("who") == "user" else "Atlas"
        txt = " ".join(x for x in [m.get("title") or "", m.get("text") or "", " | ".join(m.get("lines") or [])] if x).strip()
        if txt:
            out.append(f"{who}: {txt[:600]}")
    body = "\n".join(out)
    return "THE CONVERSATION SO FAR (latest last):\n" + body[-cap:] if body else ""


def _chat_context(cid):
    """What Atlas knows right now, so a question like “which client did the test use?” can be answered from facts instead of guessing."""
    s = state(cid)
    d = load_json(API.cdir(cid) / "discovery.json", None) or {}
    parts = ["RIGHT NOW (this is the truth about the run, never say anything different): " + status_now(cid), _run_summary(cid)]
    talk = _conversation(cid)
    if talk:
        parts.append(talk)
    if d.get("screens") or d.get("endpoints"):
        calls = "; ".join(f"{e.get('method', 'GET')} {str(e.get('path', ''))[:80]}" for e in (d.get("endpoints") or [])[:15])
        kinds = {}
        for i in s["suite"]:
            kinds[i["type"]] = kinds.get(i["type"], 0) + 1
        parts.append(f"WHAT EXPLORING FOUND: {len(d.get('screens') or [])} pages and {len(d.get('endpoints') or [])} API calls" + (f" ({calls})" if calls else "")
                     + f". THE SUITE HAS: {', '.join(f'{v} {k}' for k, v in sorted(kinds.items())) or 'nothing yet'}. "
                     + " ".join(_api_note(cid, kinds.get("api", 0))))
    last = next((m for m in reversed(s["msgs"]) if m.get("kind") == "issue"), None)
    if last:
        it = next((i for i in s["suite"] if i["id"] == last.get("item")), None)
        parts.append("The latest problem shown to the tester: " + " | ".join(last.get("lines", []))[:1200])
        if it and it.get("steps"):
            parts.append(f"The steps of that test ({it['title']}): " + json.dumps(it["steps"])[:1500] + f" Test data it uses: {it.get('test_data') or 'none'}.")
    ft = forms_text(d)
    if ft:
        parts.append("Forms found on the site:\n" + ft[:2500])
    if state(cid).get("brief") and s["brief"].get("summary"):
        parts.append("What the product does: " + s["brief"]["summary"])
    docs = docs_of(cid)
    if docs:
        parts.append("DOCUMENT EXCERPTS (answer from these when the question is about the product):\n" + docs_mod.pack(docs, cap=9000))
    return ("\n".join(parts) + "\nIf the answer is in the context above, answer it directly and say which test step or document line it comes from. Do not say you lack information that is above.\n") if parts else ""


def _route_scoped(cid, text):
    """Answer a typed message. The AI needs a few seconds, so say so while it works (otherwise the screen looks dead)."""
    show = not live(cid) and not (state(cid).get("op") and not state(cid)["op"].get("ended"))
    if show:
        op_start(cid, "Reading your message", detail="Thinking about what you wrote (the AI usually answers in 5 to 20 seconds)")
    try:
        with brain.project(cid):
            _route(cid, text)
    finally:
        if show:
            op_end(cid, True)


# ------------------------------------------------------------------ chat events
ACTION_TEXT = {"continue": "Continue", "retry": "Run this again", "skip": "Skip it", "stop": "Stop the run", "approve": "Yes, run the agent tests", "skip_agents": "Skip the agent tests",
               "repair": "Fix this test and run it again", "hitl_atlas": "You (Atlas) do it", "hitl_me": "I will do it myself", "hitl_done": "Done", "write_yes": "Yes, create test records", "write_live": "Allow test records on this live site", "write_safe": "This is our test site: allow test records", "visual_accept": "Accept the new look", "in_own": "I will provide them", "back": "Go back one step", "in_auto": "Atlas generates sample ones", "wf_resume": "I approved it: continue from where it is", "doc_api_tests": "Write API tests from the documents", "heal_yes": "Yes, update the test", "heal_no": "No, log it as a bug", "write_no": "No, read-only"}


def _start(cid, kind, fn, label, echo=True):
    if echo:
        say(cid, label, "text", who="user")
    def guarded(progress):
        host = discover.host_of((API.conn(cid) or {}).get("url", "")) if API.conn(cid) else ""
        if host:
            discover.MFA_BY_HOST[host] = lambda lab, attempt=0: need_code(cid, lab, attempt)
        op_start(cid, label)
        try:
            with brain.project(cid):
                out = fn(progress)
            op_end(cid, True)
            return out
        except JobStopped:
            op_end(cid, False, "Stopped by you")
            say(cid, "Stopped. Nothing was lost: what was already saved is kept.", "text", buttons=[btn("Update the test suite", "build", "pri")] if state(cid)["suite"] else [btn("Build my test suite", "build", "pri")])
            save(cid)
            return None
        except Exception as exc:                                      # noqa: BLE001
            op_end(cid, False, redact(str(exc).split("\n")[0], 160))
            st = state(cid)
            if st["run"].get("state") in ("running", "paused"):
                st["run"]["state"], st["run"]["ended"], st["run"]["error"] = "stopped", int(time.time()), redact(str(exc).split("\n")[0], 160)
                if st["run"].get("id"):
                    _save_run(cid, st["run"])
            msg = redact(str(exc).split("\n")[0], 260)
            if not any(m["kind"] == "form" and m.get("name") == "access" for m in st["msgs"][-3:]):
                say(cid, "Something stopped the work.", "card", title="I could not finish", lines=[msg],
                    buttons=[btn("Try again", "run" if st["suite"] else "build", "pri")])
            save(cid)
            raise
    _, err = API.start_job(cid, "studio", guarded)
    if err:
        say(cid, err)


def handle(cid, ev, quiet=False):
    if cid == HOME:
        return handle_home(ev)
    s = state(cid)
    t = ev.get("type")
    if t == "hello":
        if not s["msgs"]:
            say(cid, f"Project “{API.conn(cid)['name']}” is selected. I can test it end to end, test one part, or check what is new.", "text",
                buttons=[btn("Start testing everything", "run", "pri"), btn("Is anything new on the site?", "check_changes")] if s["suite"] else [btn("Build my test suite", "build", "pri")])
        return {"id": cid}
    if t == "form":
        if ev.get("name") == "access":
            submit_access(cid, ev.get("values") or {})
        elif ev.get("name") == "role_login":
            studio_ext.role_login(cid, ev.get("values") or {})
        elif ev.get("name") == "explore":
            explorer_ext.submit(cid, ev.get("values") or {})
        elif ev.get("name") == "answer" and live(cid):
            v = str((ev.get("values") or {}).get("value", "")).strip()
            first = str((ev.get("values") or {}).get("opener", "")).strip()
            with LOCK:
                for m in state(cid)["msgs"]:
                    if m["kind"] == "form" and m.get("name") == "answer":
                        m.update(kind="text", text=f"(you answered: {v or 'nothing'}{' after pressing ' + first if first else ''})", fields=[], buttons=[])
            save(cid)
            CMDS[cid].put({"cmd": "answer", "value": v, "opener": first})
        elif ev.get("name") == "secret" and live(cid):
            vals = ev.get("values") or {}
            with LOCK:
                for m in state(cid)["msgs"]:
                    if m["kind"] == "form" and m.get("name") == "secret":
                        m.update(kind="text", text="(secret form: done, the value is not kept in the chat)", fields=[], buttons=[])
            save(cid)
            CMDS[cid].put({"cmd": "secret", "value": vals.get("value", ""), "save": vals.get("save") in (True, "true", "on", 1)})
        elif ev.get("name") == "target" and live(cid):
            v = (ev.get("values") or {}).get("target", "").strip()
            say(cid, v, "text", who="user")
            CMDS[cid].put({"cmd": "target", "value": v})
        return {"id": cid}
    if t == "docs":
        if s.get("waiting_file") and live(cid):                        # a file dropped while Atlas waits for one is the answer, not a new document
            paths = [str(API.cdir(cid) / "uploads" / re.sub(r"[^A-Za-z0-9._-]", "_", f)) for f in (ev.get("files") or [])]
            say(cid, ", ".join(ev.get("files") or []), "text", who="user")
            CMDS[cid].put({"cmd": "file", "path": paths[0] if paths else "", "paths": paths})
            return {"id": cid}
        add_docs(cid, ev.get("files") or [], ev.get("kind") or "user_guide")
        return {"id": cid}
    if t == "need_file" and live(cid):
        say(cid, ", ".join(ev.get("files") or []), "text", who="user")
        paths = [str(API.cdir(cid) / "uploads" / re.sub(r"[^A-Za-z0-9._-]", "_", f)) for f in (ev.get("files") or [])]
        CMDS[cid].put({"cmd": "file", "path": paths[0] if paths else "", "paths": paths})
        return {"id": cid}
    if t == "action":
        a = ev.get("action")
        if a == "access_public":
            access_public(cid)
        elif a == "access_login":
            ask_access(cid, login_only=True)
        elif a == "no_docs":
            say(cid, "No documents. I explore the site and build the suite from what I see.", "text", who="user")
            say(cid, "Ready when you are.", "text", buttons=[btn("Build my test suite", "build", "pri")])
        elif a == "build":
            if s["suite"]:
                _start(cid, "studio", lambda p: update_suite(cid, p), "Update my test suite (add what is new, fix what changed)", echo=not quiet)
            else:
                _start(cid, "studio", lambda p: build_suite(cid, p), "Build my test suite", echo=not quiet)
        elif a == "build_fresh":
            _start(cid, "studio", lambda p: build_suite(cid, p), "Start over: rebuild the whole suite", echo=not quiet)
        elif a == "run_updated":
            lu = s.get("last_update") or {}
            ids = [i for i in (lu.get("added") or []) + (lu.get("changed") or []) if any(x["id"] == i for x in s["suite"])]
            if not ids:
                say(cid, "There is nothing added or changed to run. Press “Re-run the whole suite” instead.", "text", buttons=[btn("Re-run the whole suite", "run", "pri")])
            else:
                _start(cid, "studio", lambda p: run_suite(cid, p, only=ids, kind="new", note=f"{len(lu.get('added') or [])} added, {len(lu.get('changed') or [])} changed by the last update"),
                       "Run the new and changed tests", echo=not quiet)
        elif a == "update_run":
            def go_ur(p):
                out = update_suite(cid, p)
                return run_suite(cid, p, kind="update_run", note=f"{out.get('added', 0)} added, {out.get('changed', 0)} renamed, {out.get('stale', 0)} to look at") if state(cid)["suite"] else out
            _start(cid, "studio", go_ur, "Update the suite, then run everything again", echo=not quiet)
        elif a == "run":
            if not s["suite"]:
                say(cid, "There is no suite yet. Build it first.", "text", buttons=[btn("Build my test suite", "build", "pri")])
            else:
                _start(cid, "studio", lambda p: run_suite(cid, p), "Re-run the whole suite" if _ran_before(cid) else "Start testing everything", echo=not quiet)
        elif a == "run_items":
            ids = ev.get("ids") or []
            names = [i["title"] for i in s["suite"] if i["id"] in ids]
            _start(cid, "studio", lambda p: run_suite(cid, p, only=ids), "Test only: " + "; ".join(names)[:140], echo=not quiet)
        elif a == "reground":
            r = reground_suite(cid)
            ch = r["changes"]
            if r["no_ground_truth"]:
                say(cid, "I do not have the real words of the pages yet. Press “Is anything new on the site?” first: it explores the site again and keeps them.", "text", buttons=[btn("Is anything new on the site?", "check_changes")])
            else:
                say(cid, "Checked every expected word in the scenarios against the real pages.", "card", title="Test cases cleaned",
                    lines=[f"{ch.get('checked', 0)} checks looked at the page as it loads: {ch.get('kept', 0)} confirmed, {ch.get('converted', 0) + ch.get('fixed', 0)} corrected, {ch.get('dropped', 0)} removed because the page never shows those words",
                           f"{ch.get('after_action', 0)} more checks name text that only appears after an action (a new record, an error message): left as they were",
                           f"Words not on the real page: {r['before']['checks_on_invented_words']} before, {r['after']['checks_on_invented_words']} now"])
        elif a == "negatives":
            def go_neg(p):
                ids = build_negative_items(cid, p)
                det = [i for i in edge_items(cid, load_json(API.cdir(cid) / "discovery.json", {}) or {}, s["suite"])]
                s["suite"] += det
                save(cid)
                return run_suite(cid, p, only=ids + [i["id"] for i in det if i.get("variant") == "negative"], kind="new", note="New edge-case scenarios") if (ids or det) else {}
            _start(cid, "studio", go_neg, "Write and run negative scenarios", echo=not quiet)
        elif a == "edge_cases":
            def go_edge(p):
                d = load_json(API.cdir(cid) / "discovery.json", None) or {}
                new = edge_items(cid, d, s["suite"])
                if not new:
                    say(cid, "There are no fields to try awkward values on, or the edge cases are already in the suite.", "text")
                    return {}
                s["suite"] += new
                save(cid)
                say(cid, f"Added {len(new)} edge-case scenarios (awkward values typed into the fields, never saved).", "text", buttons=[btn("Run them now", "run_items", ids=[i["id"] for i in new])])
                return run_suite(cid, p, only=[i["id"] for i in new], kind="new", note="New edge-case scenarios")
            _start(cid, "studio", go_edge, "Add and run edge cases", echo=not quiet)
        elif a == "find_playbooks":
            _start(cid, "studio", lambda p: {"items": len(studio_ext.refresh(cid, p))}, "Find playbooks and roles", echo=not quiet)
        elif a == "add_role_login":
            studio_ext.ask_role_login(cid)
        elif a in ("api_host_yes", "api_host_no"):
            answer_other_host(cid, str(ev.get("host") or ""), a == "api_host_yes")
        elif a == "explore_form":
            explorer_ext.ask_goal(cid)
        elif a == "check_changes":
            _start(cid, "studio", lambda p: check_changes(cid, p), "Is anything new on the site?", echo=not quiet)
        elif a == "test_new":
            def go(p):
                keep = list((s.get("pending_new") or {}).get("impacted") or [])
                ids = build_new_items(cid, p)
                return run_suite(cid, p, only=ids + keep, kind="new", note=f"{len(ids)} new test item(s) and {len(keep)} affected existing test(s)")
            _start(cid, "studio", go, "Test the new things", echo=not quiet)
        elif a == "replay":
            rid = ev.get("run") or ""
            _start(cid, "studio", lambda p: replay(cid, p, rid), "Replay that run", echo=not quiet)
        elif a == "retest_impacted":
            ids = list((s.get("pending_new") or {}).get("impacted") or [])
            s["pending_new"] = None
            save(cid)
            if not ids:
                return say(cid, "There are no affected tests to re-test. Press “Is anything new on the site?” to look again.", "text")
            _start(cid, "studio", lambda p: run_suite(cid, p, only=ids, kind="new", note="Tests touched by what changed on the site"), "Re-test the affected tests", echo=not quiet)
        elif a == "doc_api_tests":
            def go_doc(p):
                items = build_doc_api_items(cid, p)
                return run_suite(cid, p, only=[i["id"] for i in items], kind="new", note="API checks written from the technical document") if items else {}
            _start(cid, "studio", go_doc, "Write API tests from the documents", echo=not quiet)
        elif re.fullmatch(r"opt_\d+", a) and live(cid):
            lab = next((b["label"] for m in reversed(s["msgs"]) for b in m.get("buttons", []) if b.get("action") == a), a)
            say(cid, lab, "text", who="user")
            CMDS[cid].put({"cmd": a})
        elif a == "wf_issue":
            st = s.get("wf_stall") or {}
            bug = bug_new(cid, {"title": f"Workflow stopped after {st.get('done', '?')} of {st.get('total') or '?'} stages without an approval or an error message",
                                "steps": ["Open the workflow page " + str(st.get("page", "")), "Start the workflow and let it run stage by stage", "Wait for the next stage to start"],
                                "expected": "Every stage starts and finishes, or the product says what it needs", "actual": st.get("summary", "") + " " + " ".join(st.get("notes", [])),
                                "severity": "High", "module": "Workflow", "by": "Atlas"})
            say(cid, f"Reported as {bug['id']}: {bug['title']}", "text")
        elif a == "wf_resume":
            wf = next((i for i in s["suite"] if i["type"] == "workflow"), None)
            if not wf:
                return say(cid, "There is no workflow test in this suite.", "text")
            s["wf_resume"] = True
            save(cid)
            _start(cid, "studio", lambda p: run_suite(cid, p, only=[wf["id"]], kind="workflow"), "Continue the workflow from where it is", echo=not quiet)
        elif a == "visual_accept":
            visual_accept(cid)
        elif a == "roles_accept":
            roles_accept(cid)
        elif a == "redo_unclean":
            if live(cid):
                return say(cid, "A run is going right now. Wait for it to finish, or stop it first.", "text")
            _start(cid, "studio", lambda p: redo_unclean(cid, p), "Fix and re-run the tests that did not run cleanly")
        elif a == "resume_run":
            if live(cid):
                return say(cid, "A run is going right now. Wait for it to finish, or stop it first.", "text")
            resume_run(cid)
        elif a in ("allow_auth", "deny_auth"):
            s["allow_auth"] = a == "allow_auth"
            audit(cid, "auth_checks_allowed" if s["allow_auth"] else "auth_checks_denied", "", "tester")
            save(cid)
            say(cid, "Yes, allow them" if s["allow_auth"] else "Not now", "text", who="user")
            say(cid, "Allowed. I will try wrong passwords and wrong codes the next time the suite runs." if s["allow_auth"] else "Fine. The login-security check stays skipped until you allow it.", "text",
                buttons=[btn("Run the whole suite now", "run", "pri")] if s["allow_auth"] else [])
        elif re.fullmatch(r"opt_\d+", a) and live(cid):
            lab = next((b["label"] for m in reversed(s["msgs"]) for b in m.get("buttons", []) if b.get("action") == a), a)
            say(cid, lab, "text", who="user")
            CMDS[cid].put({"cmd": a})
        elif a == "wf_resume":
            wf = next((i for i in s["suite"] if i["type"] == "workflow"), None)
            if not wf:
                return say(cid, "There is no workflow test in this suite.", "text")
            s["wf_resume"] = True
            save(cid)
            _start(cid, "studio", lambda p: run_suite(cid, p, only=[wf["id"]], kind="workflow"), "Continue the workflow from where it is", echo=not quiet)
        elif a == "visual_accept":
            visual_accept(cid)
        elif a.startswith("wf_pick_") and live(cid):
            try:
                pick = (s.get("wf_candidates") or [])[int(a[8:])]
            except (ValueError, IndexError):
                return {"id": cid}
            say(cid, f"Use {pick['path']}", "text", who="user")
            CMDS[cid].put({"cmd": "target", "value": pick["path"]})
        elif a in ("heal_yes", "heal_no"):
            heal_apply(cid, a == "heal_yes")
        elif a == "mail_draft":
            d = mail_draft(cid)
            say(cid, "Here is a short e-mail for your team. Nothing is sent from here: open it in your mail app and press Send there.\n\n**Subject:** " + d["subject"] + "\n\n" + d["body"],
                buttons=[btn("Open in my mail app", "open_url", "pri", url=d["mailto"]), btn("Open the full report", "open_url", url=f"/api/studio/report.html?id={urllib.parse.quote(cid)}")])
        elif a == "autoapprove_info":
            pol = approval_policy(cid)
            say(cid, ("**Auto-approve is ON** for this test site: when a staged workflow stops at an approval or sign-off, Atlas presses it, writes what the confirmation said in the chat and in the audit log, and carries on (at most " + str(MAX_AUTO_GATES) + " gates per run)."
                      if pol["active"] else "**Auto-approve is OFF.** Atlas never approves on its own: a workflow stops at each approval and waits for you.") +
                "\n\nTurn it on only for a site that is yours to test. It never works on a site that is not marked as a TEST site, and a real approval in a live product cannot be undone.",
                buttons=[btn("Turn it OFF", "autoapprove_off", "pri")] if pol["on"] else [btn("Yes: this is our TEST site, approve gates automatically there", "autoapprove_on", "pri")])
        elif a in ("autoapprove_on", "autoapprove_off"):
            c2 = dict(API.conn(cid))
            on = a == "autoapprove_on"
            c2["auto_approve"] = on
            if on:
                c2["safe_hosts"] = sorted(set(c2.get("safe_hosts", [])) | {_host(c2.get("url", ""))})
            API.save_conn(c2)
            audit(cid, "auto_approve_on" if on else "auto_approve_off", c2.get("url", ""), "tester")
            say(cid, "Auto-approve is now ON for this test site. Workflows will approve their gates and carry on by themselves." if on else "Auto-approve is now OFF. Atlas will stop at every approval again.")
        elif a == "gap_report":
            _start(cid, "studio", lambda p: docs_vs_app(cid, p), "Compare the documents with the application", echo=not quiet)
        elif a == "gap_tests":
            def go_gap(p):
                ids = build_gap_items(cid, p)
                return run_suite(cid, p, only=ids, kind="new", note="Tests for what the documents say and the site does not do") if ids else {}
            _start(cid, "studio", go_gap, "Write tests for the untested features", echo=not quiet)
        elif a == "not_now":
            say(cid, "Not now", "text", who="user")
            s["pending_new"] = None
            save(cid)
        elif a == "stop" and stop_work(cid):
            say(cid, "Stop", "text", who="user")
        elif a in ("pause", "resume", "stop", "skip_next") and live(cid) and CTL.get(cid) and not (a == "stop" and s["run"].get("state") == "paused"):
            say(cid, {"pause": "Pause", "resume": "Resume", "stop": "Stop the run", "skip_next": "Skip the next test"}[a], "text", who="user")
            control(cid, a)
        elif a in ACTION_TEXT and live(cid):
            say(cid, ACTION_TEXT[a], "text", who="user")
            CMDS[cid].put({"cmd": {"skip_agents": "skip"}.get(a, a)})
        return {"id": cid}
    if t == "text":
        text = (ev.get("text") or "").strip()
        if not text:
            return {"id": cid}
        if not quiet:
            say(cid, text, "text", who="user")
        if s.get("waiting_file") and live(cid) and cid in CMDS and not talk_live(cid, text):        # a typed answer while Atlas waits for a file
            if re.search(r"wrong|galat|again|dobara|provide|upload|myself|khud|change|different|another|instead|not (this|that)", text, re.I):
                CMDS[cid].put({"cmd": "again", "text": text})
                say(cid, f"Sorry. Let us do “{s['waiting_file']['label']}” again, with nothing chosen for you.", "text")
            else:
                say(cid, f"I am waiting for your file for “{s['waiting_file']['label']}”. Use the upload button above, drop the file here, or press Back / Skip.", "text")
            return {"id": cid}
        if talk_live(cid, text) and not (s["run"].get("state") == "paused" and YES.match(text)):
            return {"id": cid}
        if s["run"].get("state") == "paused" and cid in CMDS and YES.match(text):
            CMDS[cid].put({"cmd": "continue"})
        elif s["run"].get("state") == "paused" and cid in CMDS and NO.match(text):
            CMDS[cid].put({"cmd": "stop"})
        elif live(cid):
            threading.Thread(target=_route_scoped, args=(cid, text), daemon=True).start()
        else:
            threading.Thread(target=_route_scoped, args=(cid, text), daemon=True).start()
    return {"id": cid}


def handle_home(ev):
    greet_home()
    if ev.get("type") == "text":
        text = (ev.get("text") or "").strip()
        if not text:
            return {"id": HOME}
        say(HOME, text, "text", who="user")
        m = re.search(r"(?:called|named|name is|name:)\s+[\"“']?([^\"”'.,!?]+)", text, re.I)
        name = m.group(1).strip() if m else re.sub(r"^(create|new|make|start|banao|bana do)( a)?( new)?( project)?[:\s]+", "", text, flags=re.I).strip() or text
        chatty = re.match(r"^(i |i'|we |can you|could you|please|pls|want|let'?s|hello|hi\b|hey|help|test |create$|new project$)", name, re.I) and not m
        if chatty or len(name) > 60 or len(name.split()) > 6:
            say(HOME, "Sure. What is the project called? Just the name, for example: My web shop.")
            return {"id": HOME}
        return {"id": start_project(name)}
    return {"id": HOME}


def view(cid, since=0):
    if cid == HOME:
        greet_home()
    elif not state(cid)["msgs"]:
        handle(cid, {"type": "hello"})
    s = state(cid)
    return {"msgs": s["msgs"][since:], "total": len(s["msgs"]), "run": {k: s["run"].get(k) for k in ("state", "idx", "total", "started")}, "suite": len(s["suite"]), "resume": bool(s.get("pending_resume")) or any(r.get("status") == "waiting" for r in (s["run"].get("results") or [])),
            "resume_run": len((stopped_run(cid) or (None, []))[1]) if cid != HOME and s["run"].get("state") not in ("running", "paused", "paused_by_user") else 0,
            "ai": {"available": brain.available(), **(brain.USAGE if cid == HOME else ai_usage(cid))}, "op": s.get("op"), "now": time.time()}


# ------------------------------------------------------------------ projects tab
def last_status(cid):
    """item id -> latest result, from all saved runs (newest wins)."""
    out = {}
    runs = sorted((load_json(f, {}) for f in (API.cdir(cid) / "studio_runs").glob("*.json")), key=lambda r: r.get("started", 0)) if (API.cdir(cid) / "studio_runs").exists() else []
    for r in runs:
        for x in r.get("results", []):
            out[x["item"]] = {"status": x["status"], "summary": x.get("summary", ""), "at": r.get("started")}
    return out


def project_card(c):
    s = state(c["id"])
    runs = sorted((load_json(f, {}) for f in (API.cdir(c["id"]) / "studio_runs").glob("*.json")), key=lambda r: -r.get("started", 0)) if (API.cdir(c["id"]) / "studio_runs").exists() else []
    return {"id": c["id"], "name": c["name"], "url": c.get("url", ""), "docs": len(docs_of(c["id"])), "items": len(s["suite"]),
            "last_run": runs[0] and {"at": runs[0].get("started"), "state": runs[0].get("state"), "results": len(runs[0].get("results", [])),
                                     "passed": sum(1 for x in runs[0].get("results", []) if x["status"] == "passed"), "failed": sum(1 for x in runs[0].get("results", []) if x["status"] == "failed")} if runs else None,
            **_card_extras(c["id"], s)}


def _card_extras(cid, s):
    """What a project card shows besides its name: how many test cases, how many bugs are open, the quality score, the environment."""
    try:
        cases = len(structured(cid))
    except Exception:                                              # noqa: BLE001
        cases = sum(i.get("n", 0) or 0 for i in s["suite"])
    try:
        bugs = sum(1 for b in bugs_of(cid) if bug_open(b))
    except Exception:                                              # noqa: BLE001
        bugs = 0
    try:
        score = quality(cid).get("score")
    except Exception:                                              # noqa: BLE001
        score = None
    c = API.conn(cid) or {}
    return {"cases": cases, "bugs_open": bugs, "score": score, "env": c.get("env") or "Main", "apis": sum(i.get("n", 0) or 0 for i in s["suite"] if i["type"] == "api"),
            "pages": len([i for i in s["suite"] if i["type"] == "flow"]), "auto_approve": bool(c.get("auto_approve"))}


def _api_cases(cid, item):
    d = load_json(API.cdir(cid) / "discovery.json", None)
    if not d:
        return []
    tabs = atlas_mod.build(d["endpoints"], d["screens"], load_json(API.cdir(cid) / "overrides.json", {}))
    want = set(item.get("cases", []))
    return [x for x in testgen.make_cases(tabs, public=d.get("public"), keep=API.cdir(cid)) if x["id"] in want]


def structured(cid, with_api=True):
    """Every test case (written by Atlas or by a person) with the fields a QA team expects, with the reviewer's edits, approval and the latest manual result on top."""
    state(cid)                                                  # first: loading an old suite may put its ids right, also in manual.json
    d = manual_mod.load(API.cdir(cid))
    rows, public = _structured_raw(cid, with_api), (API.conn(cid) or {}).get("auth") == "none"
    for r in rows:
        if public and re.match(r"Signed in|Test account exists", r.get("preconditions") or ""):
            r["preconditions"] = "None: the site has no login"
        r.setdefault("variant", variant_of(r.get("scenario", "")) if r.get("kind") in ("API check", "API create / update", "Documented API") else "positive")
    return [manual_mod.overlay(r, d) for r in rows + manual_mod.own_rows(d)]


def result_of(row, ls):
    """The word for 'what happened last': the automated result if there is one, else what a person recorded."""
    auto, man = ls.get(row.get("item") or "-"), row.get("manual")
    if auto:
        return auto["status"]
    return f"manual {man['status']}" if man else "not run"


API_LIKE = ("api", "apiwrite", "apidoc", "pagecheck", "sitecheck", "authcheck", "crossbrowser", "visual")


def _structured_raw(cid, with_api=True):
    rows = []
    for it in state(cid)["suite"]:
        if it["type"] in API_LIKE and not with_api:
            continue                                      # automatic checks are listed only when asked for: there can be hundreds
        if it["type"] == "flow":
            rows.append({"id": it.get("tc") or it["id"], "item": it["id"], "module": it.get("area", ""), "scenario": it["title"], "preconditions": it.get("preconditions", ""),
                         "steps": it.get("steps_text") or steps_text(it.get("steps", [])), "expected": it.get("expected", ""), "priority": it.get("priority", "P2"),
                         "test_data": it.get("test_data", ""), "kind": it.get("technique") or "Browser scenario", "variant": it.get("variant") or "positive", "new": bool(it.get("new"))})
        elif it["type"] == "api" and with_api:
            for x in _api_cases(cid, it):
                rows.append({"id": x["id"], "item": it["id"], "module": x["tab"], "scenario": x["title"], "preconditions": "Test account exists" if x["check"] != "AUTH" else "Not signed in",
                             "steps": x["steps"], "expected": x["expected"], "priority": x["priority"], "test_data": x.get("path") or "none", "kind": "API check", "new": bool(it.get("new"))})
        elif it["type"] == "pagecheck" and with_api:
            rows.append({"id": it["id"], "item": it["id"], "module": "Whole site", "scenario": it["title"], "preconditions": "Signed in", "steps": ["Open each page at desktop, tablet (768) and phone (390) width", "Check images, fields and buttons for names/labels, the title, the language, the load time and the console"],
                         "expected": "No sideways scrolling, every control has a name, load under 4 s, no console errors", "priority": "P2", "test_data": "none", "kind": "Page quality", "new": False})
        elif it["type"] == "sitecheck" and with_api:
            rows.append({"id": it["id"], "item": it["id"], "module": "Whole site", "scenario": it["title"], "preconditions": "Signed in", "steps": ["Open each page", "Follow every plain link (never log-out, delete or pay links) and look at the answer", "Look for broken pictures, the main heading, the page description and email fields", "On a phone-sized window check that a menu button shows the menu"],
                         "expected": "No broken link or picture, one main heading, a description, email fields of type email, a working phone menu, https, security headers, safe cookies", "priority": "P2", "test_data": "none", "kind": "Site health", "new": False})
        elif it["type"] == "authcheck" and with_api:
            rows.append({"id": it["id"], "item": it["id"], "module": "Whole site", "scenario": it["title"], "preconditions": "The tester allowed login-security checks (they try wrong passwords and wrong codes)",
                         "steps": ["Open the sign-in", "Give a wrong password for an address that has no account, then up to 5 more times", "Give one wrong password for the real address and compare the message",
                                   "If there is a second step: an empty, a short and a non-numeric code, then up to 3 different wrong codes"],
                         "expected": "Every wrong password and wrong code is refused with a clear message, nothing crashes, and repeated guessing is slowed down or blocked", "priority": "P1",
                         "test_data": "a made-up address and made-up wrong values; the real account gets at most 1 wrong password and 3 wrong codes", "kind": "Security (login)", "new": False})
        elif it["type"] in ("crossbrowser", "visual") and with_api:
            rows.append({"id": it["id"], "item": it["id"], "module": "Whole site", "scenario": it["title"], "preconditions": "Signed in" if it["type"] == "crossbrowser" else "A baseline picture (the first run saves it)",
                         "steps": ["Open each page in Chromium, Firefox and WebKit; compare title, heading, buttons, fields and console"] if it["type"] == "crossbrowser" else ["Take a picture of each page", "Compare it with the saved baseline (small moving details are ignored)"],
                         "expected": "The same content in every browser" if it["type"] == "crossbrowser" else "No unplanned visual change", "priority": "P2", "test_data": "none", "kind": "Cross-browser" if it["type"] == "crossbrowser" else "Visual", "new": False})
        elif it["type"] == "apidoc" and with_api:
            for e in it.get("eps", []):
                rows.append({"id": f"{it['id']}:{e['key']}", "item": it["id"], "module": "Documented API", "scenario": f"{e['key']} exists, needs a login, answers JSON, is fast", "preconditions": "Test account exists",
                             "steps": ["Sign in.", f"Send GET {e['path']}.", "Send the same call without signing in."], "expected": "200 with JSON when signed in; refused (401/403) when not", "priority": "P1",
                             "test_data": "none", "kind": "Documented API", "new": True})
        elif it["type"] == "apiwrite" and with_api:
            for x in _write_cases(cid, it):
                rows.append({"id": x["id"], "item": it["id"], "module": x["tab"], "scenario": x["title"], "preconditions": "Not signed in" if x["check"] == "NOAUTH" else "Test account exists; test records allowed",
                             "steps": x.get("steps") or [x.get("skip", "")], "expected": x.get("expected") or x.get("skip", ""), "priority": x["priority"], "test_data": "ATLAS-TEST values", "kind": "API create/update", "new": bool(it.get("new"))})
        else:
            if it["type"] == "explore":
                rows.append({"id": it["id"], "item": it["id"], "module": it["area"], "scenario": it["title"], "preconditions": "Somebody is there to answer questions", "steps": [f"Open {it['start']}", f"The explorer agent works on: {it['goal']}"],
                             "expected": "The goal is reached, with proof on the page", "priority": "P2", "test_data": "ATLAS-TEST values", "kind": "Explorer agent", "new": False})
                continue
            if it["type"] in studio_ext.TYPES:
                rows.append(studio_ext.case_row(cid, it))
                continue
            rows.append({"id": it["id"], "item": it["id"], "module": it.get("area", ""), "scenario": it["title"], "preconditions": "Approval to run agent tests" if it["type"] in ("agent", "workflow") else "",
                         "steps": ["Send the prepared prompts / run the stages and watch the answers"], "expected": "No errors, sensible answers, tokens counted", "priority": "P1",
                         "test_data": "sample files / prompts made by Atlas", "kind": "Agent test", "new": bool(it.get("new"))})
    return rows


CASE_HEAD = ["Test Case ID", "Module", "Test Scenario", "Test Type", "Category", "Priority", "Preconditions", "Test Data", "Test Steps", "Expected Result", "Actual Result", "Status",
             "Executed By", "Executed On", "Defect ID", "Requirement", "Approval", "Reviewed By", "Automation"]
CASE_WIDTH = [14, 18, 44, 11, 18, 9, 28, 26, 62, 44, 44, 12, 18, 17, 14, 18, 11, 14, 13]


def case_table(cid):
    """The test cases as one professional table: every field a QA team expects, the same columns in the CSV and the Excel file."""
    ls = last_status(cid)
    bugs = bugs_of(cid)
    rows = []
    for r in structured(cid):
        auto, man = ls.get(r.get("item") or "-"), r.get("manual")
        if auto:
            status, actual, by, at = auto["status"].replace("_", " ").capitalize(), auto.get("summary", ""), "Atlas (automated)", auto.get("at")
        elif man:
            status, actual, by, at = {"pass": "Passed", "fail": "Failed", "blocked": "Blocked", "na": "Not applicable"}.get(man["status"], str(man["status"]).title()), man.get("comment", ""), man.get("by", ""), man.get("at")
        else:
            status, actual, by, at = "Not run", "", "", None
        keys = {r["id"], r.get("item") or "-"}
        defects = ", ".join(b["id"] for b in bugs if keys & set(b.get("affected") or []) and b.get("status") not in ("closed", "invalid", "verified"))
        rows.append([r["id"], r["module"], r["scenario"], str(r.get("variant") or "positive").title(), r["kind"], r["priority"], r["preconditions"], r["test_data"],
                     "\n".join(f"{i + 1}. {x}" for i, x in enumerate(r["steps"])), r["expected"], actual, status, by,
                     time.strftime("%Y-%m-%d %H:%M", time.localtime(at)) if at else "", defects, ", ".join(r.get("req") or []), str(r.get("approval") or "draft").title(),
                     r.get("reviewer", ""), "Manual" if r["kind"] == "Manual" or not r.get("item") else "Automated"])
    return rows


def export_csv(cid):
    import csv
    import io
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(CASE_HEAD)
    for r in case_table(cid):
        w.writerow(r)
    return "\ufeff" + out.getvalue()


def suite_view(cid):
    s = state(cid)
    ls = last_status(cid)
    items = []
    tag_ctx = tag_context(cid, s["suite"])
    for i in s["suite"]:
        row = {"id": i["id"], "tc": i.get("tc", ""), "type": i["type"], "title": i["title"], "area": i.get("area", ""), "promise": i.get("promise", ""), "writes": bool(i.get("writes")),
               "new": bool(i.get("new")), "updated": bool(i.get("updated")), "stale": i.get("stale", ""), "steps": len(i.get("steps", [])), "checks": i.get("n", 0), "priority": i.get("priority", ""), "last": ls.get(i["id"]),
               "variant": i.get("variant") or (variant_of(i["title"]) if i["type"] in ("apiwrite", "aisec", "aiqual") else ""), "tags": tags_of(i, tag_ctx)}
        if i["type"] == "flow":
            row["detail"] = {"preconditions": i.get("preconditions", ""), "test_data": i.get("test_data", ""), "expected": i.get("expected", ""), "steps": i.get("steps_text") or steps_text(i.get("steps", []))}
        items.append(row)
    rows = structured(cid)
    return {"items": items, "docs": [{"name": d["name"], "kind": d.get("kind", "other"), "chars": len(d.get("text", ""))} for d in docs_of(cid)],
            "summary": (s.get("brief") or {}).get("summary", ""), "gaps": real_gaps(cid, s.get("brief"))[0], "gaps_from_docs": real_gaps(cid, s.get("brief"))[1], "cases": len(rows), "variants": {v: sum(1 for r in rows if r.get("variant") == v) for v in VARIANTS}}


JOB_LOCAL = threading.local()          # the job a thread belongs to (set by the server), so a deleted project's job can be cut off


def cancelled(cid=None):
    j = getattr(JOB_LOCAL, "job", None)
    return bool(j and j.get("cancel") and (cid is None or j.get("cid") == cid))


def forget(cid):
    """Delete a project completely: its chat, suite, documents, uploads and results. A job still running for it is told to stop and may not touch the project again."""
    if not cid or cid == HOME or ".." in cid or "/" in cid:
        return
    with LOCK:
        ctl = CTL.pop(cid, None)
        if ctl:
            ctl["stop"] = True
            ctl["go"].set()
        q = CMDS.pop(cid, None)
        if q:
            q.put({"cmd": "stop"})                                        # a job that waits for an answer wakes up and ends
        ST.pop(cid, None)
        UNATTENDED.pop(cid, None)
    shutil.rmtree(DATA / cid, ignore_errors=True)


def bugs_jira_csv(cid):
    """Columns Jira's CSV importer understands (Summary, Issue Type, Priority, Description, Labels, Component/s). Map them in Jira's import wizard."""
    import csv
    import io
    pri = {"Critical": "Highest", "High": "High", "Medium": "Medium", "Low": "Low"}
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["Summary", "Issue Type", "Priority", "Description", "Labels", "Component/s", "Status"])
    for b in bugs_view(cid):
        ev = b.get("evidence", {})
        desc = ((f"*In simple words:* {b['simple']}\n\n" if b.get("simple") else "") + f"*Where:* {b['module']} > {b['feature']}\n\n*Steps to reproduce:*\n" + "\n".join(f"# {x}" for x in b["steps"]) + f"\n\n*Expected:* {b['expected']}\n*Actual:* {b['actual']}\n\n*Suspected cause:* {b['suspected_cause']}\n"
                + (f"*Console:* {' | '.join(ev.get('console', []))}\n" if ev.get("console") else "") + (f"*Network:* {' | '.join(str(n.get('method', '')) + ' ' + str(n.get('path', '')) + ' ' + str(n.get('status', '')) for n in ev.get('network', []))}\n" if ev.get("network") else "")
                + (f"*Technical details:* {b['technical']}\n" if b.get("technical") else "") + f"\n_Found by QA Atlas ({b['id']}), affected tests: {', '.join(b['affected'])}_")
        w.writerow([f"[{b['id']}] {b['title']}", "Bug", pri.get(b["severity"], "Medium"), desc, "atlas" + (" needs-review" if b.get("confidence") == "unverified" else ""), b.get("module", ""), "To Do" if bug_open(b) else ("In Progress" if b["status"] in ("fixed", "retest") else "Done")])
    return "\ufeff" + out.getvalue()


def export_xlsx(cid):
    """One professional workbook: Overview (cover + counts), Test Cases (every field), Bugs, Manual results, Latest run. Filters, frozen header, colours, print-ready."""
    import io
    from openpyxl import Workbook
    from openpyxl.formatting.rule import CellIsRule
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.worksheet.datavalidation import DataValidation
    wb = Workbook()
    ink, accent, pale = "1F2937", "C2410C", "FFF4EC"
    head = PatternFill("solid", fgColor=ink)
    thin = Side(style="thin", color="D9D4CC")
    box = Border(left=thin, right=thin, top=thin, bottom=thin)
    fills = {"passed": "BBF7D0", "failed": "FECACA", "blocked": "CBD5E1", "waiting": "FDE68A", "unverified": "FDE68A", "skipped": "E2E8F0", "not run": "F1F5F9", "test problem": "FDE68A",
             "not applicable": "E2E8F0", "manual pass": "BBF7D0", "manual fail": "FECACA", "manual blocked": "CBD5E1", "manual na": "E2E8F0"}

    def sheet(ws, header, rows, widths, status_col=None, freeze="A2"):
        ws.append(header)
        for c in ws[1]:
            c.font, c.fill, c.border = Font(bold=True, color="FFFFFF", name="Calibri", size=11), head, box
            c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        ws.row_dimensions[1].height = 30
        for r in rows:
            ws.append(r)
        for i, wd in enumerate(widths, 1):
            ws.column_dimensions[ws.cell(1, i).column_letter].width = wd
        for n, row in enumerate(ws.iter_rows(min_row=2), 2):
            for c in row:
                c.alignment, c.border, c.font = Alignment(wrap_text=True, vertical="top"), box, Font(name="Calibri", size=10)
                if n % 2 == 1:
                    c.fill = PatternFill("solid", fgColor="FAF8F5")
            if status_col is not None and str(row[status_col].value).lower() in fills:
                row[status_col].fill = PatternFill("solid", fgColor=fills[str(row[status_col].value).lower()])
                row[status_col].font = Font(name="Calibri", size=10, bold=True)
                row[status_col].alignment = Alignment(horizontal="center", vertical="top")
        ws.freeze_panes = freeze
        ws.auto_filter.ref = f"A1:{ws.cell(1, len(header)).column_letter}{max(ws.max_row, 2)}"
        ws.page_setup.orientation, ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = "landscape", 1, 0
        ws.sheet_properties.pageSetUpPr.fitToPage = True
        ws.print_title_rows = "1:1"
        ws.oddFooter.center.text = "&A  -  page &P of &N"
        ws.sheet_view.zoomScale = 90

    q, c = quality(cid), API.conn(cid)
    table = case_table(cid)
    n_cases = len(table)

    def count(col):
        out = {}
        for r in table:
            out[r[col]] = out.get(r[col], 0) + 1
        return out

    ws = wb.active
    ws.title = "Overview"
    ws.sheet_view.showGridLines = False
    ws.column_dimensions["A"].width = 30
    for col_ in "BCDEF":
        ws.column_dimensions[col_].width = 16
    ws["A1"] = "TEST CASE DOCUMENT"
    ws["A1"].font = Font(name="Calibri", size=22, bold=True, color=accent)
    ws["A2"] = c["name"]
    ws["A2"].font = Font(name="Calibri", size=14, bold=True, color=ink)
    ws.merge_cells("A1:F1")
    ws.merge_cells("A2:F2")
    info = [("Project", c["name"]), ("Application under test", c["url"]), ("Document generated", time.strftime("%Y-%m-%d %H:%M")), ("Prepared by", "QA Atlas (automated test design and execution)"),
            ("Total test cases", n_cases), ("Quality score", q["score"]), ("Passing %", q["pass_rate"]), ("Open bugs", q["open_bugs"]), ("Blocked", q["blocked"]), ("Unverified", q["unverified"])]
    r0 = 4
    for i, (k, v) in enumerate(info):
        ws.cell(r0 + i, 1, k).font = Font(name="Calibri", bold=True, color=ink)
        ws.cell(r0 + i, 1).fill = PatternFill("solid", fgColor=pale)
        ws.cell(r0 + i, 2, v).alignment = Alignment(horizontal="left")
        ws.merge_cells(start_row=r0 + i, start_column=2, end_row=r0 + i, end_column=6)
        for k2 in range(1, 7):
            ws.cell(r0 + i, k2).border = box
    r = r0 + len(info) + 2

    def block(title, data, order=None):
        nonlocal r
        ws.cell(r, 1, title)
        ws.cell(r, 2, "Cases")
        for k2 in (1, 2):
            ws.cell(r, k2).font, ws.cell(r, k2).fill, ws.cell(r, k2).border = Font(name="Calibri", bold=True, color="FFFFFF"), head, box
        r += 1
        for k in (order or sorted(data)):
            if k in data:
                ws.cell(r, 1, k or "-").border = box
                ws.cell(r, 2, data[k]).border = box
                r += 1
        r += 1
    block("By status", count(11), ["Passed", "Failed", "Test problem", "Blocked", "Waiting", "Unverified", "Skipped", "Not run", "Not applicable"])
    block("By test type", count(3), ["Positive", "Negative", "Edge"])
    block("By priority", count(5), ["P0", "P1", "P2", "P3"])
    block("By category", count(4))
    ws.cell(r, 1, "Module")
    for k2, t in enumerate(["Pass rate %", "Passed", "Failed", "Not run"], 2):
        ws.cell(r, k2, t)
    for k2 in range(1, 6):
        ws.cell(r, k2).font, ws.cell(r, k2).fill, ws.cell(r, k2).border = Font(name="Calibri", bold=True, color="FFFFFF"), head, box
    r += 1
    for m in q["modules"]:
        for k2, v in enumerate([m["name"], m["rate"], m["passed"], m["failed"], m["not_run"]], 1):
            ws.cell(r, k2, v).border = box
        r += 1
    r += 1
    ws.cell(r, 1, "How to read: the Test Cases sheet holds one row per test case. Status shows the latest result (automated or manual). Defect ID lists the open bugs found by that case.").font = Font(name="Calibri", italic=True, color="6B7280")
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=6)
    ws.cell(r, 1).alignment = Alignment(wrap_text=True, vertical="top")
    ws.row_dimensions[r].height = 32

    tc = wb.create_sheet("Test Cases")
    sheet(tc, CASE_HEAD, table, CASE_WIDTH, 11, freeze="C2")
    for row in tc.iter_rows(min_row=2):
        row[5].alignment = Alignment(horizontal="center", vertical="top")
        row[3].alignment = Alignment(horizontal="center", vertical="top")
        row[0].font = Font(name="Calibri", size=10, bold=True)
    last = max(tc.max_row, 2)
    dv = DataValidation(type="list", formula1='"Passed,Failed,Test problem,Blocked,Waiting,Unverified,Skipped,Not run,Not applicable"', allow_blank=True)
    tc.add_data_validation(dv)
    dv.add(f"L2:L{last}")
    for word, colour in (("Passed", "BBF7D0"), ("Failed", "FECACA"), ("Blocked", "CBD5E1"), ("Not run", "F1F5F9")):
        tc.conditional_formatting.add(f"L2:L{last}", CellIsRule(operator="equal", formula=[f'"{word}"'], fill=PatternFill("solid", bgColor=colour, fgColor=colour)))
    for word, colour in (("P0", "FECACA"), ("P1", "FED7AA"), ("P2", "FEF3C7"), ("P3", "E2E8F0")):
        tc.conditional_formatting.add(f"F2:F{last}", CellIsRule(operator="equal", formula=[f'"{word}"'], fill=PatternFill("solid", bgColor=colour, fgColor=colour)))
    sheet(wb.create_sheet("Bugs"), ["Bug ID", "Title", "In simple words", "Module", "Severity", "Status", "Steps to reproduce", "Expected", "Actual", "Suspected cause", "Owner", "Affected tests"],
          [[b["id"], b["title"], b["simple"], b["module"], b["severity"], b["status"], "\n".join(f"{i + 1}. {x}" for i, x in enumerate(b["steps"])), b["expected"], b["actual"], b["suspected_cause"], b["owner"], ", ".join(b["affected"])] for b in bugs_view(cid)],
          [10, 50, 60, 18, 10, 9, 60, 36, 36, 40, 14, 22])
    md = manual_mod.load(API.cdir(cid))
    sheet(wb.create_sheet("Manual results"), ["Test Case ID", "When", "Result", "By", "Comment", "Bug"],
          [[cid_, time.strftime("%Y-%m-%d %H:%M", time.localtime(x["at"])), x["status"], x["by"], x["comment"], x.get("bug", "")] for cid_, rs in md["results"].items() for x in rs], [14, 18, 10, 16, 70, 10], 2)
    runs = _runs_old_to_new(cid)
    sheet(wb.create_sheet("Latest run"), ["Test", "Result", "What happened"], [[x["title"], x["status"], x.get("summary", "")] for x in (runs[-1].get("results", []) if runs else [])], [60, 12, 90], 1)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def bugs_csv(cid):
    import csv
    import io
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["Bug ID", "Title", "In simple words", "Module", "Feature", "Severity", "Priority", "Status", "Steps to reproduce", "Expected result", "Actual result", "Suspected cause", "Owner",
                "Affected test cases", "Technical details", "Console errors", "Network errors", "Screenshot"])
    for b in bugs_view(cid):
        ev = b.get("evidence", {})
        w.writerow([b["id"], b["title"], b["simple"], b["module"], b["feature"], b["severity"], b["priority"], b["status"], "\n".join(f"{i + 1}. {x}" for i, x in enumerate(b["steps"])), b["expected"], b["actual"],
                    b["suspected_cause"], b["owner"], ", ".join(b["affected"]), b["technical"], " | ".join(ev.get("console", [])),
                    " | ".join(f"{n.get('method', '')} {n.get('path', '')} {n.get('status', '')}" for n in ev.get("network", [])), b.get("screenshot", "")])
    return "\ufeff" + out.getvalue()
