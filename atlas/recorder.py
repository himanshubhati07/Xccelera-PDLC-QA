"""Steps 4, 5 and 7 - agent runs: RECORD a prompt, CHECK the record with free rules, COMPARE two records.

Recording opens the site in a browser, signs in, goes to the page that has the prompt box, types the prompt and presses
Enter, then keeps listening to every API call for `wait_s` seconds. This SENDS A REAL PROMPT, so on a product that
charges per run it costs money and may create data. The server only does it when the caller sends confirm=true.

A Run Record = prompt + every API call (time, method, path, status, request body, response body) + the visible answer.
Rules (free, exact) judge the record first; the optional AI judge (judge.py) only gives advice on answer quality.
"""
import json
import time
import uuid
from difflib import SequenceMatcher
from urllib.parse import urlparse

from core import DATA, host_of, load_json, norm_path, redact, save_json

RECORDS = DATA / "records"
BOX = ['textarea:visible', 'input[type="text"]:visible', '[contenteditable="true"]:visible', 'input:not([type]):visible']


def record(base, email, password, page_path, prompt, wait_s=60, box=None, progress=lambda m: None, headless=True):
    from playwright.sync_api import sync_playwright
    from discover import ui_login
    origin, calls, t0 = host_of(base), [], time.time()
    note = ""
    with sync_playwright() as pw:
        br = pw.chromium.launch(headless=headless, slow_mo=0 if headless else 250)
        page = br.new_context(viewport={"width": 1440, "height": 900}).new_page()
        page.route("**/fonts.googleapis.com/**", lambda r: r.abort())
        page.route("**/fonts.gstatic.com/**", lambda r: r.abort())
        if not ui_login(page, base.rstrip("/"), email, password):
            br.close()
            raise RuntimeError("could not sign in through the login form")
        progress("Opening the page with the prompt box")
        page.goto(base.rstrip("/") + page_path, wait_until="domcontentloaded")
        page.wait_for_timeout(1500)
        sent_at = {"t": None}

        def on_response(resp):
            req = resp.request
            if req.resource_type not in ("fetch", "xhr") or host_of(resp.url) != origin or sent_at["t"] is None:
                return
            u = urlparse(resp.url)
            try:
                body = resp.text()[:20000]
            except Exception:
                body = ""
            calls.append({"t": round(time.time() - sent_at["t"], 2), "method": req.method, "path": u.path, "norm": norm_path(u.path),
                          "status": resp.status, "request": redact(req.post_data or "", 2000), "response": redact(body, 4000)})

        page.on("response", on_response)
        target = None
        for sel in ([box] if box else BOX):
            loc = page.locator(sel)
            if loc.count():
                target = loc.last
                break
        if target is None:
            note = "prompt box not found on this page"
        else:
            progress("Sending the prompt")
            target.click()
            target.fill(prompt)
            sent_at["t"] = time.time()
            target.press("Enter")
            for i in range(int(wait_s)):
                page.wait_for_timeout(1000)
                progress(f"Listening {i + 1}/{int(wait_s)}s - {len(calls)} calls")
                if hasattr(progress, "shot") and i % 3 == 0:
                    progress.shot(page.screenshot(type="jpeg", quality=55), f"Listening {i + 1}s · {len(calls)} calls")
                if hasattr(progress, "emit") and calls and i % 3 == 0:
                    c = calls[-1]
                    progress.emit({"kind": "call", "label": f"{c['method']} {c['norm']}", "status": c["status"], "t": c["t"]})
        answer = redact(page.inner_text("body")[-1500:], 1500)
        br.close()
    rec = {"id": uuid.uuid4().hex[:8], "prompt": prompt, "page": page_path, "base": base, "started": int(t0), "wait_s": wait_s,
           "calls": calls, "answer_tail": answer, "note": note}
    rec["findings"] = check(rec)
    save_json(RECORDS / f"{rec['id']}.json", rec)
    return rec


def check(rec):
    """Free rule checks on one record. Each finding carries a `symptom` the explainer understands."""
    f = []
    if rec.get("note") or not rec["calls"]:
        f.append({"symptom": "agent_empty", "detail": rec.get("note") or "no API call after the prompt was sent", "priority": "P1",
                  "title": "Prompt produced no API activity", "check": "AGENT", "http": 0})
    for c in rec["calls"]:
        if c["status"] >= 500:
            f.append({"symptom": "agent_5xx", "detail": f"{c['method']} {c['norm']} answered {c['status']} at {c['t']}s", "priority": "P1",
                      "title": f"Server error during the run: {c['method']} {c['norm']}", "check": "AGENT", "http": c["status"],
                      "path": c["path"], "endpoint": f"{c['method']} {c['norm']}", "snippet": c["response"][:600]})
    if rec["calls"] and max(c["t"] for c in rec["calls"]) > rec["wait_s"] * 0.9:
        f.append({"symptom": "agent_slow", "detail": f"calls were still arriving after {rec['wait_s']}s - the run may not have finished",
                  "priority": "P3", "title": "Run still busy at the end of the wait", "check": "AGENT", "http": 0})
    return f


def load(rid):
    return load_json(RECORDS / f"{rid}.json", None)


def list_records():
    out = []
    for p in sorted(RECORDS.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True) if RECORDS.exists() else []:
        r = load_json(p, None)
        if r:
            out.append({"id": r["id"], "prompt": r["prompt"][:80], "started": r["started"], "calls": len(r["calls"]), "findings": len(r["findings"])})
    return out


def compare(a, b):
    """Side-by-side facts for two records: the sequence of endpoints, what only one run called, status and size differences."""
    sa, sb = [f"{c['method']} {c['norm']}" for c in a["calls"]], [f"{c['method']} {c['norm']}" for c in b["calls"]]
    only_a, only_b = sorted(set(sa) - set(sb)), sorted(set(sb) - set(sa))
    stat = lambda r: {s: sum(1 for c in r["calls"] if c["status"] // 100 == s // 100) for s in (200, 400, 500)}      # noqa: E731
    size = lambda r: sum(len(c["response"]) for c in r["calls"])                                                     # noqa: E731
    return {"a": {"id": a["id"], "prompt": a["prompt"], "calls": len(sa), "status": stat(a), "bytes": size(a), "seconds": a["calls"][-1]["t"] if a["calls"] else 0},
            "b": {"id": b["id"], "prompt": b["prompt"], "calls": len(sb), "status": stat(b), "bytes": size(b), "seconds": b["calls"][-1]["t"] if b["calls"] else 0},
            "same_sequence": sa == sb, "sequence_similarity": round(SequenceMatcher(None, sa, sb).ratio(), 2),
            "only_in_a": only_a, "only_in_b": only_b,
            "answer_similarity": round(SequenceMatcher(None, a["answer_tail"], b["answer_tail"]).ratio(), 2),
            "sequence_a": sa, "sequence_b": sb}
