"""Credentials vault of ONE project.

What is kept where:
  vault.json (in the project folder)  label, kind, username, where it came from. Never a secret.
  .env (git-ignored, via core.write_env)  the secret itself, under PROJ_<PROJECT>_VAULT_<ID>.
If .env cannot be written the secret stays in memory until the server restarts.

The agent asks the vault before it asks the tester: match() finds a saved credential that looks like what a step needs.
"""
import base64
import hashlib
import hmac
import re
import struct
import threading
import time
import uuid

import core

KINDS = ("login", "password", "api key", "token", "otp / pin", "authenticator key", "test inbox", "other")
LOCK = threading.Lock()
MEMORY = {}                                                            # (project, id) -> secret, when .env was not writable
STOP = {"the", "a", "an", "of", "for", "your", "enter", "type", "please", "field", "input", "box", "new", "current", "confirm"}


def _file(folder):
    return folder / "vault.json"


def _env_key(cid, eid):
    return "PROJ_" + re.sub(r"[^A-Z0-9]+", "_", cid.upper()).strip("_") + "_VAULT_" + re.sub(r"[^A-Z0-9]+", "_", eid.upper()).strip("_")


def _load(folder):
    return core.load_json(_file(folder), {"items": []})["items"]


def _save(folder, items):
    core.save_json(_file(folder), {"items": items})


def public(e, has_secret):
    return {"id": e["id"], "label": e["label"], "kind": e.get("kind", "other"), "username": e.get("username", ""),
            "source": e.get("source", ""), "added": e.get("added", ""), "used": e.get("used", ""), "has_secret": has_secret}


def _secret(cid, e):
    if (cid, e["id"]) in MEMORY:
        return MEMORY[(cid, e["id"])]
    return {**core.read_env_file(), **__import__("os").environ}.get(_env_key(cid, e["id"]), "")


def listing(cid, folder):
    return [public(e, bool(_secret(cid, e))) for e in _load(folder)]


def secret_of(cid, folder, eid):
    e = next((x for x in _load(folder) if x["id"] == eid), None)
    return _secret(cid, e) if e else ""


def save(cid, folder, entry):
    """Add or change one credential. entry: id (to change), label, kind, username, secret (empty = keep the old one), source."""
    label = re.sub(r"\s+", " ", str(entry.get("label", ""))).strip()[:80]
    if not label:
        raise ValueError("Give the credential a name, for example “Admin login” or “Payment API key”.")
    kind = entry.get("kind") if entry.get("kind") in KINDS else "other"
    with LOCK:
        items = _load(folder)
        e = next((x for x in items if x["id"] == entry.get("id")), None)
        if e is None:
            e = {"id": uuid.uuid4().hex[:8], "added": time.strftime("%Y-%m-%d %H:%M"), "source": str(entry.get("source") or "added by hand")[:60]}
            items.append(e)
        e.update(label=label, kind=kind, username=str(entry.get("username", ""))[:120].strip())
        secret = str(entry.get("secret") or "")
        note = ""
        if secret:
            try:
                core.write_env({_env_key(cid, e["id"]): secret})
                MEMORY.pop((cid, e["id"]), None)
            except (ValueError, OSError) as exc:
                MEMORY[(cid, e["id"])] = secret
                note = f"Kept in memory only ({exc})."
        _save(folder, items)
    return {**public(e, bool(_secret(cid, e))), "note": note}


def remove(cid, folder, eid):
    with LOCK:
        items = _load(folder)
        _save(folder, [x for x in items if x["id"] != eid])
        MEMORY.pop((cid, eid), None)
    return True


def touch(folder, eid):
    with LOCK:
        items = _load(folder)
        for x in items:
            if x["id"] == eid:
                x["used"] = time.strftime("%Y-%m-%d %H:%M")
        _save(folder, items)


def _tokens(text):
    return {w for w in re.findall(r"[a-z0-9]{2,}", str(text).lower()) if w not in STOP}


def kind_of(label):
    """Guess what a field label asks for."""
    t = str(label).lower()
    if re.search(r"otp|one.?time|pin\b|verification code|2fa", t):
        return "otp / pin"
    if re.search(r"api.?key|secret key", t):
        return "api key"
    if re.search(r"token", t):
        return "token"
    if re.search(r"pass", t):
        return "password"
    if re.search(r"e-?mail|user ?name|login|user id", t):
        return "login"
    return "other"


def match(cid, folder, want):
    """The saved credential that looks most like what a step needs (by words in its label, then by kind), or None."""
    w, wk = _tokens(want), kind_of(want)
    best, score = None, 0
    for e in _load(folder):
        if not _secret(cid, e) and not e.get("username"):
            continue
        sc = len(w & _tokens(e["label"])) * 3 + (2 if e.get("kind") == wk and wk != "other" else 0)
        if wk == "login" and e.get("kind") == "login":
            sc += 1
        if sc > score:
            best, score = e, sc
    return best if score >= 2 else None


def totp(key, at=None, digits=6, step=30):
    """The 6-digit code an authenticator app (Microsoft / Google Authenticator) shows for this setup key, right now (RFC 6238)."""
    k = re.sub(r"[\s-]", "", str(key)).upper()
    k += "=" * (-len(k) % 8)
    mac = hmac.new(base64.b32decode(k), struct.pack(">Q", int((time.time() if at is None else at) // step)), hashlib.sha1).digest()
    o = mac[-1] & 15
    return str((struct.unpack(">I", mac[o:o + 4])[0] & 0x7FFFFFFF) % 10 ** digits).zfill(digits)


def find_kind(cid, folder, kind, username=""):
    """The newest saved credential of this kind that has a secret, or None. With `username`: that person's own first, then one that names nobody, never somebody else's."""
    have = [e for e in reversed(_load(folder)) if e.get("kind") == kind and _secret(cid, e)]
    if not username:
        return have[0] if have else None
    return next((e for e in have if e.get("username", "").lower() == username.lower()), None) or next((e for e in have if not e.get("username")), None)
