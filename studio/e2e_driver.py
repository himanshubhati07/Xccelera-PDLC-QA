"""Studio E2E driver: starts ONE run on studio.xccelera.ai from a prompt and walks it to the end like a tester would.

Started by the QA Testing dashboard (studio/server.py) with the path of a job file. It
  1. logs in with STUDIO_ADMIN_* from .env (never printed),
  2. asks Studio's intake which workflow fits the prompt (unless a workflow was chosen),
  3. starts the run,
  4. answers the agents' questions and approves the gates that belong to THIS run only,
  5. writes its progress to the job file so the dashboard can show it.

Safety: it only ever touches its own run, never answers a secret/credential question with a made-up value,
stops when the same step keeps asking (stuck), after max approvals, after max minutes, or when the dashboard
writes a .stop file next to the job file. A stopped driver never cancels the run on Studio (it just stops helping).
"""
import json
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "suites" / "studio-demo"))
from studio_helpers import call, login  # noqa: E402

SECRET = re.compile(r"token|api[_ ]?key|credential|vault|secret|connector|password|sandbox environment|account[_ ]id", re.I)
job_file = Path(sys.argv[1])
cfg = json.loads(job_file.read_text(encoding="utf-8"))
stop_file = job_file.with_suffix(".stop")
t0 = time.time()
tok = [None, 0.0]


def T():
    if not tok[0] or time.time() - tok[1] > 600:
        tok[0] = login()[1]["access_token"]
        tok[1] = time.time()
    return tok[0]


def save(**kw):
    cfg.update(kw)
    cfg["updated"] = time.time()
    job_file.write_text(json.dumps(cfg, indent=1, default=str), encoding="utf-8")


def retry(fn, *a, tries=4):
    for i in range(tries):
        try:
            return fn(*a)
        except Exception:  # noqa: BLE001  (network blip: wait and try again)
            if i == tries - 1:
                raise
            time.sleep(5 * (i + 1))


def answer_for(q):
    if SECRET.search(q.get("question") or ""):
        return ("Not available in this test environment. Please skip the part that needs it, mark it clearly as NOT DONE "
                "in your output, and continue. Do not pretend it was done. (Answered by the automated QA test.)")
    hint = (cfg.get("answer_hint") or "").strip()
    return ((hint + " ") if hint else "") + ("Use the details in the original request. Where the request is silent, pick the simplest "
            "sensible option and state your assumption in the output. (Answered by the automated QA test.)")


def main():
    save(state="starting", message="Logging in to Studio")
    pid = cfg["studio_project_id"]
    playbook, intake_id = cfg.get("playbook") or "", None
    st, i, _ = retry(call, "POST", f"/projects/{pid}/intake", T(), {"text": cfg["prompt"]})
    if st not in (200, 201):
        return save(state="error", message=f"Studio intake failed (HTTP {st})")
    intake_id = i.get("id")
    save(classification=i.get("classification"), recommended=i.get("recommended"), needs_confirmation=i.get("needs_confirmation"))
    if not playbook:
        playbook = i.get("recommended") or ""
    if not playbook:
        return save(state="error", message="Studio did not recommend a workflow for this prompt. Nothing was started.")
    save(playbook=playbook, message="Starting the run")
    st, run, _ = retry(call, "POST", f"/projects/{pid}/runs", T(),
                       {"title": cfg["title"], "request": cfg["prompt"], "playbook_key": playbook, "intake_id": intake_id})
    if st not in (200, 201):
        return save(state="error", message=f"Studio would not start the run (HTTP {st}): {str(run)[:160]}")
    rid = run["id"]
    save(state="running", run_id=rid, message="Run started")
    done_q, role_done, approvals, answers = set(), set(), 0, 0
    max_appr, max_sec = int(cfg.get("max_approvals") or 60), int(cfg.get("max_minutes") or 90) * 60
    while time.time() - t0 < max_sec:
        if stop_file.exists():
            return save(state="stopped", message="Stopped from the dashboard. The run itself stays on Studio.")
        r = retry(call, "GET", f"/runs/{rid}", T())[1]
        save(run_status=r["status"], node=r.get("current_node_id"), approvals=approvals, answers=answers,
             steps={s["node_id"]: s["status"] for s in r["steps"]})
        if r["status"] in ("succeeded", "failed", "cancelled", "exited"):   # "exited" = the playbook left on purpose (gate on_reject: exit)
            return save(state=r["status"], message=r.get("error") or "Run finished")
        for q in retry(call, "GET", f"/runs/{rid}/questions", T())[1] or []:
            if q.get("status") != "open" or q["id"] in done_q:
                continue
            if q.get("attempt", 1) > 3:
                return save(state="stuck", message=f"Step '{q.get('node_id')}' kept asking the same thing. Stopped helping.")
            retry(call, "POST", f"/questions/{q['id']}/answer", T(), {"answer": answer_for(q)})
            done_q.add(q["id"])
            answers += 1
        if cfg.get("auto_approve", True):
            for a in retry(call, "GET", "/approvals", T())[1] or []:
                if a.get("run_id") != rid or approvals >= max_appr:
                    continue
                for role in [x for x in (a.get("roles") or []) if x]:
                    if (a["id"], role) in role_done:
                        continue
                    retry(call, "POST", f"/approvals/{a['id']}/decision", T(),
                          {"decision": "approve", "comment": "Approved by the automated QA test run.", "as_role": role})
                    role_done.add((a["id"], role))
                    approvals += 1
        time.sleep(12)
    save(state="timeout", message=f"Gave up after {cfg.get('max_minutes') or 90} minutes. The run stays on Studio.")


try:
    main()
except Exception as e:  # noqa: BLE001
    save(state="error", message=str(e)[:200])
