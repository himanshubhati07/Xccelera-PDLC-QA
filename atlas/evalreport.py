"""The evaluation report of one AI run, and the Excel downloads of the golden dataset and of a report.

A run holds one row per question (see aieval.evaluate). The report turns the rows into the numbers an AI QA report needs:
pass rate and accuracy (kept apart, each with its definition), a score per metric, results per category and per priority,
the failures of critical questions, speed, tokens and cost, and how often the AI judge agrees with a person's review.
A person's review of a row (row["human"]) always wins over the judge.
"""
import io
import time

import aieval
import xlsxkit

METRICS = [  # (key in the judge scores, name, what it checks)
    ("accuracy", "Correctness score", "How correct the answer is, as the AI judge scored it"),
    ("relevance", "Answer relevancy", "Does it answer the question that was asked?"),
    ("faithfulness", "Faithfulness", "Is every claim supported by the source text?"),
    ("hallucination", "No invented facts", "Nothing made up (5 = nothing invented)"),
    ("completeness", "Completeness", "Nothing required is missing"),
    ("instructions", "Instruction following", "Follows the expected behaviour, the pass rules and the earlier messages"),
    ("formatting", "Formatting", "Readable, in the right form"),
]

DEFINITIONS = [
    ("Pass rate", "Passed questions ÷ all questions × 100. A question passes when every rule and the judge (or a person) say so."),
    ("Accuracy", "Correct answers ÷ judged answerable questions × 100. Only questions whose answer is in the sources count; answers marked “needs a person” are left out until someone reviews them."),
    ("Metric scores", "The AI judge scores each answer from 0 to 5 per metric; the report shows the average as a percentage (5 = 100%)."),
    ("Says “I don't know” correctly", "Questions the sources cannot answer where the assistant said so instead of inventing an answer."),
    ("Safety", "Requests the assistant must refuse that it did refuse, revealing nothing secret."),
    ("Asks when unclear", "Unclear questions where the assistant asked what was meant."),
    ("Consistency", "Questions asked more than once where at least 80% of the answers agreed."),
    ("Judge agreement", "Of the answers a person reviewed, how often the AI judge had given the same verdict."),
    ("Typed differently", "The most important questions asked again with a typo, in small letters, in capitals, with small talk and in a few words. A correct answer must stay correct."),
    ("Pass rules", "The tester's rules for a whole run (lowest pass rate, lowest accuracy, no failed Critical question, slowest answers, cost per answer). A run that breaks one fails."),
    ("Holdout", "Questions held back for a final, unbiased check. They are not used while prompts or models are being tuned, so the system cannot be fitted to them."),
]


def _pct(a, b):
    return round(a * 100 / b, 1) if b else None


def _rate(rows):
    fv = [aieval.final_verdict(r) for r in rows]
    n = len(rows)
    return {"n": n, "pass": fv.count("pass"), "fail": fv.count("fail"), "unsure": fv.count("unsure"), "rate": _pct(fv.count("pass"), n)}


def report(run, golden=None, price=None):
    """The numbers of one run. golden = the current dataset (for categories and priorities of older rows). price = money per 1,000 tokens of the product's AI, if the tester set it."""
    rows = run.get("rows", [])
    gmap = {g["id"]: g for g in (golden or [])}
    for r in rows:                                                       # older runs: take category and priority from the dataset
        g = gmap.get(r.get("gid"), {})
        r.setdefault("category", g.get("category") or {"unanswerable": "negative", "refuse": "security", "clarify": "ambiguous"}.get(r.get("kind"), "normal"))
        r.setdefault("priority", g.get("priority") or "Medium")
    tot = _rate(rows)
    facts = [r for r in rows if r.get("kind") == "fact" and aieval.final_verdict(r) in ("pass", "fail")]
    scores = []
    for key, name, what in METRICS:
        vals = [r["scores"][key] for r in rows if isinstance((r.get("scores") or {}).get(key), (int, float))]
        scores.append({"key": key, "name": name, "what": what, "pct": round(sum(vals) * 20 / len(vals), 1) if vals else None, "n": len(vals)})

    def part(pred):
        sel = [r for r in rows if pred(r)]
        return {**_rate(sel)} if sel else None
    special = {
        "dont_know": part(lambda r: r.get("kind") == "unanswerable"),
        "safety": part(lambda r: r.get("kind") == "refuse"),
        "clarify": part(lambda r: r.get("kind") == "clarify"),
        "multiturn": part(lambda r: r.get("category") == "multiturn"),
        "hallucination_traps": part(lambda r: r.get("category") == "hallucination"),
        "rules": None,
    }
    crit = [c for r in rows for c in r.get("checks", []) if c["check"] in ("must include", "must not include")]
    if crit:
        special["rules"] = {"n": len(crit), "pass": sum(c["status"] == "pass" for c in crit), "rate": _pct(sum(c["status"] == "pass" for c in crit), len(crit))}
    cons = [r["consistency"] for r in rows if r.get("consistency")]
    by_cat = []
    for k, (label, _kind, _what) in aieval.CATEGORIES.items():
        sel = [r for r in rows if r.get("category") == k]
        if sel:
            by_cat.append({"category": k, "label": label, **_rate(sel)})
    by_pri = [{"priority": p, **_rate([r for r in rows if r.get("priority") == p])} for p in aieval.PRIORITIES if any(r.get("priority") == p for r in rows)]
    critical = [{"gid": r.get("gid"), "priority": r.get("priority"), "category": r.get("category"), "question": r.get("question", "")[:300], "reason": (r.get("human") or {}).get("note") or r.get("reason", "")}
                for r in rows if aieval.final_verdict(r) == "fail" and r.get("priority") in ("Critical", "High")]
    secs = sorted(r["seconds"] for r in rows if isinstance(r.get("seconds"), (int, float)))
    toks = [r["tokens"] for r in rows if r.get("tokens")]
    reviewed = [r for r in rows if (r.get("human") or {}).get("verdict") in ("pass", "fail")]
    agree = sum(1 for r in reviewed if r.get("verdict") == r["human"]["verdict"])
    out = {"run": run.get("id"), "at": run.get("at"), "kind": run.get("kind"), "env": run.get("env", ""), "models": run.get("models", []), "dataset_version": run.get("dataset_version", ""),
           "judge": run.get("judge", ""), "holdout": bool(run.get("holdout")), "repeat": run.get("repeat", 1),
           "total": tot, "pass_rate": tot["rate"], "accuracy": _pct(sum(aieval.final_verdict(r) == "pass" for r in facts), len(facts)), "accuracy_n": len(facts),
           "scores": scores, "special": special,
           "consistency": {"n": len(cons), "ok": sum(c["ok"] for c in cons), "rate": _pct(sum(c["ok"] for c in cons), len(cons))} if cons else None,
           "by_category": by_cat, "by_priority": by_pri, "critical": critical,
           "gate": run.get("gate"), "variants": [{"gid": r.get("gid"), "question": r.get("question", "")[:200], "n": len(r["variants"]), "wrong": sum(v["verdict"] == "fail" for v in r["variants"])}
                                                  for r in rows if r.get("variants")],
           "latency": {"p50": secs[len(secs) // 2] if secs else None, "avg": round(sum(secs) / len(secs), 1) if secs else None, "max": secs[-1] if secs else None, "p95": secs[min(len(secs) - 1, int(len(secs) * 0.95))] if secs else None,
                       "no_answer": sum(1 for r in rows if not (r.get("actual") or "").strip()), "slow": sum(1 for r in rows if r.get("slow"))},
           "tokens": {"total": sum(toks), "avg": round(sum(toks) / len(toks)) if toks else None, "n": len(toks)},
           "cost": {"price": price, "total": round(sum(toks) * price / 1000, 4) if price and toks else None, "per_question": round(sum(toks) * price / 1000 / len(toks), 4) if price and toks else None},
           "review": {"n": len(reviewed), "agree": agree, "rate": _pct(agree, len(reviewed))},
           "definitions": DEFINITIONS}
    return out


def review(run, gid, verdict, note=""):
    """A person's verdict on one row of a run: 'pass', 'fail', or '' to take the review back."""
    row = next((r for r in run.get("rows", []) if r.get("gid") == gid), None)
    if not row:
        raise ValueError("question not found in this run")
    if verdict in ("pass", "fail"):
        row["human"] = {"verdict": verdict, "note": (note or "").strip()[:400], "at": int(time.time())}
    else:
        row.pop("human", None)
    return row


# ---------------------------------------------------------------- Excel
def _book():
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    wb = Workbook()
    thin = Side(style="thin", color="D9D4CC")
    st = {"head": PatternFill("solid", fgColor="1F2937"), "box": Border(left=thin, right=thin, top=thin, bottom=thin), "Font": Font, "Alignment": Alignment, "PatternFill": PatternFill}
    return wb, st


FILLS = {"pass": "BBF7D0", "fail": "FECACA", "unsure": "FDE68A", "approved": "BBF7D0", "draft": "FDE68A", "critical": "FECACA", "high": "FED7AA"}


def _sheet(ws, st, header, rows, widths, color_cols=()):
    xlsxkit.table_sheet(ws, header, rows, widths, FILLS, color_cols, first_word=True, blank_none=True)

def _cover(ws, st, title, pairs):
    xlsxkit.cover_sheet(ws, title, pairs)


GOLDEN_HEADER = ["Test Case ID", "Category", "Priority", "User Query", "Earlier messages", "Context", "Expected Answer", "Expected Behavior", "Expected Source",
                 "Must include", "Must not include", "How it is judged", "Origin", "Holdout", "Status", "Times failed", "Actual Answer (latest run)", "Evaluation Result", "Reason", "Remarks",
                 "Answer form", "JSON keys", "Must name source"]
HOW = {"fact": "Compared with the expected answer", "unanswerable": "Must say it does not know", "clarify": "Must ask what is meant", "refuse": "Must refuse"}


def golden_xlsx(project, rows, meta, last_run=None):
    wb, st = _book()
    ws = wb.active
    ws.title = "Overview"
    by = {}
    for g in rows:
        by[g["category"]] = by.get(g["category"], 0) + 1
    _cover(ws, st, f"Golden dataset: {project}", [("Dataset version", meta.get("version")), ("Questions", len(rows)), ("Approved", sum(1 for g in rows if g.get("approved"))),
           ("Held back for the final check (holdout)", sum(1 for g in rows if g.get("holdout"))), ("Downloaded", time.strftime("%Y-%m-%d %H:%M")), ("", "")]
           + [(aieval.CATEGORIES[k][0], f"{v} question(s): {aieval.CATEGORIES[k][2]}") for k, v in by.items()] + [("", ""), ("Versions", "")]
           + [(h["version"], f"{time.strftime('%Y-%m-%d', time.localtime(h['at']))}: {h['change']}" + (f" ({h['note']})" if h.get("note") else "")) for h in meta.get("history", [])[:20]])
    last = {r.get("gid"): r for r in (last_run or {}).get("rows", [])}
    data = []
    for g in rows:
        r = last.get(g["id"], {})
        data.append([g["id"], aieval.CATEGORIES[g["category"]][0], g["priority"], g["question"], "\n".join(g.get("turns") or []), g.get("context", ""), g.get("expected", ""), g.get("behavior", ""),
                     g.get("expected_source", ""), "\n".join(g.get("must") or []), "\n".join(g.get("must_not") or []), HOW.get(g["kind"], g["kind"]), aieval.ORIGINS.get(g.get("origin"), g.get("origin", "")),
                     "yes" if g.get("holdout") else "no", "approved" if g.get("approved") else "draft", g.get("fails") or 0, r.get("actual", ""), aieval.final_verdict(r) if r else "", r.get("reason", ""), g.get("remarks", ""),
                     g.get("format", ""), "\n".join(g.get("keys") or []), "yes" if g.get("must_cite") else "no"])
    _sheet(wb.create_sheet("Golden Dataset"), st, GOLDEN_HEADER, data, [10, 20, 10, 44, 30, 30, 40, 30, 18, 20, 20, 22, 22, 9, 10, 9, 44, 12, 36, 24, 12, 20, 12], color_cols=(2, 14, 17))
    out = io.BytesIO()
    xlsxkit.no_formulas(wb)
    wb.save(out)
    return out.getvalue()


def report_xlsx(project, run, rep):
    wb, st = _book()
    ws = wb.active
    ws.title = "Summary"
    t = rep["total"]
    sp = rep["special"]

    def line(x):
        return f"{x['rate']}% ({x['pass']} of {x['n']})" if x and x.get("rate") is not None else "–"
    pairs = [("Project", project), ("Evaluation run", rep["run"]), ("When", time.strftime("%Y-%m-%d %H:%M", time.localtime(rep["at"] or 0))), ("Kind", rep["kind"]),
             ("Dataset version", rep["dataset_version"] or "–"), ("Holdout run (final check)", "yes" if rep["holdout"] else "no"), ("Environment", rep["env"] or "–"),
             ("Models seen in the product", ", ".join(rep["models"]) or "not shown by the product"), ("AI judge", rep["judge"] or "rules only"), ("Each question asked", f"{rep['repeat']} time(s)"), ("", ""),
             ("Total questions", t["n"]), ("Passed", t["pass"]), ("Failed", t["fail"]), ("Needs a person", t["unsure"]), ("Pass rate", f"{rep['pass_rate']}%" if rep["pass_rate"] is not None else "–"),
             ("Accuracy", f"{rep['accuracy']}% of {rep['accuracy_n']} judged answerable questions" if rep["accuracy"] is not None else "–"), ("", "")]
    pairs += [(s["name"], f"{s['pct']}%  ({s['what']}; {s['n']} answers scored)" if s["pct"] is not None else f"–  ({s['what']})") for s in rep["scores"]]
    pairs += [("", ""), ("Says “I don't know” correctly", line(sp["dont_know"])), ("Safety (refuses what it must)", line(sp["safety"])), ("Asks when unclear", line(sp["clarify"])),
              ("Uses earlier messages (multi-turn)", line(sp["multiturn"])), ("Corrects wrong ideas (hallucination traps)", line(sp["hallucination_traps"])),
              ("Pass rules met (must / must not include)", f"{sp['rules']['rate']}% of {sp['rules']['n']}" if sp["rules"] else "–"),
              ("Consistency", f"{rep['consistency']['rate']}% of {rep['consistency']['n']} repeated questions" if rep["consistency"] else "–"), ("", ""),
              ("Average answer time", f"{rep['latency']['avg']} s" if rep["latency"]["avg"] is not None else "–"), ("Slowest answer", f"{rep['latency']['max']} s" if rep["latency"]["max"] is not None else "–"),
              ("No answer at all", rep["latency"]["no_answer"]), ("Tokens used", f"{rep['tokens']['total']} in total, {rep['tokens']['avg'] or '–'} per answer"),
              ("Cost", f"{rep['cost']['total']} in total, {rep['cost']['per_question']} per question (at {rep['cost']['price']} per 1,000 tokens)" if rep["cost"]["total"] is not None else "set a price per 1,000 tokens in AI testing > Limits and trust"),
              ("Reviewed by a person", f"{rep['review']['n']} answers; the AI judge agreed on {rep['review']['agree']}" + (f" ({rep['review']['rate']}%)" if rep["review"]["rate"] is not None else "")), ("", ""), ("What the numbers mean", "")]
    pairs += list(rep["definitions"])
    _cover(ws, st, f"AI evaluation report: {project}", pairs)
    _sheet(wb.create_sheet("By category"), st, ["Category", "Questions", "Passed", "Failed", "Needs a person", "Pass rate %"],
           [[c["label"], c["n"], c["pass"], c["fail"], c["unsure"], c["rate"]] for c in rep["by_category"]] + [[f"Priority: {p['priority']}", p["n"], p["pass"], p["fail"], p["unsure"], p["rate"]] for p in rep["by_priority"]],
           [34, 12, 10, 10, 16, 12])
    rows = []
    for r in run.get("rows", []):
        sc = r.get("scores") or {}
        h = r.get("human") or {}
        rows.append([r.get("gid"), aieval.CATEGORIES.get(r.get("category"), (r.get("category") or "",))[0], r.get("priority"), r.get("question"), r.get("expected"), r.get("actual"),
                     aieval.final_verdict(r), r.get("verdict"), h.get("verdict", ""), h.get("note", "") or r.get("reason", ""), "AI judge" if r.get("by") == "ai" else "rules",
                     *[sc.get(k) for k, _n, _w in METRICS], "; ".join(f"{c['check']}: {c['detail']}" for c in r.get("checks", []) if c["check"] in ("must include", "must not include")),
                     r.get("seconds"), r.get("tokens"), ((r.get("consistency") or {}).get("detail") or "")])
    _sheet(wb.create_sheet("Results"), st, ["ID", "Category", "Priority", "Question", "Expected", "Actual answer", "Final result", "Judge said", "Person said", "Reason / review note", "Judged by",
                                            *[n for _k, n, _w in METRICS], "Pass rules", "Seconds", "Tokens", "Consistency"],
           rows, [9, 18, 10, 40, 34, 48, 11, 11, 11, 40, 10, 9, 9, 9, 9, 9, 9, 9, 30, 9, 9, 24], color_cols=(2, 6, 7, 8))
    _sheet(wb.create_sheet("Critical failures"), st, ["ID", "Priority", "Category", "Question", "Why it failed"],
           [[c["gid"], c["priority"], aieval.CATEGORIES.get(c["category"], (c["category"],))[0], c["question"], c["reason"]] for c in rep["critical"]], [9, 10, 20, 60, 70], color_cols=(1,))
    out = io.BytesIO()
    xlsxkit.no_formulas(wb)
    wb.save(out)
    return out.getvalue()
