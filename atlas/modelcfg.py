"""Model configuration: which key and which model the AI part of Atlas uses.

Two modes. "subscription" (default): Atlas calls Claude Code and it uses whatever Claude login is on this computer. "key": the tester saves an
API key here and Atlas uses ONLY that key. The key is kept in the git-ignored .env as ATLAS_API_KEY; the settings (mode, model, address) in model_config.json.
The key is never sent back to the page and never printed: the page only sees the last four characters.

In key mode the call runs with its own empty Claude home folder, so the computer's Claude login can never be used by mistake: a wrong key gives a clear
"invalid key" error instead of silently spending the subscription.
"""
import json
import os
import re
from pathlib import Path

import core

CFG = core.DATA / "model_config.json"
HOME = core.DATA / "_claude_key_home"
ENVKEY = "ATLAS_API_KEY"
MODELS = ["", "claude-fable-5-2", "claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5"]
DEFAULT = {"mode": "subscription", "model": "", "base_url": ""}


def _load():
    try:
        return {**DEFAULT, **json.loads(CFG.read_text(encoding="utf-8"))}
    except Exception:                                                      # noqa: BLE001
        return dict(DEFAULT)


def _key():
    return (os.environ.get(ENVKEY) or core.read_env_file().get(ENVKEY) or "").strip()


def mode():
    c = _load()
    return "key" if c["mode"] == "key" and _key() else "subscription"


def model():
    return _load().get("model") or os.environ.get("ATLAS_MODEL") or ""


def public():
    """What the page may see. Never the key itself."""
    c, k = _load(), _key()
    return {"mode": mode(), "model": c["model"], "base_url": c["base_url"], "has_key": bool(k), "key_hint": ("…" + k[-4:]) if len(k) >= 8 else "", "models": MODELS}


def save(raw):
    """raw: mode, key (empty = keep the saved one), model, base_url. Raises ValueError with a plain message."""
    c = _load()
    m = "key" if raw.get("mode") == "key" else "subscription"
    key = str(raw.get("key") or "").strip()
    if key and (not re.fullmatch(r"[A-Za-z0-9_\-]{20,300}", key) or not key.startswith("sk-")):
        raise ValueError("That does not look like an API key. A key starts with sk- and has no spaces.")
    if m == "key" and not (key or _key()):
        raise ValueError("Paste your API key first, or choose 'Use the Claude login on this computer'.")
    model_name = str(raw.get("model") or "").strip()
    if model_name and not re.fullmatch(r"[A-Za-z0-9._\-]{3,80}", model_name):
        raise ValueError("The model name has a character it should not have.")
    url = str(raw.get("base_url") or "").strip().rstrip("/")
    if url and not re.fullmatch(r"https?://[^\s]{3,200}", url):
        raise ValueError("The address must start with http:// or https://")
    if key:
        core.write_env({ENVKEY: key})
        os.environ[ENVKEY] = key
    c.update(mode=m, model=model_name, base_url=url)
    core.DATA.mkdir(parents=True, exist_ok=True)
    CFG.write_text(json.dumps(c, indent=1), encoding="utf-8")
    return public()


def remove_key():
    core.write_env({ENVKEY: ""})
    os.environ.pop(ENVKEY, None)
    c = _load()
    c["mode"] = "subscription"
    CFG.write_text(json.dumps(c, indent=1), encoding="utf-8")
    return public()


def call_env():
    """Environment for the Claude Code process. None = leave it as it is (subscription mode)."""
    if mode() != "key":
        return None
    k = _key()
    HOME.mkdir(parents=True, exist_ok=True)
    (HOME / ".claude.json").write_text(json.dumps({"hasCompletedOnboarding": True, "customApiKeyResponses": {"approved": [k[-20:]], "rejected": []}}), encoding="utf-8")
    env = {x: v for x, v in os.environ.items() if x not in ("ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_API_KEY", "ANTHROPIC_BASE_URL", "CLAUDE_CONFIG_DIR")}
    env["ANTHROPIC_API_KEY"] = k
    env["CLAUDE_CONFIG_DIR"] = str(HOME)
    c = _load()
    if c["base_url"]:
        env["ANTHROPIC_BASE_URL"] = c["base_url"]
    return env


def explain(err):
    """A plain sentence for what the AI part answered when it failed."""
    t = str(err or "")
    if re.search(r"invalid api key|authentication|401|x-api-key", t, re.I):
        return "The API key was refused. Check that it is correct, active and has credit."
    if re.search(r"not logged in|please run /login", t, re.I):
        return "No login is available for this mode. Save an API key, or sign in to Claude Code on this computer."
    if re.search(r"credit balance|billing|insufficient", t, re.I):
        return "The account behind this key has no credit left."
    if re.search(r"rate.?limit|429|overloaded", t, re.I):
        return "The model is busy or the limit was reached. Try again in a minute."
    if re.search(r"model.*(not found|does not exist|invalid)|404", t, re.I):
        return "That model name is not available for this key."
    return t[:200]
