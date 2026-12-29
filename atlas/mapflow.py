"""Glue between the studio and understand.py / testmap.py: work out what the site is, show where testing stands on every kind of testing,
and let the AI think of more tests (added to the suite, the golden dataset or the manual cases, so nothing that was thought of is lost)."""
import time

import aieval
import agents
import brain
import core
import manual as manual_mod
import schedule as sched_mod
import testmap
import understand
from core import load_json
import studio as S

IDEAS_MAX = 20


def _d(cid):
    return load_json(S.API.cdir(cid) / "discovery.json", None)


def run_understanding(cid, progress=lambda m: None, d=None, docs=None, entries=None, use_ai=True):
    """Work out what the site is from what exploring saw (plus the documents). Saved to understanding.json. None when nothing is explored yet."""
    d = d or _d(cid)
    if not d:
        return None
    c = S.API.conn(cid) or {}
    docs = S.docs_of(cid) if docs is None else docs
    entries = agents.detect(d.get("screens", []), d.get("endpoints", [])) if entries is None else entries
    email = (S.API.creds(c) or ("",))[0]
    try:
        roles = S.role_logins(cid, email) or []
    except Exception:                                                     # noqa: BLE001
        roles = []
    two = bool(d.get("two_step") or (d.get("login") or {}).get("two_step"))
    u = understand.understand(c, d, docs, entries, roles, two, brain if use_ai and brain.available() else None, progress)
    understand.save(S.API.cdir(cid), u)
    if u.get("error"):
        S.log_problem(cid, "the AI describing what the site is (the picture comes from the pages only)", RuntimeError(u["error"]))
    S.audit(cid, "understood", f"{u['by']}: {sum(1 for v in u['flags'].values() if v == 'yes')} things seen", "atlas")
    return u


def card_lines(u):
    """What Atlas understood, in short plain lines for the chat."""
    p, f, sig = u.get("profile") or {}, u.get("flags") or {}, u.get("signals") or {}
    lines = []
    if p.get("purpose"):
        lines.append(("What it is: " + p["purpose"]) + (" (a guess)" if p.get("guess") else ""))
    users = [x.get("who") for x in p.get("users") or [] if x.get("who")]
    if users:
        lines.append("Used by: " + ", ".join(users[:5]))
    acc = p.get("access") or {}
    model = acc.get("model") or ""
    if f.get("roles") == "yes" or model in ("rbac", "rbac+abac"):
        lines.append("Roles: " + (", ".join(acc.get("roles") or []) or "different users see different things") + ". Each role must see only what it may.")
    if f.get("abac") == "yes" or model in ("abac", "rbac+abac"):
        lines.append("Access also depends on things like owner, department or region" + (f": {acc['rules']}" if acc.get("rules") else "."))
    if f.get("tenant") == "yes":
        lines.append("Several organisations share the product: one must never see another's data.")
    ai = p.get("ai") or {}
    if f.get("ai") in ("yes", "likely"):
        lines.append("AI: " + (ai.get("what") or "the site has AI features") + ("" if f.get("ai") == "yes" else " (not sure yet)"))
    wf = p.get("workflow") or {}
    steps = [s for s in wf.get("steps") or [] if s.get("name")]
    if wf.get("exists") or f.get("workflow") == "yes":
        chain = " → ".join(s["name"] + (" (a person approves)" if s.get("human_gate") else "") for s in steps[:10]) or "; ".join(sig.get("stages", {}).get("evidence", [])[:1])
        kind = {"static": "fixed steps", "dynamic": "steps the user builds", "both": "fixed and user-built steps"}.get(wf.get("kind"), "steps")
        if chain:
            lines.append(f"Workflow ({kind}{', several AI agents hand work to each other' if wf.get('multi_agent') else ''}): {chain}"[:400])
    yes = [sig[k]["label"] for k in sig if f.get(k) == "yes" and k not in ("roles", "abac", "tenant", "workflow", "stages")]
    if yes:
        lines.append("Seen on the site: " + ", ".join(yes[:14]))
    likely = [sig[k]["label"] for k in sig if f.get(k) == "likely"]
    if likely:
        lines.append("Maybe (not seen for sure): " + ", ".join(likely[:10]))
    if u.get("error"):
        lines.append("The AI part of this step did not answer, so this picture comes from what the pages showed.")
    return lines


def say_understanding(cid, u):
    if not u:
        return
    S.say(cid, "This is what I understood about the site from exploring it. I use it to decide what matters most to test.", "card", title="What Atlas understood",
          lines=card_lines(u), buttons=[S.btn("Open the Understanding tab", "open_tab", tab="understand")])


def _project(cid):
    s = S.state(cid)
    c = S.API.conn(cid) or {}
    try:
        roles = S.role_logins(cid, (S.API.creds(c) or ("",))[0]) or []
    except Exception:                                                     # noqa: BLE001
        roles = []
    try:
        inbox = bool(S.test_inbox(cid))
    except Exception:                                                     # noqa: BLE001
        inbox = False
    return {"role_logins": roles, "inbox": inbox, "allow_load": bool(s.get("allow_load")), "allow_write": bool(s.get("allow_write"))}


def _ai_run_files(cid, n=30):
    runs = [load_json(f, {}) for f in S._ai_dir(cid).glob("*.json")]
    return sorted([r for r in runs if r], key=lambda r: -(r.get("ts") or r.get("at") or 0))[:n]


def test_map(cid):
    """The full map (every topic with applies / status) for this project. None before the site is understood."""
    u = understand.load(S.API.cdir(cid))
    if not u:
        return None
    cdir = S.API.cdir(cid)
    s = S.state(cid)
    results = {k: v["status"] for k, v in S.last_status(cid).items()}
    golden = aieval.golden_load(cdir)
    runs = _ai_run_files(cid)
    meta = aieval.golden_version(cdir, golden, save=False) if golden else {}
    extra = {"versions": bool((meta or {}).get("history")), "ai_schedule": bool(sched_mod.read(cdir, "ai_schedule").get("enabled")),
             "schedule": bool(sched_mod.read(cdir).get("enabled")), "reviewed": any((r.get("human") or {}).get("verdict") for run in runs for r in run.get("rows", []))}
    have = testmap.coverage_keys(s["suite"], results, golden, runs, s, extra)
    out = testmap.build(u["flags"], have, _project(cid))
    out["at"] = int(time.time())
    out["ideas"] = s.get("ideas") or []
    return out


def view(cid):
    u = understand.load(S.API.cdir(cid))
    return {"understanding": u, "map": test_map(cid) if u else None, "labels": {k: v[0] for k, v in understand.SIGNALS.items()}}


def map_lines(m):
    sm = m["summary"]
    lines = [f"{sm['applicable']} kinds of testing apply to this site: {sm['tested']} tested, {sm['planned']} in the suite and not run yet, {sm['missing']} not covered yet, {sm['needs']} waiting for something from you."]
    miss = [r for r in m["rows"] if r["status"] == "missing"]
    if miss:
        lines.append("Not covered yet: " + ", ".join(r["name"] for r in miss[:8]) + (f" and {len(miss) - 8} more" if len(miss) > 8 else ""))
    needs = [r for r in m["rows"] if r["status"] == "needs"]
    for txt in sorted({r["detail"] for r in needs})[:3]:
        lines.append("To test more I need " + txt + ".")
    if sm["inside"]:
        lines.append(f"{sm['inside']} more can only be tested from inside the product (training data, how documents are stored, servers). They are listed, not guessed.")
    return lines


def say_map(cid):
    m = test_map(cid)
    if not m:
        return None
    S.say(cid, "I checked the suite against every kind of testing in your AI testing guide and the usual website testing.", "card", title="What is tested and what is not",
          lines=map_lines(m), buttons=[S.btn("Think of more tests", "ideas", "pri"), S.btn("See the full list", "open_tab", tab="coverage")])
    return m


def _pages_text(d):
    return "\n".join(f"- {s.get('name')}  {s.get('path')}" + (f"  (open by clicking “{s['via']}”)" if s.get("via") else "")
                     + (f"\n    shows: {' | '.join((s.get('shows') or [])[:12])}" if s.get("shows") else "") for s in (d or {}).get("screens", []) if not s.get("error"))


def think(cid, progress=lambda m: None):
    """The AI reads the understanding and what is not covered, and writes extra tests. Scenarios join the suite (not run yet), questions join the golden dataset
    as drafts a person checks, and the rest become manual test cases. Returns {"scenarios": [...ids], "questions": n, "manual": n}."""
    if not brain.available():
        S.say(cid, "Thinking of more tests needs the AI part, which is not set up on this computer (Settings > AI models).", "text")
        return {}
    u = understand.load(S.API.cdir(cid))
    d = _d(cid)
    if not d:
        S.say(cid, "Nothing is explored yet. Build the test suite first.", "text", buttons=[S.btn("Build my test suite", "build", "pri")])
        return {}
    if not u:
        progress("Working out what the site is about")
        u = run_understanding(cid, progress, d)
    m = test_map(cid) or {"rows": []}
    missing = [r for r in m["rows"] if r["status"] == "missing" and r["applies"] == "yes"] + [r for r in m["rows"] if r["status"] == "missing" and r["applies"] == "likely"]
    s = S.state(cid)
    progress("The AI is thinking of tests nobody listed yet")
    try:
        found = testmap.ideas(brain, understand.brief_text(u), _pages_text(d), missing, [i.get("title", "") for i in s["suite"]], S.STEPS_HELP, IDEAS_MAX)
    except core.JobStopped:
        raise
    except Exception as exc:                                              # noqa: BLE001
        S.log_problem(cid, "thinking of more tests", exc)
        S.say(cid, f"The AI could not think of more tests this time ({S.redact(str(exc).splitlines()[0] if str(exc) else type(exc).__name__, 140)}). Try again in a minute.", "text")
        return {}
    return add_ideas(cid, found, d)


def add_ideas(cid, found, d=None):
    d = d or _d(cid) or {}
    s = S.state(cid)
    cdir = S.API.cdir(cid)
    scen = [x for x in found if x["how"] == "scenario"]
    n0 = sum(1 for i in s["suite"] if str(i["id"]).startswith("IDEA-"))
    brief = {"scenarios": [{"id": f"S{n0 + k + 1}", "title": x["title"], "promise": x["why"], "steps": x["steps"], "writes": x["writes"], "priority": x["priority"], "kind": x["kind"],
                            "area": "Ideas"} for k, x in enumerate(scen)]}
    items = S._items_from_brief(brief, "IDEA-", d) if scen else []
    have = {i["id"] for i in s["suite"]}
    items = [i for i in items if i["id"] not in have]
    for i, x in zip(items, scen):
        i["topic"] = x["topic"]
    s["suite"] += items
    q_added, m_added = 0, 0
    golden = aieval.golden_load(cdir)
    for x in [x for x in found if x["how"] == "question"]:
        try:
            aieval.golden_add(golden, x["question"], x["expected"], "", "ai", category=x["category"] if x["category"] in aieval.CATEGORIES else "normal",
                              priority={"P0": "Critical", "P1": "High", "P2": "Medium"}.get(x["priority"], "Low"), remarks=f"Idea for {x['topic']}: {x['why']}"[:300])
            q_added += 1
        except Exception:                                                 # noqa: BLE001  (already in the dataset, or not valid)
            pass
    if q_added:
        aieval.golden_save(cdir, golden)
    manual_rows = [x for x in found if x["how"] == "manual" and x["manual_steps"]]
    if manual_rows:
        with S.LOCK:
            md = manual_mod.load(cdir)
            for x in manual_rows:
                try:
                    manual_mod.add_own(md, {"title": x["title"], "steps": x["manual_steps"], "expected": x["why"], "priority": x["priority"], "module": f"Ideas ({x['topic']})"}, "Atlas")
                    m_added += 1
                except ValueError:
                    pass
            manual_mod.save(cdir, md)
    s["ideas"] = ([{"at": int(time.time()), **x} for x in found] + (s.get("ideas") or []))[:60]
    S.save(cid)
    S.audit(cid, "ideas_added", f"{len(items)} scenarios, {q_added} questions, {m_added} manual", "atlas")
    lines = [f"• {x['title']}: {x['why']}" for x in found[:12]]
    tail = [f"{len(items)} new scenario(s) added to the suite (named IDEA-…), not run yet." if items else "",
            f"{q_added} question(s) added to the golden dataset as drafts: check and approve them in AI testing > Golden dataset." if q_added else "",
            f"{m_added} test case(s) need a person; they are in Test cases > my own cases." if m_added else ""]
    S.say(cid, f"I thought of {len(found)} more test(s) that were not in the suite.", "card", title="More tests", lines=lines + [t for t in tail if t],
          **({"buttons": [S.btn("Run the new scenarios", "run_items", "pri", ids=[i["id"] for i in items])]} if items else {}))
    return {"scenarios": [i["id"] for i in items], "questions": q_added, "manual": m_added}
