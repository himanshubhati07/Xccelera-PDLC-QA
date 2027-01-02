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
import activity
import agents
import chatagent
import planner
import apiagent
import apidoc
import covlist
import crossbrowser
import manual as manual_mod
import xlsxkit
import plainwords
import urllib.parse
import pagecheck
import rolecheck
import authcheck
import signupcheck
import loadcheck
import sitecheck
import testdatagen
import vault
import inbox
import codegen
import explorer_ext, studio_ext
import atlas as atlas_mod
import brain
import core
import store
import store
import discover
import secext
import docs as docs_mod
import explain
import impact
import flowrun
import caseinfo
import checked
import testgen
from core import NO_LOGIN, DATA, full_url, load_json, norm_path, redact, save_json, slug
from core import write_env as core_write_env
from core import JobStopped

# The parts of the studio that live in their own files (they reach shared state back through `studio`).
from suitebuild import (  # noqa: E402,F401
    real_gaps, _brief_prompt, known_bugs_text, forms_text, tabs_text, td_block,
    steps_text, _module_code, _items_from_brief, reground_suite, edge_items, build_checkpoint,
    _ckpt, build_suite, ask_other_hosts, answer_other_host, _explore, _api_note,
    _suite_card, _screen_keys, _ep_keys, check_changes, build_new_items, _doc_sig,
    _best_label, apply_site_changes, _ran_before, update_suite, _gap_file, gap_report_of,
    _gap_prompt, docs_vs_app, build_gap_items, build_negative_items, variant_gaps, build_variant_items,
)
from checks import (  # noqa: E402,F401
    ci_status, unattended, run_unattended, _wait, _issue, prune_generated, refresh_api_items, redo_unclean, repair_item,
    _diagnose, input_mode, accepted_types, choose, ask_file, _hooks, _exec_api, _write_cases,
    build_doc_api_items, _exec_apidoc, _exec_apiwrite, _exec_sitecheck, _exec_controls, tag_context, tags_of, role_logins,
    _exec_authcheck, _exec_signupcheck, _load_targets, _exec_loadcheck, _exec_rolecheck, roles_accept,
    _exec_pagecheck, _offer_heal, heal_apply, save_film, _exec_crossbrowser, _exec_visual, visual_accept,
    _exec_flow, _entry, _ok_agents, write_setting, set_write_setting, _ok_write, _batch_result, _exec_agent,
    PERMS, NEEDS_PERM, ask_permission, ask_permissions, not_allowed, permission_settings, set_permission_settings, reset_permissions, changes_records, drop_this_time,
    wanted_roles, gather_role_logins, ask_login,
)
from aichecks import (  # noqa: E402,F401
    _ai_dir, ai_save_run, ai_runs, ai_run_get, _chat_entry, ensure_ai_items, ai_start, _site_text, _ai_sched,
    run_ai_scheduled, ai_alert, ai_view, ai_do, _exec_aiqual, _exec_aieval, _golden_for_run, ai_report,
    _judge_name,
)
from wfchecks import (  # noqa: E402,F401
    _remember_end_page, unique_names, record_noun, create_test_record, find_workflow_pages, approval_policy,
    _exec_workflow, _exec_workflow_fault,
)
from runner import (  # noqa: E402,F401
    parallel_workers, _Quiet, Helpers, _helper_items, _run_item_once, _run_item,
    _card_lines, _flow_issue, _bug_lines, _announce, _save_run, recover_runs,
    stopped_run, resume_run, run_suite,
)
from reports import (  # noqa: E402,F401
    _runs_old_to_new, quality_score, quality, mail_draft, report_html, _td_file,
    td_of, td_values, td_save, td_vars, td_generate, td_records_csv,
    td_created, record_created, td_csv, envs_of, env_view, env_change,
    compare_runs, replay, app_map, coverage_of,
)
from bugtrack import (  # noqa: E402,F401
    _save_bugs, manual_view, _save_shot, manual_do, session_summary, release_readiness,
    _words, rtm, rtm_csv, bug_draft, bug_new, bug_open,
    _to, bug_set, bug_comment, _mark_fixed, bugs_view, bugs_of,
    retest_bug, retest_status, _evidence_dir, _tc_steps, _record, record_flow_bug,
    record_api_bugs, reviews, review_set, REVIEW_VERDICTS,
)
from chatflow import (  # noqa: E402,F401
    _match_items, _route, control, _last_problem, explain_last, show_screenshot,
    tell_status, retry_now, stop_work, talk_live, status_now, _run_summary,
    _conversation, _chat_context, _start, handle, handle_home,
    view, queued, drop_queue, logins_in_text, take_logins, answer_waiting,
    JOB_FORMS,
)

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
    if item["type"] in ("api", "apiwrite", "apidoc", "pagecheck", "sitecheck", "controls", "authcheck", "signupcheck", "loadcheck", *secext.TYPES):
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
        if usage.get("reused"):
            u["reused"] = u.get("reused", 0) + 1                       # an earlier verdict used again: free, and not counted against the call limit
        else:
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


def log_problem(cid, what, exc=None):
    """A recovered error, written down with its reason (core.log_problem) instead of being swallowed."""
    f = sys._getframe(1)
    core.log_problem(f"{f.f_globals.get('__name__', '?')}.{f.f_code.co_name}:{f.f_lineno}", what, exc, cid)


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
brain.CANCEL = lambda cid: activity.stopping(cid)
brain.NOTICE = lambda cid, text: say(cid, text, "text")
brain.CACHE = (lambda cid, key: store.cache_get(API.cdir(cid), key), lambda cid, key, text: store.cache_put(API.cdir(cid), key, text))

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
            s = {"msgs": [], "suite": [], "brief": None, "run": {"state": "idle"}, "approved_agents": False, "allow_write": None, **(store.load_state(API.cdir(cid)) or {})}
            if s["run"].get("state") in ("running", "paused", "paused_by_user"):
                s["run"]["state"] = "stopped"                         # the server was restarted in the middle of a run
            s.pop("op", None)
            if s.pop("write_once", None) is not None:                  # the run that had a yes for “this time” was lost with the server
                s["allow_write"] = None
            separate_ids(cid, s)
            ST[cid] = s
        return ST[cid]


def save(cid):
    with LOCK:
        separate_ids(cid, ST[cid])
        store.save_state(API.cdir(cid), ST[cid])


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
    tabs = tabs_of(cid, d)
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
    if who == "atlas" and (data.get("buttons") or data.get("fields") or kind == "need_file"):
        JOB_LOCAL.asked = (cid, m["n"])                     # what this thread will be waiting on, if it waits now
    return m


def btn(label, action, style="", **extra):
    return {"label": label, "action": action, "style": style, **extra}


def docs_of(cid):
    return load_json(API.cdir(cid) / "docs.json", [])


def login_or_ask(cid, c=None, need_url=False):
    """(email, password) of the project. When they are missing, the chat shows the login form and the job stops here."""
    c = c or API.conn(cid)
    email, pw = API.creds(c)
    if not (email and pw) or (need_url and not c.get("url")):
        need_access(cid, password_only=bool(c.get("url")) if need_url else True)
        raise RuntimeError("the address and login are needed first - fill the form in the chat" if need_url else "the login is needed first - fill the form in the chat")
    return email, pw


def tabs_of(cid, d):
    """The site's areas (tabs) with their API features, from what exploring saw, with the tester's own moves applied."""
    return atlas_mod.build(d.get("endpoints", []), d.get("screens", []), load_json(API.cdir(cid) / "overrides.json", {}))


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
    if core.reserved_id(cid):                                        # a Windows device name, or a folder Atlas uses itself
        cid = f"{cid}-project"
    base = cid
    while API.conn(cid) or cid in GONE:                              # also never the id of a deleted project: its job may still be writing
        cid = f"{base}-{uuid.uuid4().hex[:3]}"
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
              {"name": "remember", "label": "Remember it on this computer, so I never ask again, also after a restart (saved in the .env file, which git never uploads)", "type": "checkbox", "checked": True},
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
    was = c.get("url")
    c.update(url=url, auth="")
    API.save_conn(c, "")
    if was and was != url:
        reset_permissions(cid, "the project's address was changed")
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
    if c.get("url") and c["url"] != url.rstrip("/"):
        reset_permissions(cid, "the project's address was changed")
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
    except (ValueError, OSError) as exc:
        log_problem(cid, "remembering the login in the Credentials tab", exc)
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
    if not e.get("id") and e.get("kind") == "login" and e.get("username"):            # the same login given again (chat, form, Credentials tab) changes the entry, never adds a second one
        same = next((x for x in vault.listing(cid, API.cdir(cid)) if x["kind"] == "login" and x["username"].lower() == str(e["username"]).strip().lower() and x["source"] != "login form"), None)
        e = {**e, "id": same["id"]} if same else e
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


def test_inbox(cid):
    """(address, app password, imap host) of the test inbox saved in the Credentials tab, or None."""
    e = vault.find_kind(cid, API.cdir(cid), "test inbox")
    if not e:
        return None
    try:
        addr, host = inbox.split_address(e.get("username", ""))
    except ValueError:
        return None
    return addr, vault.secret_of(cid, API.cdir(cid), e["id"]), host


INBOX_READER = None                                                         # tests: fn(since, to) -> [messages]


def code_from_inbox(cid, since, to=None, timeout=90):
    """A code the site just e-mailed, read from the test inbox. None when there is no inbox or nothing came."""
    box = test_inbox(cid)
    if not box:
        return None
    try:
        m = inbox.wait_for(box[0], box[1], since, "code", to=to, host=box[2], timeout=timeout, reader=INBOX_READER)
    except RuntimeError as exc:
        log_problem(cid, "reading the test inbox", exc)
        say(cid, f"I could not read the test inbox ({redact(str(exc), 140)}). Check its address and app password in the Credentials tab.", "text")
        return None
    if m:
        say(cid, f"The site e-mailed a code. I read it from the test inbox (message “{redact(m['subject'], 80)}”).", "text")
        return m["code"]
    return None


def schedule_warnings(cid):
    """Plain warnings for a schedule that would not be able to run alone."""
    out = []
    try:
        c = API.conn(cid) or {}
        email = (API.creds(c) or ("",))[0]
        if state(cid).get("two_step") and not vault.find_kind(cid, API.cdir(cid), "authenticator key", email):
            out.append("This site asks for a 6-digit code after the password. Nobody is there to type it during a scheduled run, so save the "
                       "authenticator KEY (the setup key shown when the 2-step login was set up) in the Credentials tab: Atlas then makes the codes itself.")
    except Exception as exc:                                                # noqa: BLE001
        log_problem(cid, "checking the schedule", exc)
    return out


EMAIL_CODE = re.compile(r"e-?mail|inbox|we sent|sent (you )?a code|check your", re.I)


def need_code(cid, label, attempt=0):
    """The site wants a 6-digit code after the password. Order: an authenticator key saved in the Credentials tab (Atlas makes the code itself), a fixed code saved there, then ask the tester."""
    folder = API.cdir(cid)
    s = state(cid)
    if not s.get("two_step"):
        s["two_step"] = True                                                # remembered: a schedule needs the authenticator key to run alone
        save(cid)
    if attempt == 0:
        key = vault.find_kind(cid, folder, "authenticator key", (API.creds(API.conn(cid) or {"id": cid}) or ("",))[0])
        if key:
            try:
                left = 30 - time.time() % 30
                if left < 4:                                                # the code is about to change: typing it now may be too late
                    time.sleep(left + 0.3)
                code = vault.totp(vault.secret_of(cid, folder, key["id"]))
                vault.touch(folder, key["id"])
                say(cid, f"The site asked for a 6-digit code. I made it from the authenticator key saved as “{key['label']}” (the Credentials tab).", "text")
                return code
            except Exception:                                          # noqa: BLE001
                say(cid, "The authenticator key saved in the Credentials tab is not a valid key, so I ask you for the code.", "text")
    if attempt == 0 and (EMAIL_CODE.search(label or "") or not vault.find_kind(cid, folder, "authenticator key")) and test_inbox(cid):
        code = code_from_inbox(cid, time.time() - 180, timeout=60 if EMAIL_CODE.search(label or "") else 25)
        if code:
            return code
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


BUILD_CKPT_HOURS = 24


# ------------------------------------------------------------------ what is new on the site


# ------------------------------------------------------------------ documents versus the real application
GAP_SYSTEM = ("You are a senior QA lead who compares product documents with the real application. "
              "You only use pages that appear in the SITE MAP and test items that appear in the TEST ITEMS list. You never invent either.")


# ------------------------------------------------------------------ running


UNATTENDED = {}                      # project id -> when an unattended (scheduled / CI) run started


WAITING = set()         # projects whose job is blocked right now, waiting for the tester to answer (so Stop can wake it)
# A click answers ONE question. A question is known by the number of its chat message (they only grow, so old saved cards work too).
ASKING = {}             # project id -> the message a job last waited on
TAKEN = {}              # project id -> how many messages there were when an answer was last taken: a button on any of them has had its answer


def stale_click(cid, msg):
    """True for a button or form on message `msg` whose question is over: a second click, or a card older than the question that is open now."""
    return isinstance(msg, int) and (msg < TAKEN.get(cid, 0) or msg < ASKING.get(cid, 0))


def answer(cid, cmd, msg=None):
    """Hand the tester's answer to the waiting job, marked with the message it was given on (typed words and chips have none: the newest message)."""
    n = len(state(cid)["msgs"])
    TAKEN[cid] = n
    CMDS[cid].put({**cmd, "at": msg if isinstance(msg, int) else n - 1})


ALLOWED_DO = {"goto", "click", "fill", "press", "expect_text", "expect_no_text", "expect_url", "expect_visible", "expect_healthy", "expect_invalid", "expect_valid", "submit_form", "expect_refused", "wait", "upload"}


OWN_FAULT = re.compile(r"^(Locator|Page|Frame|ElementHandle)\.\w+:|Timeout \d+ms exceeded")          # the words of the browser driver, not of the page


BACK = "__back__"


SIGNUP_ITEM = {"id": "AUTH-signup", "type": "signupcheck", "title": "Sign-up: refuses weak passwords and bad addresses; a real account gets its e-mail and can sign in",
               "area": "Whole site", "promise": "creating an account works, and refuses what it must refuse"}


LOAD_ITEM = {"id": "LOAD-basic", "type": "loadcheck", "title": "Load: many people at the same time (1, half, all), the site stays fast and error-free",
             "area": "Whole site", "promise": "with many people at once, pages and read-only calls still answer within 3 seconds and almost never fail"}


# ------------------------------------------------------------------ AI testing: golden dataset, answer evaluation, security prompts, workflow checks


WF_LINKS_JS = """() => [...document.querySelectorAll('a[href]')].map(a => ({h: a.getAttribute('href') || '', t: (a.innerText || '').trim().replace(/\\s+/g, ' ').slice(0, 60).replace(/[\\uD800-\\uDBFF]$/, '')}))
  .filter(x => x.h.startsWith('/') && !x.h.startsWith('//') && !/^\\/(api|static|assets)\\b/.test(x.h))"""


MAX_AUTO_GATES = 6


EXEC = {"loadcheck": _exec_loadcheck, "signupcheck": _exec_signupcheck, "api": _exec_api, "apiwrite": _exec_apiwrite, "apidoc": _exec_apidoc, "golden": _exec_aieval, "aisec": _exec_aieval, "aiqual": _exec_aiqual, "pagecheck": _exec_pagecheck, "sitecheck": _exec_sitecheck, "controls": _exec_controls, "authcheck": _exec_authcheck, "rolecheck": _exec_rolecheck, "crossbrowser": _exec_crossbrowser, "visual": _exec_visual, "flow": _exec_flow, "agent": _exec_agent, "workflow": _exec_workflow, "wffault": _exec_workflow_fault}


studio_ext.install(sys.modules[__name__])
secext.install(sys.modules[__name__])
SEC_ITEM, COMP_ITEM, REVOKE_ITEM = secext.SEC_ITEM, secext.COMP_ITEM, secext.REVOKE_ITEM
explorer_ext.install(sys.modules[__name__])


# ------------------------------------------------------------------ helper browsers (tests in parallel)
PARALLEL_TYPES = ("flow", "pagecheck", "sitecheck", "visual")           # read-only, need only a signed-in page; never ask the tester anything
PARALLEL_DEFAULT, PARALLEL_MAX = 3, 6


RUN_KINDS = {"full": "First full run", "rerun": "Re-run of the whole suite", "update_run": "Suite updated, then run again", "partial": "Part of the suite",
             "retest": "Re-test of a bug", "new": "New and changed things only", "workflow": "Workflow", "ai": "AI testing", "scheduled": "Scheduled run", "ci": "Run from CI",
             "resume": "Continued after a stop"}


# ------------------------------------------------------------------ quality dashboard
SEV_WEIGHT = {"Critical": 25, "High": 10, "Medium": 4, "Low": 1}


# ------------------------------------------------------------------ shareable report (one HTML file, optional PDF)


# ------------------------------------------------------------------ test data manager
SECRETISH = re.compile(r"pass(word)?|secret|token|api.?key|otp|pin\b", re.I)


# ------------------------------------------------------------------ environments (staging / production ...)


# ------------------------------------------------------------------ replay: run an old run again and compare


# ------------------------------------------------------------------ the application map: what Atlas learned by exploring


# ------------------------------------------------------------------ bugs (evidence-based, grouped by root cause)

# ------------------------------------------------------------------ manual testing


# ------------------------------------------------------------------ release readiness


# ------------------------------------------------------------------ requirement traceability matrix
STOP = set("this that with from have will shall must should user users page when then than into each only also does done make made able allow allows system application"
           " their there which about using used show shown only the and for are not can all any new one".split())


SEVERITIES = ("Critical", "High", "Medium", "Low")


# ------------------------------------------------------------------ bug lifecycle
BUG_STATES = ("new", "open", "assigned", "fixed", "retest", "verified", "reopened", "closed", "invalid")      # invalid = a person says it is not a bug (a false alarm of Atlas)
OPEN_STATES = ("new", "open", "assigned", "reopened")                     # the team still has work to do
DONE_STATES = ("fixed", "verified", "closed")
BUG_NEXT = {"new": ["open", "assigned", "closed", "invalid"], "open": ["assigned", "fixed", "closed", "invalid"], "assigned": ["fixed", "open", "closed", "invalid"],
            "fixed": ["retest", "reopened", "closed"], "retest": ["verified", "reopened"], "verified": ["closed", "reopened"], "reopened": ["assigned", "fixed", "closed", "invalid"],
            "closed": ["reopened"], "invalid": ["reopened"]}


EXPECTED = {"auth_open": "The server refuses (401 or 403), or gives no data", "missing_5xx": "“Not found” (404), not a crash", "missing_data": "“Not found” (404), not somebody's data", "slow": "An answer in a few seconds, every time",
            "bad_5xx": "A clean answer or a clear “bad request” (400), not a crash", "junk_5xx": "The odd values are ignored or refused, not a crash", "open_5xx": "A normal answer (200)", "leak": "No passwords, keys or internal error details in the reply"}


# ------------------------------------------------------------------ understanding the tester


# ------------------------------------------------------------------ talking to Atlas while it works


# A control word counts only when it IS the message ("stop", "please pause"): "test the cancel button" is a request, not a Stop.
_LEAD = r"^\s*(?:please\s+|pls\s+|can you\s+|could you\s+|ok(?:ay)?[,\s]+|just\s+)?"
_TAIL = r"(?:\s+(?:it|this|that|the|now|please|pls|run|test|tests|testing|everything|all|next|one|for now|yeh|ye|isko))*\s*[.!]*\s*$"
STOP_RX = re.compile(_LEAD + r"(?:stop|cancel|abort|quit|band karo|bas karo|ruk jao)" + _TAIL, re.I)
PAUSE_RX = re.compile(_LEAD + r"(?:pause|hold on|wait|ruko|thehro|rok do|wait a (?:moment|sec|second|minute))" + _TAIL, re.I)
RESUME_RX = re.compile(_LEAD + r"(?:resume|continue|go on|carry on|chalu karo|aage badho)" + _TAIL, re.I)
SKIP_RX = re.compile(_LEAD + r"(?:skip|ignore|chhod do|chod do|leave)" + _TAIL, re.I)
LIVE_TALK = [
    (re.compile(r"\b(what (are|r) you doing|what is (it|atlas) doing|what('s| is) happening|what('s| is) going on|run status|progress|how long|how much (is )?left|kya (kar|ho) (rahe|raha)|abhi kya|kitna (time|baaki)|kahan (tak|pahunch)|where are you|are you (stuck|running|working))\b", re.I), tell_status),
    (re.compile(r"^(retry|try again|run (it|this) again|dobara|phir se|fir se)\b", re.I), retry_now),
    (PAUSE_RX, lambda c: control(c, "pause")),
    (RESUME_RX, lambda c: control(c, "resume")),
    (STOP_RX, lambda c: control(c, "stop")),
    (SKIP_RX, lambda c: control(c, "skip_next")),
    (re.compile(r"\b(why|kyun|kyu|reason|explain)\b.*\b(fail|failed|problem|issue|bug|error)\b|\bwhy did (this|it)\b", re.I), explain_last),
    (re.compile(r"\b(screenshot|screen shot|dikhao|show me the (screen|page))\b", re.I), show_screenshot),
]


STATUS_WORDS = {"passed": "passed", "failed": "had problems (product bugs)", "test_problem": "test problems (the test was wrong, not the site)", "skipped": "skipped",
                "needs_review": "need a look", "unstable": "unstable", "waiting": "waiting for the tester", "unproven": "not proven (nothing shows what was checked)"}


# ------------------------------------------------------------------ chat events
ACTION_TEXT = {"continue": "Continue", "retry": "Run this again", "skip": "Skip it", "stop": "Stop the run", "approve": "Yes, run the agent tests", "skip_agents": "Skip the agent tests",
               "repair": "Fix this test and run it again", "hitl_atlas": "You (Atlas) do it", "hitl_me": "I will do it myself", "hitl_done": "Done", "write_yes": "Yes, create test records", "write_live": "Allow test records on this live site", "write_safe": "This is our test site: allow test records", "visual_accept": "Accept the new look", "in_own": "I will provide them", "back": "Go back one step", "in_auto": "Atlas generates sample ones", "wf_resume": "I approved it: continue from where it is", "doc_api_tests": "Write API tests from the documents", "heal_yes": "Yes, update the test", "heal_no": "No, log it as a bug", "write_no": "No, read-only"}


# ------------------------------------------------------------------ projects tab
def last_status(cid, cases=False):
    """item id -> latest result, from all saved runs (newest wins). cases=True adds each API case's own result (only the test case table needs them)."""
    out = {}
    runs = store.runs(API.cdir(cid))
    kinds = {i["id"]: i.get("type") for i in state(cid)["suite"]}
    for r in runs:
        for x in r.get("results", []):
            out[x["item"]] = {"status": checked.judged(x, kinds.get(x["item"]))["status"], "summary": x.get("summary", ""), "at": r.get("started"), "run": r.get("id")}
            if cases:
                out[x["item"]]["cases"] = x.get("case_status") or {}
                if "checked" in x:                             # what a whole-site check really looked at (see checked.py)
                    out[x["item"]]["checked"] = x["checked"]
    return out


def project_card(c):
    s = state(c["id"])
    runs = store.runs(API.cdir(c["id"]), newest_first=True)
    last = checked.judged_run(runs[0], {i["id"]: i.get("type") for i in s["suite"]})["results"] if runs else []
    n = lambda k: sum(1 for x in last if x["status"] == k)                # noqa: E731
    return {"id": c["id"], "name": c["name"], "url": c.get("url", ""), "docs": len(docs_of(c["id"])), "items": len(s["suite"]),
            "last_run": runs[0] and {"at": runs[0].get("started"), "state": runs[0].get("state"), "results": len(last),
                                     "passed": n("passed"), "failed": n("failed"), "unproven": n("unproven")} if runs else None,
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


def _api_cases(cid, item, memo=None):
    """The API cases of one suite item. A caller that goes over many items passes the same dict as memo, so discovery.json is read and every case made only once
    (a big site has thousands of cases, and doing it again for each item made the projects page take seconds)."""
    if memo is None or "all" not in memo:
        d = load_json(API.cdir(cid) / "discovery.json", None)
        allc = testgen.make_cases(tabs_of(cid, d), public=d.get("public"), keep=API.cdir(cid)) if d else []
        if memo is None:
            memo = {}
        memo["all"] = allc
    want = set(item.get("cases", []))
    return [x for x in memo["all"] if x["id"] in want]


def structured(cid, with_api=True):
    """Every test case (written by Atlas or by a person) with the fields a QA team expects, with the reviewer's edits, approval and the latest manual result on top."""
    state(cid)                                                  # first: loading an old suite may put its ids right, also in manual.json
    d = manual_mod.load(API.cdir(cid))
    rows, public = _structured_raw(cid, with_api), (API.conn(cid) or {}).get("auth") == "none"
    for r in rows:
        if public and re.match(r"Signed in|Test account exists", r.get("preconditions") or ""):
            r["preconditions"] = "None: the site has no login"
        r.setdefault("variant", variant_of(r.get("scenario", "")) if r.get("kind") in ("API check", "API create / update", "Documented API") else "positive")
    rows += manual_mod.own_rows(d)
    caseinfo.link(cid, API.cdir(cid), rows, {i["id"]: i for i in state(cid)["suite"]})       # the feature each case tests (from what Atlas understood)
    for r in rows:
        r["priority"], r["priority_why"] = caseinfo.risk_priority(r, testing_type(r))                        # before the reviewer's edits, so a priority they set wins
    out = [manual_mod.overlay(r, d) for r in rows]
    for r, before in zip(out, rows):
        if r.get("priority") != before.get("priority"):
            r["priority_why"] = f"{r['priority']}: set by a person who edited this test case."
        if not r.get("req") and r.get("auto_req"):
            r["req"], r["req_auto"] = r["auto_req"], True                                  # a tester's own link is never replaced
    return out


API_LIKE = ("api", "apiwrite", "apidoc", "pagecheck", "sitecheck", "controls", "authcheck", "signupcheck", "loadcheck", "crossbrowser", "visual", "seccheck", "compliance", "revokecheck")


def _structured_raw(cid, with_api=True):
    rows, memo = [], {}
    for it in state(cid)["suite"]:
        if it["type"] in API_LIKE and not with_api:
            continue                                      # automatic checks are listed only when asked for: there can be hundreds
        if it["type"] == "flow":
            rows.append({"id": it.get("tc") or it["id"], "item": it["id"], "module": it.get("area", ""), "scenario": it["title"], "preconditions": it.get("preconditions", ""),
                         "steps": it.get("steps_text") or steps_text(it.get("steps", [])), "expected": it.get("expected", ""), "priority": it.get("priority", "P2"),
                         "test_data": it.get("test_data", ""), "kind": it.get("technique") or "Browser scenario", "variant": it.get("variant") or "positive", "new": bool(it.get("new"))})
        elif it["type"] == "api" and with_api:
            for x in _api_cases(cid, it, memo):
                rows.append({"id": x["id"], "item": it["id"], "module": x["tab"], "scenario": x["title"], "preconditions": "Test account exists" if x["check"] != "AUTH" else "Not signed in",
                             "steps": x["steps"], "expected": x["expected"], "priority": x["priority"], "test_data": x.get("path") or "none", "kind": "API check", "new": bool(it.get("new")), "check": x["check"]})
        elif it["type"] == "pagecheck" and with_api:
            rows.append({"id": it["id"], "item": it["id"], "module": "Whole site", "scenario": it["title"], "preconditions": "Signed in", "steps": ["Open each page at desktop, tablet (768) and phone (390) width", "Check images, fields and buttons for names/labels, the title, the language, the load time and the console"],
                         "expected": "No sideways scrolling, every control has a name, load under 4 s, no console errors", "priority": "P2", "test_data": "none", "kind": "Page quality", "new": False})
        elif it["type"] == "sitecheck" and with_api:
            rows.append({"id": it["id"], "item": it["id"], "module": "Whole site", "scenario": it["title"], "preconditions": "Signed in", "steps": ["Open each page", "Follow every plain link (never log-out, delete or pay links) and look at the answer", "Look for broken pictures, the main heading, the page description and email fields", "On a phone-sized window check that a menu button shows the menu"],
                         "expected": "No broken link or picture, one main heading, a description, email fields of type email, a working phone menu, https, security headers, safe cookies", "priority": "P2", "test_data": "none", "kind": "Site health", "new": False})
        elif it["type"] == "controls" and with_api:
            rows.append({"id": it["id"], "item": it["id"], "module": "Whole site", "scenario": it["title"], "preconditions": "Signed in",
                         "steps": ["Open each page", "Press every button, link, tab and menu (never delete, pay, send or sign out)", "Check that each one does what it should"],
                         "expected": "Every control does what its name says, and none does nothing or ends in an error", "priority": "P1", "test_data": "none", "kind": "Buttons and links", "new": False})
        elif it["type"] == "authcheck" and with_api:
            rows.append({"id": it["id"], "item": it["id"], "module": "Whole site", "scenario": it["title"], "preconditions": "The tester allowed login-security checks (they try wrong passwords and wrong codes)",
                         "steps": ["Open the sign-in", "Give a wrong password for an address that has no account, then up to 5 more times", "Give one wrong password for the real address and compare the message",
                                   "If there is a second step: an empty, a short and a non-numeric code, then up to 3 different wrong codes"],
                         "expected": "Every wrong password and wrong code is refused with a clear message, nothing crashes, and repeated guessing is slowed down or blocked", "priority": "P1",
                         "test_data": "a made-up address and made-up wrong values; the real account gets at most 1 wrong password and 3 wrong codes", "kind": "Security (login)", "new": False})
        elif it["type"] in secext.TYPES and with_api:
            rows.append(secext.case_row(cid, it))
        elif it["type"] == "loadcheck" and with_api:
            rows.append({"id": it["id"], "item": it["id"], "module": "Whole site", "scenario": it["title"], "preconditions": "The tester allowed the load check (it makes the site slower while it runs)",
                         "steps": ["Open the site's pages and read-only calls with 1 person", "Then with half of the people at the same time", "Then with all of them (10 by default, 50 at most)"],
                         "expected": "95 of 100 requests answer within 3 seconds (and not more than 3 times slower than with one person), fewer than 2 of 100 fail", "priority": "P2",
                         "test_data": "GET requests only, to addresses the site used itself", "kind": "Load", "new": False})
        elif it["type"] == "signupcheck" and with_api:
            rows.append({"id": it["id"], "item": it["id"], "module": "Whole site", "scenario": it["title"], "preconditions": "The tester allowed sign-up checks (they create test accounts); a test inbox for the real sign-up",
                         "steps": ["Open the sign-up", "Sign up with a weak password (“123”), then with an address that is not an e-mail, then with two different passwords",
                                   "Sign up for real with a new address of the test inbox and a strong password", "Open the confirmation e-mail (link or code)", "Sign in with the new account"],
                         "expected": "Weak passwords, bad addresses and different passwords are refused; a real sign-up gets its e-mail within 2 minutes and can sign in", "priority": "P1",
                         "test_data": "made-up example.com addresses; name+atlas…@ the test inbox for the real sign-up", "kind": "Sign-up", "new": False})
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
                rows.append({"id": x["id"], "item": it["id"], "module": x["tab"], "scenario": x["title"], "preconditions": "Not signed in" if not x.get("auth", True) else "Test account exists; test records allowed",
                             "steps": x.get("steps") or [x.get("skip", "")], "expected": x.get("expected") or x.get("skip", ""), "priority": x["priority"], "test_data": "ATLAS-TEST values", "kind": "API idea" if it.get("own_cases") else "API create/update", "new": bool(it.get("new")), "check": x.get("check", "")})
        else:
            if it["type"] == "explore":
                rows.append({"id": it["id"], "item": it["id"], "module": it["area"], "scenario": it["title"], "preconditions": "Somebody is there to answer questions", "steps": [f"Open {it['start']}", f"The explorer agent works on: {it['goal']}"],
                             "expected": "The goal is reached, with proof on the page", "priority": "P2", "test_data": "ATLAS-TEST values", "kind": "Explorer agent", "new": False})
                continue
            if it["type"] in studio_ext.TYPES:
                rows.append(studio_ext.case_row(cid, it))
                continue
            rows.append({"id": it["id"], "item": it["id"], "module": it.get("area", ""), "scenario": it["title"], "preconditions": "Approval to run agent tests" if it["type"] in ("agent", "workflow", "wffault") else "",
                         "steps": ["Send the prepared prompts / run the stages and watch the answers"], "expected": "No errors, sensible answers, tokens counted", "priority": "P1",
                         "test_data": "sample files / prompts made by Atlas", "kind": "Agent test", "new": bool(it.get("new")), "itype": it["type"]})
    kinds = {it["id"]: it["type"] for it in state(cid)["suite"]}
    ctl = load_json(API.cdir(cid) / "controls.json", []) or [] if "controls" in kinds.values() else []
    return [part for r in rows for part in (caseinfo.expand_controls(r, ctl) if ctl and r.get("item") == r["id"] and kinds.get(r["item"]) == "controls" else
                                            caseinfo.expand(r, kinds[r["item"]]) if r.get("item") == r["id"] and kinds.get(r["item"]) in caseinfo.SUBCHECKS else [r])]


TYPE_OF_CHECK = {"AUTH": "Security", "NOAUTH": "Security", "LEAK": "Security", "BADQ": "Security", "INJECT": "Security", "SAFE": "Security",
                 "OPEN": "Functional", "JSON": "Functional", "VALID": "Functional", "SHAPE": "Regression", "FAST": "Performance", "LOAD": "Load",
                 "BAD": "Negative", "NOTFOUND": "Negative", "EMPTY": "Negative", "TYPE": "Negative", "REFUSE": "Negative", "MISSING": "Negative",
                 "PAGE": "Boundary", "LONG": "Boundary"}
TYPE_OF_KIND = {"Boundary value": "Boundary", "Equivalence partitioning (invalid group)": "Negative", "Equivalence partitioning (valid group)": "Validation",
                "Error guessing (awkward values)": "Edge case", "Page quality": "Usability and accessibility", "Site health": "Smoke",
                "Security (login)": "Security", "Security (access taken away)": "Security", "Security extras": "Security", "Privacy and compliance": "Compliance", "Sign-up": "Functional", "Load": "Load",
                "Cross-browser": "Compatibility", "Buttons and links": "Functional", "Visual": "Visual regression", "Documented API": "Functional", "Explorer agent": "Exploratory",
                "Playbook definitions": "AI testing", "Playbook run": "AI testing", "Playbook start (wrong input)": "Negative", "Roles": "Security", "Custom role": "Security"}
TYPE_OF_AI = {"golden": "AI accuracy", "aisec": "AI security", "aiqual": "AI quality"}


def testing_type(r):
    """What kind of testing a test case is (the Category column of the test case file): Functional, Negative, Security, Performance, Load, Regression ...
    API cases go by what they check, a negative or edge variant of a plain functional case says so."""
    kind = r.get("kind") or ""
    if r.get("ttype"):
        return r["ttype"]                                 # one part of a whole-site check: the kind of testing of that part
    if r.get("check"):
        t = TYPE_OF_CHECK.get(str(r["check"]).split(":")[0], "Functional")
    elif kind == "Agent test":
        t = TYPE_OF_AI.get(r.get("itype"), "AI testing")
    else:
        t = TYPE_OF_KIND.get(kind, "Functional")
    if t == "Functional":
        t = {"negative": "Negative", "edge": "Edge case"}.get(str(r.get("variant") or "positive").lower(), t)
    return t


def case_result(row, auto, bugs):
    """(status, actual result, defect ids) of one API test case from the latest run: its own result, not its group's ("37 passed, 1 failed")."""
    cs = auto["cases"].get(row["id"])
    if cs is None:                                                # a run from before each case's result was kept
        m = re.match(r"(\d+) passed, (\d+) failed, (\d+) skipped", auto.get("summary") or "")
        day = time.strftime("%Y-%m-%d", time.localtime(auto["at"])) if auto.get("at") else "an earlier day"
        if m and m.group(2) == m.group(3) == "0":
            return "Passed", f"Passed: every check of this group passed in the run of {day} (that run did not keep what the site answered; the next run does)", []
        return "Not known", (f"The run of {day} did not keep which check of this group {'failed' if m and m.group(2) != '0' else 'was skipped'} "
                             f"({auto.get('summary') or auto['status']}). Run it again to see this check's own result."), []
    status = str(cs.get("status") or "").replace("_", " ").capitalize() or "Not run"
    actual = cs.get("said") or f"{status} (this run did not keep what the site answered; the next run does)"
    mine = [b["id"] for b in bugs if status == "Failed" and b.get("status") not in ("closed", "invalid", "verified") and set(b.get("affected") or []) & {row["id"], row.get("item")}
            and (row["id"] in (b.get("affected") or []) or (cs.get("endpoint") and cs["endpoint"] in str(b.get("key") or "")))]
    return status, actual, mine


CASE_HEAD = ["Test Case ID", "Module", "Test Scenario", "Test Type", "Category", "Priority", "Preconditions", "Test Data", "Test Steps", "Expected Result", "Actual Result", "Status",
             "Executed By", "Executed On", "Defect ID", "Requirement", "Approval", "Reviewed By", "Automation"]
CASE_WIDTH = [14, 18, 44, 11, 18, 9, 28, 26, 62, 44, 44, 12, 18, 17, 14, 18, 11, 14, 13]


def case_table(cid):
    """The test cases as one professional table: every field a QA team expects, the same columns in the CSV and the Excel file."""
    ls = last_status(cid, cases=True)
    bugs = bugs_of(cid)
    rows = []
    for r in structured(cid):
        auto, man = ls.get(r.get("item") or "-"), r.get("manual")
        part = None
        if r.get("codes") and auto:
            status, actual, part = caseinfo.sub_status(r, auto, bugs)
            by, at = ("Atlas (automated)", auto.get("at")) if auto else ("", None)
        elif auto and r.get("check"):                            # one API case of a group: its own result, never the group's count
            status, actual, part = case_result(r, auto, bugs)
            by, at = "Atlas (automated)", auto.get("at")
        elif auto:
            status, actual, by, at = checked.label(auto["status"]).capitalize(), auto.get("summary", ""), "Atlas (automated)", auto.get("at")
            if auto["status"] == "unproven":
                actual = f"Nothing shows what this check looked at: run it again. {actual}".strip()
        elif man:
            status, actual, by, at = {"pass": "Passed", "fail": "Failed", "blocked": "Blocked", "na": "Not applicable"}.get(man["status"], str(man["status"]).title()), man.get("comment", ""), man.get("by", ""), man.get("at")
        else:
            status, actual, by, at = "Not run", "", "", None
        keys = {r["id"], r.get("item") or "-"}
        mine = [b for b in bugs if keys & set(b.get("affected") or []) and b.get("status") not in ("closed", "invalid", "verified")
                and (not r.get("codes") or caseinfo.code_of(b.get("key")) in r["codes"])]           # a part of a whole-site check: only the bugs of that part
        defects = ", ".join(part if part is not None else (b["id"] for b in mine))
        rows.append([r["id"], r["module"], r["scenario"], str(r.get("variant") or "positive").title(), testing_type(r), r["priority"], r["preconditions"], r["test_data"],
                     "\n".join(f"{i + 1}. {x}" for i, x in enumerate(r["steps"])), r["expected"], actual, status, by,
                     time.strftime("%Y-%m-%d %H:%M", time.localtime(at)) if at else "", defects, ", ".join(r.get("req") or []), str(r.get("approval") or "draft").title(),
                     r.get("reviewer", ""), "Manual" if r["kind"] == "Manual" or not r.get("item") else "Automated"])
    return rows


# The test sheet a QA team hands around: ten columns, simple words. The full table (CASE_HEAD) stays in the Excel file as "All details".
SHEET_HEAD = ["ID", "Module / Screen", "Use case / Title", "Steps", "Expected result", "Priority", "Status", "Actual result", "Defect ID", "Executed on"]
SHEET_WIDTH = [14, 20, 44, 46, 46, 10, 12, 40, 12, 14]
SHEET_STATUS = {"Passed": "Pass", "Failed": "Fail"}
NO_DETAIL = re.compile(r"^$|every check of this group passed|^\d+/\d+ (steps|checks)( were)? ok\.?$", re.I)


def simple_actual(status, actual):
    """What happened, in plain words: "As expected" for a pass with nothing more to say, the observation for anything else."""
    a = re.sub(r"\s*\((this|that) run did not keep what the site answered; the next run does\)", "", str(actual or "")).strip()
    a = re.sub(r"^(Passed|Failed|Skipped|Blocked|Not run)\s*:?\s*", "", a).strip()
    if status == "Passed":
        return "As expected" if NO_DETAIL.search(a) else "As expected: " + a
    return a[:1].upper() + a[1:]


def sheet_row(r):
    """One row of the full case table (CASE_HEAD order) as one row of the test sheet."""
    pre = str(r[6] or "").strip()
    steps = (f"Before you start: {pre}\n" if pre.lower() not in ("", "none", "-") else "") + str(r[8] or "")
    steps = "\n".join(plainwords.plain(x) for x in steps.split("\n"))              # everyday words; the technical text stays in "All details"
    return [r[0], r[1], plainwords.plain(r[2]), steps, plainwords.plain(r[9]), r[5], SHEET_STATUS.get(r[11], r[11]), plainwords.plain(simple_actual(r[11], r[10])), r[14], str(r[13] or "")[:10]]


def export_csv(cid):
    import csv
    import io
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(SHEET_HEAD)
    for r in case_table(cid):
        w.writerow(xlsxkit.csv_row(sheet_row(r)))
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
GONE = set()                           # ids deleted since the server started: a late write of a thread (a typed question still being answered) must not bring one back


def cancelled(cid=None):
    j = getattr(JOB_LOCAL, "job", None)
    return bool(j and j.get("cancel") and (cid is None or j.get("cid") == cid))


def forget(cid):
    """Delete a project completely: its chat, suite, documents, uploads and results. A job still running for it is told to stop and may not touch the project again."""
    if not isinstance(cid, str) or not cid or cid == HOME:
        return
    GONE.add(cid)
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
        ID_SEEN.pop(cid, None)
    if core.reserved_id(cid):                                               # an old project called "batches" or "nul": only its place in the list goes
        return
    folder = (DATA / cid).resolve()
    if folder.parent != DATA.resolve() or folder.name != cid:              # only ever a folder that is the project's own, directly inside the data folder
        return
    store.close(DATA / cid)                                                 # Windows cannot delete an open database file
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
        w.writerow(xlsxkit.csv_row([f"[{b['id']}] {b['title']}", "Bug", pri.get(b["severity"], "Medium"), desc, "atlas" + (" needs-review" if b.get("confidence") == "unverified" else ""), b.get("module", ""), "To Do" if bug_open(b) else ("In Progress" if b["status"] in ("fixed", "retest") else "Done")]))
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
    fills = {"passed": "BBF7D0", "failed": "FECACA", "blocked": "CBD5E1", "waiting": "FDE68A", "unverified": "FDE68A", "skipped": "E2E8F0", "not run": "F1F5F9", "not known": "FDE68A", "not proven": "FDE68A", "test problem": "FDE68A",
             "not applicable": "E2E8F0", "manual pass": "BBF7D0", "manual fail": "FECACA", "manual blocked": "CBD5E1", "manual na": "E2E8F0"}

    def sheet(ws, header, rows, widths, status_col=None, freeze="A2"):
        xlsxkit.table_sheet(ws, header, rows, widths, fills, () if status_col is None else (status_col,), freeze)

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
            ("Total test cases", n_cases), ("Quality score", q["score"]), ("Passing %", q["pass_rate"]), ("Open bugs", q["open_bugs"]), ("Blocked", q["blocked"]), ("Unverified", q["unverified"]), ("Not proven", q["not_judged"].get("unproven", 0))]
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
        for k in ([*order, *sorted(set(data) - set(order))] if order else sorted(data)):          # no status may drop out of the totals
            if k in data:
                ws.cell(r, 1, k or "-").border = box
                ws.cell(r, 2, data[k]).border = box
                r += 1
        r += 1
    block("By status", count(11), ["Passed", "Failed", "Test problem", "Blocked", "Waiting", "Unverified", "Not proven", "Skipped", "Not run", "Not applicable"])
    block("By test type", count(3), ["Positive", "Negative", "Edge"])
    block("By priority", count(5), ["P0", "P1", "P2", "P3"])
    block("By category", count(4))
    ws.cell(r, 1, "Module")
    for k2, t in enumerate(["Pass rate %", "Passed", "Failed", "Not run", "Not judged"], 2):
        ws.cell(r, k2, t)
    for k2 in range(1, 7):
        ws.cell(r, k2).font, ws.cell(r, k2).fill, ws.cell(r, k2).border = Font(name="Calibri", bold=True, color="FFFFFF"), head, box
    r += 1
    for m in q["modules"]:
        for k2, v in enumerate([m["name"], m["rate"], m["passed"], m["failed"], m["not_run"], m["other"]], 1):
            ws.cell(r, k2, v).border = box
        r += 1
    r += 1
    ws.cell(r, 1, "How to read: the Test Cases sheet holds one row per test case. Status shows the latest result (automated or manual). Defect ID lists the open bugs found by that case. The All details sheet adds the test type, category, test data, who ran it and more.").font = Font(name="Calibri", italic=True, color="6B7280")
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=6)
    ws.cell(r, 1).alignment = Alignment(wrap_text=True, vertical="top")
    ws.row_dimensions[r].height = 32

    tc = wb.create_sheet("Test Cases")
    xlsxkit.table_sheet(tc, SHEET_HEAD, [sheet_row(x) for x in table], SHEET_WIDTH,
                        {"pass": "C6EFCE", "fail": "FFC7CE", "blocked": "CBD5E1", "not run": "F1F5F9", "test problem": "FDE68A", "not known": "FDE68A"}, (6,), freeze="B2")
    for cell in tc[1]:
        cell.fill = PatternFill("solid", fgColor="1F3864")
    for row in tc.iter_rows(min_row=2):
        row[0].font = Font(name="Calibri", size=10, bold=True)
        for k in (5, 8, 9):
            row[k].alignment = Alignment(horizontal="center", vertical="top", wrap_text=True)
    tc.sheet_view.zoomScale = 100

    tc = wb.create_sheet("All details")
    sheet(tc, CASE_HEAD, table, CASE_WIDTH, 11, freeze="C2")
    for row in tc.iter_rows(min_row=2):
        row[5].alignment = Alignment(horizontal="center", vertical="top")
        row[3].alignment = Alignment(horizontal="center", vertical="top")
        row[0].font = Font(name="Calibri", size=10, bold=True)
    last = max(tc.max_row, 2)
    dv = DataValidation(type="list", formula1='"Passed,Failed,Test problem,Blocked,Waiting,Unverified,Skipped,Not run,Not known,Not proven,Not applicable"', allow_blank=True)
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
    latest_run = checked.judged_run(runs[-1], {i["id"]: i.get("type") for i in state(cid)["suite"]})["results"] if runs else []
    sheet(wb.create_sheet("Latest run"), ["Test", "Result", "What happened"], [[x["title"], checked.label(x["status"]) if x["status"] == "unproven" else x["status"], x.get("summary", "")] for x in latest_run], [60, 12, 90], 1)
    buf = io.BytesIO()
    xlsxkit.no_formulas(wb)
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
        w.writerow(xlsxkit.csv_row([b["id"], b["title"], b["simple"], b["module"], b["feature"], b["severity"], b["priority"], b["status"], "\n".join(f"{i + 1}. {x}" for i, x in enumerate(b["steps"])), b["expected"], b["actual"],
                                    b["suspected_cause"], b["owner"], ", ".join(b["affected"]), b["technical"], " | ".join(ev.get("console", [])),
                                    " | ".join(f"{n.get('method', '')} {n.get('path', '')} {n.get('status', '')}" for n in ev.get("network", [])), b.get("screenshot", "")]))
    return "\ufeff" + out.getvalue()
