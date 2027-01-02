"""Quality dashboard, the shareable report, test data, environments, replay, the application map.

Moved out of studio.py. Shared state, constants and helpers are reached through S (the studio module),
so tests that replace studio.<name> still reach this code."""
import re
import time
import checked
import covlist
import testgen
import manual as manual_mod
import urllib.parse
import testdatagen
from insights import found_in
import store
import flowrun

import studio as S

def _runs_old_to_new(cid):
    return store.runs(S.API.cdir(cid))


def quality_score(pass_rate, coverage, open_bugs):
    """0-100. Half is how much of what ran passes, 30% how much of the product is covered, 20% is lost to open bugs by severity."""
    if pass_rate is None:
        return None
    bug_part = max(0, 100 - sum(S.SEV_WEIGHT.get(b["severity"], 4) for b in open_bugs))
    cov = 0 if coverage is None else coverage
    return round(0.5 * pass_rate * 100 + 0.3 * cov * 100 + 0.2 * bug_part)


def quality(cid):
    runs, suite, bugs, gap = S._runs_old_to_new(cid), S.state(cid)["suite"], S.bugs_of(cid), S.gap_report_of(cid)
    status = S.last_status(cid, cases=True)
    kinds = {i["id"]: i.get("type") for i in suite}
    ids = set(kinds)
    latest = {k: v for k, v in status.items() if k in ids}                 # last_status reads each one with checked.judged()
    done = [v for v in latest.values() if v["status"] in ("passed", "failed")]
    pass_rate = (sum(1 for v in done if v["status"] == "passed") / len(done)) if done else None
    judged = {k for k, v in latest.items() if v["status"] in ("passed", "failed")}          # skipped, blocked and unclear results cover nothing
    if gap and gap.get("features"):
        tested = sum(1 for f in gap["features"] if f.get("status") == "tested" and judged & set(f.get("covered_by") or []))
        coverage = tested / len(gap["features"])
        cov_note = f"{tested} of {len(gap['features'])} documented features are tested"
    else:
        coverage = (len(judged) / len(ids)) if ids else None
        cov_note = f"{len(judged)} of {len(ids)} test items have passed or failed (run “Documents versus the application” for a better number)"
    open_bugs = [b for b in bugs if S.bug_open(b) and b.get("confidence") != "unverified"]          # an unconfirmed finding is a question, not a defect
    trend = []
    read = [checked.judged_run(r, kinds) for r in runs]
    for r in read[-10:]:
        ex = [x for x in r["results"] if x["status"] in ("passed", "failed")]
        hollow = sum(1 for x in r["results"] if x["status"] == "unproven")
        trend.append({"at": r.get("started"), "passed": sum(1 for x in ex if x["status"] == "passed"), "failed": sum(1 for x in ex if x["status"] == "failed"), "env": r.get("env", ""),
                      "unproven": hollow, "other": len(r["results"]) - len(ex) - hollow,
                      "rate": round(100 * sum(1 for x in ex if x["status"] == "passed") / len(ex)) if ex else None})
    flips = {}
    for r in read:
        for x in r["results"]:
            if x["status"] in ("passed", "failed"):
                flips.setdefault(x["item"], []).append(x["status"])
    unstable = [{"item": k, "title": next((i["title"] for i in suite if i["id"] == k), k), "changes": sum(1 for a, b in zip(v, v[1:]) if a != b)} for k, v in flips.items() if sum(1 for a, b in zip(v, v[1:]) if a != b) >= 2]
    sev = {k: sum(1 for b in open_bugs if b["severity"] == k) for k in S.SEV_WEIGHT}
    mods = {}
    for i in suite:
        v = latest.get(i["id"])
        m = mods.setdefault(i.get("area") or "Other", {"name": i.get("area") or "Other", "passed": 0, "failed": 0, "other": 0, "not_run": 0})
        if not v:
            m["not_run"] += 1
        elif v["status"] in ("passed", "failed"):
            m[v["status"]] += 1
        else:
            m["other"] += 1
    modules = sorted(({**m, "rate": round(100 * m["passed"] / (m["passed"] + m["failed"])) if m["passed"] + m["failed"] else None} for m in mods.values()), key=lambda m: (m["rate"] is None, m["rate"] or 0))
    return {"modules": modules, "blocked": sum(1 for v in latest.values() if v["status"] == "blocked"), "unverified": sum(1 for v in latest.values() if v["status"] == "unverified"),
            "not_judged": {st: n for st in sorted({v["status"] for v in latest.values()} - {"passed", "failed"}) if (n := sum(1 for v in latest.values() if v["status"] == st))},
            "automated": len(ids), "score": S.quality_score(pass_rate, coverage, open_bugs), "pass_rate": None if pass_rate is None else round(pass_rate * 100), "coverage": None if coverage is None else round(coverage * 100), "coverage_note": cov_note,
            "open_bugs": len(open_bugs), "fixed_bugs": sum(1 for b in bugs if b["status"] in S.DONE_STATES), "to_retest": sum(1 for b in bugs if b["status"] in ("fixed", "retest")), "severity": sev, "trend": trend, "unstable": unstable[:6], "items": len(suite), "cases": len(S.structured(cid)),
            "never_run": sum(1 for i in ids if i not in latest), "ai": S.ai_usage(cid), "last_run": runs[-1].get("started") if runs else None,
            "how": "Score = 50% of what ran passes + 30% " + ("coverage of the documented features" if gap and gap.get("features") else "share of the test items that have passed or failed")
                   + " + 20% minus open bugs (Critical 25, High 10, Medium 4, Low 1 points each)."}


def mail_draft(cid):
    """A short plain-text e-mail for the team: what ran, what is wrong (one line per distinct problem), and where the full report is. Nothing is sent."""
    import urllib.parse
    c, runs = S.API.conn(cid), S._runs_old_to_new(cid)
    run = runs[-1] if runs else None
    bugs = sorted((b for b in S.bugs_view(cid) if S.bug_open(b)), key=lambda b: (S.SEV_WEIGHT.get(b["severity"], 9) * -1, b["id"]))
    kinds = {i["id"]: i.get("type") for i in S.state(cid)["suite"]}
    res = checked.judged_run(run, kinds)["results"]
    n = {k: sum(1 for x in res if x["status"] == k) for k in ("passed", "failed", "waiting", "unproven")}
    when = time.strftime("%d %b %Y, %H:%M", time.localtime((run or {}).get("started") or time.time()))
    subject = f"[QA] {len(bugs)} open problem(s) on {c['name']} - {when}" if bugs else f"[QA] No open problems on {c['name']} - {when}" if n["passed"] + n["failed"] else f"[QA] Nothing was tested on {c['name']} - {when}"
    L = ["Hi team,", "", f"We ran automated tests on {c['name']} ({c.get('url', '')}) on {when}."]
    if res:
        other = len(res) - n["passed"] - n["failed"] - n["waiting"] - n["unproven"]          # every other state, so that the numbers add up
        hollow = f"{n['unproven']} not proven (nothing shows what was checked), " if n["unproven"] else ""
        L.append(f"Result: {n['passed']} passed, {n['failed']} failed, {hollow}{other} not finished or skipped, {n['waiting']} waiting for a person (out of {len(res)} checks).")
    L.append("")
    if bugs:
        L.append(f"Open problems ({len(bugs)}), worst first:")
        for i, b in enumerate(bugs[:8], 1):
            pages = (b.get("evidence") or {}).get("pages") or []
            L.append(f"{i}. [{b['severity']}] {b['title']}" + (f" - affects {len(pages)} pages" if len(pages) > 1 else ""))
            if b.get("actual"):
                L.append("   Seen: " + str(b["actual"]).replace("\n", " ")[:140])
        if len(bugs) > 8:
            L.append(f"...and {len(bugs) - 8} more (see the report).")
        L += ["", "The full report has the steps to see each problem, the expected result and screenshots."]
    else:
        L.append("No problems are open.")
    L += ["", "Regards,", "QA"]
    body = "\n".join(L)
    return {"subject": subject, "body": body, "mailto": "mailto:?subject=" + urllib.parse.quote(subject) + "&body=" + urllib.parse.quote(body[:1500])}


def report_html(cid, run_id=None):
    """A single self-contained HTML page: score, results of one run (the latest by default), proof screenshots and the open bugs. Opens anywhere, prints to PDF."""
    import base64
    import html as H
    c, q = S.API.conn(cid), S.quality(cid)
    runs = S._runs_old_to_new(cid)
    run = next((r for r in runs if r.get("id") == run_id), None) if run_id else (runs[-1] if runs else None)
    allb = S.bugs_of(cid)
    found_here = [b for b in allb if run and found_in(b) == run.get("id") and b.get("status") != "invalid"]          # "not a bug" is not handed on as one
    bugs = found_here + [b for b in allb if S.bug_open(b) and b not in found_here]            # what this run found, then everything else still open
    ev = S._evidence_dir(cid)

    def img(fn):
        f = ev / str(fn or "")
        return f'<img src="data:image/jpeg;base64,{base64.b64encode(f.read_bytes()).decode()}" style="max-width:520px;border:1px solid #cbd5e1;border-radius:6px">' if fn and f.is_file() and f.parent == ev else ""
    col = {"passed": "#16a34a", "failed": "#dc2626", "waiting": "#d97706", "skipped": "#64748b", "blocked": "#475569", "unverified": "#d97706", "needs_review": "#d97706", "unstable": "#d97706", "unproven": "#d97706", "test_problem": "#64748b"}
    rows = ""
    for x in checked.judged_run(run, {i["id"]: i.get("type") for i in S.state(cid)["suite"]})["results"]:
        pr = x.get("proof") or {}
        rows += (f'<tr><td>{H.escape(x.get("title", ""))}</td><td style="color:{col.get(x["status"], "#000")};font-weight:600">{H.escape(checked.label(x["status"]) if x["status"] == "unproven" else x["status"])}</td><td>{H.escape(x.get("summary", ""))}'
                 + (f'<br>{img(pr.get("screenshot"))}' if pr.get("screenshot") else "") + "</td></tr>")
    brows = "".join(f'<div style="border:1px solid #fecaca;background:#fef2f2;border-radius:8px;padding:10px;margin:8px 0"><b>{H.escape(b["id"])} · {H.escape(b["severity"])}</b> {H.escape(b["title"])}<br>'
                    f'<small>Module: {H.escape(str(b.get("module", "")))} · Owner: {H.escape(str(b.get("owner", "")))}</small><ol>' + "".join(f"<li>{H.escape(str(st))}</li>" for st in b.get("steps", [])) + "</ol>"
                    f'<div><b>Expected:</b> {H.escape(str(b.get("expected", "")))}<br><b>Actual:</b> {H.escape(str(b.get("actual", "")))}</div></div>' for b in bugs)
    mods = "".join(f'<tr><td>{H.escape(m["name"])}</td><td>{"-" if m["rate"] is None else str(m["rate"]) + "%"}</td><td>{m["passed"]}</td><td>{m["failed"]}</td><td>{m["other"]}</td><td>{m["not_run"]}</td></tr>' for m in q["modules"])
    unjudged = "".join(f'<span class="k">{H.escape(checked.label(st).capitalize())} <b>{n}</b></span>' for st, n in q["not_judged"].items() if st not in ("blocked", "unverified"))
    rr, man, rt = S.release_readiness(cid), manual_mod.summary(S.structured(cid, with_api=False)), S.rtm(cid)
    colr = {"pass": "#16a34a", "fail": "#dc2626", "warn": "#d97706", "na": "#6b7280"}
    rr_rows = "".join(f'<tr><td>{H.escape(c["name"])}</td><td style="color:{colr[c["status"]]};font-weight:600">{"not checked" if c["status"] == "na" else c["status"]}</td><td>{H.escape(c["detail"])}</td></tr>' for c in rr["checks"])
    rt_rows = "<table><tr><th>Requirement</th><th>Test cases</th><th>Coverage</th></tr>" + "".join(f'<tr><td>{H.escape(x["id"])} {H.escape(x["text"][:120])}</td><td>{H.escape(", ".join(c["id"] for c in x["cases"]) or "none")}</td><td>{H.escape(x["state"].replace("_", " "))}</td></tr>' for x in rt["rows"][:60]) + "</table>" if rt["rows"] else ""
    ai_rows = "".join(f'<p><b>{H.escape(a["kind"])}</b> {time.strftime("%Y-%m-%d %H:%M", time.localtime(a["at"]))} ({H.escape(a["env"])}): {a["pass"]} pass · {a["fail"]} fail · {a["unsure"]} need a person</p>' for a in S.ai_runs(cid)[:4] if a["kind"] != "workflow") or "<p>No AI test run yet.</p>"
    when = time.strftime("%Y-%m-%d %H:%M", time.localtime((run or {}).get("started") or time.time()))
    return f"""<!doctype html><html><head><meta charset="utf-8"><title>QA report: {H.escape(c['name'])}</title><style>
body{{font-family:Segoe UI,Arial,sans-serif;max-width:980px;margin:24px auto;padding:0 16px;color:#0f172a}}table{{border-collapse:collapse;width:100%}}td,th{{border:1px solid #e2e8f0;padding:6px 8px;text-align:left;vertical-align:top}}
th{{background:#f1f5f9}}.k{{display:inline-block;margin:4px 10px 4px 0;padding:8px 14px;background:#f1f5f9;border-radius:8px}}</style></head><body>
<h1>QA report: {H.escape(c['name'])}</h1><p>{H.escape((run or {}).get('name') or '')}{(' · ' + H.escape(str(run.get('note')))) if run and run.get('note') else ''}</p><p>{H.escape(c['url'])} · run on {when}{(' · environment ' + H.escape(str(run.get('env', '')))) if run and run.get('env') else ''}</p>
<div><span class="k">Quality score <b>{'-' if q['score'] is None else q['score']}</b></span><span class="k">Passing <b>{'-' if q['pass_rate'] is None else str(q['pass_rate']) + '%'}</b></span>
<span class="k">Open bugs <b>{q['open_bugs']}</b></span><span class="k">Blocked <b>{q['blocked']}</b></span><span class="k">Unverified <b>{q['unverified']}</b></span>{unjudged}<span class="k">Never run <b>{q['never_run']}</b></span></div>
<h2>Pass rate by module</h2><table><tr><th>Module</th><th>Pass rate</th><th>Passed</th><th>Failed</th><th>Not judged</th><th>Not run</th></tr>{mods}</table>
<h2>Release readiness: {H.escape(rr['verdict'].replace('_', ' ').upper())}</h2><table><tr><th>Check</th><th>Status</th><th>Detail</th></tr>{rr_rows}</table>
<h2>Manual testing</h2><p>{man['pass']} passed · {man['fail']} failed · {man['blocked']} blocked · {man['na']} not applicable · {man['not_run']} not run by hand · {man['approved']} of {man['total']} cases approved</p>
<h2>Requirements</h2><p>{rt['summary']['covered']} of {rt['summary']['total']} covered · {rt['summary']['pass']} passing · {rt['summary']['fail']} failing · {rt['summary']['untested']} not tested</p>{rt_rows}
<h2>AI testing</h2>{ai_rows}
<h2>Results of this run</h2><table><tr><th>Test</th><th>Result</th><th>What happened / proof</th></tr>{rows or '<tr><td colspan=3>No run yet.</td></tr>'}</table>
<h2>Bugs ({len(found_here)} found in this run, {len([b for b in bugs if b not in found_here])} others still open)</h2>{brows or '<p>None.</p>'}<p style="color:#64748b;font-size:12px">Made by QA Atlas. Evidence is from the real run; nothing was changed on the site except records named ATLAS-TEST.</p></body></html>"""


def _td_file(cid):
    return S.API.cdir(cid) / "testdata.json"


def td_of(cid):
    d = S.load_json(S._td_file(cid), {"values": [], "created": []})
    return {"values": d.get("values", []), "created": d.get("created", [])}


def td_values(cid):
    return {v["key"]: v["value"] for v in S.td_of(cid)["values"]}


def td_save(cid, values):
    """The tester's own test data (names, emails, numbers). Passwords and keys are refused: they must never be saved in files."""
    clean = []
    for v in (values or [])[:30]:
        k, val = str(v.get("key", "")).strip()[:60], str(v.get("value", "")).strip()[:200]
        if not k or not val:
            continue
        if S.SECRETISH.search(k):
            raise ValueError(f"“{k}” looks like a secret. Passwords and keys are never saved here: put them in the project's login or in the .env file.")
        clean.append({"key": k, "value": val})
    with S.LOCK:
        d = S.td_of(cid)
        d["values"] = clean
        S.save_json(S._td_file(cid), d)
    S.audit(cid, "test_data_saved", f"{len(clean)} value(s)", "tester")
    return clean


def td_vars(steps, vals):
    """Copy of the steps with {{key}} replaced by the tester's value, so one scenario can run with the tester's own data."""
    if not vals:
        return steps
    def sub(x):
        return re.sub(r"\{\{\s*([^}]+?)\s*\}\}", lambda m: vals.get(m.group(1), m.group(0)), x) if isinstance(x, str) else x
    return [{k: sub(v) for k, v in st.items()} for st in steps]


def td_generate(cid, n=10):
    """Generated good/bad values and sample records for every form found, plus what the tester still has to provide."""
    d = S.load_json(S.API.cdir(cid) / "discovery.json", None) or {}
    forms = testdatagen.forms_of(d)
    tf = S.API.cdir(cid) / "testfiles"
    have = sorted({f.suffix.lstrip(".").lower() for f in tf.glob("*")}) if tf.exists() else []
    return {"forms": testdatagen.dataset(forms, max(1, min(int(n or 10), 50))), "missing": testdatagen.missing(forms, [v["key"] for v in S.td_of(cid)["values"]], have), "have_files": have}


def td_records_csv(cid, idx, n=10):
    g = S.td_generate(cid, n)["forms"]
    return testdatagen.records_csv(g[idx]) if 0 <= idx < len(g) else ""


def td_created(cid, kind, name, note="", item="", run_id=""):
    with S.LOCK:
        d = S.td_of(cid)
        d["created"].append({"at": int(time.time()), "run": run_id, "item": item, "kind": kind, "name": str(name)[:160], "note": note[:200]})
        d["created"] = d["created"][-300:]
        S.save_json(S._td_file(cid), d)


def record_created(cid, item, res, run_id):
    """What a run that was allowed to write left behind on the site. Atlas never deletes, so this is the clean-up list for the team."""
    if not S.state(cid).get("allow_write"):
        return
    if item["type"] == "flow":
        for st in res.get("steps", []):
            if st["status"] != "passed":
                continue
            if st["do"] == "fill" and "ATLAS-TEST" in str(st.get("value") or ""):
                S.td_created(cid, "text typed", st["value"], f"typed into “{st.get('target')}”", item["id"], run_id)
            elif st["do"] == "upload":
                S.td_created(cid, "file added", st.get("target") or "file", "a sample file", item["id"], run_id)
            elif st["do"] == "click" and flowrun.WRITE.search(str(st.get("target") or "")):
                S.td_created(cid, "button pressed", st["target"], "may have created or changed a record", item["id"], run_id)
    elif item["type"] in ("agent", "workflow", "golden", "aisec", "aiqual") and res.get("status") != "skipped":
        S.td_created(cid, item["type"] + " run", item["title"], "may have created records named ATLAS-TEST-… on the site", item["id"], run_id)


def td_csv(cid):
    import csv
    import io
    import xlsxkit
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["When", "Kind", "Name", "Note", "Test item", "Run"])
    for c in S.td_of(cid)["created"]:
        w.writerow(xlsxkit.csv_row([time.strftime("%Y-%m-%d %H:%M", time.localtime(c["at"])), c["kind"], c["name"], c["note"], c.get("item", ""), c.get("run", "")]))
    return "﻿" + out.getvalue()


def envs_of(c):
    envs = list(c.get("envs") or [])
    if not any(e["url"] == c.get("url") for e in envs):
        envs.insert(0, {"name": c.get("env") or "Main", "url": c.get("url", "")})
    return envs


def env_view(cid):
    c = S.API.conn(cid)
    envs = S.envs_of(c)
    act = next((e["name"] for e in envs if e["url"] == c.get("url")), envs[0]["name"])
    return {"active": act, "envs": [{**e, "live": S.looks_live(e["url"], c)} for e in envs]}


def env_change(cid, action, name="", url=""):
    c = S.API.conn(cid)
    if not c:
        raise ValueError("project not found")
    envs, name = S.envs_of(c), re.sub(r"\s+", " ", name or "").strip()[:30]
    if action == "add":
        url = (url or "").strip().rstrip("/")
        if url and not url.startswith(("http://", "https://")):
            url = "https://" + url
        if not name or not re.match(r"^https?://[^/\s]+\.[^/\s]+|^https?://localhost|^https?://127\.", url):
            raise ValueError("a name and a full address are needed, for example Staging and https://staging.example.com")
        if any(e["name"].lower() == name.lower() for e in envs):
            raise ValueError(f"there is already an environment called {name}")
        if len(envs) >= 6:
            raise ValueError("at most 6 environments per project")
        envs.append({"name": name, "url": url})
        c["envs"] = envs
        S.API.save_conn(c)
        S.audit(cid, "environment_added", f"{name}: {url}", "tester")
    elif action == "use":
        if S.live(cid):
            raise ValueError("a run is in progress. Stop it first, then switch the environment")
        e = next((x for x in envs if x["name"] == name), None)
        if not e:
            raise ValueError("no such environment")
        c["envs"], c["url"], c["env"] = envs, e["url"], e["name"]
        S.API.save_conn(c)
        S.reset_permissions(cid, f"environment {e['name']}")                  # every environment asks again
        S.audit(cid, "environment_switched", f"{e['name']}: {e['url']}", "tester")
        S.say(cid, f"Now testing {e['name']} ({e['url']}).", "card", title="Environment changed",
            lines=([f"CARE: this does not look like a test or staging site. I will ask again before creating any test records."] if S.looks_live(e["url"], S.API.conn(cid)) else [])
            + ["The test suite stays the same. If the two sites differ, press “Is anything new on the site?”.", "Every permission (test records, agent tests, login security, sign-up, load, sign-out) is asked again for this environment."],
            buttons=[S.btn("Is anything new on the site?", "check_changes"), S.btn("Start testing everything", "run", "pri")])
    elif action == "remove":
        cur = next((e["name"] for e in envs if e["url"] == c.get("url")), "")
        if name == cur:
            raise ValueError("this is the environment in use: switch to another one first")
        c["envs"] = [e for e in envs if e["name"] != name]
        S.API.save_conn(c)
        S.audit(cid, "environment_removed", name, "tester")
    return S.env_view(cid)


def compare_runs(old, new):
    ns = {r["item"]: checked.judged(r) for r in new}
    out = []
    for o in (checked.judged(r) for r in old):
        n = ns.get(o["item"])
        if not n:
            continue
        bad = ("failed", "test_problem")
        change = ("not_comparable" if o["status"] != n["status"] and "unproven" in (o["status"], n["status"]) else "fixed" if o["status"] in bad and n["status"] == "passed" else "new_failure" if o["status"] == "passed" and n["status"] == "failed"
                  else "still_failing" if o["status"] in bad and n["status"] in bad else "same")
        out.append({"item": o["item"], "title": o.get("title", ""), "was": o["status"], "now": n["status"], "change": change})
    return out


def replay(cid, progress, run_id):
    old = store.run(S.API.cdir(cid), re.sub(r'[^A-Za-z0-9_-]', '', run_id))
    if not old:
        S.say(cid, "I could not find that run anymore.", "text")
        return {}
    have = {i["id"] for i in S.state(cid)["suite"]}
    ids = [r["item"] for r in old.get("results", []) if r["item"] in have]
    if not ids:
        S.say(cid, "None of the tests of that run exist in the suite anymore.", "text")
        return {}
    S.audit(cid, "run_replayed", f"{run_id}: {len(ids)} items", "tester")
    out = S.run_suite(cid, progress, only=ids, kind="partial", note=f"Replay of {run_id}")
    new = store.run(S.API.cdir(cid), out["run"]) if out.get("run") else None
    if not new:
        return out
    kinds = {i["id"]: i.get("type") for i in S.state(cid)["suite"]}
    cmp_ = S.compare_runs(checked.judged_run(old, kinds)["results"], checked.judged_run(new, kinds)["results"])
    lab = {"fixed": "Fixed", "new_failure": "Newly failing", "still_failing": "Still failing", "not_comparable": "Cannot be compared, one result is not proven", "same": "Same"}
    n = {k: sum(1 for x in cmp_ if x["change"] == k) for k in lab}
    S.say(cid, "Here is the replay compared with the earlier run.", "card", title=f"Replay: {n['fixed']} fixed, {n['new_failure']} newly failing, {n['still_failing']} still failing" + (f", {n['not_comparable']} not comparable" if n["not_comparable"] else ""),
        lines=[f"{lab[x['change']]}: {x['title']} ({checked.label(x['was']) if x['was'] == 'unproven' else x['was']} → {checked.label(x['now']) if x['now'] == 'unproven' else x['now']})" for x in cmp_ if x["change"] != "same"][:14] or ["Every test gave the same result as before."])
    return out


def app_map(cid):
    """Everything the exploration found, page by page, with what is tested and what the documents say. Pure data: nothing is opened."""
    d = S.load_json(S.API.cdir(cid) / "discovery.json", None)
    if not d:
        return {"pages": [], "totals": {}}
    suite, gap = S.state(cid)["suite"], S.gap_report_of(cid) or {}
    documented = {f["screen"]: f for f in gap.get("features", []) if f.get("screen")}
    undocumented = {u["path"] for u in gap.get("undocumented", [])}
    by_page = {}
    for e in d.get("endpoints", []):
        for sc in e.get("screens", []) or []:
            by_page.setdefault(sc, []).append(f"{e['method']} {e['path']}")
    pages = []
    for sc in d.get("screens", []):
        sf = sc.get("surfaces") or {}
        btns = []
        for b in sf.get("btns", []):
            if not b.get("inNav") and b["text"] and b["text"] not in btns and not b.get("inDialog"):
                btns.append(b["text"])
        tests = [i for i in suite if (i["type"] == "flow" and any(st.get("do") == "goto" and str(st.get("value", "")).split("?")[0].rstrip("/") == sc["path"].rstrip("/") for st in i.get("steps", [])))
                 or (i["type"] == "api" and i.get("area") == sc["name"])]
        forms = [{"opener": x["via"], "fields": [b.get("label") or b.get("placeholder") for b in x.get("boxes", [])] + [c["label"] for c in x.get("checks", [])],
                  "required": [b.get("label") for b in x.get("boxes", []) if b.get("required")], "buttons": [b["text"] for b in x.get("btns", []) if b.get("inDialog") and not re.match(r"close", b["text"], re.I)],
                  "files": [f.get("label") or "file" for f in x.get("files", [])]} for x in sc.get("deep") or []]
        pages.append({"path": sc["path"], "name": sc["name"], "title": sc.get("title", ""), "error": sc.get("error", ""), "buttons": btns[:14], "fields": [b.get("label") or b.get("placeholder") for b in sf.get("boxes", [])][:10],
                      "uploads": [f.get("label") or "file" for f in sf.get("files", [])], "forms": forms, "tabs": sc.get("tabs") or [],
                      "stages": [{"name": g["name"], "actions": g.get("actions", [])} for g in sc.get("stages") or []], "apis": sorted(set(by_page.get(sc["name"], [])))[:12],
                      "tests": [{"id": i["id"], "title": i["title"]} for i in tests][:6], "documented": (documented.get(sc["path"]) or {}).get("name", ""), "undocumented": sc["path"] in undocumented})
    return {"at": d.get("at"), "pages": pages, "login": bool(d.get("login")), "totals": {
        "pages": len(pages), "apis": len(d.get("endpoints", [])), "forms": sum(len(p["forms"]) for p in pages), "tabs": sum(len(p["tabs"]) for p in pages),
        "workflows": sum(1 for p in pages if p["stages"]), "uploads": sum(1 for p in pages if p["uploads"] or any(f["files"] for f in p["forms"])), "untested": sum(1 for p in pages if not p["tests"] and not p["error"])}}


def coverage_of(cid):
    """What exploring found against what was really tested (see coverage.py)."""
    d = S.load_json(S.API.cdir(cid) / "discovery.json", None)
    if not d:
        return covlist.build({}, [])
    suite = S.state(cid)["suite"]
    runs = [dict(r) for r in S._runs_old_to_new(cid)]
    cases, memo = {}, {}
    if any(i["type"] in ("api", "apiwrite") for i in suite):
        for i in suite:
            if i["type"] == "api":
                cases.update({x["id"]: x["endpoint"] for x in S._api_cases(cid, i, memo)})
            elif i["type"] == "apiwrite":
                cases.update({x["id"]: x["endpoint"] for x in S._write_cases(cid, i)})
    return covlist.build(d, suite, runs, bool(S.state(cid).get("allow_write")), cases, testgen.families(d.get("endpoints", [])))
