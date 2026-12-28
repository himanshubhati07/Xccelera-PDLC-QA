"""The explorer agent, joined to the Studio chat: the form, the suite item, its result, and the repeatable test it leaves behind. The agent itself lives in explorer.py."""
import re

import brain
import explorer
import playbooks as pb_mod
from core import redact

S = None
TYPE = "explore"


def install(studio):
    global S
    S = studio
    S.EXEC[TYPE] = _exec


def ask_goal(cid, note=""):
    S.say(cid, note or "Tell me what to do on the site, like you would tell a colleague. I look, click and adapt until it is done.", "form", name="explore", submit="Start", fields=[
        {"name": "goal", "label": "The goal, with how you know it is reached", "placeholder": "Find the rules for Saudi Arabia and open the first one"},
        {"name": "start", "label": "Start on this page (empty: the first page)", "placeholder": "/knowledge/rules"},
        {"name": "write", "label": "It may create test records (otherwise the browser stops everything that would save something)", "type": "checkbox"}])


def submit(cid, v):
    goal = redact(re.sub(r"\s+", " ", str(v.get("goal") or "")).strip(), 500)
    if len(goal) < 8:
        return ask_goal(cid, "I need a goal of a few words, for example: “open the newest order and find its total”.")
    start = "/" + str(v.get("start") or "").strip().lstrip("/") if not re.match(r"[a-z]+:", str(v.get("start") or "").strip(), re.I) else "/"
    s, write = S.state(cid), v.get("write") in (True, "true", "on", 1, "1")
    old = next((i for i in s["suite"] if i["type"] == TYPE and i["goal"].lower() == goal.lower() and bool(i.get("writes")) == write and i["start"] == start), None)
    n = 1 + max([int(m.group(1)) for i in s["suite"] if (m := re.match(r"GOAL-(\d+)", i["id"]))] or [0])
    item = old or {"id": f"GOAL-{n}", "type": TYPE, "title": f"Goal: {goal[:110]}", "goal": goal, "start": start, "area": "Explorer agent", "priority": "P2", "n": 1, "writes": write, "variant": "positive", "promise": goal}
    if not old:
        s["suite"].append(item)
        S.save(cid)
    if not S.live(cid):
        S.say(cid, f"I use at most {explorer.MAX_STEPS} AI questions (they count on your Claude plan)." + ("" if write else " Look-only: nothing on the site is saved."), "text")
    S.handle(cid, {"type": "action", "action": "run_items", "ids": [item["id"]]}, quiet=True)


def route(cid, text):
    """'explore: find the cheapest lamp' or '/explore'. True when it was meant for the agent."""
    m = re.match(r"\s*/?(?:explore|goal)\b\s*:?\s*(.*)$", text, re.I | re.S)
    if not m or re.match(r"(the |this )?(site|website|again)\b", m.group(1), re.I):            # "explore the site again" is the map, not a goal
        return False
    submit(cid, {"goal": m.group(1)}) if m.group(1).strip() else ask_goal(cid)
    return True


def kept(suite):
    """Goals, and the tests made from them, belong to the tester: a rebuilt suite keeps them."""
    return [i for i in suite if i["id"].startswith("GOAL-")]


def _exec(cid, item, ctx, progress):
    if S.unattended(cid):
        return {"status": "skipped", "summary": "the explorer agent works only when somebody is there"}
    if not brain.available():
        return {"status": "blocked", "summary": "the AI is not available on this computer, and the explorer agent needs it"}
    page, base, write = ctx["page"], ctx["c"]["url"], bool(item.get("writes") and ctx["hooks"].get("allow_write"))
    hooks = {"stopped": lambda: bool((S.CTL.get(cid) or {}).get("stop")), "secret": lambda label: S.need_secret(cid, label),
             "gate": lambda label: S.choose(cid, f"To reach the goal I would press “{label}”. It decides or sends something. May I?", ["Yes, press it this once", "No"], title="Your decision") == 0}
    rec = explorer.explore(page, base, item["goal"], lambda p, sys_: brain.ask_json(p, sys_, timeout=120), item.get("start") or "/", write, 0, hooks, progress)
    if rec["end"] == "no AI":
        return {"status": "blocked", "summary": "the AI did not answer: " + rec["why"]}
    if rec["end"] == "stopped":
        return {"status": "skipped", "summary": "stopped by you before it finished"}
    cards, review = [], [f"the agent thinks this is wrong: {x}" for x in rec["odd"][:6]]
    lines = explorer.story(rec)
    for e in rec["errors"][:5]:
        what = f"{e['method']} {e['path']} answers HTTP {e['status']}" if e["kind"] == "http" else f"the page {e['path']} shows “{e['what']}”"
        if not write:                                                        # free and safe: do it again without the AI
            S.op_detail(cid, "Repeating the way to an error, to be sure")
            if not explorer.same_error(e, explorer.replay(page, base, rec, e["at"])):
                review.append(f"seen once and not again when repeated: {what}")
                continue
        steps = [f"Open {base}{item.get('start') or '/'}"] + [x.split(". ", 1)[1] for x, st in zip(lines, rec["steps"]) if st["status"] == "done" and st["n"] <= e["step"]]
        card = pb_mod.finding("ex_" + e["kind"], what[0].upper() + what[1:], e["path"], steps, "The page works without a server error", what, "High", "Backend / Screen", ["The server fails on this way through the site"],
                              e.get("status"), e.get("method", "GET"), e["path"])
        card["where"].update(tab="Explorer agent", feature=item["goal"][:80])
        card["seen"] = "seen once; not repeated because the way there creates data" if write else "reproduced 2 of 2 times"
        if write:
            card["confidence"] = "unverified"
        cards.append(card)
    made = ""
    if rec["end"] == "reached":
        made = _keep_test(cid, item, rec, page, base, write)
        said = f"goal reached in {len(rec['steps'])} steps. Proof on the page: “{rec['proof']}”"
    else:
        said = f"goal not reached ({rec['end']}): {rec['why'] or f'{explorer.MAX_STEPS} steps were used'}"
        review.insert(0, said + ". That can be the site, the goal, or the agent: please look")
    S.say(cid, "What the explorer agent did", "card", title="Goal reached" if rec["end"] == "reached" else "Goal not reached", lines=lines[:30] + ([f"Stopped {rec['held']} request(s) that would have saved something"] if rec["held"] else []) + ([made] if made else []))
    if review:
        S.say(cid, "These are not proven, so I do not report them as bugs. Please look at them.", "card", title="Needs a look", lines=review[:10])
    return {"status": "failed" if cards else "needs_review" if review else "passed", "cards": cards, "review": review, "n_ok": 1, "summary": said + (f"; {len(cards)} problem(s)" if cards else ""), "proof_lines": lines}


def _keep_test(cid, item, rec, page, base, write):
    """The way that worked becomes an ordinary scenario: later runs need no AI. A look-only one is tried at once and kept only when it works."""
    if not rec["replayable"] or len(rec["flow"]) < 2:
        return ""
    if not write and not explorer.replay(page, base, rec)["ok"]:
        return "I could not repeat this way without the AI, so I made no ordinary test of it."
    s, tid = S.state(cid), item["id"] + "-T"
    test = {"id": tid, "type": "flow", "title": f"Repeat of the goal: {item['goal'][:90]}", "area": "Explorer agent", "priority": "P2", "writes": write, "variant": "positive", "promise": item["goal"],
            "expected": f"The page shows “{rec['proof']}”", "steps": rec["flow"] + explorer.proof_steps(rec)}
    s["suite"] = [i for i in s["suite"] if i["id"] != tid] + [test]
    S.save(cid)
    return f"Saved as an ordinary test ({tid}): from now on it runs without the AI."
