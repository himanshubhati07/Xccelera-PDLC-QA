"""The thinking part: calls Claude Code headless (`claude -p`) so it uses the user's Claude subscription, no API key needed.

Used for reading documents, turning scenarios into steps, diagnosing a failed step and answering chat questions.
Tests replace IMPL with a fake so nothing is spent.
"""
import contextlib
import json
import re
import shutil
import subprocess
import sys
import threading
import time

import core
import modelcfg

CLAUDE = shutil.which("claude") or "claude"
USAGE = {"calls": 0, "cost_usd": 0.0, "tokens_in": 0, "tokens_out": 0}
IMPL = None                                   # tests: fn(prompt, system) -> str
ENGLISH = "Always write in English, whatever language the question or the documents are in. Never use Hindi, Hinglish or any other language in your answer."
LOCK = threading.Lock()
_LOCAL = threading.local()
LIMIT_CHECK = None                            # fn(project_id): raises BrainError when the project used up its AI budget
RECORD = None                                 # fn(project_id, usage dict): remembers what one call used
CACHE = None                                  # (get(project_id, key) -> text|None, put(project_id, key, text)): reused answers
CANCEL = None                                 # fn(project_id) -> True once the tester pressed Stop: an AI call in flight is ended, not waited out
_BUSY = {}                                    # project id -> {thread id: when it started waiting for the AI}
CACHED_JOBS = ("judge",)                      # only the judge: the same question, expected answer and product answer always deserve the same verdict.
                                              # Writing and page work are never reused: a rebuilt suite or a repaired test must be thought out again.


@contextlib.contextmanager
def project(cid):
    """Everything asked inside this block is counted for (and limited per) this project."""
    old = getattr(_LOCAL, "cid", None)
    _LOCAL.cid = cid
    try:
        yield
    finally:
        _LOCAL.cid = old


def busy(cid):
    """Since when this project has been waiting for an AI answer (the longest wait), or None."""
    with LOCK:
        d = _BUSY.get(cid)
        return min(d.values()) if d else None


@contextlib.contextmanager
def nowait():
    """A call somebody is watching in the chat: a blocked provider raises at once instead of stopping to ask (which would freeze the chat itself)."""
    old = getattr(_LOCAL, "nowait", False)
    _LOCAL.nowait = True
    try:
        yield
    finally:
        _LOCAL.nowait = old


def _cancelled():
    cid = getattr(_LOCAL, "cid", None)
    return bool(CANCEL and cid and not getattr(_LOCAL, "nowait", False) and CANCEL(cid))


def _kill(p):
    """End the AI program and everything it started."""
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True, **NO_WINDOW)
    p.kill()


def _run_cli(cmd, prompt, env, timeout):
    """subprocess.run that gives up as soon as the tester presses Stop."""
    kw = {"text": True, "encoding": "utf-8", "env": env, **NO_WINDOW}
    if not (CANCEL and getattr(_LOCAL, "cid", None)):
        return subprocess.run(cmd, input=prompt, capture_output=True, timeout=timeout, **kw)
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **kw)
    end, send = time.time() + timeout, prompt
    while True:
        try:
            out, err = p.communicate(input=send, timeout=1)
            return subprocess.CompletedProcess(cmd, p.returncode, out, err)
        except subprocess.TimeoutExpired:
            send = None                                       # already handed over
            stop = _cancelled()
            if stop or time.time() > end:
                _kill(p)
                p.communicate()
                if stop:
                    raise core.JobStopped("Stopped by you")
                raise subprocess.TimeoutExpired(cmd, timeout)


class BrainError(RuntimeError):
    pass


class BrainBlocked(BrainError):
    """The provider cannot be used right now: no credit left, or the key was refused. The job should pause, not fail."""
    def __init__(self, msg, kind, prov=""):
        super().__init__(msg)
        self.kind, self.prov = kind, prov


BLOCK_HOOK = None                             # fn(project_id, provider, job, kind, message) -> "retry" | "stop": asks the tester what to do and waits


def available(job="write"):
    """True when the provider chosen for this job can be called: a saved OpenAI/OpenRouter key works over the web, the
    Claude providers need the claude program. (It used to ask only for the claude program, so an OpenAI-only setup looked
    like “no AI”.) Nothing is sent: only the settings are read."""
    if IMPL is not None:
        return True
    try:
        prov, _model, _key = modelcfg.route(job)
    except RuntimeError:
        return False
    return prov in ("openai", "openrouter") or bool(shutil.which("claude"))


JOB_OF = {"aieval.ai_judge": "judge", "judge.judge": "judge", "driver": "pages", "pageread": "pages", "explorer_ext": "pages", "playbooks": "judge", "studio.repair_item": "pages", "studio._diagnose": "pages"}


def _job():
    """What kind of work is being asked, from the function that asked (so no call site has to say it)."""
    f = sys._getframe(1)
    while f:
        mod = f.f_globals.get("__name__", "")
        if mod not in ("brain", "modelcfg"):
            return JOB_OF.get(f"{mod}.{f.f_code.co_name}") or JOB_OF.get(mod) or "write"
        f = f.f_back
    return "write"


def _fail(prov, raw):
    kind = modelcfg.classify(raw)
    msg = modelcfg.explain(raw)
    return BrainBlocked(msg, kind, prov) if kind in ("credit", "auth") and prov != "login" else BrainError(msg)


# Windows: the server runs without a console (started by Windows itself, so closing the editor does not close it). Claude Code started from
# such a process gets a console of its own that Windows closes after a few seconds, which ends every longer AI answer with nothing.
# A console without a window stays for as long as the answer takes.
NO_WINDOW = {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}


# the model Claude Code uses on its own may not be usable (it needs extra credits, it was withdrawn): every call would fail while others work
MODEL_GONE = re.compile(r"requires usage credits|switch to another model|model.{0,60}(not found|does not exist|invalid|not available|no longer)", re.I)
FALLBACK = {}                                 # {"model": the one that works}: remembered until the server restarts
NOTICE = None                                 # fn(project_id, text): say once what was switched


def _cli(prov, key, model, prompt, system, timeout):
    """A call on the model chosen in Model configuration, or on the computer's default. When nobody chose one and the default cannot be used,
    the next one that works is taken; a model the tester chose is never swapped."""
    own = model or (FALLBACK.get("model", "") if prov == "login" else "")
    try:
        return _cli_once(prov, key, own, prompt, system, timeout)
    except BrainError as exc:
        if model or own or prov != "login" or not MODEL_GONE.search(str(exc)):
            raise
        for other in ("sonnet", "opus", "haiku"):
            try:
                out = _cli_once(prov, key, other, prompt, system, timeout)
            except BrainError as again:
                if MODEL_GONE.search(str(again)):
                    continue
                raise
            FALLBACK["model"] = other
            if NOTICE and getattr(_LOCAL, "cid", None):
                NOTICE(_LOCAL.cid, f"The AI model this computer uses by default cannot be used right now (“{str(exc)[:160]}”), so I use {other.title()} instead. "
                                   "You can pick another one in Model configuration.")
            return out
        raise


def _cli_once(prov, key, model, prompt, system, timeout):
    """Claude Code headless. For a key or token it runs with its own empty Claude home, so the login of this computer is never used."""
    cmd = [CLAUDE, "-p", "--output-format", "json", "--no-session-persistence", "--system-prompt", system, "--tools="]
    if model:
        cmd += ["--model", model]
    try:
        p = _run_cli(cmd, prompt, modelcfg.cli_env(prov, key), timeout)
    except subprocess.TimeoutExpired:
        raise BrainError("the AI took too long to answer")
    except FileNotFoundError:
        raise BrainError("Claude Code is not installed on this computer, so this choice is unavailable")
    try:
        d = json.loads(p.stdout)
    except Exception:
        raise _fail(prov, (p.stderr or p.stdout or "no answer").strip())
    if d.get("is_error"):
        raise _fail(prov, d.get("result"))
    u = d.get("usage") or {}
    mu = d.get("modelUsage") or {}
    models = [{"model": m, "in": int(v.get("inputTokens") or 0), "out": int(v.get("outputTokens") or 0), "cache_read": int(v.get("cacheReadInputTokens") or 0),
               "cache_write": int(v.get("cacheCreationInputTokens") or 0), "thinking": int(v.get("thinkingTokens") or 0), "cost_usd": float(v.get("costUSD") or 0)} for m, v in mu.items()]
    meta = {"models": models, "ms": int(d.get("duration_ms") or 0), "api_ms": int(d.get("duration_api_ms") or 0), "turns": int(d.get("num_turns") or 0), "stop": str(d.get("stop_reason") or ""),
            "session": str(d.get("session_id") or ""), "cost_usd": float(d.get("total_cost_usd") or 0),
            "tokens_in": int(u.get("input_tokens") or 0) + int(u.get("cache_creation_input_tokens") or 0) + int(u.get("cache_read_input_tokens") or 0), "tokens_out": int(u.get("output_tokens") or 0)}
    return str(d.get("result") or ""), meta


def _http(prov, key, model, prompt, system, timeout):
    t0 = time.time()
    try:
        text, u, cost, used = modelcfg.http_chat(prov, key, model, system, prompt, timeout)
    except RuntimeError as e:
        raise _fail(prov, e)
    ms = int((time.time() - t0) * 1000)
    return text, {"models": [{"model": used, "in": u["in"], "out": u["out"], "cache_read": 0, "cache_write": 0, "thinking": 0, "cost_usd": float(cost or 0)}], "ms": ms, "api_ms": ms, "turns": 1,
                  "stop": "", "session": "", "cost_usd": float(cost or 0), "tokens_in": u["in"], "tokens_out": u["out"]}


def ask_with(prov, key, model, prompt, system, timeout=300):
    """One call to a chosen provider (used to try a key). Returns the answer text."""
    return (_http if prov in ("openai", "openrouter") else _cli)(prov, key, model, prompt, system, timeout)[0]


def ask(prompt, system="You are a careful senior QA engineer. Be concrete and brief.", timeout=300):
    cid = getattr(_LOCAL, "cid", None)
    if LIMIT_CHECK and cid:
        LIMIT_CHECK(cid)
    system = system.rstrip() + " " + ENGLISH
    if IMPL:
        return IMPL(prompt, system)
    if _cancelled():
        raise core.JobStopped("Stopped by you")
    job = _job()
    ckey = None
    if CACHE and cid and job in CACHED_JOBS:
        try:
            prov0, model0, _k = modelcfg.route(job)
            import hashlib
            ckey = "ai:" + hashlib.sha256("\x00".join((job, prov0, model0, system, prompt)).encode("utf-8")).hexdigest()
            hit = CACHE[0](cid, ckey)
        except Exception:                                             # noqa: BLE001  no cache is fine: the call is simply made
            ckey, hit = None, None
        if hit is not None:
            with LOCK:
                USAGE["cache_hits"] = USAGE.get("cache_hits", 0) + 1
            if RECORD:
                RECORD(cid, {"model": model0 or prov0, "models": [], "what": "reused an earlier verdict (same question and same answer)", "prompt": prompt.strip()[:600],
                             "ms": 0, "api_ms": 0, "turns": 0, "stop": "reused", "session": "", "asked_model": model0, "job": job, "provider": prov0, "cost_usd": 0.0,
                             "tokens_in": 0, "tokens_out": 0, "reused": True})
            return hit
    for _round in range(20):                                          # a blocked provider pauses the job here; after the tester's answer the SAME call is tried again
        try:
            prov, model, key = modelcfg.route(job)
        except RuntimeError as e:
            raise BrainError(str(e))
        tid = threading.get_ident()
        try:
            with LOCK:
                _BUSY.setdefault(cid or "", {})[tid] = time.time()
            try:
                text, meta = (_http if prov in ("openai", "openrouter") else _cli)(prov, key, model, prompt, system, timeout)
            finally:
                with LOCK:
                    _BUSY.get(cid or "", {}).pop(tid, None)
            if prov != "login":
                modelcfg.mark_ok(prov)
            break
        except BrainBlocked as e:
            modelcfg.mark_bad(e.prov, e.kind, str(e))
            if getattr(_LOCAL, "nowait", False) or not (BLOCK_HOOK and cid and BLOCK_HOOK(cid, e.prov, job, e.kind, str(e)) == "retry"):
                raise
    else:
        raise BrainError("the AI provider stayed unavailable")
    with LOCK:
        USAGE["calls"] += 1
        USAGE["cost_usd"] += meta["cost_usd"]
        USAGE["tokens_in"] += meta["tokens_in"]
        USAGE["tokens_out"] += meta["tokens_out"]
    used = ", ".join(x["model"] for x in meta["models"]) or model
    what = getattr(_LOCAL, "what", None) or " ".join(prompt.strip().split())[:80]
    if RECORD and cid:
        RECORD(cid, {"model": used, "models": meta["models"], "what": what, "prompt": prompt.strip()[:600], "ms": meta["ms"], "api_ms": meta["api_ms"], "turns": meta["turns"], "stop": meta["stop"],
                     "session": meta["session"], "asked_model": model, "job": job, "provider": prov, "cost_usd": meta["cost_usd"], "tokens_in": meta["tokens_in"], "tokens_out": meta["tokens_out"]})
    if ckey and text.strip():
        try:
            CACHE[1](cid, ckey, text)
        except Exception:                                             # noqa: BLE001
            pass
    return text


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
