"""Run the Atlas tests of a project from a CI job and use the answer as the job's result.

    python atlas/ci.py --project my-project --url http://127.0.0.1:8910 --token $ATLAS_CI_TOKEN [--no-wait]

Exit code 0: the run finished, judged at least one test, nothing failed and no open Critical/High bug. 1: something to look at. 2: could not start or the time ran out.
Switch it on by putting ATLAS_CI_TOKEN=<16 or more random characters> in Atlas's .env. Without that the server refuses every CI call.
"""
import argparse
import json
import sys
import time
import urllib.error
import urllib.request


def call(url, body=None):
    req = urllib.request.Request(url, json.dumps(body).encode() if body is not None else None, {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", required=True)
    ap.add_argument("--url", default="http://127.0.0.1:8910")
    ap.add_argument("--token", required=True)
    ap.add_argument("--no-wait", action="store_true")
    ap.add_argument("--timeout", type=int, default=3600)
    a = ap.parse_args(argv)
    st, r = call(a.url + "/api/studio/ci", {"id": a.project, "token": a.token})
    if st != 200:
        print(f"could not start: {r.get('error') or r.get('reason')}")
        return 2
    print("run started")
    if a.no_wait:
        return 0
    t0 = time.time()
    time.sleep(5)
    while time.time() - t0 < a.timeout:
        st, r = call(f"{a.url}/api/studio/ci/status?id={a.project}&token={a.token}")
        if st != 200:
            print("status failed:", r)
            return 2
        if r["state"] != "running":
            print(f"passed {r['passed']}, failed {r['failed']}, blocked {r['blocked']}, skipped {r.get('skipped', 0)}, unverified {r.get('unverified', 0)}, unproven {r.get('unproven', 0)}, open bugs {r['open_bugs']}")
            if not r["passed"] and not r["failed"]:
                print("Nothing was judged, so this is not a success.")
            for b in r["critical_high_bugs"]:
                print(f"  {b['id']} [{b['severity']}] {b['title']}")
            if r.get("ai_gate"):
                print("AI pass rules " + ("met" if r["ai_gate"].get("ok") else "NOT met") + ":")
                for ln in r["ai_gate"].get("lines", []):
                    print("  " + ln)
            return r["exit"]
        time.sleep(15)
    print("timed out waiting for the run")
    return 2


if __name__ == "__main__":
    sys.exit(main())
