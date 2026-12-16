"""Run Schemathesis against Studio's public OpenAPI: GET only (read-only), few examples, 1 worker.
The login token is passed to the child process through an env var and is never printed."""
import os
import subprocess
import sys

REPO = str(__import__('pathlib').Path(__file__).resolve().parents[2])
sys.path.insert(0, os.path.join(REPO, "suites", "studio-demo"))
from studio_helpers import login  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
st, data, _ = login()
env = dict(os.environ, ST_TOKEN=data["access_token"], PYTHONIOENCODING="utf-8")
cmd = [
    "schemathesis", "run",
    "https://studio.xccelera.ai/api/v1/openapi.json",
    "--url", "https://studio.xccelera.ai",
    "--include-method", "GET",
    "--exclude-path-regex", "stream",
    "--header", "Authorization: Bearer " + data["access_token"],
    "--max-examples", "3",
    "--workers", "1",
    "--request-timeout", "20",
    "--phases", "examples,fuzzing",
]
out = os.path.join(HERE, "reports", "schemathesis_report.txt")
os.makedirs(os.path.dirname(out), exist_ok=True)
with open(out, "w", encoding="utf-8") as f:
    r = subprocess.run(cmd, env=env, stdout=f, stderr=subprocess.STDOUT, timeout=540)
print("exit", r.returncode, "->", out)
