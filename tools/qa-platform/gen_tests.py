"""Generate one EvalView test YAML per Studio playbook (read-only: GET only)."""
import json
import os
import sys

REPO = str(__import__('pathlib').Path(__file__).resolve().parents[2])
sys.path.insert(0, os.path.join(REPO, "suites", "studio-demo"))
from studio_helpers import call, login  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "tests")
os.makedirs(OUT, exist_ok=True)

st, data, _ = login()
tok = data["access_token"]
st, pbs, _ = call("GET", "/playbooks", tok)
rows = pbs if isinstance(pbs, list) else pbs.get("items", [])
print("playbooks:", len(rows))

import urllib.request  # noqa: E402

made = 0
for pb in rows:
    key = pb["key"]
    req = urllib.request.Request(
        "http://127.0.0.1:8777",
        data=json.dumps({"query": f"playbook:{key}"}).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        out = json.load(urllib.request.urlopen(req, timeout=60))
    except Exception as e:  # noqa: BLE001
        print("skip", key, e)
        continue
    seq = [s["tool"] for s in out.get("steps", [])]
    if not seq:
        print("no steps", key)
        continue
    # keep the YAML simple and explicit
    lines = [
        f"name: playbook-{key}",
        f"description: Shape of Studio playbook '{key}' (phases and gates in order).",
        "input:",
        f"  query: \"playbook:{key}\"",
        "expected:",
        "  tools:",
    ]
    for t in dict.fromkeys(seq):
        lines.append(f"    - \"{t}\"")
    lines.append("  tool_sequence:")
    for t in seq:
        lines.append(f"    - \"{t}\"")
    lines += [
        "thresholds:",
        "  min_score: 0",
        "  max_cost: 0.01",
        "  max_latency: 60000",
    ]
    with open(os.path.join(OUT, f"{key}.yaml"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    made += 1
print("yaml written:", made)
