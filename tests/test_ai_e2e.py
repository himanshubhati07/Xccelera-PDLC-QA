"""AI end-to-end tests (REAL agents - they cost real money).

These tests are OFF by default. To run them switch "AI tests: ON" in the dashboard (with a budget cap),
or in a terminal:  $env:RUN_AI_E2E="1"; pytest -m ai_e2e

Rules (to keep the cost low):
  * Only 3-5 essential flows. Everything else stays a free UI test.
  * Small, clear request (Size S, low risk) - never heavy playbooks again and again.
  * The test only checks STRUCTURE (a step appeared, status changed, approval gate shown);
    never ask another AI to "judge" the output.
  * "Kick off" creates a new ticket (data is created on staging) - run it only against a dedicated test project
    and ask the team first.
"""
import json
import os
import re
import time
from pathlib import Path

import pytest
from playwright.sync_api import expect

REQUEST = os.getenv("AI_E2E_REQUEST", "Show the EMI breakdown on the loan statement")   # small, clear, low risk
KEYWORDS = [k.strip() for k in os.getenv("AI_E2E_KEYWORDS", "").split(",") if k.strip()]  # words the result must contain
MAX_COST = float(os.getenv("AI_E2E_MAX_COST", "20"))        # fail if one run costs more than this (same currency as /api/costs)
TIMEOUT = int(os.getenv("AI_E2E_TIMEOUT", "240"))           # seconds to wait for the first approval gate
CONFIRMED = os.getenv("AI_E2E_CONFIRM") == "1"              # explicit consent: this test CREATES a ticket and spends money
WATCH_ALL = os.getenv("AI_E2E_WATCH_ALL") == "1"            # keep watching after the first gate until the whole cycle is done (a human approves on the site)
PROJECT = os.getenv("AI_E2E_PROJECT", "")                   # project name in the site's "Switch project" menu (empty = site default)
ASK_APPROVE = os.getenv("AI_E2E_ASK_APPROVE") == "1"          # at every gate ask the person in the dashboard; approve only after they press OK
DRY = os.getenv("AI_E2E_DRY") == "1"                        # dry run: type the prompt but do NOT send it (free)
EXPECT_GATE = os.getenv("AI_E2E_EXPECT_GATE", "").strip()     # name of the gate the cycle should stop at (or "done")
CASE_ID, CASE_TITLE = os.getenv("PL_CASE_ID", ""), os.getenv("PL_CASE_TITLE", "")
RUN_ID = os.getenv("PL_RUN_ID", "manual")                   # set by the dashboard Prompt lab
LAB = Path(__file__).resolve().parent.parent / "reports" / "prompt_lab"
# POSTs this test must never make (it stops at the first approval gate and changes no settings)
FORBIDDEN_POST = re.compile(r"approv|reject|override|reset|speed|steering|rules|orchestrator|skills|connectors|members|retry|rerun|/event|override|/chat|/outputs|/git|/tasks", re.I)


class Lab:
    """Writes reports/prompt_lab/<run id>.json step by step so the dashboard can show progress live."""

    def __init__(self, page):
        LAB.mkdir(parents=True, exist_ok=True)
        self.page, self.t0 = page, time.time()
        self.data = {"id": RUN_ID, "prompt": REQUEST, "keywords": KEYWORDS, "max_cost": MAX_COST, "dry": DRY, "state": "running",
                     "started": self.t0, "case": CASE_ID or None, "case_title": CASE_TITLE or None, "test_project": os.getenv("AI_E2E_TEST_PROJECT") or None, "timeline": [], "checks": [], "cost": None, "seconds": None, "output": "", "work_item": None}
        self.save()

    def save(self):
        (LAB / f"{RUN_ID}.json").write_text(json.dumps(self.data, indent=1, default=str, ensure_ascii=False), encoding="utf-8")

    def step(self, text):
        self.data["timeline"].append({"t": round(time.time() - self.t0, 1), "text": text})
        self.snap()
        self.save()

    def snap(self):
        try:
            self.page.screenshot(path=str(LAB / f"{RUN_ID}_live.jpg"), type="jpeg", quality=60)
        except Exception:  # noqa: BLE001
            pass

    def check(self, name, ok, detail=""):
        self.data["checks"].append({"name": name, "ok": bool(ok), "detail": str(detail)[:300]})
        self.save()
        return ok

    def finish(self, state):
        self.data["state"] = state
        self.data["seconds"] = round(time.time() - self.t0, 1)
        try:
            self.page.screenshot(path=str(LAB / f"{RUN_ID}.png"), full_page=True)
        except Exception:  # noqa: BLE001
            pass
        self.save()


def _spend(api) -> float:
    return float(api.get("/api/costs", timeout=40000).json()["spend"])


def _ask_and_approve(api, lab, item, wid):
    """Shows an approval request in the dashboard and waits for the person's answer. Approves on the site ONLY after they press OK."""
    wait = (item.get("waitingOn") or [None])[0]
    ap = next((a for a in item.get("approvals", []) if wait and a.get("id") == wait.get("id")), None)
    if not ap:
        return None
    voted = {v.get("role") for v in ap.get("votes", []) if v.get("decision") == "approve"}
    who = next((a for a in ap.get("assignees", []) if a.get("role") not in voted), None)
    if not who:
        return None
    ctx = ap.get("context") or {}
    lab.data["pending"] = {"approval": ap["id"], "label": ap.get("nodeLabel"), "role": who["role"], "uid": who["uid"], "roles": ap.get("roles"),
                           "outputs": [o.get("title") for o in ctx.get("outputs", [])], "cost": lab.data.get("cost"), "key": item.get("key"), "at": time.time(),
                           "guideline": [f"{r.get('status')}: {r.get('text')}" for r in (ap.get("guideline") or {}).get("results", [])]}
    decision_file = LAB / f"{RUN_ID}.decision.json"
    decision_file.unlink(missing_ok=True)
    lab.step(f"Waiting for you: approve gate '{ap.get('nodeLabel')}' as {who['uid']} ({who['role']})? Answer in the dashboard popup")
    end = time.time() + 900
    while time.time() < end:
        time.sleep(1.5)
        if decision_file.exists():
            dec = json.loads(decision_file.read_text(encoding="utf-8"))
            decision_file.unlink(missing_ok=True)
            lab.data.pop("pending", None)
            lab.save()
            if dec.get("decision") != "approve":
                lab.step(f"You chose not to approve '{ap.get('nodeLabel')}' - the cycle stays paused on the site")
                return False
            note = (dec.get("note") or "Approved from QA Studio Prompt lab (confirmed by the tester)")[:300]
            r = api.post(f"/api/approvals/{ap['id']}/approve", data={"user": who["uid"], "role": who["role"], "pid": item.get("pid"), "note": note}, timeout=40000)
            lab.check(f"Approved '{ap.get('nodeLabel')}' as {who['uid']} after your OK", r.ok, f"HTTP {r.status} {r.text()[:150]}" if not r.ok else "")
            lab.step(f"Approved '{ap.get('nodeLabel')}' as {who['uid']} ({who['role']})" if r.ok else f"Approval failed: HTTP {r.status}")
            return r.ok
    lab.data.pop("pending", None)
    lab.step("No answer within 15 minutes - stopped waiting; the cycle stays paused")
    return False


def _strip(model) -> str:
    return re.sub(r"\s*\(.*\)$", "", str(model or ""))


def _model_settings(api) -> dict:
    """The model settings of the website right now (Model gateway page): which model each tier should use."""
    gw = api.get("/api/gateway", timeout=40000).json()
    return {"tiers": gw.get("tiers", {}), "endpoints": {k: v.get("models", {}) for k, v in (gw.get("endpoints") or {}).items()}}


def _verify_models(api, lab, wid, settings_at_start):
    """Compares the model each AI call REALLY used (traces) with the model the website's settings say that tier should use."""
    rows = [r for r in api.get("/api/traces", timeout=40000).json() if r.get("wi") == wid and r.get("kind") == "llm"]
    try:
        now = _model_settings(api)["tiers"]
    except Exception:  # noqa: BLE001
        now = {}
    if now and now != settings_at_start["tiers"]:
        lab.step("Note: the model settings on the website were changed while this run was in progress")
    bad, calls = [], []
    for r in rows:
        d = r.get("data", {})
        tier = d.get("tier")
        want = (settings_at_start["tiers"].get(tier) or {}).get("model")
        used = d.get("model")
        ok = (not want) or _strip(used) == _strip(want)
        calls.append({"step": r.get("nodeLabel"), "agent": d.get("agent"), "tier": tier, "setting": want, "used": used, "ok": ok, "inr": d.get("inr"), "effort": d.get("effort")})
        if not ok:
            bad.append(f"{r.get('nodeLabel')}: setting says {want}, the call used {used}")
    lab.data["calls"] = calls
    if calls:
        lab.check("Every AI call used the model chosen in the website's model settings", not bad, "; ".join(bad))
    return bad


def _over_limit(api, spend_before, lab) -> bool:
    """Live cost guard: True (and recorded) as soon as this run has cost more than MAX_COST."""
    try:
        cost = round(_spend(api) - spend_before, 4)
    except Exception:  # noqa: BLE001
        return False
    lab.data["cost"] = cost
    if cost > MAX_COST:
        lab.data["stopped"] = "cost_limit"
        lab.check(f"Cost stayed within the limit {MAX_COST}", False, f"cost {cost}")
        lab.step(f"STOPPED: cost {cost} passed the limit {MAX_COST}")
        return True
    return False


def _key(r):
    return str(r.get("id") or r.get("key") or json.dumps(r, sort_keys=True)[:80])


def _work(api):
    data = api.get("/api/work", timeout=40000).json()
    rows = [r for r in (data if isinstance(data, list) else data.get("items") or data.get("work") or []) if isinstance(r, dict)]
    return {_key(r): r for r in rows}


@pytest.mark.ai_e2e
@pytest.mark.skipif(not (CONFIRMED or DRY), reason="PAID + creates a ticket on staging. Set AI_E2E_CONFIRM=1 (and use a dedicated test project) to run it; AI_E2E_DRY=1 only types the prompt")
def test_small_enhancement_reaches_first_approval_gate(home, api):
    """Sends one prompt to the real AI agents, waits for the first approval gate, never approves, captures the output and checks cost/keywords."""
    page = home.page
    lab = Lab(page)
    blocked, errors = [], []

    def guard_route(route):
        req = route.request
        if req.method not in ("GET", "HEAD", "OPTIONS") and FORBIDDEN_POST.search(req.url):
            blocked.append(f"{req.method} {req.url[:100]}")
            return route.abort()
        route.continue_()

    page.route("**/*", guard_route)
    page.on("pageerror", lambda e: errors.append(str(e)[:200]))
    try:
        spend_before = _spend(api)
        settings = _model_settings(api)
        lab.data["gateway"] = settings
        lab.step("Model settings on the website: " + ", ".join(f"{t} = {c.get('model')} ({c.get('effort')})" for t, c in settings["tiers"].items()))
        before = _work(api)
        lab.step(f"Opened the site. Model spend before: {spend_before}")

        if PROJECT:
            home.project_switcher.select_option(label=PROJECT)
            lab.step(f"Selected project: {PROJECT}")
        home.work_input.fill(REQUEST)
        expect(home.send_button).to_be_enabled()
        lab.step("Typed the prompt in the work box")
        if DRY:
            lab.check("Prompt accepted by the work box (dry run, nothing was sent)", True)
            lab.step("Dry run finished - Send was NOT pressed, no cost")
            lab.data["output"] = page.locator("body").inner_text()[:4000]
            lab.finish("passed")
            return

        # 1. Send -> the site's AI reads the prompt and shows what it understood + the planned steps
        home.send_button.click()
        lab.step("Pressed Send - the site is reading the prompt (AI classification)")
        kick = page.get_by_role("button", name="Kick off")
        try:
            kick.first.wait_for(state="visible", timeout=TIMEOUT * 1000)
        except Exception:  # noqa: BLE001
            lab.check("The site understood the prompt and offered the plan (Kick off button)", False, "no Kick off button")
            lab.data["output"] = page.locator("body").inner_text()[:8000]
            lab.finish("failed")
            pytest.fail("The site never showed the plan / Kick off button after Send")
        lab.data["preview"] = page.locator("main").inner_text()[:6000]
        lab.check("The site understood the prompt and offered the plan (Kick off button)", True)
        lab.step("Plan shown: " + " ".join(lab.data["preview"].split())[:220])

        # 2. Kick off -> the PDLC cycle starts as a work item
        kick.first.click()
        lab.step("Pressed Kick off - the PDLC cycle starts")
        deadline = time.time() + TIMEOUT
        item = None
        while time.time() < deadline and item is None:
            page.wait_for_timeout(2500)
            lab.snap()
            fresh = {k: v for k, v in _work(api).items() if k not in before}
            item = next(iter(fresh.values()), None)
            if _over_limit(api, spend_before, lab):
                break
        if lab.data.get("stopped") == "cost_limit":
            lab.finish("failed")
            pytest.fail(f"Stopped: cost passed the limit {MAX_COST}")
        lab.check("A new work item was created", item, json.dumps(item)[:200] if item else f"nothing within {TIMEOUT}s")
        if item is None:
            lab.finish("failed")
            pytest.fail(f"No new work item appeared within {TIMEOUT}s after Kick off: {REQUEST!r}")
        wid = item["id"]
        lab.step(f"Work item {item.get('key', wid)} created: {item.get('title', '')}")

        # 3. follow the whole cycle, step by step
        last_at, gate, done = None, False, False
        while time.time() < deadline:
            page.wait_for_timeout(3000)
            lab.snap()
            try:
                item = api.get(f"/api/work/{wid}", timeout=40000).json()
            except Exception:  # noqa: BLE001
                continue
            lab.data["work_item"] = item
            try:
                lab.data["cost"] = round(_spend(api) - spend_before, 4)
            except Exception:  # noqa: BLE001
                pass
            lab.data["seconds"] = round(time.time() - lab.t0, 1)
            if lab.data["cost"] is not None and lab.data["cost"] > MAX_COST:
                lab.data["stopped"] = "cost_limit"
                lab.step(f"STOPPED: cost {lab.data['cost']} passed the limit {MAX_COST}. This test stops watching now (it never approves, so the site cannot move past its gate by itself)")
                break
            at = (item.get("curLabel"), item.get("status"))
            if at != last_at:
                lab.step(f"Now at: {item.get('curLabel')} ({item.get('status')}, {item.get('progress')}%)")
                last_at = at
            lab.save()
            if item.get("status") == "done":
                done = True
                break
            if item.get("waitingOn") or item.get("status") == "waiting":     # a human decision is needed
                gate = True
                if ASK_APPROVE:
                    res = _ask_and_approve(api, lab, item, wid)
                    if res:                                         # approved with your OK - the cycle moves on, keep following it
                        deadline = max(deadline, time.time() + 120)
                        page.wait_for_timeout(4000)
                        continue
                    if res is False:
                        break
                if not WATCH_ALL and not ASK_APPROVE:
                    break
                deadline = max(deadline, time.time() + 60)      # a human is approving on the site - keep watching
        lab.data["work_item"] = item
        if lab.data.get("stopped") == "cost_limit":
            lab.check(f"Cost stayed within the limit {MAX_COST}", False, f"cost {lab.data.get('cost')} - stopped early")
        lab.check("The cycle ran to the end" if done else "The cycle reached its first approval gate (never approved by this test)", done or gate,
                  f"status={item.get('status')}, at {item.get('curLabel')}")
        _verify_models(api, lab, wid, settings)
        if EXPECT_GATE:
            where = " ".join([str(item.get("curLabel") or "")] + [str(w.get("label") or "") for w in (item.get("waitingOn") or [])]).lower()
            ok_gate = (item.get("status") == "done") if EXPECT_GATE.lower() == "done" else EXPECT_GATE.lower() in where
            lab.check(f'Cycle stopped at the expected point: "{EXPECT_GATE}"', ok_gate, f"actual: {item.get('curLabel')} ({item.get('status')})")
        output = page.locator("body").inner_text()
        lab.data["output"] = output[:8000]
        haystack = (lab.data.get("preview", "") + output + json.dumps(item, default=str)).lower()
        for kw in KEYWORDS:
            lab.check(f'Result contains "{kw}"', kw.lower() in haystack)
        spent = round(_spend(api) - spend_before, 4)
        lab.data["cost"] = spent
        lab.check(f"Cost {spent} is within the limit {MAX_COST}", spent <= MAX_COST)
        lab.check("No forbidden write was attempted", not blocked, blocked)
        lab.check("No JavaScript errors on the page", not errors, errors)
        lab.step(f"Finished: cost {spent}, {round(time.time() - lab.t0, 1)}s")
        ok = all(c["ok"] for c in lab.data["checks"])
        lab.finish("passed" if ok else "failed")
        assert ok, "Failed checks: " + "; ".join(c["name"] for c in lab.data["checks"] if not c["ok"])
    except BaseException as e:
        if lab.data["state"] == "running":
            lab.data["error"] = str(e)[:400]
            lab.finish("failed")
        raise
