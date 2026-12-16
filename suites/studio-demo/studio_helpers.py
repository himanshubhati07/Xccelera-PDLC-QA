"""Shared helpers for the Xccelera Studio suite (https://studio.xccelera.ai).

Everything here is READ-ONLY: the only POST requests are login / token refresh, which create a session
but never change business data. Credentials come from .env (STUDIO_ADMIN_EMAIL / STUDIO_ADMIN_PASSWORD).
"""
import json
import os
import re
import urllib.error
import urllib.request
from pathlib import Path

import pytest
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[2] / ".env")

BASE = os.getenv("STUDIO_BASE_URL", "https://studio.xccelera.ai").rstrip("/")
API = BASE + "/api/v1"
EMAIL = os.getenv("STUDIO_ADMIN_EMAIL", "")
PASSWORD = os.getenv("STUDIO_ADMIN_PASSWORD", "")
# The site root now opens the sign-up page, so tests that need the login form open /login directly.
# The submit button reads "Log in" today and "Sign in" before, so accept both.
LOGIN_URL = BASE + "/login"
LOGIN_BUTTON = re.compile(r"^(log|sign) ?in$", re.I)


def call(method, path, token=None, body=None, raw_body=None):
    """One HTTP call. Returns (status, parsed_json_or_text, headers). Never raises on 4xx/5xx."""
    headers = {"Accept": "application/json"}
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    if raw_body is not None:
        data, headers["Content-Type"] = raw_body, "application/json"
    if token:
        headers["Authorization"] = "Bearer " + token
    url = path if path.startswith("http") else API + path
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=40) as r:
            status, text, hdrs = r.status, r.read().decode("utf-8", "replace"), dict(r.headers)
    except urllib.error.HTTPError as e:
        status, text, hdrs = e.code, e.read().decode("utf-8", "replace"), dict(e.headers)
    try:
        return status, json.loads(text), hdrs
    except ValueError:
        return status, text, hdrs


def login(email=None, password=None):
    return call("POST", "/auth/login", body={"email": email or EMAIL, "password": password or PASSWORD})


def need_credentials():
    if not (EMAIL and PASSWORD):
        pytest.skip("STUDIO_ADMIN_EMAIL / STUDIO_ADMIN_PASSWORD are not set in .env")


@pytest.fixture(scope="session")
def tokens():
    """One admin login for the whole run (access + refresh token)."""
    need_credentials()
    status, data, _ = login()
    assert status == 200, f"Admin login failed with HTTP {status}"
    return data


@pytest.fixture(scope="session")
def token(tokens):
    return tokens["access_token"]


@pytest.fixture(scope="session")
def get(token):
    """get('/projects') -> parsed JSON; fails the test with a clear message on a non-200."""
    def _get(path, expect=200):
        status, data, _ = call("GET", path, token)
        assert status == expect, f"GET {path} returned HTTP {status} (expected {expect}): {str(data)[:200]}"
        return data
    return _get


@pytest.fixture(scope="session")
def projects(get):
    return get("/projects")


@pytest.fixture(scope="session")
def roles(get):
    return get("/roles")


# ------------------------------------------------------------------------------ extra accounts (optional, from .env)
def env_login(prefix):
    """Log in with PREFIX_EMAIL / PREFIX_PASSWORD from .env. Returns the access token or None when not configured."""
    email, password = os.getenv(prefix + "_EMAIL", ""), os.getenv(prefix + "_PASSWORD", "")
    if not (email and password):
        return None
    status, data, _ = login(email, password)
    assert status == 200, f"{prefix}: login failed with HTTP {status}"
    return data["access_token"]


@pytest.fixture(scope="session")
def role_tokens():
    """{role key: access token} for every STUDIO_ROLE_<ROLE>_EMAIL / _PASSWORD pair found in .env (ba, pm, arch, techlead, ux, platform, qa, sec, product...)."""
    out = {}
    for key in os.environ:
        if key.startswith("STUDIO_ROLE_") and key.endswith("_EMAIL"):
            role = key[len("STUDIO_ROLE_"):-len("_EMAIL")].lower()
            tok = env_login(f"STUDIO_ROLE_{role.upper()}")
            if tok:
                out[role] = tok
    return out


@pytest.fixture(scope="session")
def orgb_token():
    """Access token of the second organisation's admin (STUDIO_ORGB_EMAIL / STUDIO_ORGB_PASSWORD), or a skip."""
    tok = env_login("STUDIO_ORGB")
    if not tok:
        pytest.skip("Org B is not configured: set STUDIO_ORGB_EMAIL and STUDIO_ORGB_PASSWORD in .env")
    return tok


# ------------------------------------------------------------------------------ verifier evidence (read from the runs' own logs)
import re as _re

NO_VALID = _re.compile(r"needs a person|did not give a valid|no valid result|could not verify", _re.I)


def verify_evidence(get, playbooks):
    """The platform's verifier runs inside the engine after an agent step (it is not a node of the playbook).
    Evidence is in each run's event log: a system event "Verifying '<step>'" followed by a 'verify' event with the verdict.
    Returns {"cutoff": first time the verifier was seen, "runs": [{run_id, title, playbook, created, steps: {label: {reached, verified, ok, message}}}]}.
    Runs created before the verifier first appeared are left out (they cannot have been verified)."""
    runs = []
    for p in get("/projects"):
        for r in get(f"/projects/{p['id']}/runs"):
            ev = get(f"/runs/{r['id']}/events")
            det = get(f"/runs/{r['id']}")
            labels = {n["id"]: n["label"] for n in ((playbooks.get(det["playbook_key"]) or {}).get("flow") or {}).get("nodes", []) if n["type"] == "step"}
            steps = {labels[s["node_id"]]: {"reached": True, "verified": False, "ok": None, "message": ""}
                     for s in det["steps"] if s["node_id"] in labels and (s.get("attempts") or 0) >= 1}
            pending = None
            for e in sorted(ev, key=lambda x: x.get("created_at", "")):
                m = _re.match(r"Verifying '(.+)'", e.get("message", ""))
                if m:
                    pending = m.group(1)
                    steps.setdefault(pending, {"reached": True, "verified": False, "ok": None, "message": ""})["verified"] = True
                elif e.get("kind") == "verify" and pending:
                    steps[pending]["message"] = e["message"]
                    steps[pending]["ok"] = not NO_VALID.search(e["message"])
                    pending = None
            first = min((e["created_at"] for e in ev if e.get("kind") == "verify" or str(e.get("message", "")).startswith("Verifying '")), default=None)
            runs.append({"run_id": r["id"], "title": det["title"], "playbook": det["playbook_key"], "created": det["created_at"], "steps": steps, "first": first, "status": det["status"]})
    seen = [x["created"] for x in runs if x["first"]]
    cutoff = min(seen) if seen else None
    return {"cutoff": cutoff, "runs": [x for x in runs if cutoff and x["created"] >= cutoff]}
