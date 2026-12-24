"""Model configuration: the keys of the model providers, which model each kind of AI job uses, and the limits.

Providers: OpenAI, Anthropic, OpenRouter (API keys) and Claude Subscription (a token from `claude setup-token`; no per-token cost). A ChatGPT subscription
cannot be used: it has no public API a server can call.

A key is TRIED first (one tiny call) and kept only if the provider accepts it; the label says whether it works and has credit. Keys live in the
git-ignored .env, never in project files, and the page only ever sees the last four characters. Settings and labels live in model_config.json.

Claude Code is the engine for Anthropic and Claude Subscription. For them it runs with its own empty Claude home folder, so the Claude login of this
computer is never used by mistake. OpenAI and OpenRouter are called directly over HTTPS.
"""
import json
import os
import re
import time

import core

CFG = core.DATA / "model_config.json"
HOME = core.DATA / "_claude_key_home"
PROVIDERS = {
    "openai": {"label": "OpenAI", "env": "ATLAS_KEY_OPENAI", "hint": "sk-...", "url": "https://api.openai.com/v1/chat/completions", "probe": "gpt-4o-mini",
               "models": ["gpt-4o", "gpt-4o-mini"], "check": r"sk-[A-Za-z0-9_\-]{20,}"},
    "anthropic": {"label": "Anthropic", "env": "ATLAS_API_KEY", "hint": "sk-ant-api03-...", "probe": "", "models": ["claude-fable-5-2", "claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5"],
                  "check": r"sk-ant-[A-Za-z0-9_\-]{20,}"},
    "openrouter": {"label": "OpenRouter", "env": "ATLAS_KEY_OPENROUTER", "hint": "sk-or-v1-...", "url": "https://openrouter.ai/api/v1/chat/completions", "probe": "openai/gpt-4o-mini",
                   "models": ["anthropic/claude-sonnet-4.5", "openai/gpt-4o", "google/gemini-2.5-pro"], "check": r"sk-or-[A-Za-z0-9_\-]{20,}"},
    "claude_sub": {"label": "Claude Subscription", "env": "ATLAS_KEY_CLAUDE_SUB", "hint": "sk-ant-oat01-... (run: claude setup-token)", "probe": "", "models": ["claude-sonnet-5-5", "claude-opus-5-5", "claude-haiku-5-5"],
                   "check": r"sk-ant-[A-Za-z0-9_\-]{20,}"},
}
ORDER = ["anthropic", "claude_sub", "openai", "openrouter"]                       # "auto" takes the first one that works
JOBS = [("write", "Writing test cases from documents and the site"), ("fix", "Repairing and diagnosing a failed test"), ("navigate", "Reading pages and driving a workflow"),
        ("judge", "Judging the product's AI answers"), ("golden", "Writing golden questions"), ("report", "Bug reports and manual-test write-ups"), ("chat", "Replying in the chat")]
DEFAULTS = {"status": {}, "jobs": {}, "limits": {"calls": 400}}


def _load():
    try:
        c = json.loads(CFG.read_text(encoding="utf-8"))
    except Exception:                                                      # noqa: BLE001
        c = {}
    return {"status": c.get("status") or {}, "jobs": c.get("jobs") or {}, "limits": {**DEFAULTS["limits"], **(c.get("limits") or {})}}


def _save(c):
    core.DATA.mkdir(parents=True, exist_ok=True)
    CFG.write_text(json.dumps(c, indent=1), encoding="utf-8")


def key_of(prov):
    env = PROVIDERS[prov]["env"]
    return (os.environ.get(env) or core.read_env_file().get(env) or "").strip()


def public():
    """What the page may see. Never a key."""
    c = _load()
    rows = []
    for pid, p in PROVIDERS.items():
        k = key_of(pid)
        st = c["status"].get(pid) or {}
        rows.append({"id": pid, "label": p["label"], "hint": p["hint"], "has_key": bool(k), "key_hint": (k[:7] + "..." + k[-4:]) if len(k) >= 14 else "", "ok": bool(k) and bool(st.get("ok")),
                     "status": st.get("label") if k else "No key yet", "models": p["models"]})
    jobs = [{"id": j, "label": lab, **(c["jobs"].get(j) or {"provider": "auto", "model": ""})} for j, lab in JOBS]
    return {"providers": rows, "jobs": jobs, "limits": c["limits"], "choices": [["auto", "Automatic (first key that works)"], ["login", "Claude login on this computer"]] + [[p, v["label"]] for p, v in PROVIDERS.items()],
            "chatgpt": "Not supported: a ChatGPT subscription has no public API a server can call. Use an OpenAI API key instead."}


# ------------------------------------------------------------------ trying a key
def explain(err):
    """A plain sentence for what the AI part answered when it failed."""
    t = str(err or "")
    if re.search(r"invalid api key|invalid x-api-key|authentication|incorrect api key|unauthori[sz]ed|\b401\b|invalid.*token|oauth", t, re.I):
        return "The key was refused. Check that it is correct and still active."
    if re.search(r"not logged in|please run /login", t, re.I):
        return "No login is available for this choice. Save a key for it, or pick the Claude login on this computer."
    if re.search(r"credit balance|billing|insufficient|quota|\b402\b|payment", t, re.I):
        return "The account behind this key has no credit left."
    if re.search(r"rate.?limit|\b429\b|overloaded", t, re.I):
        return "The model is busy or the limit was reached. Try again in a minute."
    if re.search(r"model.*(not found|does not exist|invalid)|\b404\b", t, re.I):
        return "That model name is not available for this key."
    return t[:200]


def http_chat(prov, key, model, system, prompt, timeout=300, max_tokens=None):
    """OpenAI-style chat call. Returns (text, usage dict, cost or None, model used). Raises RuntimeError with the provider's message."""
    import urllib.error
    import urllib.request
    p = PROVIDERS[prov]
    body = {"model": model, "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}]}
    if max_tokens:
        body["max_tokens"] = max_tokens
    if prov == "openrouter":
        body["usage"] = {"include": True}
    req = urllib.request.Request(p["url"], data=json.dumps(body).encode("utf-8"), headers={"Authorization": "Bearer " + key, "Content-Type": "application/json", "User-Agent": "qa-atlas"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            d = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read().decode("utf-8")).get("error", {})
            msg = msg.get("message") if isinstance(msg, dict) else str(msg)
        except Exception:                                                  # noqa: BLE001
            msg = ""
        raise RuntimeError(f"HTTP {e.code} {msg or ''}".strip())
    except OSError as e:
        raise RuntimeError("could not reach the provider: " + str(e)[:120])
    u = d.get("usage") or {}
    text = ((d.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
    return text, {"in": int(u.get("prompt_tokens") or 0), "out": int(u.get("completion_tokens") or 0)}, u.get("cost"), d.get("model") or model


def cli_env(prov, key):
    """Environment for a Claude Code process that must use only this key or token. None = the login of this computer."""
    if prov not in ("anthropic", "claude_sub") or not key:
        return None
    HOME.mkdir(parents=True, exist_ok=True)
    (HOME / ".claude.json").write_text(json.dumps({"hasCompletedOnboarding": True, "customApiKeyResponses": {"approved": [key[-20:]], "rejected": []}}), encoding="utf-8")
    env = {x: v for x, v in os.environ.items() if x not in ("ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_API_KEY", "ANTHROPIC_BASE_URL", "CLAUDE_CONFIG_DIR")}
    env["CLAUDE_CONFIG_DIR"] = str(HOME)
    env["ANTHROPIC_API_KEY" if prov == "anthropic" else "CLAUDE_CODE_OAUTH_TOKEN"] = key
    return env


def check(prov, key):
    """Try the key once. Returns (ok, label). Never raises."""
    import brain
    try:
        if prov in ("openai", "openrouter"):
            http_chat(prov, key, PROVIDERS[prov]["probe"], "Answer with one word.", "Say OK.", 40, max_tokens=5)
            return True, "Key works · has credit"
        brain.ask_with(prov, key, "", "Reply with the single word OK.", "You answer with one word.", 90)
        return True, "Key works · has credit" if prov == "anthropic" else "Key works · Claude subscription: no per-token credit"
    except Exception as e:                                                 # noqa: BLE001
        return False, explain(e)


def save_key(prov, key):
    """Try the key and keep it only if the provider accepts it. Raises ValueError with the reason when it does not."""
    if prov not in PROVIDERS:
        raise ValueError("unknown provider")
    key = str(key or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_\-]{20,400}", key) or not re.fullmatch(PROVIDERS[prov]["check"], key):
        raise ValueError(f"That does not look like a {PROVIDERS[prov]['label']} key (it starts with {PROVIDERS[prov]['hint'].split(' ')[0]}). Nothing was saved.")
    ok, label = check(prov, key)
    if not ok:
        raise ValueError(label + " Nothing was saved.")
    core.write_env({PROVIDERS[prov]["env"]: key})
    os.environ[PROVIDERS[prov]["env"]] = key
    c = _load()
    c["status"][prov] = {"ok": True, "label": label, "at": int(time.time())}
    _save(c)
    return public()


def remove_key(prov):
    if prov not in PROVIDERS:
        raise ValueError("unknown provider")
    core.write_env({PROVIDERS[prov]["env"]: ""})
    os.environ.pop(PROVIDERS[prov]["env"], None)
    c = _load()
    c["status"].pop(prov, None)
    _save(c)
    return public()


def save_settings(raw):
    c = _load()
    for j, _ in JOBS:
        v = (raw.get("jobs") or {}).get(j)
        if v is not None:
            prov = v.get("provider") if v.get("provider") in ("auto", "login", *PROVIDERS) else "auto"
            model = str(v.get("model") or "").strip()
            if model and not re.fullmatch(r"[A-Za-z0-9._:/\-]{2,80}", model):
                raise ValueError("A model name has a character it should not have.")
            c["jobs"][j] = {"provider": prov, "model": model}
    lim = raw.get("limits") or {}
    if "calls" in lim:
        try:
            c["limits"]["calls"] = max(10, min(100000, int(lim["calls"])))
        except (TypeError, ValueError):
            raise ValueError("The number of AI calls must be a whole number.")
    _save(c)
    return public()


def calls_limit():
    return int(_load()["limits"].get("calls") or 400)


# ------------------------------------------------------------------ which provider does a job use
def route(job):
    """(provider, model, key) for a job. provider 'login' = the Claude login of this computer."""
    c = _load()
    want = c["jobs"].get(job) or c["jobs"].get("default") or {"provider": "auto", "model": ""}
    prov, model = want.get("provider", "auto"), want.get("model", "")
    if prov == "auto":
        prov = next((p for p in ORDER if key_of(p) and (c["status"].get(p) or {}).get("ok")), "login")
    if prov == "login":
        return "login", model or os.environ.get("ATLAS_MODEL", ""), ""
    k = key_of(prov)
    if not k:
        raise RuntimeError(f"No key is saved for {PROVIDERS[prov]['label']}, which is chosen for this job. Add it in Model configuration.")
    if not model and prov in ("openai", "openrouter"):
        model = PROVIDERS[prov]["probe"]
    return prov, model, k
