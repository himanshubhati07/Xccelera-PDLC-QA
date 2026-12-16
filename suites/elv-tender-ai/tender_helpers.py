"""Shared helpers for the ELV Tender AI suite (https://tender.xccelera.ai).

Source of the cases: "ELV Tender AI Documentation" (16 Dec 2026). Everything here is READ-ONLY unless the run
switches on TENDER_E2E_WRITE: the only POST is the login call. Credentials come from .env, never from the code:
TENDER_ADMIN_EMAIL / TENDER_ADMIN_PASSWORD, TENDER_SALES_EMAIL / TENDER_SALES_PASSWORD.
TENDER_TEST_ID is the tender the pipeline checks open (a test or demo tender, never a real customer bid).
"""
import http.cookiejar
import json
import os
import re
import urllib.error
import urllib.request
from pathlib import Path

import pytest
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[2] / ".env")

BASE = os.getenv("TENDER_BASE_URL", "https://tender.xccelera.ai").rstrip("/")
ADMIN_EMAIL, ADMIN_PASSWORD = os.getenv("TENDER_ADMIN_EMAIL", ""), os.getenv("TENDER_ADMIN_PASSWORD", "")
SALES_EMAIL, SALES_PASSWORD = os.getenv("TENDER_SALES_EMAIL", ""), os.getenv("TENDER_SALES_PASSWORD", "")
TENDER_ID = os.getenv("TENDER_TEST_ID", "15")
WRITE = os.getenv("TENDER_E2E_WRITE") == "1"
SIGN_IN = re.compile(r"^sign ?in$", re.I)

# Every screen of the sidebar: (sidebar name, address, who may open it). From section 3 of the documentation.
SCREENS = [
    ("Dashboard", "/dashboard", "all"), ("Tenders", "/tenders", "all"), ("Inbox", "/inbox", "all"), ("Activity", "/history", "all"),
    ("Learning loop", "/learning", "all"), ("Library chat", "/knowledge/chat", "all"), ("Documents", "/knowledge/documents", "all"),
    ("Review queue", "/knowledge/review", "all"), ("Vendors", "/knowledge/vendors", "all"), ("Rules and standards", "/knowledge/rules", "all"),
    ("Team", "/admin/team", "admin"), ("Company", "/admin/company", "admin"), ("Model configuration", "/admin/models", "admin"),
    ("AI usage", "/admin/usage", "admin"), ("Account", "/account", "all"),
]
# Every read the documentation names (section 11.2). Without a login each one must answer 401.
READ_APIS = ["/api/auth/me", "/api/projects?include_archived=true", f"/api/tenders/{TENDER_ID}/workspace", f"/api/tenders/{TENDER_ID}/approval",
             "/api/inbox", "/api/learning/items?status=proposed", "/api/agents/status", "/api/chat/status",
             "/api/chat/conversations?limit=5&offset=0", "/api/dashboards", "/api/dashboards/widgets", "/api/dashboards/prebuilt",
             "/api/dashboards/ai/status"]


class Session:
    """A logged-in cookie session for API calls."""

    def __init__(self, email=None, password=None):
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))
        self.login = self.call("POST", "/api/auth/login", {"email": email, "password": password}) if email is not None else None

    def call(self, method, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(BASE + path, data=data, method=method,
                                     headers={"Accept": "application/json", **({"Content-Type": "application/json"} if data else {})})
        try:
            with self.opener.open(req, timeout=40) as r:
                status, text = r.status, r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            status, text = e.code, e.read().decode("utf-8", "replace")
        try:
            return status, json.loads(text)
        except ValueError:
            return status, text


def anonymous(path):
    """One GET without any login. Returns (status, parsed body)."""
    return Session().call("GET", path)


_SESSIONS = {}


def session_for(role):
    email, password = (ADMIN_EMAIL, ADMIN_PASSWORD) if role == "admin" else (SALES_EMAIL, SALES_PASSWORD)
    var = "TENDER_ADMIN_EMAIL / TENDER_ADMIN_PASSWORD" if role == "admin" else "TENDER_SALES_EMAIL / TENDER_SALES_PASSWORD"
    if not (email and password):
        pytest.skip(f"{var} are not set in .env")
    if role not in _SESSIONS:
        s = Session(email, password)
        assert s.login[0] == 200, f"could not log in as {role}: HTTP {s.login[0]}"
        _SESSIONS[role] = s
    return _SESSIONS[role]


def need_write():
    if not WRITE:
        pytest.skip("creates or changes data on the site: set TENDER_E2E_WRITE=1 in .env (STUDIO_E2E_WRITE switch)")


def sign_in(page, role="admin"):
    """Signs the browser in WITHOUT typing the form again: the cookies of one API login per role are reused by every test,
    so a whole run logs in once (a login per test could trip the site's rate limit)."""
    session_for(role)                       # skips with a clear reason when the login is not in .env
    host = BASE.split("//", 1)[1].split("/")[0]
    cookies = [{"name": c.name, "value": c.value, "domain": host, "path": c.path or "/", "secure": c.secure, "httpOnly": False}
               for c in _SESSIONS[role].jar]
    assert cookies, "the login did not return a session cookie"
    page.context.add_cookies(cookies)
    page.goto(BASE + "/dashboard", wait_until="domcontentloaded", timeout=60000)
    page.wait_for_url(lambda u: "/login" not in u, timeout=30000)
