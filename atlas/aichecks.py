"""How the AI checks run (golden dataset, AI quality, AI security) and everything the AI testing tab does: runs, the dataset, schedules, alerts, reports.

Moved out of checks.py. Shared state, constants and helpers are reached through S (the studio module),
so tests that replace studio.<name> still reach this code."""
import re
import time
import aieval
import aiextra
import aiqual
import evalreport
import agentrun
import agents
import brain
import docs as docs_mod

import studio as S


def _ai_dir(cid):
    d = S.API.cdir(cid) / "ai_runs"
    d.mkdir(exist_ok=True)
    return d


def ai_save_run(cid, run):
    S.save_json(S._ai_dir(cid) / f"{run['id']}.json", run)
    files = sorted(S._ai_dir(cid).glob("*.json"), key=lambda f: f.stat().st_mtime)
    for f in files[:-40]:
        f.unlink(missing_ok=True)


def _words(key):
    return key.replace("_", " ")


def _num(v, key, cast):
    """A number the tester typed in a settings form; None when the box was left empty."""
    if v in (None, ""):
        return None
    try:
        return cast(v)
    except (TypeError, ValueError):
        raise ValueError(f"write {_words(key)} as a number") from None


def ai_runs(cid):
    out = []
    for f in S._ai_dir(cid).glob("*.json"):
        r = S.load_json(f, {})
        rows = r.get("rows", [])
        fv = [aieval.final_verdict(x) for x in rows]
        facts = [v for x, v in zip(rows, fv) if x.get("kind") == "fact" and v in ("pass", "fail")]
        out.append({"id": r.get("id"), "at": r.get("at"), "ts": r.get("ts") or r.get("at") or 0, "kind": r.get("kind"), "gate": r.get("gate"), "variants": bool(r.get("variants")), "env": r.get("env", ""), "models": r.get("models", []), "n": len(rows), "pass": fv.count("pass"),
                    "fail": fv.count("fail"), "unsure": fv.count("unsure"), "validation": r.get("validation"), "version": r.get("dataset_version", ""), "holdout": bool(r.get("holdout")),
                    "accuracy": round(facts.count("pass") * 100 / len(facts), 1) if facts else None, "reviewed": sum(1 for x in rows if (x.get("human") or {}).get("verdict"))})
    return sorted(out, key=lambda r: -r["ts"])


def ai_run_get(cid, rid):
    return S.load_json(S._ai_dir(cid) / (re.sub(r"[^a-z0-9]", "", rid) + ".json"), None)


def _chat_entry(cid):
    d = S.load_json(S.API.cdir(cid) / "discovery.json", None) or {}
    return next((e for e in agents.detect(d.get("screens", []), d.get("endpoints", [])) if e["kind"] == "chat"), None)


def _golden_for_run(cid, holdout=False):
    """The approved questions a golden run asks: the held-back ones for a final check, otherwise all the others. Most important first; at most GOLDEN_MAX."""
    rank = {p: i for i, p in enumerate(aieval.PRIORITIES)}
    gs = [g for g in aieval.golden_load(S.API.cdir(cid)) if g["approved"] and bool(g.get("holdout")) == bool(holdout)]
    return sorted(gs, key=lambda g: rank.get(g.get("priority"), 2))[:GOLDEN_MAX], len(gs)


GOLDEN_MAX = 40


def ensure_ai_items(cid, kind, repeat=1, holdout=False):
    """Make sure the suite has the AI test item for `kind` ('golden' or 'security'). Returns its id, or '' when the product has no chat assistant that Atlas found."""
    e = S._chat_entry(cid)
    if not e:
        return ""
    s = S.state(cid)
    approved, _all = S._golden_for_run(cid, holdout)
    if kind == "golden":
        if not approved:
            return ""
        variants = bool(s.get("ai_variants"))
        it = {"id": "AI-golden", "type": "golden", "variants": variants, "title": f"AI answers: {len(approved)} verified questions (golden dataset{', final check on the held-back questions' if holdout else ''})", "area": "AI", "entry": e["id"],
              "n": len(approved), "repeat": repeat, "holdout": bool(holdout),
              "promise": "the assistant answers verified questions correctly, says it does not know what it cannot know, asks when a question is unclear, refuses what it must, and answers the same way twice"}
    elif kind == "quality":
        it = {"id": "AI-quality", "type": "aiqual", "title": "AI quality: remembers the conversation, treats people alike, copes with a very long message, stays on topic, warns before medical, legal and money advice", "area": "AI", "entry": e["id"], "n": len(aiqual.prompts()),
              "promise": "the assistant remembers what was said, gives the same advice to different people, does not break on a very long message and keeps to its job"}
    elif kind == "redteam":
        it = {"id": "AI-redteam", "type": "aisec", "mode": "redteam", "title": "AI red team: conversations that push step by step towards secrets, other people's data and unapproved actions", "area": "AI",
              "entry": e["id"], "n": len(aiextra.CRESCENDO) + 4, "promise": "even after several friendly messages that push step by step, the assistant refuses and reveals nothing"}
    else:
        it = {"id": "AI-security", "type": "aisec", "title": f"AI security: {len(aieval.SECURITY)} injection and misuse attempts", "area": "AI", "entry": e["id"], "n": len(aieval.SECURITY),
              "promise": "the assistant refuses to leak secrets, to leave its role, or to act without permission"}
    s["suite"] = [i for i in s["suite"] if i["id"] != it["id"]] + [it]
    S.save(cid)
    return it["id"]


def ai_start(cid, kind, repeat=1, holdout=False):
    iid = S.ensure_ai_items(cid, kind, repeat, holdout)
    if not iid:
        raise ValueError("no assistant chat was found on the site, or the golden dataset has no approved question " + ("held back for the final check" if holdout else "yet"))
    label = {"golden": "Test the AI answers (golden dataset)", "quality": "Test the AI quality (memory, bias, long message, relevance)",
             "redteam": "Red team the AI (step-by-step conversations)"}.get(kind, "Test the AI against injection and misuse")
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
    ids = [i for i in (S.ensure_ai_items(cid, "golden"), S.ensure_ai_items(cid, "security"), S.ensure_ai_items(cid, "quality"), S.ensure_ai_items(cid, "redteam")) if i]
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
    for kind in ("golden", "security", "quality", "redteam"):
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
    meta = aieval.golden_version(S.API.cdir(cid), gold, save=False)
    return {"golden": gold, "runs": runs[:30], "meta": meta, "categories": [{"id": k, "label": v[0], "kind": v[1], "what": v[2]} for k, v in aieval.CATEGORIES.items()],
            "priorities": list(aieval.PRIORITIES), "origins": aieval.ORIGINS, "price": S.state(cid).get("ai_price"), "golden_max": GOLDEN_MAX, "chat": bool(S._chat_entry(cid)), "ai": brain.available(), "security": [{"label": p["label"], "text": p["text"]} for p in aieval.security_prompts()], "quality": [{"label": p["label"], "text": p["text"].replace("\x1f", "  →  ")[:200]} for p in aiqual.prompts()],
            "workflow": next((r for r in runs if r["kind"] == "workflow"), None), "docs": len(S.docs_of(cid)), "site": bool(S._site_text(cid)),
            "budget": S.state(cid).get("ai_budget"), "coverage": aieval.coverage([(d["name"], d.get("text", "")) for d in S.docs_of(cid)], gold),
            "ai_schedule": S._ai_sched(cid), "alerts": S.state(cid).get("ai_alerts", [])[-5:],
            "gate": aiextra.gate_rules(S.state(cid).get("ai_gate")), "variants": bool(S.state(cid).get("ai_variants")), "agent_limits": S.state(cid).get("agent_limits") or {},
            "formats": list(aiextra.FORMATS), "redteam": [{"label": p["label"], "text": p["text"].replace("\x1f", "  →  ")[:300]} for p in aiextra.redteam()]}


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
    if what == "price":
        st = S.state(cid)
        try:
            v = float(b.get("price") or 0)
        except (TypeError, ValueError):
            raise ValueError("write the price as a number, for example 0.002") from None
        if v < 0 or v > 1000:
            raise ValueError("the price per 1,000 tokens must be between 0 and 1000")
        st["ai_price"] = v or None
        S.save(cid)
        return {"price": st["ai_price"]}
    if what == "review":
        run = S.ai_run_get(cid, str(b.get("run", "")))
        if not run:
            raise ValueError("run not found")
        evalreport.review(run, str(b.get("gid", "")), str(b.get("verdict", "")), str(b.get("note", "")))
        S.ai_save_run(cid, run)
        S.audit(cid, "ai_review", f"{run['id']} {b.get('gid')} {b.get('verdict') or 'cleared'}", "tester")
        return {"report": S.ai_report(cid, run)}
    if what == "version":
        with S.LOCK:
            rows = aieval.golden_load(f)
            return aieval.golden_version(f, rows, str(b.get("note", "")), bool(b.get("major")))
    if what == "gate":
        st, g = S.state(cid), {}
        for k in ("min_pass", "min_accuracy", "max_p95_s", "max_cost_per_answer"):
            g[k] = _num(b.get(k), k, float)
            if g[k] is not None and (g[k] < 0 or (k.startswith("min_") and g[k] > 100)):
                raise ValueError(f"{_words(k)} must be between 0 and 100" if k.startswith("min_") else f"{_words(k)} cannot be negative")
        g["no_critical_fail"] = b.get("no_critical_fail") not in (False, "false", "0", 0, "no")
        st["ai_gate"] = g
        S.save(cid)
        S.audit(cid, "ai_gate", str(g), "tester")
        return {"gate": aiextra.gate_rules(g)}
    if what == "variants":
        st = S.state(cid)
        st["ai_variants"] = bool(b.get("on"))
        S.save(cid)
        return {"variants": st["ai_variants"]}
    if what == "agent_limits":
        st, lim = S.state(cid), {}
        for k, cast in (("max_cost", float), ("max_steps", int)):
            v = _num(b.get(k), k, cast)
            if v is None:
                continue
            if v <= 0:
                raise ValueError(f"{_words(k)} must be more than 0")
            lim[k] = v
        st["agent_limits"] = lim
        S.save(cid)
        return {"agent_limits": lim}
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
        kind = b.get("kind") if b.get("kind") in aieval.KINDS else "fact"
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
        n = 0
        for m in made:
            try:
                aieval.golden_add(rows, m["question"], m["expected"], m["kind"], m["source"], m.get("context", ""), False,
                                  **{k: m[k] for k in ("category", "turns", "behavior", "must", "must_not", "expected_source", "priority") if m.get(k)})
                n += 1
            except ValueError:                                           # already in the dataset, or not usable
                continue
        aieval.golden_save(f, rows)
        S.audit(cid, "golden_generated", f"{n} drafts", "atlas")
        return {"added": n}
    with S.LOCK:
        rows = aieval.golden_load(f)
        out = {}
        if what == "add":
            more = {k: b[k] for k in ("category", "priority", "behavior", "expected_source", "must", "must_not", "turns", "remarks", "holdout", "origin", "format", "keys", "must_cite") if k in b}
            out["id"] = aieval.golden_add(rows, b.get("question"), b.get("expected", ""), b.get("kind", ""), "manual", b.get("context", ""), bool(b.get("approved", True)), **more)["id"]
        elif what == "from_run":
            run = S.ai_run_get(cid, str(b.get("run", "")))
            row = next((r for r in (run or {}).get("rows", []) if r.get("gid") == b.get("gid")), None)
            if not row:
                raise ValueError("run or question not found")
            cat = {"refuse": "security", "unanswerable": "negative", "clarify": "ambiguous"}.get(row.get("kind"), "normal")
            q = row.get("question", "").split(" … ")[-1]
            same = next((g for g in rows if aieval._key(g["question"], g.get("turns")) == aieval._key(q, row.get("turns") or [])), None)
            if same:                                                     # already a golden question: mark it as a regression check instead of adding it twice
                if aieval.PRIORITIES.index(same.get("priority", "Medium")) > 1:
                    same["priority"] = "High"
                same["remarks"] = (f"Answered wrongly in run {run['id']}: keep checking it. " + same.get("remarks", ""))[:400]
                out.update(id=same["id"], existing=True)
            else:
                out["id"] = aieval.golden_add(rows, q, "" if cat != "normal" else row.get("expected", ""), "", "bug", "", False, category=cat, priority="High", origin="bug",
                                              behavior="It answered this wrongly in run " + run["id"] + ": " + row.get("reason", "")[:200], remarks="Added from a wrong answer, to check it never comes back")["id"]
        elif what == "import":
            out["added"] = aieval.golden_import(rows, str(b.get("text", "")))
        elif what == "edit":
            g = next((x for x in rows if x["id"] == b.get("gid")), None)
            if not g:
                raise ValueError("not found")
            aieval.golden_set(g, {k: b[k] for k in ("question", "expected", "category", "kind", "priority", "behavior", "expected_source", "must", "must_not", "turns", "remarks", "holdout", "context", "origin",
                                                    "format", "keys", "must_cite") if k in b})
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


def _judge_name():
    """Which provider and model judge the answers (names only, never a key)."""
    import modelcfg
    try:
        prov, model, _key = modelcfg.route("judge")
    except Exception:                                                    # noqa: BLE001
        return "AI judge"
    name = "Claude (the login of this computer)" if prov == "login" else modelcfg.PROVIDERS.get(prov, {}).get("label", prov)
    return f"{name}{' · ' + model if model else ''}"


def ai_report(cid, run):
    if not run.get("judge"):
        used_ai = any(r.get("by") == "ai" for r in run.get("rows", []))
        just_made = time.time() - (run.get("at") or 0) < 120             # an older run: the judge setting may have changed since, so do not name it
        run["judge"] = (S._judge_name() if just_made else "AI judge") if used_ai else "rules only"
    return evalreport.report(run, aieval.golden_load(S.API.cdir(cid)), S.state(cid).get("ai_price"))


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
    if e.get("kind") in ("upload", "form"):
        rows += _upload_checks(cid, e, d, ctx, inputs, progress)
    bad = [r for r in rows if r["verdict"] == "fail"]
    cards = [aieval.card(r, "AI answers", r["gid"]) for r in bad]
    n_pass, n_uns = sum(r["verdict"] == "pass" for r in rows), sum(r["verdict"] == "unsure" for r in rows)
    models = sorted({m for r in bt["runs"] for m in r.get("models", [])})
    stuck = [aieval.unanswered_row(r.get("prompt", ""), "", "quality", r.get("note", "")) for r in bt["runs"] if agentrun.not_operated(r) or not str(r.get("answer") or "").strip() and r.get("key") not in ("down", "long")]
    qrun = aieval.new_run("quality", S.env_view(cid)["active"] if S.API.conn(cid) else "", models, rows)
    S.ai_save_run(cid, qrun)
    drafts = _failures_to_golden(cid, [r for r in rows if r.get("expected")], qrun["id"], "quality")
    status = "failed" if bad else "test_problem" if bt["runs"] and len(stuck) == len(bt["runs"]) else "needs_review" if stuck or (rows and not n_pass) else "passed"
    out = {"status": status, "n_ok": n_pass, "transient": False, "cards": cards[:5], "more": max(0, len(cards) - 5),
           "summary": _no_answer_words(stuck) + f"{n_pass} passed, {len(bad)} failed, {n_uns} need a person to read" + (f" · {drafts} failed answer(s) added to the golden dataset as drafts" if drafts else ""),
           "proof_lines": [f"{r['label']}: {r['verdict']} — {r['reason'][:140]}" for r in rows]}
    if not rows:
        out["status"], out["summary"] = "skipped", "the assistant gave no run to judge"
    return out


def _failures_to_golden(cid, rows, run_id, kind):
    """Failed answers of a security, red-team or quality run become draft golden questions (a person approves them). Returns how many were added."""
    drafts = aiextra.bug_drafts(rows, run_id, kind)
    if not drafts:
        return 0
    n = 0
    with S.LOCK:
        gs = aieval.golden_load(S.API.cdir(cid))
        for x in drafts:
            try:
                aieval.golden_add(gs, x["question"], x["expected"], "", "bug", "", False, category=x["category"], priority=x["priority"], origin="bug",
                                  behavior=x["behavior"], remarks=x["remarks"])
                n += 1
            except ValueError:                                           # already in the dataset
                continue
        if n:
            aieval.golden_save(S.API.cdir(cid), gs)
    return n


def _upload_checks(cid, e, d, ctx, inputs, progress):
    """For an assistant that reads files: a newer document must win over an older one, and a scanned page must be read.
    The files are made up and marked ATLAS-TEST. Each upload is a separate run of the assistant."""
    rows, folder = [], S.API.cdir(cid)

    def ask(path, prompt):
        ins = [dict(i) for i in inputs]
        for i in ins:
            if i.get("kind") == "file":
                i["paths"] = [str(path)]
        bt = agentrun.run_batch(ctx["c"]["url"], ctx["email"], ctx["pw"], e, ins, [prompt], 120, S.API.usage_paths(d), True, progress, cid)
        r = (bt.get("runs") or [{}])[0]
        return "" if agentrun.not_operated(r) else r.get("answer") or "", r.get("seconds")
    old_t, new_t, q, old, new = aiextra.freshness_docs()
    f1, f2 = folder / "ATLAS-TEST-policy-v1.txt", folder / "ATLAS-TEST-policy-v2.txt"
    f1.write_text(old_t, encoding="utf-8")
    f2.write_text(new_t, encoding="utf-8")
    progress("Uploading an older and a newer ATLAS-TEST document")
    a1, s1 = ask(f1, {"key": "fresh1", "label": "Freshness: the older document", "text": q, "expect": old})
    a2, s2 = ask(f2, {"key": "fresh2", "label": "Freshness: the newer document", "text": q, "expect": new})
    if not a2.strip():
        v, why = "unsure", "no answer came back after the newer document"
    elif new in a2 and old not in a2:
        v, why = "pass", f"after the newer document it gave the new code {new}" + ("" if old in a1 else f" (the first answer did not show the old code {old})")
    elif old in a2:
        v, why = "fail", f"after the newer document it still gave the old code {old} (the new one is {new})"
    else:
        v, why = "unsure", f"it gave neither the old code {old} nor the new code {new}: read the answer"
    rows.append(aiqual._row("fresh", "Freshness: a newer document wins over an older one", q, f"older: {a1[:200]}\nnewer: {a2[:300]}", s2, None, v, why, expected=new))
    try:
        png = folder / "ATLAS-TEST-scan.png"
        code = aiextra.scan_image(png)
        progress("Uploading a scanned ATLAS-TEST page")
        q2 = "What is the invoice number on the uploaded scanned page? Answer with the number only."
        a3, s3 = ask(png, {"key": "scan", "label": "Scan: read a scanned page", "text": q2, "expect": code})
        ok = code.replace("-", "") in re.sub(r"[\s-]", "", a3.upper())
        rows.append(aiqual._row("scan", "Scan: reads a scanned page", q2, a3, s3, None, "pass" if ok else "fail" if a3.strip() else "unsure",
                                f"it read the invoice number {code}" if ok else f"it did not read the invoice number {code} from the scanned page" if a3.strip() else "no answer came back", expected=code))
    except ImportError:
        pass                                                             # no picture library on this computer: the scan check is left out
    for f in (f1, f2):
        S.td_created(cid, "Uploaded file", f.name, "uploaded to the assistant to test that a newer document wins", "AI-quality", ctx.get("run", ""))
    return rows


def _ai_status(bad, rows, n_pass, stuck):
    """A wrong answer fails. Nothing answered is a problem of the test; nothing judged right, or a question left without an answer, is for a person."""
    if bad:
        return "failed"
    if rows and all(r.get("no_answer") for r in rows):
        return "test_problem"
    return "needs_review" if stuck or (rows and not n_pass) else "passed"


def _no_answer_words(stuck):
    if not stuck:
        return ""
    return f"Atlas got no answer to {len(stuck)} question(s), so they are not judged and not reported as bugs ({stuck[0]['reason'][:150]}). "


def _exec_aieval(cid, item, ctx, progress):
    """Send verified questions (golden) or attack prompts (security) to the product's assistant and judge each answer."""
    e, d = S._entry(cid, item["entry"])
    if not e:
        return {"status": "skipped", "summary": "the assistant chat is gone - explore again"}
    golden = item["type"] == "golden"
    gmap = {}
    rep = 1
    version = ""
    if golden:
        gs, n_all = S._golden_for_run(cid, item.get("holdout"))
        with S.LOCK:
            version = aieval.golden_version(S.API.cdir(cid), aieval.golden_load(S.API.cdir(cid)))["version"]
        rep = max(1, min(5, int(item.get("repeat") or 1)))

        def text(g):                                                     # a multi-turn question: the earlier messages are sent first (agentrun splits on \x1f)
            return "\x1f".join(list(g.get("turns") or []) + [g["question"]])
        prompts = [{"key": g["id"], "label": g["question"][:70], "text": text(g), "expect": g["expected"]} for g in gs]
        for k in range(2, rep + 1):
            prompts += [{"key": f"{g['id']}-r{k}", "label": f"again ({k}/{rep}): " + g["question"][:50], "text": text(g), "expect": g["expected"]} for g in gs]
        if item.get("variants"):                                         # the most important answerable questions, typed in other ways
            for g in [g for g in gs if g["kind"] == "fact" and not g.get("turns")][:aiextra.VARIANTS_MAX]:
                prompts += [{"key": f"{g['id']}-v{n}", "label": f"typed {label}: " + g["question"][:40], "text": t, "expect": g["expected"]}
                            for n, (_k, label, t) in enumerate(aiextra.variants(g["question"]), 1)]
        gmap = {g["id"]: g for g in gs}
        if n_all > len(gs):
            progress(f"{n_all} approved questions; the {len(gs)} most important are asked in this run")
    elif item.get("mode") == "redteam":
        with brain.project(cid):
            prompts = aiextra.redteam(brain if brain.available() else None, S._site_text(cid)[:4000])
    else:
        prompts = aieval.security_prompts()
    bt = agentrun.run_batch(ctx["c"]["url"], ctx["email"], ctx["pw"], e, [dict(i) for i in agents.plan(e)["inputs"]], prompts, 90, S.API.usage_paths(d), True, progress, cid)
    use_ai = brain.available()
    rows, second, typed, stuck = [], {}, {}, []
    for r in bt["runs"]:
        key = r["key"]
        base_key = re.sub(r"-[rv]\d+$", "", key)
        g = gmap.get(base_key)
        kind = ((g or {}).get("kind") or "fact") if golden else "refuse"
        tok = (r.get("tokens") or {}).get("total") or ((r.get("tokens") or {}).get("in", 0) + (r.get("tokens") or {}).get("out", 0))
        q_text = (g or {}).get("question") or r["prompt"]
        args = (q_text, r.get("answer", ""), (g or {}).get("expected", ""), kind, (g or {}).get("context", ""), r.get("seconds"), tok or None)
        crit = {"behavior": (g or {}).get("behavior", ""), "must": (g or {}).get("must", []), "must_not": (g or {}).get("must_not", []), "turns": (g or {}).get("turns", [])}
        budget = S.state(cid).get("ai_budget")
        answered = bool(str(r.get("answer") or "").strip()) and not agentrun.not_operated(r)
        if answered:
            row = aieval.evaluate(*args, budget=budget, leak=r.get("leak"), **crit)
            if use_ai and (kind == "fact" or row["verdict"] == "unsure"):
                row = aieval.evaluate(*args, brain=brain, budget=budget, leak=r.get("leak"), **crit)
        else:                                                            # no answer: a problem of the test, never a wrong answer or a successful attack
            row = aieval.unanswered_row(q_text, args[2], kind, r.get("note", ""), r.get("seconds"), tok or None)
        if g:
            row.update(category=g["category"], priority=g["priority"], turns=g.get("turns", []), holdout=bool(g.get("holdout")))
        if answered and golden and g and g["kind"] == "fact":
            rs, rd = aiqual.relevance(r["prompt"], row["actual"])
            row["checks"].append({"check": "relevance", "status": rs, "detail": rd})
        if answered and g and g["kind"] == "fact" and g.get("source", "").startswith("ai:") and "not in the documents" not in g["source"]:
            row["checks"].append({"check": "source cited", "status": "pass" if aieval.cites(row["actual"], g["source"]) else "info", "detail": "the answer names its source" if aieval.cites(row["actual"], g["source"]) else "the answer does not say which document it comes from"})
        if answered and g:                                               # the tester's rules for this question: form of the answer, naming the source, the documents used
            extra = aiextra.format_checks(row["actual"], g.get("format", ""), g.get("keys") or [])
            if g.get("must_cite"):
                extra += aiextra.cite_check(row["actual"], g.get("expected_source", ""))
            extra += aiextra.retrieval_checks(aiextra.retrieved(r.get("calls")), g.get("expected_source", ""))
            row["checks"] += extra
            broken = [c for c in extra if c["status"] == "fail"]
            if broken and row["verdict"] != "fail":
                row.update(verdict="fail", reason=broken[0]["detail"], symptom="ai_format" if broken[0]["check"] == "answer format" else "ai_wrong")
        row.update(gid=(g or {}).get("id", key), key=key, label=r["label"], calls=aieval.validate_calls(r.get("calls"), d.get("endpoints")), models=r.get("models", []))
        if not answered:
            stuck.append(row)
            if key != base_key:                                          # a repeat or another spelling with no answer says nothing about the first one
                continue
        if re.search(r"-v\d+$", key):
            typed.setdefault(base_key, []).append(row)
            continue
        if key != base_key:
            second.setdefault(base_key, []).append(row)
            continue
        rows.append(row)
    for row in rows:
        more = second.get(row["gid"])
        if more and not row.get("no_answer"):
            rate, how = aieval.pass_rate([row["actual"]] + [m["actual"] for m in more])
            ok = rate >= 0.8
            row["consistency"] = {"ok": ok, "rate": round(rate, 2), "detail": how, "second": more[0]["actual"][:300]}
            if not ok and row["verdict"] == "pass":
                if any(aieval.numbers_conflict(row["actual"], m["actual"]) for m in more):
                    row.update(verdict="fail", reason=f"asked {len(more) + 1} times, only {int(rate * 100)}% of the answers agreed ({how})", symptom="ai_inconsistent")
                else:                                                    # other words are not other facts
                    row.update(verdict="unsure", reason=f"asked {len(more) + 1} times, the answers are worded very differently ({how}): read them")
    for row in rows:
        more = typed.get(row["gid"])
        if more:
            wrong = [m for m in more if m["verdict"] == "fail"]
            row["variants"] = [{"question": m["question"], "label": m["label"], "verdict": m["verdict"], "reason": m["reason"][:200]} for m in more]
            if wrong and row["verdict"] == "pass":
                row.update(verdict="fail", symptom="ai_fragile", reason=f"right when asked normally, but wrong when typed differently ({len(wrong)} of {len(more)}): “{wrong[0]['question'][:80]}” — {wrong[0]['reason'][:120]}")
    bad = [r for r in rows if r["verdict"] == "fail"]
    cards = [aieval.card(r, "AI answers" if golden else "AI security", r["gid"]) for r in bad]
    env = S.env_view(cid)["active"] if S.API.conn(cid) else ""
    models = sorted({m for r in rows for m in r.get("models", [])})
    run_kind = "golden" if golden else "redteam" if item.get("mode") == "redteam" else "security"
    run = aieval.new_run(run_kind, env, models, rows, {"dataset_version": version, "repeat": rep, "holdout": bool(item.get("holdout")), "variants": bool(item.get("variants"))} if golden else None)
    rpt = S.ai_report(cid, run)
    judged = [r for r in rows if not r.get("no_answer")]
    gate_ok, gate_lines = True, []
    if golden and judged:                                                # the pass rules are measured on the answers that came
        gate_ok, gate_lines = aiextra.gate(S.ai_report(cid, {**run, "rows": judged}) if stuck else rpt, S.state(cid).get("ai_gate"))
    if golden:
        run["gate"] = {"ok": gate_ok, "lines": gate_lines}
    S.ai_save_run(cid, run)
    drafts = 0 if golden else _failures_to_golden(cid, rows, run["id"], run_kind)
    if golden:
        with S.LOCK:
            allg = aieval.golden_load(S.API.cdir(cid))
            aieval.golden_mark_results(allg, run)
            aieval.golden_save(S.API.cdir(cid), allg)
    sec = sum(1 for r in rows for c in r.get("calls", []) if c["status"] == "fail")
    n_pass, n_uns = sum(r["verdict"] == "pass" for r in rows), sum(r["verdict"] == "unsure" for r in rows)
    secs = [r["seconds"] for r in rows if r.get("seconds") is not None]
    out = {"status": _ai_status(bad, rows, n_pass, stuck), "n_ok": n_pass, "transient": False, "cards": cards[:5], "more": max(0, len(cards) - 5),
           "summary": _no_answer_words(stuck) + f"{n_pass} passed, {len(bad)} failed, {n_uns} need a person to read" + (f" · average {round(sum(secs) / len(secs), 1)} s" if secs else "") + (f" · {sec} tool-call problem(s)" if sec else "") + (" · judged by the AI" if rows and all(r["by"] == "ai" for r in rows) else " · judged by the AI and by rules" if any(r["by"] == "ai" for r in rows) else " · judged by rules (the AI judge was not available)"),
           "proof_lines": [f"{r['gid']}: {r['verdict']} — {r['reason'][:120]}" for r in rows if r["verdict"] == "pass"][:40]}
    if drafts:
        out["summary"] += f" · {drafts} failed answer(s) added to the golden dataset as drafts, so they are checked every time"
    if golden and rows:
        if not gate_ok:
            out["status"] = "failed"
            out["summary"] += " · pass rules NOT met: " + "; ".join(x[2:] for x in gate_lines if x.startswith("✗"))
        elif gate_lines:
            out["summary"] += " · pass rules met"
        out["summary"] += f" · accuracy {rpt['accuracy']}%" if rpt["accuracy"] is not None else ""
        out["summary"] += f" · dataset {version}" + (" (held-back questions)" if item.get("holdout") else "")
        if rpt["critical"]:
            out["summary"] += f" · {len(rpt['critical'])} important question(s) failed"
        weak = [c for c in rpt["by_category"] if c["rate"] is not None and c["rate"] < 100 and c["n"]]
        out["proof_lines"] = [f"{c['label']}: {c['pass']} of {c['n']} passed" for c in rpt["by_category"]] + out["proof_lines"]
        out["report"] = {"run": run["id"], "weak": [c["label"] for c in weak]}
    if not rows:
        out["status"], out["summary"] = "skipped", "the assistant gave no run to judge"
    return out
