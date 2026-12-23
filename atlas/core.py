"""Shared helpers for QA Atlas: paths, storage, path normalising, a tiny .env reader and an HTTP session.

QA Atlas is a standalone tool. It does not import anything from the older QA Testing dashboard.
Rules that every module follows:
  * discovery and generated tests are READ-ONLY (they navigate and send GET requests only; the single POST is the login);
  * passwords live in memory only, never in a file, a log or a report;
  * every stored text passes through `redact()` so tokens and passwords cannot leak into a report.
"""
import http.cookiejar
import json
import threading
import os
import re
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parent
DATA = ROOT / "data"                     # git-ignored: connections, atlases, results, run records
DATA.mkdir(exist_ok=True)

ID_SEG = re.compile(r"^(\d+|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|[0-9a-f]{16,}|(?=[A-Za-z_-]*\d)[A-Za-z0-9_-]{20,})$", re.I)
SECRET = re.compile(r"(eyJ[\w-]{10,}\.[\w-]{10,}\.[\w-]{5,}|gh[pousr]_[A-Za-z0-9]{20,}|sk-[A-Za-z0-9_-]{16,}|"
                    r"(?i:(password|passwd|secret|token|api[_-]?key|authorization)\"?\s*[:=]\s*\"?)[^\s\",}]{4,})")


def norm_path(path: str) -> str:
    """/api/tenders/15/workspace -> /api/tenders/{id}/workspace ; {run_id} templates become {id} too."""
    path = re.sub(r"\{[^/}]+\}", "{id}", path.split("?")[0])
    return "/".join("{id}" if (s and s != "{id}" and ID_SEG.match(s)) else s for s in path.split("/")) or "/"


def redact(text, limit=None):
    """Remove anything that looks like a token or password before text is stored or shown."""
    out = SECRET.sub(lambda m: (m.group(2) + "=") + "[hidden]" if m.group(2) else "[hidden]", str(text))
    return out[:limit] if limit else out


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(text).lower()).strip("-") or "x"


def read_env_file():
    """Minimal .env reader (KEY=VALUE lines) for the repo root, so credentials never have to be pasted into the UI."""
    out = {}
    try:
        for line in (REPO / ".env").read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                out[k.strip()] = v.strip().strip('"').strip("'")
    except OSError:
        pass
    return out


def write_env(pairs):
    """Put KEY=VALUE lines into the repo's .env (existing keys are replaced, nothing else is touched). Refuses unless .env is git-ignored, so a secret can never be committed by accident."""
    import subprocess
    f = REPO / ".env"
    try:
        ignored = subprocess.run(["git", "check-ignore", "-q", ".env"], cwd=str(REPO), capture_output=True, timeout=15).returncode == 0
    except Exception:                                                  # noqa: BLE001
        ignored = False
    if not ignored:
        raise ValueError(".env is not ignored by git here, so I will not write a password into it")
    lines = f.read_text(encoding="utf-8").splitlines() if f.exists() else []
    for k, v in pairs.items():
        new = f"{k}={v}"
        for i, ln in enumerate(lines):
            if ln.split("=", 1)[0].strip() == k:
                lines[i] = new
                break
        else:
            lines.append(new)
    f.write_text("\n".join(lines) + "\n", encoding="utf-8")


def creds_from_env(prefix: str):
    """('email', 'password') from <PREFIX>_ADMIN_EMAIL / <PREFIX>_ADMIN_PASSWORD (process env wins over .env)."""
    env = {**read_env_file(), **os.environ}
    p = prefix.upper().rstrip("_")
    return env.get(f"{p}_ADMIN_EMAIL", ""), env.get(f"{p}_ADMIN_PASSWORD", "")


def load_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def save_json(path: Path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(obj, indent=1, ensure_ascii=False)
    tmp = path.with_suffix(path.suffix + f".{threading.get_ident()}.tmp")
    tmp.write_text(text, encoding="utf-8")
    for i in range(6):                                  # OneDrive / antivirus can hold a file for a moment on Windows
        try:
            tmp.replace(path)
            return
        except PermissionError:
            time.sleep(0.15 * (i + 1))
    path.write_text(text, encoding="utf-8")
    try:
        tmp.unlink()
    except OSError:
        pass


READ_MAX = 25_000_000          # replies are read up to 25 MB: a big but valid JSON answer must still parse


class Http:
    """One cookie session. call() never raises on HTTP errors; it returns a dict with status, ms, text and json."""

    def __init__(self, base: str, timeout=40):
        self.base, self.timeout = base.rstrip("/"), timeout
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))
        self.headers = {"Accept": "application/json", "User-Agent": "QA-Atlas/1.0 (read-only)"}

    def call(self, method, path, body=None, headers=None):
        data = json.dumps(body).encode() if body is not None else None
        h = {**self.headers, **(headers or {}), **({"Content-Type": "application/json"} if data else {})}
        req = urllib.request.Request(self.base + path, data=data, method=method, headers=h)
        t0, status, text, ctype, cut = time.time(), 0, "", "", False
        try:
            with self.opener.open(req, timeout=self.timeout) as r:
                raw = r.read(READ_MAX + 1)
                status, text, ctype = r.status, raw[:READ_MAX].decode("utf-8", "replace"), r.headers.get("Content-Type", "")
                cut = len(raw) > READ_MAX
        except urllib.error.HTTPError as e:
            raw = e.read(READ_MAX + 1)
            status, text, ctype, cut = e.code, raw[:READ_MAX].decode("utf-8", "replace"), e.headers.get("Content-Type", ""), len(raw) > READ_MAX
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            status, text = 0, f"connection error: {e}"
        try:
            parsed = json.loads(text)
        except ValueError:
            parsed = None
        return {"status": status, "ms": int((time.time() - t0) * 1000), "text": text, "json": parsed, "ctype": ctype, "truncated": cut}

    def login(self, spec, email, password):
        """Replay the login call seen during discovery. Returns (ok, result)."""
        if not spec:
            return False, {"status": 0, "text": "no login call known - run discovery first", "json": None}
        body = {**spec.get("extra", {}), spec["email_key"]: email, spec["password_key"]: password}
        res = self.call(spec.get("method", "POST"), spec["path"], body)
        tok = (res["json"] or {}).get("access_token") or (res["json"] or {}).get("token") if isinstance(res["json"], dict) else None
        if tok:
            self.headers["Authorization"] = f"Bearer {tok}"
        return 200 <= res["status"] < 300, res


def host_of(url: str) -> str:
    return urlparse(url).netloc.lower()


class Progress:
    """What a background job reports to the UI: a status line, a live feed of events, and the latest browser screenshot."""

    def __init__(self, job, shot_path=None):
        self.job, self.shot_path = job, shot_path

    def __call__(self, msg):
        self.job["msg"] = str(msg)

    def emit(self, event):
        ev = self.job.setdefault("events", [])
        seq = self.job.get("seq", 0)                                   # the running number of the event; "n" belongs to the event itself (step 3 of 5, item 2 of 29)
        self.job["seq"] = seq + 1
        ev.append({"n": seq, **event, "seq": seq})
        if len(ev) > 3000:
            del ev[:500]

    def shot(self, jpeg_bytes, label=""):
        if self.shot_path:
            self.shot_path.write_bytes(jpeg_bytes)
        self.job["shot"] = {"label": label, "n": self.job.get("shot", {}).get("n", 0) + 1}
