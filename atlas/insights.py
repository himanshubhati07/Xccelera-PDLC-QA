"""Insights over time for one project, from the saved runs and bugs (no AI, nothing is run):

  runs       every run: when, what kind, how many passed / failed / skipped, the pass rate
  flaky      tests whose result keeps changing between passed and failed without anyone touching them
  failing    tests that failed most often in the last runs
  changes    the latest run against the run before: what newly failed, what got fixed
  bugs       bugs found and fixed per week, and the open bugs by severity
  trust      can the results be believed: bugs a person marked "not a bug", failures that were the test's own fault, and a few results per run a person checks
  headline   a few plain sentences that say what all of this means
"""
import random
import time

import checked

RECENT = 10            # runs looked at for flaky and failing tests
WEEKS = 8
JUDGED = ("passed", "failed")
SAMPLE = 10            # results per run picked for a person to check
TRUST_RUNS = 10
CHECKABLE = ("passed", "failed", "test_problem")


def found_in(bug):
    """The run that found a bug: from its history, because the runs of older bugs were saved sorted by their random ids."""
    note = str(((bug.get("history") or [{}])[0]).get("note") or "")
    return note[len("found in run "):] if note.startswith("found in run ") else (bug.get("runs") or [""])[0]


def _counts(results):
    c = {"passed": 0, "failed": 0, "skipped": 0, "unproven": 0, "other": 0}
    for x in results:
        st = x.get("status")
        c[st if st in c else "other"] += 1
    return c


def _rate(c):
    n = c["passed"] + c["failed"]
    return round(100 * c["passed"] / n) if n else None


def _week(t):
    return time.strftime("%Y-%m-%d", time.localtime(t - (time.localtime(t).tm_wday * 86400)))      # the Monday of that week


def sample(run, n=SAMPLE):
    """The results of a run a person is asked to check: always the same ones for the same run (the run id is the seed), passed and failed alike."""
    pool = [x for x in run.get("results") or [] if x.get("item") and x.get("status") in CHECKABLE]
    return random.Random(str(run.get("id"))).sample(pool, min(n, len(pool)))


def _pct(a, b):
    return round(100 * a / b) if b else None


def trust(runs, bugs, reviews=None):
    """How far the results can be believed, per run (newest first) and over all of them."""
    reviews = reviews or {}
    auto = [b for b in bugs if b.get("runs") and not str(b.get("key", "")).startswith("manual:")]           # bugs a person wrote are not Atlas's alarms
    rows = []
    for r in [r for r in runs if r.get("results")][-TRUST_RUNS:][::-1]:
        rid, res = r.get("id"), r["results"]
        first = [b for b in auto if found_in(b) == rid]
        again = [b for b in auto if b.get("status") == "invalid" and rid in b["runs"] and found_in(b) != rid]
        rev = reviews.get(rid) or {}
        picked = [{"item": x["item"], "title": x.get("title") or x["item"], "status": x.get("status"), "summary": str(x.get("summary") or "")[:220],
                   **({"verdict": rev[x["item"]]["verdict"], "note": rev[x["item"]].get("note", ""), "by": rev[x["item"]].get("by", "")} if x["item"] in rev else {})} for x in sample(r)]
        rows.append({"id": rid, "no": r.get("no"), "name": r.get("name") or "", "at": r.get("started"), "total": len(res),
                     "bugs_found": len(first), "bugs_invalid": sum(b.get("status") == "invalid" for b in first), "false_alarms_again": len(again),
                     "failed": sum(x.get("status") == "failed" for x in res), "test_problems": sum(x.get("status") == "test_problem" for x in res),
                     "sample": picked, "checked": sum("verdict" in x for x in picked), "wrong": sum(x.get("verdict") == "wrong" for x in picked)})
    invalid = sum(b.get("status") == "invalid" for b in auto)
    fails = sum(x["failed"] + x["test_problems"] for x in rows)
    tps = sum(x["test_problems"] for x in rows)
    checked = [v for run in reviews.values() for v in run.values() if v.get("verdict")]
    right = sum(v["verdict"] == "right" for v in checked)
    total = {"bugs": len(auto), "invalid": invalid, "false_alarm_pct": _pct(invalid, len(auto)),
             "failures": fails, "test_problems": tps, "test_problem_pct": _pct(tps, fails),
             "checked": len(checked), "right": right, "right_pct": _pct(right, len(checked))}
    return {"runs": rows, "total": total, "headline": trust_words(total)}


def trust_words(t):
    out = []
    if t["bugs"]:
        out.append(f"{t['invalid']} of the {t['bugs']} bugs Atlas found were marked “not a bug” by a person ({t['false_alarm_pct']}% false alarms)." if t["invalid"]
                   else f"None of the {t['bugs']} bugs Atlas found has been marked “not a bug” yet. Mark one when it is a false alarm, so this number tells the truth.")
    if t["failures"]:
        out.append(f"{t['test_problems']} of {t['failures']} failures in the latest runs were the test's own fault, not the site's ({t['test_problem_pct']}%).")
    if t["checked"]:
        out.append(f"A person checked {t['checked']} results: Atlas was right in {t['right']} of them ({t['right_pct']}%).")
    else:
        out.append(f"Nobody has checked a sample yet: open a run below and say for each of its {SAMPLE} picked results whether Atlas was right.")
    return out


def project(runs, bugs, done_states=("closed", "verified", "invalid"), reviews=None, kinds=None):
    """runs old to new (the saved run records), bugs as saved, kinds = {item id: test type} of the suite. Returns the insights as one dict."""
    runs = [{**r, **checked.judged_run(r, kinds)} for r in runs]          # everything below reads a result that proves nothing as "unproven"
    rows = []
    for r in runs:
        res = r.get("results") or []
        if not res:
            continue
        c = _counts(res)
        rows.append({"id": r.get("id"), "no": r.get("no"), "name": r.get("name") or "", "kind": r.get("kind") or "", "state": r.get("state") or "", "at": r.get("started"),
                     "minutes": round(((r.get("ended") or r.get("started") or 0) - (r.get("started") or 0)) / 60, 1), "total": len(res), **c, "pass_rate": _rate(c)})
    titles = {x["item"]: x.get("title") or x["item"] for r in runs for x in r.get("results") or [] if x.get("item")}
    hist = {}
    for r in [r for r in runs if r.get("results")][-RECENT:]:
        for x in r["results"]:
            if x.get("item"):
                hist.setdefault(x["item"], []).append(x.get("status"))
    flaky = []
    for item, sts in hist.items():
        judged = [s for s in sts if s in JUDGED]
        flips = sum(1 for a, b in zip(judged, judged[1:]) if a != b)
        if len(judged) >= 3 and flips >= 2:
            flaky.append({"item": item, "title": titles.get(item, item), "flips": flips, "history": judged[-8:]})
    flaky.sort(key=lambda x: -x["flips"])
    failing = sorted(({"item": i, "title": titles.get(i, i), "failed": sts.count("failed"), "ran": len(sts)} for i, sts in hist.items() if "failed" in sts),
                     key=lambda x: (-x["failed"], x["item"]))[:10]
    changes = {"new_failures": [], "fixed": [], "compared": None}
    judged_runs = [r for r in runs if r.get("results")]
    if len(judged_runs) >= 2:
        last, before = judged_runs[-1], judged_runs[-2]
        was = {x["item"]: x.get("status") for x in before["results"] if x.get("item")}
        for x in last["results"]:
            w = was.get(x.get("item"))
            if w == "passed" and x.get("status") == "failed":
                changes["new_failures"].append({"item": x["item"], "title": titles.get(x["item"], x["item"])})
            elif w == "failed" and x.get("status") == "passed":
                changes["fixed"].append({"item": x["item"], "title": titles.get(x["item"], x["item"])})
        changes["compared"] = [before.get("name") or before.get("id"), last.get("name") or last.get("id")]
    weeks = {}
    now = time.time()
    for k in range(WEEKS - 1, -1, -1):
        weeks[_week(now - k * 7 * 86400)] = {"found": 0, "fixed": 0}
    for b in bugs:
        if b.get("first_seen") and _week(b["first_seen"]) in weeks:
            weeks[_week(b["first_seen"])]["found"] += 1
        if b.get("fixed_at") and b.get("status") in done_states and _week(b["fixed_at"]) in weeks:
            weeks[_week(b["fixed_at"])]["fixed"] += 1
    open_bugs = [b for b in bugs if b.get("status") not in done_states]
    sev = {}
    for b in open_bugs:
        sev[b.get("severity") or "Unknown"] = sev.get(b.get("severity") or "Unknown", 0) + 1
    return {"runs": rows[-30:], "flaky": flaky[:10], "failing": failing, "changes": changes,
            "bugs": {"weeks": [{"week": w, **v} for w, v in weeks.items()], "open": len(open_bugs), "by_severity": sev},
            "headline": headline(rows, flaky, failing, changes, open_bugs), "trust": trust(runs, bugs, reviews)}


def headline(rows, flaky, failing, changes, open_bugs):
    """A few plain sentences: where the quality is going and what to look at first."""
    out = []
    big = [r for r in rows if r["total"] >= 5]                                           # runs of one or two tests say little about the whole product
    full = [r for r in big if r["pass_rate"] is not None]
    if big and big[-1]["pass_rate"] is None:
        out.append("The latest bigger run could not judge any test, so it has no pass rate.")
    elif len(full) >= 2:
        a, b = full[0]["pass_rate"], full[-1]["pass_rate"]
        trend = "went up" if b > a else "went down" if b < a else "stayed the same"
        out.append(f"Over the last {len(full)} bigger runs the pass rate {trend}: {a}% then, {b}% in the latest run.")
    elif full:
        out.append(f"The latest bigger run passed {full[-1]['pass_rate']}% of the tests it could judge. Run the tests again later to see a trend.")
    else:
        out.append("There are no runs with enough tests yet to show a trend.")
    if rows and rows[-1].get("unproven"):
        out.append(f"{rows[-1]['unproven']} result(s) of the latest run are not proven (nothing shows what was checked), so they count neither as passed nor as failed.")
    if changes["new_failures"]:
        out.append(f"{len(changes['new_failures'])} test(s) passed in the run before and fail now (look at these first): {', '.join(x['item'] for x in changes['new_failures'][:4])}.")
    if changes["fixed"]:
        out.append(f"{len(changes['fixed'])} test(s) failed before and pass now.")
    if flaky:
        out.append(f"{len(flaky)} test(s) keep changing between passed and failed, so their result cannot be trusted yet: {', '.join(x['item'] for x in flaky[:3])}.")
    if failing and failing[0]["failed"] >= 3:
        out.append(f"{failing[0]['item']} failed {failing[0]['failed']} of its last {failing[0]['ran']} runs.")
    high = [b for b in open_bugs if b.get("severity") in ("Critical", "High")]
    out.append(f"{len(open_bugs)} bug(s) are open" + (f", {len(high)} of them Critical or High." if high else ", none of them Critical or High."))
    return out
