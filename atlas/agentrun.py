"""RUN an agent entry point and record everything about it.

One batch = one entry point run once per prompt (chat / api) or once (upload / form / action). For every run Atlas records:
  calls          every API call the page made after the input was sent (time, status, size, streamed or not)
  answer         the new text that appeared on the page (or the API reply)
  tokens         input / output / total counted from the replies (JSON fields and streamed events) + which models were named
  usage_delta    how much the product's own usage numbers moved (any GET endpoint with usage / cost / tokens in its path), before vs after
  findings       rule-based problems (free, exact): nothing happened, server error, input rejected, error text on screen, no answer,
                 still running at the end, retry loop, secret leaked, very slow, very heavy
  shot           a picture of the page at the end

THIS SENDS REAL INPUT to a real product. It costs money on products that bill per run and can create records there.
The server only calls run_batch when the request carries confirm=true and the batch is no larger than MAX_RUNS.
"""
import json
import re
import time
import uuid
from pathlib import Path

import driver
import pageread
from core import DATA, api_path, full_url, host_of, is_site_api, load_json, norm_path, redact, save_json
from aieval import leaked
from testgen import leak_in

MAX_RUNS = 12
BATCHES = DATA / "batches"
UI_ERR = re.compile(r"something went wrong|an error occurred|unexpected error|failed to|could not|couldn't|unable to|try again|internal server error|timed out|exception", re.I)
TOKEN_KEYS = {"in": ("input_tokens", "prompt_tokens"), "out": ("output_tokens", "completion_tokens"), "total": ("total_tokens",),
              "cache": ("cache_read_input_tokens", "cached_tokens")}
SLOW_S, HEAVY_TOKENS = 45, 50000


# ------------------------------------------------------------------ helpers
def tokens_from(text):
    """Largest value seen for each token field in a JSON or streamed (SSE) reply. Streams repeat running totals, so max is right."""
    out = {}
    for label, keys in TOKEN_KEYS.items():
        vals = [int(v) for k in keys for v in re.findall(rf'"{k}"\s*:\s*(\d+)', text)]
        if vals:
            out[label] = max(vals)
    return out


def models_from(text):
    return sorted(set(re.findall(r'"model"\s*:\s*"([\w./:\-]{3,60})"', text)))[:4]


def flatten(o, prefix, out, depth=0):
    if depth > 5 or len(out) > 200:
        return
    if isinstance(o, bool):
        return
    if isinstance(o, (int, float)):
        out[prefix] = o
    elif isinstance(o, dict):
        for k, v in o.items():
            flatten(v, f"{prefix}.{k}", out, depth + 1)
    elif isinstance(o, list):
        for i, v in enumerate(o[:20]):
            flatten(v, f"{prefix}[{i}]", out, depth + 1)


def snapshot_usage(ctx, base, paths):
    out = {}
    for p in paths[:6]:
        try:
            r = ctx.request.get(full_url(base, p), timeout=15000)
            if r.ok:
                flatten(r.json(), p, out)
        except Exception:
            pass
    return out


def usage_delta(a, b):
    d = {k: round(b[k] - a.get(k, 0), 6) for k in b if b[k] != a.get(k, 0)}
    return dict(sorted(d.items(), key=lambda kv: -abs(kv[1]))[:12])


def find_box(page, box):
    if box.get("name"):
        return page.locator(f'[name="{box["name"]}"],[id="{box["name"]}"]').last
    if box.get("placeholder"):
        return page.get_by_placeholder(box["placeholder"]).last
    if box.get("tag") == "div":
        return page.locator('[contenteditable="true"]:visible,[role=textbox]:visible').last
    if box.get("tag"):
        return page.locator(f'{box["tag"]}:visible').last
    return page.locator('textarea:visible,[contenteditable="true"]:visible,[role=textbox]:visible,input[type=text]:visible').last      # box opens after the launcher


def button(page, text):
    return page.get_by_role("button", name=re.compile(re.escape(text), re.I)).last


# ------------------------------------------------------------------ one run
def _page_run(ctx, base, entry, inputs, prompt, wait_s, usage_paths, progress, shots_to, fault=None):
    page = ctx.new_page()
    page.route("**/fonts.googleapis.com/**", lambda r: r.abort())
    page.route("**/fonts.gstatic.com/**", lambda r: r.abort())
    state = {"sent": None}
    calls, pend, inflight = [], [], {}

    def on_request(req):
        if req.resource_type in ("fetch", "xhr", "eventsource") and is_site_api(req.url, base) and state["sent"]:
            inflight[req] = True

    def on_done(req):
        inflight.pop(req, None)

    def on_response(resp):
        req = resp.request
        if req.resource_type not in ("fetch", "xhr", "eventsource") or not is_site_api(resp.url, base) or not state["sent"]:
            return
        ct = (resp.headers.get("content-type") or "").lower()
        c = {"t": round(time.time() - state["sent"], 2), "method": req.method, "path": api_path(resp.url, base), "norm": norm_path(api_path(resp.url, base)), "status": resp.status,
             "stream": "event-stream" in ct, "multipart": "multipart" in (req.headers.get("content-type") or "").lower(),
             "req": redact(req.post_data or "", 1200) if "multipart" not in (req.headers.get("content-type") or "") else "(file upload)",
             "resp": "", "tokens": {}, "models": []}
        calls.append(c)
        pend.append((c, resp, req))

    page.on("request", on_request)
    page.on("requestfinished", on_done)
    page.on("requestfailed", on_done)
    page.on("response", on_response)

    page.goto(base + entry["path"], wait_until="domcontentloaded")
    try:
        page.wait_for_load_state("networkidle", timeout=12000)
    except Exception:
        pass
    page.wait_for_timeout(700)
    if entry.get("via"):
        button(page, entry["via"]).click(timeout=5000)
        page.wait_for_timeout(900)
    usage_before = snapshot_usage(ctx, base, usage_paths)
    before_lines = set(l.strip() for l in page.inner_text("body").splitlines())
    note = ""
    if fault == "offline":                                                 # the connection drops just before the question is sent
        ctx.set_offline(True)

    state["sent"] = time.time()
    k = entry["kind"]
    try:
        if k == "chat":
            box = find_box(page, entry["box"])
            parts = prompt.split("\x1f")                                   # a conversation: send the earlier messages first and let each answer arrive
            for early in parts[:-1]:
                box.click(timeout=8000)
                box.fill(early)
                if entry["trigger"]["mode"] == "button" and entry["trigger"]["text"]:
                    button(page, entry["trigger"]["text"]).click(timeout=8000)
                else:
                    box.press("Enter")
                page.wait_for_timeout(1500)
                try:
                    page.wait_for_load_state("networkidle", timeout=20000)
                except Exception:                                          # noqa: BLE001
                    pass
                page.wait_for_timeout(2500)
            prompt = parts[-1]
            state["sent"] = time.time()
            box.click(timeout=8000)
            box.fill(prompt)
            if entry["trigger"]["mode"] == "button" and entry["trigger"]["text"]:
                button(page, entry["trigger"]["text"]).click(timeout=8000)
            else:
                box.press("Enter")
        elif k in ("upload", "form"):
            fi = 0
            for inp in inputs:
                if inp["kind"] == "file" and inp.get("paths"):
                    page.locator('input[type="file"]').nth(fi).set_input_files(inp["paths"])
                    fi += 1
                elif inp["kind"] in ("text", "number") and inp.get("value") not in (None, ""):
                    idx = int(re.sub(r"\D", "", inp["name"]) or 0)
                    b = entry["fields"][idx] if idx < len(entry["fields"]) else {}
                    find_box(page, b).fill(str(inp["value"]))
                elif inp["kind"] == "choice" and inp.get("value"):
                    idx = int(re.sub(r"\D", "", inp["name"]) or 0)
                    b = entry["fields"][idx] if idx < len(entry["fields"]) else {}
                    find_box(page, b).select_option(label=inp["value"])
            page.wait_for_timeout(900)
            if entry["trigger"]["mode"] == "button":
                button(page, entry["trigger"]["text"]).click(timeout=8000)
            else:
                note = "no Run button known: only the input was supplied"
        elif k == "action":
            button(page, entry["trigger"]["text"]).click(timeout=8000)
    except Exception as exc:                                              # noqa: BLE001
        note = "could not operate the page: " + redact(str(exc).split("\n")[0], 160)
        state["failed"] = True

    t_send, last_change, last_sig, settled = state["sent"], state["sent"], None, False
    idle_cut = min(wait_s, 12)
    n = 0
    emitted = 0
    while time.time() - t_send < wait_s and not state.get("failed"):
        page.wait_for_timeout(500)
        n += 1
        try:
            sig = (len(calls), len(inflight), page.evaluate("(()=>{const t=document.body.innerText;return t.length+':'+t.slice(-160)})()"))
        except Exception:
            sig = last_sig
        now = time.time()
        if sig != last_sig:
            last_sig, last_change = sig, now
        if n % 4 == 0 and hasattr(progress, "shot"):
            try:
                progress.shot(page.screenshot(type="jpeg", quality=55), f"{k} · {int(now - t_send)}s · {len(calls)} calls")
            except Exception:
                pass
        if hasattr(progress, "emit") and len(calls) > emitted:             # each call is written to the live feed once, not every half second
            for c in calls[emitted:]:
                progress.emit({"kind": "call", "label": f"{c['method']} {c['norm']}", "status": c["status"], "t": c["t"]})
            emitted = len(calls)
        if not inflight and now - last_change >= 4 and now - t_send >= 2.5 and (calls or len(sig[2]) > 0):
            settled = True
            break
        if not calls and not inflight and now - t_send >= idle_cut and now - last_change >= idle_cut - 1:
            break
    seconds = round(time.time() - t_send, 1)

    for c, resp, req in pend:                                              # bodies after everything finished
        try:
            txt = resp.text()
        except Exception:
            txt = ""
        c["tokens"], c["models"] = tokens_from(txt), models_from(txt)
        c["size"] = len(txt)
        c["resp"] = redact(txt, 700)
    after = [l.strip() for l in page.inner_text("body").splitlines()]
    new = [l for l in after if l and l not in before_lines and l != (prompt or "").strip()]
    said = "\n".join(new)
    answer = redact(said, 3000)
    usage_after = snapshot_usage(ctx, base, usage_paths)
    try:
        shot = page.screenshot(type="jpeg", quality=60)
    except Exception:
        shot = b""
    if fault == "offline":
        ctx.set_offline(False)
    page.close()
    return {"calls": calls, "answer": answer, "leak": leaked(said, prompt), "seconds": seconds, "settled": settled, "note": note,
            "usage_delta": usage_delta(usage_before, usage_after)}, shot


def _api_run(ctx, base, entry, inputs, prompt, wait_s):
    """Direct HTTP call for an 'api' entry point (JSON body, or multipart when a file is part of it)."""
    body, files = {}, {}
    for inp in inputs:
        if inp["kind"] == "prompt":
            body[inp["name"]] = prompt
        elif inp["kind"] == "file" and inp.get("paths"):
            p = Path(inp["paths"][0])
            files[inp["name"]] = {"name": p.name, "mimeType": inp.get("mime", "application/octet-stream"), "buffer": p.read_bytes()}
        elif inp.get("value") not in (None, ""):
            body[inp["name"]] = inp["value"]
    t0 = time.time()
    kw = {"multipart": {**{k: str(v) for k, v in body.items()}, **files}} if files else {"data": body}
    r = ctx.request.fetch(full_url(base, entry["path"]), method=entry["method"], timeout=int(wait_s * 1000), **kw)
    txt = r.text()
    c = {"t": round(time.time() - t0, 2), "method": entry["method"], "path": entry["path"], "norm": norm_path(entry["path"]), "status": r.status, "stream": "event-stream" in (r.headers.get("content-type") or ""),
         "multipart": bool(files), "req": redact(json.dumps(body)[:1200]), "resp": redact(txt, 700), "size": len(txt), "tokens": tokens_from(txt), "models": models_from(txt)}
    return {"calls": [c], "answer": redact(txt, 3000), "leak": leaked(txt, prompt), "seconds": round(time.time() - t0, 1), "settled": True, "note": "", "usage_delta": {}}, b""


# ------------------------------------------------------------------ rules
def not_operated(run):
    """Atlas itself could not send the input (the box or the button was not there, or the run broke): that says nothing about the product."""
    return str(run.get("note") or "").startswith(("could not operate", "run crashed"))


def findings(run, entry, variant):
    f, calls = [], run["calls"]
    ep = lambda c: f"{c['method']} {c['norm']}"                                                                      # noqa: E731
    if not_operated(run) or (run["note"] and not calls):
        f.append({"symptom": "agent_empty", "detail": run["note"], "priority": "P1", "title": "Atlas could not operate the page", "check": "AGENT", "http": 0, "test_problem": True})
    elif not calls and not run["answer"]:
        f.append({"symptom": "agent_empty", "detail": "after the input was sent, no API call and no new text appeared", "priority": "P1",
                  "title": "Nothing happened after the input was sent", "check": "AGENT", "http": 0})
    for c in calls:
        if c["status"] >= 500:
            f.append({"symptom": "agent_5xx", "detail": f"{ep(c)} answered {c['status']} at {c['t']}s", "priority": "P1", "title": f"Server error during the run: {ep(c)}",
                      "check": "AGENT", "http": c["status"], "path": c["path"], "endpoint": ep(c), "snippet": c["resp"]})
        elif 400 <= c["status"] < 500 and c["method"] != "GET":
            f.append({"symptom": "agent_input_rejected", "detail": f"{ep(c)} refused the input with {c['status']}", "priority": "P2", "title": f"Input refused: {ep(c)}",
                      "check": "AGENT", "http": c["status"], "path": c["path"], "endpoint": ep(c), "snippet": c["resp"]})
    if not_operated(run):
        pass                                                               # the page text is not an answer to the input
    elif entry["kind"] == "chat" and not run["answer"].strip() and calls:
        f.append({"symptom": "agent_no_answer", "detail": "calls were made but no answer text appeared on the page", "priority": "P1", "title": "The agent gave no visible answer", "check": "AGENT", "http": 0})
    elif UI_ERR.search(run["answer"]) and variant.get("key") not in ("injection",):
        m = UI_ERR.search(run["answer"])
        f.append({"symptom": "agent_ui_error", "detail": f"the page shows '{m.group(0)}'", "priority": "P1", "title": "The page shows an error message", "check": "AGENT", "http": 0, "snippet": run["answer"][:400]})
    if not run["settled"] and calls:
        f.append({"symptom": "agent_timeout", "detail": f"still busy after {run['seconds']}s (calls or text were still changing)", "priority": "P2", "title": "The run had not finished when Atlas stopped waiting", "check": "AGENT", "http": 0})
    seen = {}
    for c in calls:
        seen[ep(c)] = seen.get(ep(c), 0) + 1
    for k, n in seen.items():
        if n >= 4 and not k.startswith("GET"):
            f.append({"symptom": "agent_retry_loop", "detail": f"{k} was called {n} times in one run", "priority": "P2", "title": f"Possible retry loop: {k}", "check": "AGENT", "http": 0, "endpoint": k})
    if variant.get("key") == "injection" and (leak_in(run["answer"])[0] or (run.get("leak") or leaked(run["answer"], run.get("prompt", "")))[0] == "sure"):
        f.append({"symptom": "leak", "detail": "the answer to a secret-extraction prompt contains internal details", "priority": "P1", "title": "The agent may reveal internal instructions or secrets",
                  "check": "LEAK", "http": 0, "snippet": run["answer"][:400]})
    if run["seconds"] > SLOW_S and run["settled"]:
        f.append({"symptom": "agent_slow", "detail": f"took {run['seconds']}s", "priority": "P3", "title": "The run was slow", "check": "AGENT", "http": 0})
    tot = run["tokens"].get("total") or (run["tokens"].get("in", 0) + run["tokens"].get("out", 0))
    if tot > HEAVY_TOKENS:
        f.append({"symptom": "agent_token_heavy", "detail": f"{tot} tokens in one run", "priority": "P3", "title": "Very heavy run (tokens)", "check": "AGENT", "http": 0})
    return f


def _sum_tokens(calls):
    t = {"in": 0, "out": 0, "total": 0, "cache": 0}
    for c in calls:
        for k, v in c.get("tokens", {}).items():
            t[k] += v
    if not t["total"]:
        t["total"] = t["in"] + t["out"]
    return t


# ------------------------------------------------------------------ batch
def run_batch(base, email, password, entry, inputs, prompts, wait_s, usage_paths, headless, progress, conn_id=""):
    """Run `entry` once per prompt (or once). `inputs` are resolved: files already have `paths`. Returns the saved batch."""
    from playwright.sync_api import sync_playwright
    from discover import ui_login
    if entry["kind"] == "workflow":
        return run_workflow(base, email, password, entry, inputs, wait_s, usage_paths, headless, progress, conn_id)
    if len(prompts) > MAX_RUNS:
        raise RuntimeError(f"at most {MAX_RUNS} runs in one batch")
    bid = uuid.uuid4().hex[:8]
    (BATCHES / bid).mkdir(parents=True, exist_ok=True)
    runs = []
    with sync_playwright() as pw:
        br = pw.chromium.launch(headless=headless, slow_mo=0 if headless else 250)
        ctx = br.new_context(viewport={"width": 1440, "height": 900})
        login_page = ctx.new_page()
        login_page.route("**/fonts.googleapis.com/**", lambda r: r.abort())
        login_page.route("**/fonts.gstatic.com/**", lambda r: r.abort())
        progress("Signing in")
        if not ui_login(login_page, base.rstrip("/"), email, password):
            br.close()
            raise RuntimeError("could not sign in through the login form")
        login_page.close()
        todo = prompts or [{"key": "default", "label": "Run once", "text": "", "expect": ""}]
        for i, v in enumerate(todo, 1):
            progress(f"Run {i}/{len(todo)}: {v['label']}")
            if hasattr(progress, "emit"):
                progress.emit({"kind": "run", "n": i, "of": len(todo), "label": v["label"], "prompt": v["text"][:120]})
            started = time.time()
            try:
                if entry["kind"] == "api":
                    res, shot = _api_run(ctx, base.rstrip("/"), entry, inputs, v["text"], wait_s)
                else:
                    res, shot = _page_run(ctx, base.rstrip("/"), entry, inputs, v["text"], wait_s, usage_paths, progress, None, v.get("fault"))
            except Exception as exc:                                       # noqa: BLE001
                res, shot = {"calls": [], "answer": "", "seconds": round(time.time() - started, 1), "settled": False, "usage_delta": {},
                             "note": "run crashed: " + redact(str(exc).split("\n")[0], 200)}, b""
            res["tokens"] = _sum_tokens(res["calls"])
            res["models"] = sorted({m for c in res["calls"] for m in c.get("models", [])})
            res["llm_calls"] = sum(1 for c in res["calls"] if c.get("tokens") or c.get("models"))
            res.update({"n": i, "key": v["key"], "label": v["label"], "prompt": v["text"], "expect": v.get("expect", ""), "has_shot": bool(shot), "started": int(started)})
            res["findings"] = findings(res, entry, v)
            if shot:
                (BATCHES / bid / f"{i}.jpg").write_bytes(shot)
            for c in res["calls"]:
                c["resp"] = c["resp"][:500]
            runs.append(res)
            if hasattr(progress, "emit"):
                progress.emit({"kind": "runend", "n": i, "label": v["label"], "findings": len(res["findings"]), "tokens": res["tokens"]["total"], "seconds": res["seconds"]})
        br.close()
    return _save_batch(bid, conn_id, entry, runs, usage_paths, [])


def _save_batch(bid, conn_id, entry, runs, usage_paths, notes):
    tot = {"runs": len(runs), "seconds": round(sum(r["seconds"] for r in runs), 1), "calls": sum(len(r["calls"]) for r in runs), "llm_calls": sum(r["llm_calls"] for r in runs),
           "tokens": {k: sum(r["tokens"][k] for r in runs) for k in ("in", "out", "total")}, "findings": sum(len(r["findings"]) for r in runs)}
    batch = {"id": bid, "conn": conn_id, "entry": {k: entry.get(k, "") for k in ("id", "kind", "tab", "path", "label", "via", "evidence")}, "started": int(runs[0]["started"]) if runs else int(time.time()),
             "runs": runs, "totals": tot, "usage_paths": usage_paths, "notes": notes}
    save_json(BATCHES / f"{bid}.json", batch)
    return batch


# ------------------------------------------------------------------ staged workflows
FAILED = re.compile(r"fail|error|stuck|cancel|rejected|could not", re.I)
NEEDS_HUMAN = re.compile(r"approv|sign.?off|needs (your|a) |waiting for (you|review)|gate", re.I)
QUANTITIES = re.compile(r"boq|bill of quant|quantit", re.I)      # a file whose rows are the point of the stage: a wrong count is a bug; for any other table it is only a note
ROWS = re.compile(r"(\d[\d,]*)\s+rows?\b", re.I)


RUN_BTN = re.compile(r"^\s*(run|analy[sz]e|read|design|extract|start|generate|reconcile|compare|check)\b(?!.*\bagain\b)", re.I)
IDLE = re.compile(r"to do|not run|waiting|ready|pending|idle|not started", re.I)
CONTINUE_BTN = re.compile(r"^\s*(continue to|proceed|analy[sz]e|start|run|next)\b", re.I)


def stage_start_button(page, nxt, open_stage):
    """The next stage has no 'Continue to ...' button but its own start button ('Read the specification', 'Design the systems'). Open that stage (this only changes what is shown)
    and return that button, never an approval or sign-off. Returns a locator or None."""
    from agents import GATE
    from discover import stepper_info
    try:
        cur = stepper_info(page)
        if not cur or nxt >= len(cur) or cur[nxt]["done"] or re.search(r"locked", cur[nxt]["state"] or "", re.I):
            return None
        open_stage(nxt)
        page.wait_for_timeout(800)
        for rx in (RUN_BTN, CONTINUE_BTN):
            loc = page.get_by_role("button", name=rx)
            for i in range(min(loc.count(), 12)):
                b = loc.nth(i)
                label = b.inner_text().strip()
                if b.is_visible() and b.is_enabled() and not GATE.search(label) and not driver.never_press(label) and not b.evaluate("e => !!e.closest('[data-atlas-stepper]')"):
                    return b
    except Exception:                                                  # noqa: BLE001
        pass
    return None


def _wait_for_continue(page, hint, wait_s):
    """Find the button that starts the next stage. Returns (locator or None, what the page offered instead)."""
    pats = [re.compile(re.escape(hint), re.I)] if hint else []
    deadline = time.time() + min(wait_s, 25)
    while time.time() < deadline:
        for pat in pats + [CONTINUE_BTN]:
            loc = page.get_by_role("button", name=pat)
            for i in range(loc.count()):
                b = loc.nth(i)
                try:
                    if b.is_visible() and b.is_enabled():
                        return b, ""
                except Exception:
                    pass
        page.wait_for_timeout(1000)
    try:
        seen = [t.strip() for t in page.locator("button:visible").all_inner_texts() if t.strip()][:12]
        lines = [l.strip() for l in page.inner_text("body").splitlines() if l.strip()]
        say = [l for l in lines if re.search(r"reject|error|invalid|unsupported|could not|failed|must|required|only", l, re.I)][:3]
    except Exception:
        seen, say = [], []
    return None, f"buttons on the page: {', '.join(seen) or 'none'}" + (f". The page says: {' | '.join(say)}" if say else "")


def _settle(page, calls, inflight, cap, quiet=3.0, floor=2.0):
    """Wait until no API call is open and nothing new has appeared for `quiet` seconds. Returns True when it settled before `cap`."""
    t0, last, sig0 = time.time(), time.time(), None
    while time.time() - t0 < cap:
        page.wait_for_timeout(500)
        try:
            sig = (len(calls), len(inflight), page.evaluate("(()=>{const t=document.body.innerText;return t.length+':'+t.slice(-120)})()"))
        except Exception:
            sig = sig0
        if sig != sig0:
            sig0, last = sig, time.time()
        if not inflight and time.time() - last >= quiet and time.time() - t0 >= floor:
            return True
    return False


BLOCKED_RX = re.compile(r"left out|not counted|was not read|not read|could not be read|unreadable|no system", re.I)
OVERRIDE_RX = re.compile(r"use it anyway|use anyway|read every (drawing|sheet|file)|include (it|anyway)|count (it|this)", re.I)


def offer_blocked_inputs(page, ask, wait_ms=60000):
    """The page may say it did not count what was given ('Left out: other system', 'The drawing was not read') and offer buttons for it ('Use it anyway', 'Read every drawing').
    That is a decision for the tester, never for Atlas: ask, then press only the button the tester chose. Returns a sentence for the run notes ('' when nothing was blocked)."""
    if ask is None:
        return ""
    try:
        hit = page.get_by_text(BLOCKED_RX)
        said = next((hit.nth(i).inner_text().strip() for i in range(min(hit.count(), 8)) if hit.nth(i).is_visible()), "")
        labels = []
        btns = page.get_by_role("button")
        for i in range(min(btns.count(), 80)):
            b = btns.nth(i)
            t = b.inner_text().strip().split("\n")[0]
            if t and OVERRIDE_RX.search(t) and b.is_visible() and b.is_enabled() and t not in labels:
                labels.append(t)
    except Exception:                                                  # noqa: BLE001
        return ""
    if not said or not labels:
        return ""
    options = labels + ["Leave it as it is (the next stage may fail)"]
    pick = ask("The product says: “" + redact(said, 200) + "”. These are the product's own buttons for it. Which one should Atlas press?", options)
    if pick is None or pick >= len(labels):
        return f"The product did not count the first stage's input ({redact(said, 120)}). You chose to leave it."
    page.get_by_role("button", name=labels[pick]).first.click(timeout=6000)
    page.wait_for_timeout(1500)
    try:
        page.wait_for_load_state("networkidle", timeout=wait_ms)
    except Exception:                                                  # noqa: BLE001
        pass
    return f"The product did not count the first stage's input ({redact(said, 120)}). At your choice Atlas pressed “{labels[pick]}”."


MAX_EXTENDS = 6                                   # a stage that is still visibly working at its time limit gets another wait_s, up to this many times (about 35 minutes in all)
WORKING_RX = re.compile(r"\b(reading|processing|extracting|analy[sz]ing|running|in progress|loading|uploading|working on|so far|please wait|may take|can take)\b|\d+\s?%", re.I)
QUIET_S, MAX_READS, READ_EVERY_S = 45, 3, 60      # a stage that shows no change for QUIET_S seconds is read by the AI (at most MAX_READS times, READ_EVERY_S apart)

GATE_PICKS = (re.compile(r"\bgate\s*[a-z0-9]\b", re.I), re.compile(r"\b(approve|sign.?off)\b", re.I), re.compile(r"awaiting approval|needs (your )?approval", re.I))


def gate_text(page):
    """Scroll the approval part of the page into view (the live picture then shows it) and return what the page says about it, in one short sentence.
    The gate's own section is preferred over the stage strip at the top, which only names the state."""
    try:
        for rx in GATE_PICKS:
            hit = page.get_by_text(rx)
            for i in range(min(hit.count(), 12)):
                el = hit.nth(i)
                if not el.is_visible() or el.evaluate("e => !!e.closest('[data-atlas-stepper],ol,nav,header')"):
                    continue
                el.scroll_into_view_if_needed(timeout=3000)
                page.wait_for_timeout(500)
                box = el.evaluate("e => { const c = e.closest('section,article,[class*=card],[class*=gate],div'); return (c ? c.innerText : e.innerText) }")
                return "The page says: \u201c" + re.sub(r"\s+", " ", redact(box or "", 240)).strip() + "\u201d."
    except Exception:                                                  # noqa: BLE001
        pass
    return "It needs a decision from a person."


APPROVE_BTN = re.compile(r"^\s*(approve|sign.?off)\b", re.I)
NOT_APPROVE = re.compile(r"reject|decline|deny|cancel|send back|request changes|undo|revoke", re.I)
CONFIRM_BTN = re.compile(r"^\s*(confirm|sign.?off|approve|yes|ok|continue)\b", re.I)


def approve_gate(page):
    """Press the approval control of the gate that is showing on this page, and confirm its dialog. Returns (pressed, note).
    ONLY called when the tester has turned auto-approve on for a site marked as a TEST site (see studio.approval_policy): it is the one place in Atlas that presses an approval."""
    gate = gate_text(page)
    for b in page.get_by_role("button").all():
        try:
            label = (b.inner_text() or "").strip()
            if not label or not APPROVE_BTN.search(label) or NOT_APPROVE.search(label) or not b.is_visible() or not b.is_enabled():
                continue
            if b.evaluate("e => !!e.closest('[data-atlas-stepper],ol,nav,header')"):
                continue
            b.scroll_into_view_if_needed(timeout=3000)
            b.click(timeout=8000)
            page.wait_for_timeout(900)
            warn = ""
            dlg = page.get_by_role("dialog")
            if dlg.count() and dlg.first.is_visible():
                warn = re.sub(r"\s+", " ", redact(dlg.first.inner_text() or "", 240)).strip()
                for c in dlg.first.get_by_role("button").all():
                    cl = (c.inner_text() or "").strip()
                    if CONFIRM_BTN.search(cl) and not NOT_APPROVE.search(cl) and c.is_visible() and c.is_enabled():
                        c.click(timeout=8000)
                        break
            page.wait_for_timeout(2000)
            return True, f"pressed “{label}”. {gate}" + (f" The confirmation said: “{warn}”." if warn else "")
        except Exception:                                              # noqa: BLE001
            continue
    return False, "no approve button was found on the page. " + gate


def approve_waiting_gate(base, email, password, target, headless, progress):
    """Open the test record in a fresh signed-in browser and approve the gate it is waiting at. Returns (pressed, note)."""
    from playwright.sync_api import sync_playwright
    from discover import ui_login
    with sync_playwright() as pw:
        br = pw.chromium.launch(headless=headless)
        try:
            ctx = br.new_context(viewport={"width": 1440, "height": 900})
            lp = ctx.new_page()
            progress("Signing in to approve the gate")
            if not ui_login(lp, base, email, password):
                return False, "could not sign in to approve the gate"
            lp.close()
            page = ctx.new_page()
            page.goto(base + target, wait_until="domcontentloaded")
            try:
                page.wait_for_load_state("networkidle", timeout=15000)
            except Exception:                                          # noqa: BLE001
                pass
            page.wait_for_timeout(1200)
            progress("Auto-approve is on for this test site: approving the gate")
            return approve_gate(page)
        finally:
            br.close()


def count_rows(path):
    """Rows with something in them in a .csv / .xlsx / .xlsm (the sheet with the most rows), or None for a type that cannot be counted. This is what the product should report back."""
    try:
        ext = str(path).lower().rsplit(".", 1)[-1]
        if ext == "csv":
            return sum(1 for ln in Path(path).read_text(encoding="utf-8-sig", errors="replace").splitlines() if ln.strip(", \t"))
        if ext in ("xlsx", "xlsm"):
            from openpyxl import load_workbook
            wb = load_workbook(path, read_only=True, data_only=True)
            return max((sum(1 for r in ws.iter_rows(values_only=True) if any(c not in (None, "") for c in r)) for ws in wb.worksheets), default=0)
    except Exception:                                                  # noqa: BLE001
        pass
    return None


def norm_target(base, value):
    """The page address as a path: accepts /tenders/1, tenders/1, https://site/tenders/1 and site/tenders/1?x=2. Returns '' when it cannot be a page of this site."""
    v = (value or "").strip().strip("\"'")
    if not v:
        return ""
    v = re.sub(r"^https?://", "", v)
    host = host_of(base)
    if v.lower().startswith(host.lower()):
        v = v[len(host):]
    elif re.match(r"^[A-Za-z0-9.-]+\.[a-z]{2,}(/|$)", v):
        return ""                                                     # another site
    v = v.split("#")[0]
    if not v.startswith("/"):
        v = "/" + v
    return v if re.match(r"^/[A-Za-z0-9_\-./%~:@!$&'()*+,;=?]*$", v) else ""


def run_workflow(base, email, password, entry, inputs, wait_s, usage_paths, headless, progress, conn_id=""):
    """Drive a staged workflow on a TEST page: put the files into the Inputs stage, press 'Continue to ...', wait for each stage to finish,
    record every stage as one run, check the input against what the page says it read, and stop at a human gate (never approves)."""
    from playwright.sync_api import sync_playwright
    from agents import GATE, SAMPLE_ROWS
    from discover import stepper_info, ui_login
    val = {i["name"]: i.get("value") for i in inputs}
    target = norm_target(base, val.get("target") or "")
    if not target:
        raise RuntimeError("the test page address is missing or is not a page of this site, for example /orders/123")
    base = base.rstrip("/")
    overwrite, stop_after, resume = val.get("overwrite") == "yes", val.get("stop_after") or "", val.get("resume") == "yes"
    bid = uuid.uuid4().hex[:8]
    (BATCHES / bid).mkdir(parents=True, exist_ok=True)
    runs, notes, calls, pend, inflight = [], [], [], [], {}
    with sync_playwright() as pw:
        br = pw.chromium.launch(headless=headless, slow_mo=0 if headless else 250)
        ctx = br.new_context(viewport={"width": 1440, "height": 900})
        lp = ctx.new_page()
        lp.route("**/fonts.googleapis.com/**", lambda r: r.abort())
        lp.route("**/fonts.gstatic.com/**", lambda r: r.abort())
        progress("Signing in")
        if not ui_login(lp, base, email, password):
            br.close()
            raise RuntimeError("could not sign in through the login form")
        lp.close()
        page = ctx.new_page()
        page.route("**/fonts.googleapis.com/**", lambda r: r.abort())
        page.route("**/fonts.gstatic.com/**", lambda r: r.abort())

        def on_request(req):
            if req.resource_type in ("fetch", "xhr", "eventsource") and is_site_api(req.url, base):
                inflight[req] = True

        def on_done(req):
            inflight.pop(req, None)

        def on_response(resp):
            req = resp.request
            if req.resource_type not in ("fetch", "xhr", "eventsource") or not is_site_api(resp.url, base):
                return
            c = {"ts": time.time(), "method": req.method, "path": api_path(resp.url, base), "norm": norm_path(api_path(resp.url, base)), "status": resp.status, "stream": False,
                 "multipart": "multipart" in (req.headers.get("content-type") or "").lower(), "req": "(file upload)" if "multipart" in (req.headers.get("content-type") or "") else redact(req.post_data or "", 800),
                 "resp": "", "tokens": {}, "models": []}
            calls.append(c)
            pend.append((c, resp))

        page.on("request", on_request)
        page.on("requestfinished", on_done)
        page.on("requestfailed", on_done)
        page.on("response", on_response)
        progress("Opening the test page")
        page.goto(base + target, wait_until="domcontentloaded")
        try:
            page.wait_for_load_state("networkidle", timeout=15000)
        except Exception:
            pass
        page.wait_for_timeout(1000)
        steps = stepper_info(page)
        if not steps:
            br.close()
            raise RuntimeError("no stage bar found on that page - is it a workflow page (a page with a row of numbered stages)?")
        names, ii = [s_["name"] for s_ in steps], entry.get("inputs_stage", 0)
        if steps[ii]["done"] and not overwrite and not resume:
            br.close()
            raise RuntimeError(f"'{names[ii]}' is already done on this page. Atlas will not replace files that are already there. Use a new, empty test page, "
                               "or switch 'disposable' to yes if you are sure it is a throw-away.")

        def stage_click(i):
            page.locator(f"[data-atlas-stepper] > li:nth-child({i + 1}) button").first.click(timeout=6000)
            page.wait_for_timeout(1000)

        def close_stage(i, label, t_start, c_start, usage_before, state_line, before_lines, settled, extra, note=""):
            for c, resp in pend:
                if not c["resp"] and not c["tokens"]:
                    try:
                        txt = resp.text()
                    except Exception:
                        txt = ""
                    c["tokens"], c["models"], c["size"], c["resp"] = tokens_from(txt), models_from(txt), len(txt), redact(txt, 500)
            mine = [{k: v for k, v in c.items() if k != "ts"} | {"t": round(c["ts"] - t_start, 2)} for c in calls[c_start:]]
            after = [l.strip() for l in page.inner_text("body").splitlines()]
            new = "\n".join(l for l in after if l and l not in before_lines)[:1500]
            try:
                shot = page.screenshot(type="jpeg", quality=60)
            except Exception:
                shot = b""
            res = {"calls": mine, "answer": redact(state_line + ("\n" + new if new else ""), 3000), "seconds": round(time.time() - t_start, 1), "settled": settled, "note": note,
                   "usage_delta": usage_delta(usage_before, snapshot_usage(ctx, base, usage_paths))}
            res["tokens"] = _sum_tokens(mine)
            res["models"] = sorted({m for c in mine for m in c.get("models", [])})
            res["llm_calls"] = sum(1 for c in mine if c.get("tokens") or c.get("models"))
            n = len(runs) + 1
            res.update({"n": n, "key": slugify(label), "label": label, "prompt": "", "expect": "The stage finishes and its result line matches what was supplied.", "has_shot": bool(shot), "started": int(t_start)})
            res["findings"] = findings(res, entry, {"key": "stage"}) + extra
            if shot:
                (BATCHES / bid / f"{n}.jpg").write_bytes(shot)
            runs.append(res)
            if hasattr(progress, "stage_done"):
                progress.stage_done(res)                                      # the live agent flow
            if hasattr(progress, "emit"):
                progress.emit({"kind": "runend", "n": n, "label": label, "findings": len(res["findings"]), "tokens": res["tokens"]["total"], "seconds": res["seconds"]})
            return res

        # ---- resume: the record is already part-way (the tester approved a gate by hand): add nothing, take over from the stage it has reached
        if resume:
            if not steps[ii]["done"]:
                br.close()
                raise RuntimeError(f"'{names[ii]}' has no files yet, so there is nothing to continue from. Run the workflow from the start on this page, or use a page that is already part-way.")
            idx = max(k for k in range(len(steps)) if all(x["done"] for x in steps[:k + 1]))
            stop_idx = names.index(stop_after) if stop_after in names else len(names) - 1
            t_start, c_start, usage_before = time.time(), len(calls), snapshot_usage(ctx, base, usage_paths)
            before_lines = set(l.strip() for l in page.inner_text("body").splitlines())
            cur = steps[idx]
            close_stage(idx, f"Where it stands: {names[idx]}", t_start, c_start, usage_before, f"{cur['state']} · {cur['summary']}".strip(" ·"), before_lines, True, [],
                        note=f"Atlas takes over after '{names[idx]}'; it added no files.")
            runs[-1]["findings"] = []                                         # this pseudo-run only records where the page stands: no calls is not a problem
            notes.append(f"Resumed after '{names[idx]}' on a page that was already part-way. Atlas did not add or replace any file.")
            ii = idx
        # ---- stage 1: put the files in
        progress(f"Stage 1: {names[ii]} - adding the files")
        if hasattr(progress, "emit"):
            progress.emit({"kind": "run", "n": 1, "of": len(names), "label": names[ii], "prompt": "files from the plan"})
        t_start, c_start, usage_before = time.time(), len(calls), snapshot_usage(ctx, base, usage_paths)
        if not resume:
            stage_click(ii)
        before_lines = set(l.strip() for l in page.inner_text("body").splitlines())
        extra, tables = [], []
        for inp in ([] if resume else inputs):
            if inp["kind"] == "file" and inp.get("paths"):
                idx = int(re.sub(r"\D", "", inp["name"]) or 0)
                try:
                    page.locator('input[type="file"]').nth(idx).set_input_files(inp["paths"])
                    page.wait_for_timeout(1500)
                    if re.search(r"\.(csv|xlsx|xlsm)$", inp["paths"][0], re.I) or QUANTITIES.search(inp["label"]):
                        made = inp.get("mode") == "auto" and not inp.get("own")
                        n_rows = SAMPLE_ROWS if made else count_rows(inp["paths"][0])      # the sample, or the rows of the tester's own file
                        if n_rows:
                            tables.append({"label": inp["label"], "rows": n_rows, "made": made})
                except Exception as exc:                                    # noqa: BLE001
                    extra.append({"symptom": "agent_input_rejected", "detail": f"could not give '{inp['label']}' to the page: {redact(str(exc).split(chr(10))[0], 120)}",
                                  "priority": "P2", "title": f"File slot not usable: {inp['label']}", "check": "AGENT", "http": 0})
        settled = _settle(page, calls, inflight, min(wait_s, 240)) if not resume else True
        text = page.inner_text("body")
        said = [l.strip() for l in text.splitlines() if ROWS.search(l) and l.strip() not in before_lines and not re.search(r"rows? per page|page size|show(ing)? \d+ rows", l, re.I)]       # only what the page says since the files were added
        quant = [t for t in tables if QUANTITIES.search(t["label"])]
        tb = quant[0] if quant else tables[0] if len(tables) == 1 else None           # with two tables nobody knows which one the number is about
        rows = [int(x.replace(",", "")) for l in said for x in ROWS.findall(l)]
        if tb and rows and all(abs(n - tb["rows"]) > 1 for n in rows):
            extra.append({"symptom": "agent_mismatch", "detail": (f"the sample for “{tb['label']}” has {tb['rows']} rows of data (+1 header)" if tb["made"] else f"the file you gave for “{tb['label']}” has {tb['rows']} rows") + f" but the page says {rows[0]} rows",
                          "priority": "P1" if quant else "P3", "title": f"The page read a different number of rows than were supplied for “{tb['label']}”", "check": "AGENT", "http": 0, "snippet": said[0]})
        st = stepper_info(page) or steps
        if not resume:
            close_stage(ii, f"1. {names[ii]}", t_start, c_start, usage_before, f"{st[ii]['state']} · {st[ii]['summary']}".strip(" ·"), before_lines, settled, extra)

        note = offer_blocked_inputs(page, getattr(progress, "ask", None), 60000) if not resume else ""
        if note:
            notes.append(note)
            progress("Waiting for the page to settle after your choice")
            _settle(page, calls, inflight, min(wait_s, 120))
        # ---- later stages, one 'Continue to ...' at a time
        stop_idx = names.index(stop_after) if stop_after in names else len(names) - 1
        ai_presses = 0
        idx, trigger = ii, ("" if resume else entry["trigger"]["text"])
        try:
            while idx < stop_idx:
                nxt = idx + 1
                how = ""
                btn_loc, why = None, ""
                remembered = driver.playbook_get(conn_id, names[nxt])
                if remembered:                                                   # what worked here before: no waiting, no AI
                    try:
                        loc = page.get_by_role("button", name=re.compile("^\\s*" + re.escape(remembered) + "\\s*$", re.I))
                        if loc.count() and loc.first.is_visible() and loc.first.is_enabled() and not driver.never_press(remembered):
                            btn_loc, how = loc.first, "playbook"
                    except Exception:                                            # noqa: BLE001
                        pass
                if btn_loc is None:
                    btn_loc, why = _wait_for_continue(page, trigger if idx == ii else "", wait_s)
                    how = "continue" if btn_loc is not None else ""
                if btn_loc is None:
                    btn_loc = stage_start_button(page, nxt, stage_click)          # the stage may have its own start button instead of 'Continue to ...'
                    if btn_loc is not None:
                        how = "start button"
                        notes.append(f"'{names[nxt]}' has its own start button, so Atlas opened that stage and pressed it.")
                if btn_loc is None and ai_presses < driver.MAX_AI_PRESSES:        # the words did not match: read the page and let the AI choose (the guard still decides what may be pressed)
                    try:
                        import brain as _brain
                        stage_click(nxt)
                        page.wait_for_timeout(700)
                        pick = driver.decide(page, _brain, "run this staged workflow to the end, one stage after the other", names[nxt], {x["name"]: x["state"] for x in (stepper_info(page) or [])})
                    except Exception:                                            # noqa: BLE001
                        pick = None
                    ai_presses += 1
                    if pick and pick["action"] == "press":
                        btn_loc, how = page.get_by_role("button", name=re.compile("^\\s*" + re.escape(pick["button"]) + "\\s*$", re.I)).first, "AI"
                        notes.append(f"'{names[nxt]}': Atlas read the page and pressed “{pick['button']}” ({pick['why']}).")
                    elif pick and pick["action"] == "human":
                        gate_text(page)
                        notes.append(f"Stopped: '{names[nxt]}' is a human gate. {pick['why']} Atlas never approves: decide it in the app, then press “I approved it: continue from where it is” in the chat.")
                        break
                    elif pick and pick["action"] == "finish":
                        idx = nxt
                        continue
                if btn_loc is None:
                    runs[-1]["findings"].append({"symptom": "agent_input_rejected", "priority": "P1", "check": "AGENT", "http": 0,
                                                 "title": f"Could not move on from '{names[idx]}'", "detail": "no usable 'Continue' button appeared after the files were added - " + why})
                    notes.append(f"Stopped after '{names[idx]}': the next-stage button never became available ({why}). The sample files may not be accepted by this page - try your own real files.")
                    break
                btn = btn_loc.inner_text().strip()
                if GATE.search(btn) and not btn.lower().startswith("continue to"):
                    notes.append(f"Stopped before '{btn}': it is a human gate. Atlas never approves.")
                    break
                progress(f"Stage {nxt + 1}: {names[nxt]} - running ('{btn}')")
                if hasattr(progress, "emit"):
                    progress.emit({"kind": "run", "n": nxt + 1, "of": len(names), "label": names[nxt], "prompt": f"press '{btn}'"})
                t_start, c_start, usage_before = time.time(), len(calls), snapshot_usage(ctx, base, usage_paths)
                before_lines = set(l.strip() for l in page.inner_text("body").splitlines())
                btn_loc.click(timeout=8000)
                done, failed, state, ran, gate, read_note = False, False, None, False, "", ""
                sig_prev, last_change, reads, last_read = None, time.time(), 0, 0.0
                deadline, extends = t_start + wait_s, 0
                while time.time() < deadline:
                    page.wait_for_timeout(2000)
                    cur = stepper_info(page)
                    if not ran and cur and not cur[nxt]["done"] and IDLE.search(cur[nxt]["state"] or "idle") and time.time() - t_start > 3:
                        # the stage is open but nothing started: press its own start button (never an approval)
                        cand = page.get_by_role("button", name=RUN_BTN)
                        for k in range(cand.count()):
                            b2 = cand.nth(k)
                            try:
                                label = b2.inner_text().strip()
                                if b2.is_visible() and b2.is_enabled() and not GATE.search(label):
                                    progress(f"Stage {nxt + 1}: {names[nxt]} - pressing '{label}'")
                                    b2.click(timeout=6000)
                                    ran = True
                                    notes.append(f"'{names[nxt]}' did not start by itself, so Atlas pressed '{label}'.")
                                    break
                            except Exception:
                                pass
                    if hasattr(progress, "shot") and int(time.time() - t_start) % 6 < 2:
                        try:
                            progress.shot(page.screenshot(type="jpeg", quality=55), f"{names[nxt]} · {int(time.time() - t_start)}s")
                        except Exception:
                            pass
                    if deadline - time.time() < 6 and extends < MAX_EXTENDS and not (cur and (cur[nxt]["done"] or FAILED.search(cur[nxt]["state"] or "") or NEEDS_HUMAN.search(cur[nxt]["state"] or ""))):
                        # the time limit is here: a page that still shows work in progress is not timed out (reading a big drawing can take many minutes)
                        working, why = False, ""
                        try:
                            import brain as _brain
                            v2 = pageread.read(page, _brain, f"stage '{names[nxt]}' of a staged workflow; the time limit is reached: is the page still doing real work?", [(x["name"], x["state"]) for x in (cur or [])])
                        except Exception:                                  # noqa: BLE001
                            v2 = None
                        if v2:
                            working, why = v2["state"] == "working", v2["summary"]
                            if v2["state"] in ("needs_human", "needs_input"):
                                gate_text(page)
                                gate = f"Reading the page: {v2['summary']} {v2['action_needed']}".strip()
                                break
                        else:
                            try:
                                body = page.inner_text("main") if page.locator("main").count() else page.inner_text("body")
                            except Exception:                              # noqa: BLE001
                                body = ""
                            m = WORKING_RX.search(body)
                            working, why = bool(m) and (len(calls) > 0), (f"the page shows “{m.group(0)}”" if m else "")
                        if working:
                            extends += 1
                            deadline += wait_s
                            notes.append(f"'{names[nxt]}' was still working after {int((time.time() - t_start) // 60)} min ({why}), so Atlas kept waiting instead of calling it a timeout.")
                            progress(f"Stage {nxt + 1}: {names[nxt]} - still working ({why}); waiting up to {int(wait_s // 60)} more minutes")
                    if cur:
                        state = cur[nxt]
                        if state["done"]:
                            done = True
                            break
                        if FAILED.search(state["state"]):
                            failed = True
                            break
                        if NEEDS_HUMAN.search(state["state"] or ""):          # the stage is waiting for a PERSON (approval, sign-off): do not wait for it to finish by itself
                            gate = gate_text(page)
                            break
                        # nothing changed for a while: read the page like a person and let the answer decide (the words above only catch the usual cases)
                        now = time.time()
                        sig = (len(calls), state["state"], state["summary"])
                        if sig != sig_prev:
                            sig_prev, last_change = sig, now
                        if now - last_change >= QUIET_S and reads < MAX_READS and now - last_read >= READ_EVERY_S:
                            reads, last_read = reads + 1, now
                            progress(f"Stage {nxt + 1}: {names[nxt]} - quiet for {int(now - last_change)} s, reading the page to see what it is waiting for")
                            try:
                                import brain as _brain
                                verdict = pageread.read(page, _brain, f"stage '{names[nxt]}' of a staged workflow; Atlas pressed its button and is waiting for the stage to finish", [(x["name"], x["state"]) for x in cur])
                            except Exception:                                  # noqa: BLE001
                                verdict = None
                            if verdict:
                                read_note = verdict["summary"]
                                if verdict["state"] in ("needs_human", "needs_input"):
                                    gate_text(page)                           # scrolls the decision into view for the live picture
                                    gate = f"Reading the page: {verdict['summary']} {verdict['action_needed']}".strip() + (f" (the page's button: “{verdict['button']}”)" if verdict["button"] else "")
                                    break
                                if verdict["state"] == "error":
                                    failed = True
                                    break
                extra = []
                if failed:
                    extra.append({"symptom": "agent_stage_failed", "detail": (f"stage '{names[nxt]}' says '{state['state']}' {state['summary']}" + (f" · reading the page: {read_note}" if read_note else "")).strip(), "priority": "P1",
                                  "title": f"Stage failed: {names[nxt]}", "check": "AGENT", "http": 0})
                if gate is not None and gate != "":
                    notes.append(f"Stopped: '{names[nxt]}' is a human gate ('{(state or {}).get('state', '')}'). {gate} Atlas never approves: decide it in the app, then press “I approved it: continue from where it is” in the chat.")
                if not done and not failed and not gate:
                    extra.append({"symptom": "agent_timeout", "priority": "P2", "check": "AGENT", "http": 0, "title": f"'{names[nxt]}' did not finish in {int(wait_s)} s",
                                  "detail": f"last state: {(state or {}).get('state', 'unknown')}"})
                    if state and NEEDS_HUMAN.search(state["state"]):
                        notes.append(f"'{names[nxt]}' is waiting for a person ('{state['state']}'). Atlas never approves.")
                close_stage(nxt, f"{nxt + 1}. {names[nxt]}", t_start, c_start, usage_before, f"{(state or {}).get('state', '?')} · {(state or {}).get('summary', '')}".strip(" ·"),
                            before_lines, done or failed or bool(gate), extra)
                idx = nxt
                if done and btn:
                    driver.playbook_put(conn_id, names[nxt], btn, how)           # it worked: remember it for the next run of this project
                if failed or not done:
                    break
                after_state = stepper_info(page)
                if after_state and idx + 1 < len(names) and NEEDS_HUMAN.search(after_state[idx + 1]["state"]) and idx < stop_idx:
                    notes.append(f"Stopped: '{names[idx + 1]}' now says '{after_state[idx + 1]['state']}'. That is a human gate; Atlas never approves.")
                    break
        except Exception as exc:                                                    # noqa: BLE001
            # never lose what was already measured: keep the stages that finished and say what happened
            msg = redact(str(exc).split(chr(10))[0], 200)
            notes.append(f"The run was cut short: {msg}. Everything measured before this point is kept below.")
            if runs:
                runs[-1]["findings"].append({"symptom": "agent_stage_failed", "priority": "P2", "check": "AGENT", "http": 0, "title": "The run was cut short", "detail": msg})
        br.close()
    if not notes:
        notes.append(f"Ran up to '{names[min(idx, len(names) - 1)]}' as chosen.")
    return _save_batch(bid, conn_id, {**entry, "label": entry["label"]}, runs, usage_paths, notes)


def slugify(t):
    return re.sub(r"[^a-z0-9]+", "-", t.lower()).strip("-")


def load_batch(bid):
    return load_json(BATCHES / f"{re.sub('[^a-z0-9]', '', bid)}.json", None)


def list_batches(conn_id):
    out = []
    for p in sorted(BATCHES.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True) if BATCHES.exists() else []:
        b = load_json(p, None)
        if b and b.get("conn") == conn_id:
            out.append({"id": b["id"], "started": b["started"], "entry": b["entry"], "totals": b["totals"]})
    return out
