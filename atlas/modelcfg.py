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
    "openai": {"label": "OpenAI", "env": "ATLAS_KEY_OPENAI", "hint": "sk-...", "url": "https://api.openai.com/v1/chat/completions", "list": "https://api.openai.com/v1/models",
               "check": r"sk-[A-Za-z0-9_\-]{20,}"},
    "anthropic": {"label": "Anthropic", "env": "ATLAS_API_KEY", "hint": "sk-ant-api03-...", "list": "https://api.anthropic.com/v1/models?limit=100", "check": r"sk-ant-[A-Za-z0-9_\-]{20,}"},
    "openrouter": {"label": "OpenRouter", "env": "ATLAS_KEY_OPENROUTER", "hint": "sk-or-v1-...", "url": "https://openrouter.ai/api/v1/chat/completions", "list": "https://openrouter.ai/api/v1/models",
                   "check": r"sk-or-[A-Za-z0-9_\-]{20,}"},
    "claude_sub": {"label": "Claude Subscription", "env": "ATLAS_KEY_CLAUDE_SUB", "hint": "sk-ant-oat01-... (run: claude setup-token)", "check": r"sk-ant-[A-Za-z0-9_\-]{20,}"},
}
# A Claude subscription token has no model list to read: Claude Code itself understands these short names and always maps them to the current model.
SUB_MODELS = ["opus", "sonnet", "haiku"]
ORDER = ["anthropic", "claude_sub", "openai", "openrouter"]                       # "auto" takes the first one that works
JOBS = [("write", "Writing: test cases, golden questions, bug reports and the chat"), ("pages", "Working on pages: reading them, driving workflows, repairing failed tests"),
        ("judge", "Judging the product's AI answers")]
DEFAULTS = {"status": {}, "jobs": {}, "limits": {"calls": 400}, "models": {}}


def _load():
    try:
        c = json.loads(CFG.read_text(encoding="utf-8"))
    except Exception:                                                      # noqa: BLE001
        c = {}
    return {"status": c.get("status") or {}, "jobs": c.get("jobs") or {}, "limits": {**DEFAULTS["limits"], **(c.get("limits") or {})}, "models": c.get("models") or {}}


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
                     "status": st.get("label") if k else "No key yet", "kind": st.get("kind", ""), "models": c["models"].get(pid, []) if k else []})
    jobs = [{"id": j, "label": lab, **(c["jobs"].get(j) or {"provider": "auto", "model": ""})} for j, lab in JOBS]
    return {"providers": rows, "jobs": jobs, "limits": c["limits"], "choices": [["auto", "Automatic (first key that works)"], ["login", "Claude login on this computer"]] + [[p, v["label"]] for p, v in PROVIDERS.items()],
            "chatgpt": "Not supported: a ChatGPT subscription has no public API a server can call. Use an OpenAI API key instead."}


# ------------------------------------------------------------------ trying a key
def classify(err):
    """What kind of failure: credit (no money left), auth (key refused or login missing), rate (busy), model (name not available), other."""
    t = str(err or "")
    if re.search(r"credit balance|billing|insufficient|quota|\b402\b|payment|no credit|exceeded your current", t, re.I):
        return "credit"
    if re.search(r"invalid api key|invalid x-api-key|authentication|incorrect api key|unauthori[sz]ed|\b401\b|\b403\b|invalid.*token|oauth|not logged in|please run /login|refused", t, re.I):
        return "auth"
    if re.search(r"rate.?limit|\b429\b|overloaded", t, re.I):
        return "rate"
    if re.search(r"model.*(not found|does not exist|invalid|not available)|\b404\b", t, re.I):
        return "model"
    return "other"


def explain(err):
    """A plain sentence for what the AI part answered when it failed."""
    t = str(err or "")
    k = classify(t)
    return {"credit": "The account behind this key has no credit left.", "auth": "The key was refused. Check that it is correct and still active.",
            "rate": "The model is busy or the limit was reached. Try again in a minute.", "model": "That model name is not available for this key."}.get(k) or t[:200]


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


def _get(url, headers, timeout=25):
    import urllib.error
    import urllib.request
    req = urllib.request.Request(url, headers={"User-Agent": "qa-atlas", **headers})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read().decode("utf-8")).get("error", {})
            msg = msg.get("message") if isinstance(msg, dict) else str(msg)
        except Exception:                                                  # noqa: BLE001
            msg = ""
        raise RuntimeError(f"HTTP {e.code} {msg or ''}".strip())
    except OSError as e:
        raise RuntimeError("could not reach the provider: " + str(e)[:120])


CHAT_ID = re.compile(r"^(gpt-|chatgpt-|o\d)", re.I)
NOT_CHAT = re.compile(r"instruct|embed|whisper|tts|dall|audio|realtime|transcribe|moderation|image|search|computer-use|codex|davinci|babbage", re.I)


def fetch_models(prov, key):
    """The models this key can really use, asked from the provider. Raises RuntimeError (the provider's reason) when the key is refused."""
    if prov == "claude_sub":
        return list(SUB_MODELS)
    url, p = PROVIDERS[prov]["list"], prov
    if p == "anthropic":
        d = _get(url, {"x-api-key": key, "anthropic-version": "2023-06-01"})
        return sorted({m["id"] for m in d.get("data", []) if m.get("id")}, reverse=True)
    d = _get(url, {"Authorization": "Bearer " + key})
    ids = [m["id"] for m in d.get("data", []) if m.get("id")]
    if p == "openai":
        ids = [i for i in ids if CHAT_ID.match(i) and not NOT_CHAT.search(i)]
    return sorted(set(ids))[:400]


def _cheap(prov, models):
    """A small model to try the key with (the cheapest guess from the list the provider gave)."""
    for pat in ("haiku", "mini", "flash", "small", "nano"):
        m = next((x for x in models if pat in x.lower()), None)
        if m:
            return m
    return models[0] if models else ""


def verify(prov, key):
    """Is this key valid and does it have credit? One list call (key valid, models) and one tiny question (credit). Never raises.
    Returns {ok, label, kind, models}. kind: '' | auth | credit | rate | other."""
    import brain
    models = []
    try:
        models = fetch_models(prov, key)
    except Exception as e:                                                 # noqa: BLE001
        return {"ok": False, "label": explain(e), "kind": classify(e) if classify(e) != "other" else "auth", "models": []}
    try:
        if prov == "openrouter":
            try:
                cr = _get("https://openrouter.ai/api/v1/credits", {"Authorization": "Bearer " + key}).get("data", {})
                left = float(cr.get("total_credits") or 0) - float(cr.get("total_usage") or 0)
                if left <= 0:
                    return {"ok": False, "label": "The account behind this key has no credit left.", "kind": "credit", "models": models}
                return {"ok": True, "label": f"Key works · ${left:,.2f} credit left", "kind": "", "models": models}
            except RuntimeError:
                pass                                                       # a key without access to the credit page: fall through to a real question
        if prov in ("openai", "openrouter"):
            http_chat(prov, key, _cheap(prov, models), "Answer with one word.", "Say OK.", 40, max_tokens=5)
        else:
            brain.ask_with(prov, key, _cheap(prov, models) if prov == "anthropic" else "haiku", "Reply with the single word OK.", "You answer with one word.", 90)
        return {"ok": True, "label": "Key works · has credit" if prov != "claude_sub" else "Key works · Claude subscription: no per-token credit", "kind": "", "models": models}
    except Exception as e:                                                 # noqa: BLE001
        k = classify(e)
        return {"ok": False, "label": explain(e), "kind": k, "models": models}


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


def _remember(prov, res):
    c = _load()
    c["status"][prov] = {"ok": res["ok"], "label": res["label"], "kind": res.get("kind", ""), "at": int(time.time())}
    if res.get("models"):
        c["models"][prov] = res["models"]
    _save(c)


def save_key(prov, key):
    """Verify the key first and keep it only if the provider accepts it. Raises ValueError with the reason when it does not."""
    if prov not in PROVIDERS:
        raise ValueError("unknown provider")
    key = str(key or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_\-]{20,400}", key) or not re.fullmatch(PROVIDERS[prov]["check"], key):
        raise ValueError(f"That does not look like a {PROVIDERS[prov]['label']} key (it starts with {PROVIDERS[prov]['hint'].split(' ')[0]}). Nothing was saved.")
    res = verify(prov, key)
    if not res["ok"]:
        raise ValueError(res["label"] + " Nothing was saved.")
    core.write_env({PROVIDERS[prov]["env"]: key})
    os.environ[PROVIDERS[prov]["env"]] = key
    _remember(prov, res)
    return public()


def recheck(prov):
    """Verify the saved key again (valid? credit left?) and refresh its model list. Used by the Check button and after the tester says credit was added."""
    k = key_of(prov) if prov in PROVIDERS else ""
    if not k:
        raise ValueError("No key is saved for this provider.")
    res = verify(prov, k)
    _remember(prov, res)
    return public()


def mark_bad(prov, kind, label):
    c = _load()
    c["status"][prov] = {"ok": False, "label": label, "kind": kind, "at": int(time.time())}
    _save(c)


def mark_ok(prov):
    c = _load()
    st = c["status"].get(prov) or {}
    if not st.get("ok"):
        c["status"][prov] = {"ok": True, "label": "Key works · has credit" if prov != "claude_sub" else "Key works · Claude subscription: no per-token credit", "kind": "", "at": int(time.time())}
        _save(c)


def alternatives(job, bad):
    """Other providers that have a working key, for the 'continue with another provider' choice. [(id, label)]"""
    c = _load()
    return [(p, PROVIDERS[p]["label"]) for p in ORDER if p != bad and key_of(p) and (c["status"].get(p) or {}).get("ok")]


def remove_key(prov):
    if prov not in PROVIDERS:
        raise ValueError("unknown provider")
    core.write_env({PROVIDERS[prov]["env"]: ""})
    os.environ.pop(PROVIDERS[prov]["env"], None)
    c = _load()
    c["status"].pop(prov, None)
    c["models"].pop(prov, None)
    _save(c)
    return public()


def save_settings(raw):
    c = _load()
    old_jobs = {"fix": "pages", "navigate": "pages", "golden": "write", "report": "write", "chat": "write"}
    for o, n in old_jobs.items():
        c["jobs"].pop(o, None)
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
            n = int(lim["calls"])
        except (TypeError, ValueError):
            raise ValueError("The number of AI calls must be a whole number.")
        if not 10 <= n <= 100000:
            raise ValueError("The number of AI calls must be between 10 and 100000. Nothing was saved.")
        c["limits"]["calls"] = n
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
        prov = (next((p for p in ORDER if key_of(p) and (c["status"].get(p) or {}).get("ok")), None)
                or next((p for p in ORDER if key_of(p)), None)                        # keys exist but none works right now: try the first so the tester is asked, never fall back to the login silently
                or "login")
    if prov == "login":
        return "login", model or os.environ.get("ATLAS_MODEL", ""), ""
    k = key_of(prov)
    if not k:
        raise RuntimeError(f"No key is saved for {PROVIDERS[prov]['label']}, which is chosen for this job. Add it in Model configuration.")
    if not model and prov in ("openai", "openrouter"):
        model = _cheap(prov, c["models"].get(prov, [])) or ("gpt-4o-mini" if prov == "openai" else "openai/gpt-4o-mini")
    return prov, model, k
