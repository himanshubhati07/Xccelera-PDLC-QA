"""Agent flow traces: one picture of a multi-agent run (a staged workflow or a playbook), in the spirit of Langfuse.

A trace is a run; each agent / stage / step is a node with what went in, what came out, its model calls, tokens, cost, time and
state (waiting, running, done, failed, waiting for a person). Edges say which node hands its output to which. Traces are saved per
project in traces/<id>.json and rewritten while the run goes on, so the page can show it live.

compare(a, b) puts two runs of the same flow side by side: which node's output changed first, which later nodes changed after it
(a ripple), and which stayed the same although something before them changed.

Numbers are never invented: a cost the product reports is "reported"; one worked out from a known model's public price and the
tokens is "estimated"; otherwise it is "not reported".
"""
import difflib
import json
import re
import time
import uuid
from pathlib import Path

from core import load_json, redact, save_json

STATES = ("waiting", "running", "done", "failed", "gate", "skipped")
TEXT_MAX = 12000
KEEP = 60                                       # traces kept per project

# USD per 1M tokens (input, output): public list prices, used only to ESTIMATE when the product reports tokens but no cost.
# A model is priced only under its own name (a date or "latest" after it is the same model): "gpt-5-pro" is not "gpt-5".
PRICES = [
    ("gpt-4o-mini", 0.15, 0.60), ("gpt-4o", 2.50, 10.00), ("gpt-4.1-nano", 0.10, 0.40), ("gpt-4.1-mini", 0.40, 1.60), ("gpt-4.1", 2.00, 8.00),
    ("gpt-5-nano", 0.05, 0.40), ("gpt-5-mini", 0.25, 2.00), ("gpt-5", 1.25, 10.00), ("o4-mini", 1.10, 4.40), ("o3-mini", 1.10, 4.40), ("o3", 2.00, 8.00),
    ("gpt-3.5", 0.50, 1.50), ("gemini-1.5-flash", 0.075, 0.30), ("gemini-2.0-flash", 0.10, 0.40), ("gemini-2.5-flash", 0.30, 2.50), ("flash", 0.30, 2.50),
    ("gemini-1.5-pro", 1.25, 5.00), ("gemini-2.5-pro", 1.25, 10.00), ("mistral-large", 2.00, 6.00), ("mistral-small", 0.20, 0.60),
    ("llama-3.1-8b", 0.05, 0.08), ("llama-3.1-70b", 0.60, 0.80), ("deepseek-chat", 0.27, 1.10), ("deepseek-reasoner", 0.55, 2.19),
]
# Claude is priced per version (platform.claude.com pricing page, checked 31 Dec 2026; the retired 3.x models are not on it
# and keep their last list price). A name without a version, or a version not listed here, has no price: never guessed.
CLAUDE = {
    "fable-5-2": (8.00, 40.00), "mythos-5-2": (8.00, 40.00), "fable-5-1": (10.00, 50.00), "mythos-5-1": (10.00, 50.00), "fable-5": (10.00, 50.00), "mythos-5": (10.00, 50.00),
    "opus-5-6": (4.00, 20.00), "opus-5-5": (4.00, 20.00), "opus-5": (5.00, 25.00), "opus-4-8": (5.00, 25.00), "opus-4-7": (5.00, 25.00), "opus-4-6": (5.00, 25.00),
    "opus-4-5": (5.00, 25.00), "opus-4-1": (15.00, 75.00), "opus-4": (15.00, 75.00),
    "sonnet-5-6": (2.00, 10.00), "sonnet-5-5": (2.00, 10.00), "sonnet-5": (2.00, 10.00), "sonnet-4-6": (3.00, 15.00), "sonnet-4-5": (3.00, 15.00), "sonnet-4": (3.00, 15.00),
    "sonnet-3-7": (3.00, 15.00), "sonnet-3-5": (3.00, 15.00),
    "haiku-5-5": (0.10, 0.50), "haiku-4-5": (1.00, 5.00), "haiku-3-5": (0.80, 4.00), "haiku-3": (0.25, 1.25),
}
LONG_PROMPT = {"haiku-5-5": 100_000}             # above this many input tokens the price is higher; a step's total cannot say which calls were


def _plain(model):
    m = (model or "").lower().split("/")[-1]                                       # "openai/gpt-4o" is gpt-4o
    m = re.sub(r"^(?:(?:[a-z]{2}|apac|global)\.)?(?:anthropic|meta|mistral|google)\.", "", m)
    m = re.sub(r"(?:[-@]\d{8}|-\d{4}-\d{2}-\d{2}|-\d{4}|-00\d|-latest|-instruct|-v\d+(?::\d+)?)+$", "", m)
    return "gpt-3.5" if m == "gpt-3.5-turbo" else "flash" if m == "gemini-flash" else m


def _claude(m):
    """"claude-sonnet-4.5" and "claude-3-7-sonnet" as "sonnet-4-5" and "sonnet-3-7"; "" for another maker's model."""
    if not m.startswith("claude-"):
        return ""
    m = m[7:].replace(".", "-")
    m = re.sub(r"^(\d(?:-\d)?)-(haiku|sonnet|opus)$", r"\2-\1", m)
    return re.sub(r"-0$", "", m)


def price_of(model):
    m = _plain(model)
    return CLAUDE.get(_claude(m)) if m.startswith("claude-") else {name: (i, o) for name, i, o in PRICES}.get(m)


def estimate(model, tin, tout):
    p = price_of(model)
    if not p or not (tin or tout) or (tin or 0) > LONG_PROMPT.get(_claude(_plain(model)), float("inf")):
        return None
    return round(((tin or 0) * p[0] + (tout or 0) * p[1]) / 1_000_000, 6)


def cost_of(reported, model, tin, tout):
    """{"value", "source"}: the product's own number wins; else an estimate from the model's price; else not reported."""
    if reported is not None:
        return {"value": round(float(reported), 6), "source": "reported"}
    e = estimate(model, tin, tout)
    return {"value": e, "source": "estimated"} if e is not None else {"value": None, "source": "not reported"}


def _clip(t, n=TEXT_MAX):
    t = redact(str(t or ""), n + 50)
    return t[:n]


def node(nid, label, agent="", kind="agent", status="waiting"):
    return {"id": str(nid), "label": label, "agent": agent, "kind": kind, "status": status, "started": None, "seconds": None,
            "input": {"text": "", "from": [], "files": []}, "output": {"text": "", "files": []}, "calls": [], "models": [],
            "tokens": {"in": 0, "out": 0}, "cost": {"value": None, "source": "not reported"}, "findings": [], "judge": None, "expects": "", "shot": "", "note": ""}


def new(kind, name, project, item="", run=""):
    return {"id": time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:4], "kind": kind, "name": name, "project": project, "item": item, "run": run,
            "started": int(time.time()), "ended": None, "status": "running", "nodes": [], "edges": [], "totals": {}, "atlas_ai": None, "notes": []}


def chain(nodes):
    """Edges for steps that hand their output to the next one, in order."""
    return [[a["id"], b["id"]] for a, b in zip(nodes, nodes[1:])]


def totals(tr):
    n = tr["nodes"]
    costs = [x["cost"] for x in n if x["cost"]["value"] is not None]
    src = {c["source"] for c in costs}
    unknown = sum(1 for x in n if x["cost"]["source"] == "partial" or x["cost"]["value"] is None and (x["models"] or x["tokens"]["in"] or x["tokens"]["out"]))
    t0 = [x["started"] for x in n if x["started"]]
    return {"steps": len(n), "done": sum(x["status"] == "done" for x in n), "failed": sum(x["status"] == "failed" for x in n),
            "running": next((x["label"] for x in n if x["status"] == "running"), ""), "waiting_person": next((x["label"] for x in n if x["status"] == "gate"), ""),
            "seconds": round(sum(x["seconds"] or 0 for x in n), 1), "wall": round((tr["ended"] or time.time()) - min(t0), 1) if t0 else None,
            "tokens_in": sum(x["tokens"]["in"] or 0 for x in n), "tokens_out": sum(x["tokens"]["out"] or 0 for x in n),
            "llm_calls": sum(1 for x in n for c in x["calls"] if c.get("tokens") or c.get("models")), "calls": sum(len(x["calls"]) for x in n),
            "cost": round(sum(c["value"] for c in costs), 6) if costs else None,
            "cost_source": "not reported" if not costs else f"partial: {unknown} step(s) with AI use have no cost" if unknown else ("reported" if src == {"reported"} else "estimated" if src == {"estimated"} else "partly estimated"),
            "models": sorted({m for x in n for m in x["models"]})}


def finish(tr, status=None):
    tr["status"] = status or tr["status"]
    if tr["status"] != "running" and not tr["ended"]:
        tr["ended"] = int(time.time())
    tr["totals"] = totals(tr)
    return tr


# ------------------------------------------------------------------ staged workflows (agentrun.run_workflow)
def _stage_key(label):
    return re.sub(r"^\s*(where it stands:\s*)?(\d+\.\s*)?", "", str(label or ""), flags=re.I).strip().lower()


def _calls(raw):
    out = []
    for c in raw or []:
        tok = c.get("tokens") or {}
        models = c.get("models") or []
        out.append({"t": c.get("t"), "method": c.get("method", ""), "path": c.get("path") or c.get("norm", ""), "status": c.get("status"),
                    "models": models, "tokens": {"in": tok.get("in", 0), "out": tok.get("out", 0)} if tok else {},
                    "cost": estimate(models[0] if models else "", tok.get("in"), tok.get("out")), "req": _clip(c.get("req"), 600), "resp": _clip(c.get("resp"), 600)})
    return out


def stage_node(res, nid=None):
    """One finished stage (a run of agentrun's close_stage) as a node."""
    label = re.sub(r"^\s*where it stands:\s*", "", res.get("label", ""), flags=re.I)
    n = node(nid or _stage_key(label) or res.get("key"), label, kind="stage")
    n["started"], n["seconds"] = res.get("started"), res.get("seconds")
    n["output"]["text"] = _clip(res.get("answer"))
    n["calls"] = _calls(res.get("calls"))
    n["models"] = res.get("models") or sorted({m for c in n["calls"] for m in c["models"]})
    tok = res.get("tokens") or {}
    n["tokens"] = {"in": tok.get("in", 0), "out": tok.get("out", 0)}
    reported = next((v for k, v in (res.get("usage_delta") or {}).items() if re.search(r"cost|spend|usd|amount", k, re.I) and isinstance(v, (int, float)) and v > 0), None)
    n["cost"] = cost_of(reported, n["models"][0] if n["models"] else "", n["tokens"]["in"], n["tokens"]["out"])
    if n["cost"]["source"] != "reported" and any(c["cost"] for c in n["calls"]):
        unpriced = any(c["cost"] is None and (c["models"] or c["tokens"]) for c in n["calls"])          # then the sum is only part of the cost
        n["cost"] = {"value": round(sum(c["cost"] or 0 for c in n["calls"]), 6), "source": "partial" if unpriced else "estimated"}
    n["findings"] = [{"title": f.get("title", ""), "detail": f.get("detail", ""), "priority": f.get("priority", "")} for f in res.get("findings") or []]
    n["note"] = res.get("note", "")
    gate = any("gate" in (f.get("symptom", "") + f.get("title", "")).lower() for f in res.get("findings") or [])
    bad = [f for f in res.get("findings") or [] if f.get("priority") in ("P0", "P1", "P2") and not gate]
    n["status"] = "gate" if gate else "failed" if bad or not res.get("settled", True) else "done"
    return n


def from_workflow(project, item, stage_names, bt, run="", name=""):
    """A trace from a workflow batch. Every stage the page shows is a node (not reached yet = waiting); each stage gets the one before it's output."""
    tr = new("workflow", name or (bt.get("entry") or {}).get("label") or "Workflow", project, item, run)
    tr["started"] = bt.get("started") or tr["started"]
    tr["batch"] = bt.get("id", "")
    names = [x for x in stage_names or []] or [re.sub(r"^\s*where it stands:\s*", "", r.get("label", ""), flags=re.I) for r in bt.get("runs", [])]
    by = {}
    for r in bt.get("runs", []):
        by[_stage_key(r.get("label"))] = r                       # a later try of the same stage replaces the earlier one
    nodes = []
    for i, nm in enumerate(names):
        k = _stage_key(nm)
        r = by.get(k)
        n = stage_node(r, k) if r else node(k, re.sub(r"^\s*\d+\.\s*", "", nm), kind="stage")
        n["label"] = re.sub(r"^\s*\d+\.\s*", "", nm) or n["label"]
        if r and r.get("has_shot") and bt.get("id"):
            n["shot"] = f"/api/batch-shot?bid={bt['id']}&n={r.get('n')}"
        if i and nodes:
            n["input"] = {"text": nodes[-1]["output"]["text"][:4000], "from": [nodes[-1]["id"]], "files": []}
        nodes.append(n)
    extra = [r for k, r in by.items() if k not in {x["id"] for x in nodes}]
    nodes += [stage_node(r) for r in extra]
    tr["nodes"], tr["edges"] = nodes, chain(nodes)
    tr["notes"] = list(bt.get("notes") or [])[:6]
    reached = [n for n in nodes if n["status"] != "waiting"]
    status = "gate" if any(n["status"] == "gate" for n in nodes) or any("human gate" in x.lower() for x in tr["notes"]) else "failed" if any(n["status"] == "failed" for n in nodes) else "done" if reached else "stopped"
    if status == "gate" and not any(n["status"] == "gate" for n in nodes):
        nxt = next((n for n in nodes if n["status"] == "waiting"), None)
        if nxt:
            nxt["status"], nxt["note"] = "gate", "waiting for a person to approve"
    tr["ended"] = int((bt.get("started") or time.time()) + sum(r.get("seconds") or 0 for r in bt.get("runs", [])))
    return finish(tr, status)


def first_inputs(tr, inputs):
    """The files and values given to the first stage."""
    if tr["nodes"]:
        files = [p.split("/")[-1].split("\\")[-1] for i in inputs or [] for p in (i.get("paths") or [])]
        vals = [f"{i.get('label') or i.get('name')}: {i.get('value')}" for i in inputs or [] if i.get("value") and i.get("kind") != "file" and i.get("name") not in ("target", "overwrite", "resume", "stop_after")]
        tr["nodes"][0]["input"] = {"text": "\n".join(vals), "from": [], "files": files}
    return tr


# ------------------------------------------------------------------ playbooks (playbooks.execute)
STATUS_MAP = [(r"^(succeeded|success|completed?|done|finished|passed|approved)$", "done"), (r"^(failed|failure|error(ed)?|cancell?ed|aborted|rejected|timed_?out)$", "failed"),
              (r"running|in_progress|active|started|processing", "running"), (r"wait|pending_approval|awaiting|needs_|blocked_on", "gate"),
              (r"^(skipped|not_?needed|bypassed)$", "skipped")]


def _state(s, kind=""):
    s = str(s or "").lower()
    for rx, st in STATUS_MAP:
        if re.search(rx, s):
            return "gate" if st == "gate" or (kind == "gate" and st == "running") else st
    return "waiting"


def from_playbook(project, item, pb, rec, run=""):
    """A trace from a playbook definition (every step, also not reached) and a run record (playbooks.execute or a live poll)."""
    tr = new("playbook", pb.get("name") or pb.get("key") or "Playbook", project, item, run)
    tr["started"] = int(rec.get("started") or tr["started"])
    tr["run_id"] = rec.get("run_id", "")
    done = {str(s.get("id")): s for s in rec.get("steps") or []}
    nodes = []
    for d in pb.get("steps") or []:
        n = node(d["id"], d.get("label") or d["id"], d.get("agent", ""), "gate" if d.get("type") == "gate" else "agent")
        n["expects"] = d.get("expects", "")[:1500]
        nodes.append(n)
    known = {n["id"] for n in nodes}
    for s in rec.get("steps") or []:
        if str(s.get("id")) not in known:
            nodes.append(node(s.get("id"), s.get("label") or s.get("id"), s.get("agent", ""), "gate" if s.get("type") == "gate" else "agent"))
    for n in nodes:
        s = done.get(n["id"])
        if not s:
            continue
        n["status"] = _state(s.get("status"), n["kind"])
        n["agent"] = n["agent"] or s.get("agent", "")
        n["started"] = _epoch(s.get("started_at"))
        n["seconds"] = s.get("seconds")
        n["input"] = {"text": _clip(s.get("input")), "from": [], "files": [], "how": s.get("input_from", "")}
        n["output"] = {"text": _clip(s.get("output")), "files": s.get("files") or []}
        u = s.get("usage") or {}
        n["tokens"] = {"in": u.get("in") or 0, "out": u.get("out") or 0}
        n["models"] = [u["model"]] if u.get("model") else []
        n["cost"] = cost_of(u.get("cost"), u.get("model") or "", u.get("in"), u.get("out"))
        if u.get("in") or u.get("out") or u.get("model"):
            n["calls"] = [{"t": 0, "method": "model", "path": u.get("model") or "model call", "status": "", "models": n["models"], "tokens": dict(n["tokens"]), "cost": n["cost"]["value"], "req": "", "resp": ""}]
        if s.get("error"):
            n["findings"].append({"title": "The step reported an error", "detail": s["error"], "priority": "P1"})
        if s.get("judge"):
            n["judge"] = s["judge"]
        if s.get("attempts") and int(s.get("attempts") or 0) > 1:
            n["note"] = f"tried {s['attempts']} times"
    edges = [[a, b] for a, b in pb.get("edges") or [] if a in {n["id"] for n in nodes} and b in {n["id"] for n in nodes}]
    tr["nodes"], tr["edges"] = nodes, edges or chain(nodes)
    for n in nodes:
        n["input"]["from"] = [a for a, b in tr["edges"] if b == n["id"]]
    tr["notes"] = list(rec.get("notes") or [])[:6]
    end = rec.get("end") or ""
    status = "running" if not end else "gate" if end == "waiting for you" or any(n["status"] == "gate" for n in nodes) else "failed" if end != "finished" or _state(rec.get("status")) == "failed" else "done"
    if rec.get("seconds"):
        tr["ended"] = int(tr["started"] + rec["seconds"])
    run_u = rec.get("run_usage") or {}
    finish(tr, status)
    if run_u.get("cost") is not None and tr["totals"]["cost_source"] != "reported":
        tr["totals"]["cost"], tr["totals"]["cost_source"] = run_u["cost"], "reported"
    return tr


def _epoch(v):
    if isinstance(v, (int, float)):
        return int(v)
    try:
        import datetime
        return int(datetime.datetime.fromisoformat(str(v).replace("Z", "+00:00")).timestamp())
    except (ValueError, TypeError):
        return None


# ------------------------------------------------------------------ Atlas's own AI during the run
def atlas_ai(cdir, start, end):
    """Calls Atlas itself made to its AI while the run went on (judging outputs, diagnosing), from the project's AI log."""
    rows = []
    f = Path(cdir) / "ai_log.jsonl"
    if f.exists():
        for line in f.read_text(encoding="utf-8", errors="replace").splitlines()[-3000:]:
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if start <= int(r.get("at") or 0) <= (end or time.time()) + 5:
                rows.append(r)
    if not rows:
        return None
    return {"calls": len(rows), "tokens_in": sum(int(r.get("tokens_in") or 0) for r in rows), "tokens_out": sum(int(r.get("tokens_out") or 0) for r in rows),
            "cost": round(sum(float(r.get("cost_usd") or 0) for r in rows), 4), "models": sorted({m.get("model", "") for r in rows for m in r.get("models") or [] if isinstance(m, dict)} - {""}),
            "what": [str(r.get("what") or r.get("job") or "")[:80] for r in rows[:8]]}


# ------------------------------------------------------------------ two runs side by side
def _sim(a, b):
    if not a and not b:
        return 1.0
    return round(difflib.SequenceMatcher(None, a[:6000], b[:6000], autojunk=False).ratio(), 3)


def _diff(a, b, n=80):
    out = []
    for line in difflib.unified_diff(a.splitlines(), b.splitlines(), lineterm="", n=1):
        if line.startswith(("---", "+++")):
            continue
        out.append(line)
        if len(out) >= n:
            out.append("… (more changes)")
            break
    return out


def _order(tr):
    """Node ids in hand-over order (a node after every node that feeds it)."""
    ids = [n["id"] for n in tr["nodes"]]
    preds = {i: {a for a, b in tr["edges"] if b == i} for i in ids}
    done, out = set(), []
    while len(out) < len(ids):
        ready = [i for i in ids if i not in done and preds[i] <= done] or [next(i for i in ids if i not in done)]
        for i in ready:
            done.add(i)
            out.append(i)
    return out


def compare(a, b, same_at=0.98):
    """What changed from run a to run b, node by node. kind: same | changed (first) | ripple (changed after an earlier change) |
    absorbed (same although something before it changed) | new | gone | not run."""
    na, nb = {n["id"]: n for n in a["nodes"]}, {n["id"]: n for n in b["nodes"]}
    order = _order(b) + [i for i in _order(a) if i not in nb]
    up = {i: {x for x, y in (b["edges"] if i in nb else a["edges"]) if y == i} for i in order}
    changed, rows = set(), []
    for i in order:
        x, y = na.get(i), nb.get(i)
        before = {j for j in changed if j in _ancestors(i, up)}
        if not x or not y:
            kind = "new" if y else "gone"
            sim, diff = None, []
        elif x["status"] == "waiting" or y["status"] == "waiting":
            kind, sim, diff = "not run", None, []
        else:
            sim = _sim(x["output"]["text"], y["output"]["text"])
            diff = [] if sim >= 1 else _diff(x["output"]["text"], y["output"]["text"])
            if sim >= same_at:
                kind = "absorbed" if before else "same"
            else:
                kind = "ripple" if before else "changed"
                changed.add(i)
            in_sim = _sim(x["input"]["text"], y["input"]["text"])
        rows.append({"id": i, "label": (y or x)["label"], "kind": kind, "similarity": sim, "diff": diff, "because_of": sorted(before),
                     "input_similarity": in_sim if x and y and kind not in ("not run",) else None,
                     "status": [x["status"] if x else None, y["status"] if y else None],
                     "tokens": [(x["tokens"]["in"] + x["tokens"]["out"]) if x else None, (y["tokens"]["in"] + y["tokens"]["out"]) if y else None],
                     "cost": [x["cost"]["value"] if x else None, y["cost"]["value"] if y else None],
                     "seconds": [x["seconds"] if x else None, y["seconds"] if y else None]})
    first = [r for r in rows if r["kind"] == "changed"]
    rip = [r for r in rows if r["kind"] == "ripple"]
    absorbed = [r for r in rows if r["kind"] == "absorbed"]
    lines = []
    if not first:
        lines.append("Every step gave the same output in both runs." if not any(r["kind"] in ("new", "gone") for r in rows) else "The steps are not the same in both runs.")
    for r in first:
        lines.append(f"“{r['label']}” gave a different output ({round((1 - (r['similarity'] or 0)) * 100)}% changed)" + (" although its input was the same: this step itself behaves differently." if (r["input_similarity"] or 0) >= same_at else " because its input changed."))
    if rip:
        lines.append("Changed after that: " + ", ".join(f"“{r['label']}”" for r in rip) + ".")
    if absorbed:
        lines.append("Stayed the same although an earlier step changed: " + ", ".join(f"“{r['label']}”" for r in absorbed) + ".")
    return {"a": _head(a), "b": _head(b), "rows": rows, "summary": lines}


def _ancestors(i, up, seen=None):
    seen = set() if seen is None else seen
    for p in up.get(i, ()):
        if p not in seen:
            seen.add(p)
            _ancestors(p, up, seen)
    return seen


def _head(tr):
    return {"id": tr["id"], "name": tr["name"], "started": tr["started"], "status": tr["status"], "totals": tr.get("totals") or {}}


# ------------------------------------------------------------------ storage
def folder(cdir):
    f = Path(cdir) / "traces"
    f.mkdir(parents=True, exist_ok=True)
    return f


def save(cdir, tr):
    if not tr.get("totals"):
        tr["totals"] = totals(tr)
    save_json(folder(cdir) / f"{tr['id']}.json", tr)
    old = sorted(folder(cdir).glob("*.json"))[:-KEEP]
    for f in old:
        f.unlink(missing_ok=True)
    return tr


def get(cdir, tid):
    return load_json(folder(cdir) / (re.sub(r"[^A-Za-z0-9-]", "", tid or "") + ".json"), None)


def index(cdir):
    out = []
    for f in sorted(folder(cdir).glob("*.json"), reverse=True):
        tr = load_json(f, None)
        if tr:
            out.append({**_head(tr), "kind": tr["kind"], "item": tr.get("item", ""), "steps": len(tr["nodes"])})
    return out


# ------------------------------------------------------------------ while the run goes on
class Live:
    """Keeps one trace file up to date while a run goes on, so the page can draw it live. Every change is saved at once
    (a stage starts or ends rarely, and a playbook poll changes it only when a step changes)."""

    def __init__(self, cdir, tr):
        self.cdir, self.tr = cdir, tr
        save(cdir, tr)

    def start(self, label):
        """A stage / step began: it is the running one."""
        k = _stage_key(label)
        for n in self.tr["nodes"]:
            if n["id"] == k or _stage_key(n["label"]) == k:
                if n["status"] in ("waiting", "gate"):
                    n["status"], n["started"] = "running", int(time.time())
            elif n["status"] == "running":
                n["status"] = "done"
        self.save()

    def stage_done(self, res):
        """A workflow stage finished (agentrun's close_stage result)."""
        new_n = stage_node(res)
        k = new_n["id"]
        for i, n in enumerate(self.tr["nodes"]):
            if n["id"] == k or _stage_key(n["label"]) == k:
                new_n["id"], new_n["label"], new_n["input"] = n["id"], n["label"], n["input"]
                self.tr["nodes"][i] = new_n
                if i + 1 < len(self.tr["nodes"]) and self.tr["nodes"][i + 1]["status"] == "waiting":
                    self.tr["nodes"][i + 1]["input"] = {"text": new_n["output"]["text"][:4000], "from": [new_n["id"]], "files": []}
                break
        else:
            self.tr["nodes"].append(new_n)
            self.tr["edges"] = chain(self.tr["nodes"])
        self.save()

    def replace(self, tr):
        """A whole new picture (a playbook poll, or the final one): it keeps this trace's id."""
        tr["id"], tr["started"] = self.tr["id"], self.tr.get("started") or tr["started"]
        self.tr = tr
        self.save()

    def save(self):
        self.tr["totals"] = totals(self.tr)
        save(self.cdir, self.tr)


def workflow_live(cdir, project, item, run, name, stage_names):
    """A live trace with every stage of the page waiting, chained in order."""
    tr = new("workflow", name, project, item, run)
    tr["nodes"] = [node(_stage_key(nm), re.sub(r"^\s*\d+\.\s*", "", nm), kind="stage") for nm in stage_names]
    tr["edges"] = chain(tr["nodes"])
    return Live(cdir, tr)
