"""What the Agent flows page asks for: the list of traces of a project, one trace, and two runs side by side.
Runs made before traces existed (workflow batches, playbook runs) are turned into traces once, the first time the list is opened."""
import glob
from pathlib import Path

import agentrun
import agents
import flowtrace
from core import load_json
import studio as S

BACKFILL_MAX = 15


def _stage_names(cid, entry):
    """The stages of the workflow a batch ran: the same entry by id, else by label, else the project's only workflow."""
    d = load_json(S.API.cdir(cid) / "discovery.json", None) or {}
    wfs = [x for x in agents.detect(d.get("screens", []), d.get("endpoints", [])) if x["kind"] == "workflow"]
    e = next((x for x in wfs if x["id"] == entry.get("id")), None) or next((x for x in wfs if x["label"] == entry.get("label")), None) or (wfs[0] if len(wfs) == 1 else None)
    return [st["name"] for st in (e or {}).get("stages", [])]


def backfill(cid):
    """Traces for the runs that were made before traces existed. Done once per project (a marker file says so)."""
    cdir = S.API.cdir(cid)
    mark = flowtrace.folder(cdir) / ".backfilled"
    if mark.exists():
        return 0
    n = 0
    batches = []
    for f in glob.glob(str(agentrun.BATCHES / "*.json")):
        b = load_json(Path(f), None)
        if b and b.get("conn") == cid and (b.get("entry") or {}).get("kind") == "workflow" and b.get("runs"):
            batches.append(b)
    for b in sorted(batches, key=lambda x: x.get("started") or 0)[-BACKFILL_MAX:]:
        names = _stage_names(cid, b["entry"]) or []
        tr = flowtrace.from_workflow(cid, "", names, b, "", f"Workflow: {b['entry'].get('label', '')[:70]}")
        tr["id"] = f"b-{b['id']}"
        tr["notes"] = ["Drawn from an earlier run, made before agent flows were recorded."] + tr["notes"]
        flowtrace.save(cdir, tr)
        n += 1
    import studio_ext
    for f in sorted((cdir / "playbook_runs").glob("*.json"))[-BACKFILL_MAX:] if (cdir / "playbook_runs").exists() else []:
        rec = load_json(f, None)
        pb = rec and studio_ext._find_pb(cid, rec.get("playbook"))
        if rec and pb:
            tr = flowtrace.from_playbook(cid, "", pb, rec)
            tr["id"] = "p-" + f.stem[:40]
            flowtrace.save(cdir, tr)
            n += 1
    mark.write_text(str(n), encoding="utf-8")
    return n


def traces(cid):
    try:
        backfill(cid)
    except Exception as exc:                                              # noqa: BLE001  (old runs that cannot be read are skipped, never in the way)
        S.log_problem(cid, "drawing agent flows of earlier runs", exc)
    return flowtrace.index(S.API.cdir(cid))


def one(cid, tid):
    tr = flowtrace.get(S.API.cdir(cid), tid)
    if tr and tr["status"] == "running" and not S.live(cid):
        tr["status"] = "stopped"                                          # the job ended (stopped, or the server restarted) before the run finished
        for n in tr["nodes"]:
            if n["status"] == "running":
                n["status"], n["note"] = "failed", "the run was stopped while this step was going on"
        flowtrace.save(S.API.cdir(cid), flowtrace.finish(tr, "stopped"))
    if tr:
        import aiextra
        lim = S.state(cid).get("agent_limits") or {}
        tr["checks"] = aiextra.budget_checks(tr, lim.get("max_cost"), lim.get("max_steps"))
    return tr


def compare(cid, a, b):
    ta, tb = one(cid, a), one(cid, b)
    if not (ta and tb):
        return None
    return flowtrace.compare(ta, tb)
