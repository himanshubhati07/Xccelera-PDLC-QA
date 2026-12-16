"""Tiny local bridge so EvalView (which expects an 'agent' that answers a query with steps) can read Studio playbooks.

Query format:  "playbook:<key>"  ->  the playbook's declared phases / gates as EvalView 'steps'.
READ-ONLY: it only performs GET requests (plus one login). Nothing is started on Studio and nothing costs money.
Set SHIM_SIMULATE=gate_role to pretend a gate's role changed, SHIM_SIMULATE=drop_step to pretend a phase was removed
(only to prove that EvalView notices a change; it never touches Studio).
"""
import json
import os
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ENV = Path(__file__).resolve().parents[2] / ".env"   # repo root .env (git-ignored)
_cfg = {}
for line in ENV.read_text(encoding="utf-8").splitlines():
    if "=" in line and not line.lstrip().startswith("#"):
        k, v = line.split("=", 1)
        _cfg[k.strip()] = v.strip().strip('"').strip("'")
BASE = _cfg.get("STUDIO_BASE_URL", "https://studio.xccelera.ai").rstrip("/") + "/api/v1"
_token = {"v": None}


def http(method, path, body=None, token=None):
    req = urllib.request.Request(BASE + path, method=method, headers={"Accept": "application/json", "Content-Type": "application/json"})
    if token:
        req.add_header("Authorization", "Bearer " + token)
    data = json.dumps(body).encode() if body is not None else None
    with urllib.request.urlopen(req, data=data, timeout=60) as r:
        return json.loads(r.read().decode())


def token():
    if not _token["v"]:
        d = http("POST", "/auth/login", {"email": _cfg["STUDIO_ADMIN_EMAIL"], "password": _cfg["STUDIO_ADMIN_PASSWORD"]})
        _token["v"] = d["access_token"]
    return _token["v"]


def playbook_as_steps(key):
    det = http("GET", f"/playbooks/{key}", token=token())
    ver = http("GET", f"/playbooks/{key}/versions/{det['published']['version']}", token=token())
    steps = []
    for n in ver["flow"]["nodes"]:
        t = n["type"]
        if t == "step":
            steps.append({"tool": f"step:{n['skill_key']}", "parameters": {"id": n["id"], "agent": n.get("agent_key")}, "output": n["label"]})
        elif t == "gate":
            rej = n.get("on_reject") or {}
            roles = list(n.get("roles") or [])
            steps.append({"tool": f"gate:{n['kind']}", "parameters": {"id": n["id"], "roles": roles, "quorum": n.get("quorum"),
                                                                     "on_reject": rej.get("action"), "target": rej.get("target")}, "output": n["label"]})
        elif t == "wait":
            steps.append({"tool": "wait:" + str(n.get("event")), "parameters": {"id": n["id"]}, "output": n["label"]})
    sim = os.environ.get("SHIM_SIMULATE", "")
    if sim == "drop_step":
        steps = [s for i, s in enumerate(steps) if i != 1]
    elif sim == "gate_role":
        for s in steps:
            if s["tool"].startswith("gate:") and s["parameters"]["roles"]:
                s["parameters"]["roles"] = ["intern"]
                break
    return {"output": f"{ver['name']} - {ver['summary']} (version {ver['version']}, {len(steps)} phases/gates)", "steps": steps, "cost": 0.0,
            "validation_ok": (ver.get("validation") or {}).get("ok")}


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, obj):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        self._send(200, {"status": "ok"})

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(n) or b"{}")
        q = (body.get("query") or "").strip()
        try:
            if not q.startswith("playbook:"):
                return self._send(400, {"error": "query must look like playbook:<key>"})
            self._send(200, playbook_as_steps(q.split(":", 1)[1]))
        except Exception as e:  # noqa: BLE001 - report to EvalView as a normal error
            self._send(500, {"error": str(e)[:200]})


if __name__ == "__main__":
    port = int(os.environ.get("SHIM_PORT", "8777"))
    print(f"studio shim on http://127.0.0.1:{port} (read-only)", flush=True)
    HTTPServer(("127.0.0.1", port), H).serve_forever()
