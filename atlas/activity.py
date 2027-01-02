"""What Atlas is doing for a project right now. ONE answer, read by the loader on the page, the "what are you doing?" reply and the chat agent,
so they can never disagree (a loader that spins while the chat says "nothing is running" was the worst of it).

Shared state and helpers are reached through S (the studio module), so tests that replace studio.<name> still reach this code."""
import time

import brain
import studio as S

QUIET_S = 90                     # no sign of life from a job for this long: say so, and offer Stop
THINKING = {}                    # project id -> since when the chat agent is reading a message


def job(cid):
    """The server's record of this project's job (running or finished). None without a server (tests)."""
    fn = getattr(S.API, "job_info", None)
    return fn(cid) if fn else None


def stopping(cid):
    j, ctl = job(cid), S.CTL.get(cid)
    return bool((j and j.get("state") == "running" and j.get("stop")) or (ctl and ctl.get("stop") and S.state(cid)["run"].get("state") in ("running", "paused", "paused_by_user")))


def _open_forms(cid, limit=12):
    """The latest cards the tester can still act on, newest first."""
    out, seen = [], 0
    for m in reversed(S.state(cid)["msgs"]):
        if m.get("who") != "atlas":
            continue
        seen += 1
        if m.get("fields") or m.get("buttons") or m.get("groups") or m.get("kind") == "need_file":
            out.append(m)
        if seen >= limit or len(out) >= 4:
            break
    return out


def card(m, waiting=False):
    """One card as plain data: what it asks, which fields and buttons it has. Values typed into fields are never part of it."""
    return {"n": m["n"], "waiting": waiting, "kind": m.get("kind"), "name": m.get("name", ""), "title": m.get("title") or m.get("text", "")[:300],
            "lines": [str(x)[:200] for x in (m.get("lines") or [])][:8],
            "fields": [{"name": f.get("name"), "label": f.get("label"), "type": f.get("type", "text"), "value": "" if f.get("type") == "password" else str(f.get("value") or "")[:120]} for f in (m.get("fields") or [])],
            "buttons": [{"action": b.get("action"), "label": b.get("label")} for b in (m.get("buttons") or [])],
            **({"tick_list": {g["key"]: [x["id"] for x in g["items"]][:80] for g in m["groups"]}} if m.get("groups") else {})}


def question(cid):
    """The question a job is blocked on right now, or None. This is what a typed message is checked against first."""
    if cid not in S.WAITING:
        return None
    msgs, n = S.state(cid)["msgs"], S.ASKING.get(cid, -1)
    m = msgs[n] if 0 <= n < len(msgs) else None
    if not m or not (m.get("fields") or m.get("buttons") or m.get("kind") == "need_file"):
        m = next(iter(_open_forms(cid)), None)
    return card(m, True) if m else None


def open_cards(cid):
    """The question being waited on first, then the other cards that can still be used (address form, permission questions, result buttons)."""
    q = question(cid)
    rest = [card(m) for m in _open_forms(cid) if not q or m["n"] != q["n"]]
    return ([q] if q else []) + rest


def _current_item(cid):
    s = S.state(cid)
    run, ids = s.get("run") or {}, (S.CTL.get(cid) or {}).get("ids") or []
    if run.get("state") not in ("running", "paused", "paused_by_user"):
        return None
    idx = run.get("idx", 0)
    it = next((i for i in s["suite"] if idx < len(ids) and i["id"] == ids[idx]), None)
    return {"n": min(idx + 1, run.get("total", 0) or idx + 1), "of": run.get("total", 0), "id": it["id"] if it else "", "title": it["title"] if it else "", "type": it.get("type", "") if it else "",
            "data": str(it.get("test_data") or "")[:300] if it else "", "steps": len(it.get("steps") or []) if it else 0}


def _mmss(sec):
    sec = max(0, int(sec))
    return f"{sec // 60} min {sec % 60} s" if sec >= 60 else f"{sec} s"


def activity(cid):
    """{state, title, detail, since, quiet_s, item, question, stoppable, queued}
    state: idle | thinking | working | waiting (your answer) | paused (you paused it) | stopping"""
    now = time.time()
    s = S.state(cid)
    run, op, j = s.get("run") or {}, s.get("op"), job(cid)
    # an op left open by a job that has ended (it died without closing it) must not keep the loader alive
    if op and op.get("ended") is None and j and j.get("state") in ("done", "error"):
        S.op_end(cid, j["state"] == "done", "" if j["state"] == "done" else str(j.get("msg", ""))[:160])
        op = s.get("op")
    op_open = bool(op and op.get("ended") is None)
    running = bool(j and j.get("state") == "running") or op_open or run.get("state") in ("running", "paused", "paused_by_user")
    item = _current_item(cid)
    out = {"state": "idle", "title": "", "detail": "", "since": None, "quiet_s": 0, "item": item, "question": question(cid), "stoppable": False,
           "queued": S.queued(cid)}
    if running:
        out["stoppable"] = True
        out["since"] = (op or {}).get("started") or (j or {}).get("started") or run.get("started")
        title = (op or {}).get("title") if op_open else ""
        if item and item["title"]:
            title = f"Testing {item['n']} of {item['of']}: {item['title']}"
        elif op_open and op.get("steps"):
            doing = next((x for x in op["steps"] if x["state"] == "doing"), None)
            if doing:
                title = f"{op['title']}: {doing['label']}"
        out["title"] = title or "Working"
        detail = ""
        if op_open:
            doing = next((x for x in op.get("steps") or [] if x["state"] == "doing"), None)
            detail = (doing or {}).get("detail") or op.get("detail") or ""
        msg = (j or {}).get("msg") or ""
        if msg and msg not in ("Starting",) and not (item and item["title"] and item["title"] in msg):
            detail = msg
        ai = brain.busy(cid)
        if ai:
            detail = (detail + " · " if detail else "") + f"waiting for the AI to answer ({_mmss(now - ai)})"
        if item and item["title"] and item["title"] in detail and detail.startswith("Test "):     # the title already says this
            detail = ""
        out["detail"] = detail
        beat = (j or {}).get("beat") or out["since"] or now
        out["quiet_s"] = 0 if ai else int(now - beat)
        out["state"] = "working"
        if run.get("state") == "paused_by_user":
            out["state"], out["title"] = "paused", "Paused by you" + (f" before test {item['n']} of {item['of']}" if item else "")
        if out["question"] and cid in S.WAITING:
            q = out["question"]
            out["state"], out["title"], out["detail"], out["quiet_s"] = "waiting", "Waiting for your answer", q["title"][:160], 0
        if stopping(cid):
            out["state"], out["title"], out["detail"] = "stopping", "Stopping", (f"finishing the current step of “{item['title']}”" if item and item["title"] else "finishing the current step")
        return out
    if cid in THINKING:
        out.update(state="thinking", title="Reading your message", since=THINKING[cid], detail="")
    return out


def sentence(cid):
    """The answer to "what are you doing?", from the same record the page shows."""
    a, s = activity(cid), S.state(cid)
    if a["state"] in ("idle", "thinking"):
        last = (s.get("run") or {}).get("results") or []
        if last:
            kinds = {i["id"]: i.get("type") for i in s["suite"]}
            r = last[-1]
            return f"Nothing is running right now. The last test I ran was “{r['title']}”: {S.checked.label(S.checked.judged(r, kinds.get(r.get('item')))['status'])}. Say what you want me to do next."
        return "Nothing is running right now. Say what you want me to do."
    out = [a["title"] + "."]
    if a["detail"]:
        out.append(("Right now: " if a["state"] == "working" else "") + a["detail"].rstrip(".") + ".")
    if a["since"]:
        out.append(f"This has been going for {_mmss(time.time() - a['since'])}.")
    if a["state"] == "waiting":
        q = a["question"] or {}
        opts = [b["label"] for b in q.get("buttons") or []]
        out.append("Nothing moves until you answer. You can answer in the card or just type it here" + (f" ({' / '.join(opts[:4])})" if opts else "") + ", or say “skip” or “stop”.")
    if a["quiet_s"] > QUIET_S:
        out.append(f"There has been no new step for {_mmss(a['quiet_s'])}, so something may be slow. You can press Stop.")
    if a["queued"]:
        out.append("After this: " + "; ".join(a["queued"]) + ".")
    return " ".join(out)
