"""The thinking part: calls Claude Code headless (`claude -p`) so it uses the user's Claude subscription, no API key needed.

Used for reading documents, turning scenarios into steps, diagnosing a failed step and answering chat questions.
Tests replace IMPL with a fake so nothing is spent.
"""
import contextlib
import json
import os
import re
import shutil
import subprocess
import threading
import time

import modelcfg

CLAUDE = shutil.which("claude") or "claude"
USAGE = {"calls": 0, "cost_usd": 0.0, "tokens_in": 0, "tokens_out": 0}
IMPL = None                                   # tests: fn(prompt, system) -> str
ENGLISH = "Always write in English, whatever language the question or the documents are in. Never use Hindi, Hinglish or any other language in your answer."
LOCK = threading.Lock()
_LOCAL = threading.local()
LIMIT_CHECK = None                            # fn(project_id): raises BrainError when the project used up its AI budget
RECORD = None                                 # fn(project_id, usage dict): remembers what one call used


@contextlib.contextmanager
def project(cid):
    """Everything asked inside this block is counted for (and limited per) this project."""
    old = getattr(_LOCAL, "cid", None)
    _LOCAL.cid = cid
    try:
        yield
    finally:
        _LOCAL.cid = old


class BrainError(RuntimeError):
    pass


def available():
    return IMPL is not None or bool(shutil.which("claude"))


def ask(prompt, system="You are a careful senior QA engineer. Be concrete and brief.", timeout=300):
    cid = getattr(_LOCAL, "cid", None)
    if LIMIT_CHECK and cid:
        LIMIT_CHECK(cid)
    system = system.rstrip() + " " + ENGLISH
    if IMPL:
        return IMPL(prompt, system)
    cmd = [CLAUDE, "-p", "--output-format", "json", "--no-session-persistence", "--system-prompt", system, "--tools="]
    if modelcfg.model():
        cmd += ["--model", modelcfg.model()]
    try:
        p = subprocess.run(cmd, input=prompt, capture_output=True, text=True, encoding="utf-8", timeout=timeout, env=modelcfg.call_env())
    except subprocess.TimeoutExpired:
        raise BrainError("the AI took too long to answer")
    except FileNotFoundError:
        raise BrainError("Claude Code is not installed on this computer, so the AI part is unavailable")
    try:
        d = json.loads(p.stdout)
    except Exception:
        raise BrainError(modelcfg.explain((p.stderr or p.stdout or "no answer").strip()))
    if d.get("is_error"):
        raise BrainError(modelcfg.explain(d.get("result")))
    u = d.get("usage") or {}
    with LOCK:
        USAGE["calls"] += 1
        USAGE["cost_usd"] += float(d.get("total_cost_usd") or 0)
        USAGE["tokens_in"] += int(u.get("input_tokens") or 0) + int(u.get("cache_creation_input_tokens") or 0) + int(u.get("cache_read_input_tokens") or 0)
        USAGE["tokens_out"] += int(u.get("output_tokens") or 0)
    mu = d.get("modelUsage") or {}
    models = [{"model": m, "in": int(v.get("inputTokens") or 0), "out": int(v.get("outputTokens") or 0), "cache_read": int(v.get("cacheReadInputTokens") or 0),
               "cache_write": int(v.get("cacheCreationInputTokens") or 0), "thinking": int(v.get("thinkingTokens") or 0), "cost_usd": float(v.get("costUSD") or 0)} for m, v in mu.items()]
    model = ", ".join(x["model"] for x in models) or str(d.get("model") or "") or (modelcfg.model())
    what = getattr(_LOCAL, "what", None) or " ".join(prompt.strip().split())[:80]
    if RECORD and cid:
        RECORD(cid, {"model": model, "models": models, "what": what, "prompt": prompt.strip()[:600], "ms": int(d.get("duration_ms") or 0), "api_ms": int(d.get("duration_api_ms") or 0),
                     "turns": int(d.get("num_turns") or 0), "stop": str(d.get("stop_reason") or ""), "session": str(d.get("session_id") or ""), "asked_model": os.environ.get("ATLAS_MODEL") or "default",
                     "cost_usd": float(d.get("total_cost_usd") or 0),
                     "tokens_in": int(u.get("input_tokens") or 0) + int(u.get("cache_creation_input_tokens") or 0) + int(u.get("cache_read_input_tokens") or 0),
                     "tokens_out": int(u.get("output_tokens") or 0)})
    return str(d.get("result") or "")


def test_connection():
    """One tiny question with the saved settings. Returns what was used, so the tester can see the key and model really work."""
    t0 = time.time()
    before = dict(USAGE)
    out = ask("Reply with the single word OK.", "You answer with one word.", timeout=90)
    return {"ok": True, "answer": out.strip()[:40], "mode": modelcfg.mode(), "model": modelcfg.model() or "(default of the account)", "seconds": round(time.time() - t0, 1),
            "tokens": (USAGE["tokens_in"] - before["tokens_in"]) + (USAGE["tokens_out"] - before["tokens_out"]), "cost_usd": round(USAGE["cost_usd"] - before["cost_usd"], 5)}


def _json_in(text):
    t = text.strip()
    m = re.search(r"```(?:json)?\s*([\s\S]*?)```", t)
    if m:
        t = m.group(1).strip()
    for o, c in (("{", "}"), ("[", "]")):
        a, b = t.find(o), t.rfind(c)
        if a != -1 and b > a:
            try:
                return json.loads(t[a:b + 1])
            except Exception:
                continue
    raise ValueError("no JSON found")


def ask_json(prompt, system="You are a careful senior QA engineer.", timeout=420):
    """Ask for JSON only; one repair attempt if the answer is not valid JSON."""
    out = ask(prompt + "\n\nAnswer with ONE valid JSON value only. No prose, no markdown.", system, timeout)
    try:
        return _json_in(out)
    except ValueError:
        out = ask("Your previous answer was not valid JSON. Return ONLY the corrected JSON, nothing else.\n\n" + out[:12000], system, timeout)
        return _json_in(out)
