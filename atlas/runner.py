"""Running the suite: helper browsers, one test with retries, the run itself, cut-off runs and resuming.

Moved out of studio.py. Shared state, constants and helpers are reached through S (the studio module),
so tests that replace studio.<name> still reach this code."""
import queue
import threading
import time
import uuid
import manual as manual_mod
import checked
import readguard
import studio_ext
import brain
import core
import store
import store
import discover
import explain

import studio as S

def parallel_workers(cid):
    """How many extra browsers run read-only tests ahead of the main one (Settings: “parallel”, 0 = one at a time)."""
    try:
        n = int(S.state(cid).get("parallel", S.PARALLEL_DEFAULT))
    except (TypeError, ValueError):
        n = S.PARALLEL_DEFAULT
    return max(0, min(S.PARALLEL_MAX, n))


class _Quiet:
    """Progress for a helper browser: it writes nothing in the chat and stops with the run. Its live picture is shown only while the run is waiting for this very test."""
    def __init__(self, cid, helpers=None, item=None):
        self.cid, self.helpers, self.item = cid, helpers, item

    def __call__(self, msg):
        if (S.CTL.get(self.cid) or {}).get("stop") or getattr(self.helpers, "quit", False):   # the run's stop flag is gone once the run has ended
            raise core.JobStopped("Stopped by you")

    def emit(self, event):
        self(event)

    def shot(self, *a, **k):
        h = self.helpers
        if h and h.show and h.watching == self.item:
            h.show.shot(*a, **k)


class Helpers:
    """Extra browsers that run read-only tests while the main browser goes through the suite in order.

    - They share the main browser's sign-in (cookies and storage), so the tester is never asked for a second login or code.
      A helper that is not signed in stops at once; its tests are then run by the main browser as usual.
    - The chat, the order of the results and every decision stay with the main browser: it takes a helper's result when it
      reaches that test. Only a PASSED result is taken; anything else is run again by the main browser, so a failure gets
      the usual second try, diagnosis and questions, and is never reported from a helper alone.
    - A test no helper has started yet when the main browser reaches it is simply run by the main browser."""

    def __init__(self, cid, ctx, items, n):
        self.cid, self.ctx, self.n = cid, ctx, n
        self.todo = [i for i in items]
        self.claimed, self.done = set(), {}
        self.show, self.watching = None, None                                     # the run's progress, and the test it is waiting for: the live picture follows it
        self.lock, self.cv = threading.Lock(), threading.Condition()
        self.threads = []
        self.quit = False
        self.session = ctx["page"].context.storage_state()

    def start(self):
        for k in range(self.n):
            t = threading.Thread(target=self._work, name=f"helper-{k + 1}", daemon=True)
            self.threads.append(t)
            t.start()
        return self

    def _next(self):
        with self.lock:
            while self.todo:
                it = self.todo.pop(0)
                if it["id"] not in self.claimed:
                    self.claimed.add(it["id"])
                    return it
        return None

    def _put(self, item_id, res):
        with self.cv:
            self.done[item_id] = res
            self.cv.notify_all()

    def _work(self):
        from playwright.sync_api import sync_playwright
        cid, ctx, ctl = self.cid, self.ctx, S.CTL.get(self.cid) or {}
        mine = None
        try:
            with sync_playwright() as pw_, brain.project(cid):
                br = pw_.chromium.launch(headless=True)
                try:
                    page = readguard.new_context(br, False, viewport={"width": 1366, "height": 800}, storage_state=self.session).new_page()
                    readguard.guard_of(page.context).learn = False
                    keep = {k: v for k, v in ctx.items() if k not in ("page", "br", "pw_", "hooks", "signed", "api_headers", "confirming")}
                    hooks = {**ctx["hooks"], "allow_write": False, **{k: _needs_tester for k in ("ask_target", "need_file", "need_value", "gate")}}
                    wctx = {**keep, "page": page, "br": br, "pw_": pw_, "hooks": hooks, "confirming": True, "helper": True}
                    if ctx.get("signed") and ctx.get("email") != S.NO_LOGIN and studio_ext.signed_out({**wctx, "signed": dict(ctx["signed"])}):
                        S.log_problem(cid, "a helper browser was not signed in with the shared session, so the main browser runs those tests")
                        return
                    while not self.quit and not ctl.get("stop"):
                        while ctl.get("pause") and not ctl.get("stop") and not self.quit:
                            time.sleep(1)
                        mine = self._next()
                        if mine is None:
                            return
                        try:
                            res = S.verified(mine, S.EXEC[mine["type"]](cid, mine, wctx, S._Quiet(cid, self, mine["id"])))     # the same proof rule as the main browser
                        except core.JobStopped:
                            self._put(mine["id"], None)
                            return
                        except NeedsTester:
                            res = None                                            # the main browser runs it and may ask
                        except Exception as exc:                                  # noqa: BLE001  the main browser runs it again
                            S.log_problem(cid, f"a helper browser could not run {mine['id']}", exc)
                            res = None
                        self._put(mine["id"], res)
                        mine = None
                finally:
                    br.close()
        except Exception as exc:                                                  # noqa: BLE001
            S.log_problem(cid, "starting a helper browser", exc)
        finally:
            if mine is not None:
                self._put(mine["id"], None)
            with self.cv:
                self.cv.notify_all()

    def take(self, item_id):
        """The helper's PASSED result for this test, or None (then the main browser runs it)."""
        with self.lock:
            if item_id not in self.claimed:
                self.claimed.add(item_id)                                         # nobody started it: the main browser takes it
                return None
        self.watching = item_id
        try:
            with self.cv:
                while item_id not in self.done:
                    if (S.CTL.get(self.cid) or {}).get("stop"):           # Stop does not wait for what a second browser is doing
                        raise core.JobStopped("Stopped by you")
                    if not any(t.is_alive() for t in self.threads):
                        return None
                    self.cv.wait(0.5)
                res = self.done.pop(item_id)
        finally:
            self.watching = None
        if not res or res.get("status") != "passed":
            return None
        picture = (res.get("evidence") or {}).get("screenshot")
        if picture and self.show:
            self.show.shot(picture, "end of the test")                          # without this the preview would keep an earlier test's page
        return res

    def stop(self):
        self.quit = True
        stopped = (S.CTL.get(self.cid) or {}).get("stop")
        for t in self.threads:
            t.join(timeout=1 if stopped else 60)                          # after Stop each one closes by itself when its current step ends


NeedsTester = core.NeedsTester


def _needs_tester(*_a, **_k):
    """Helper browsers never ask in the chat: several of them asking at once mixed up the answers, and a helper waiting for an answer held up the whole run
    (nothing was saved). The test is handed back and the main browser runs it, where asking is allowed."""
    raise NeedsTester()


def _helper_items(cid, items, ctl):
    if manual_mod.load(S.API.cdir(cid))["settings"].get("require_approval"):
        items = [i for i in items if i["type"] != "flow"]
    return [i for i in items if i["type"] in S.PARALLEL_TYPES and not i.get("writes") and not i.get("form_typing") and i["id"] not in ctl["skip"]
            and (i.get("variant") or "positive") not in ("negative", "edge")]


def _run_item_once(cid, item, ctx, progress):
    """Agent items need their own browser, so they run in a fresh thread (sync Playwright cannot nest)."""
    box = {}

    parent_job = getattr(S.JOB_LOCAL, "job", None)

    def work():
        S.JOB_LOCAL.job = parent_job
        try:
            with brain.project(cid):                                   # AI calls made inside this thread count for this project
                box["res"] = S.EXEC[item["type"]](cid, item, ctx, progress)
        except core.JobStopped as exc:                                # Stop is not a failed test
            box["stopped"] = exc
        except Exception as exc:                                      # noqa: BLE001
            box["res"] = {"status": "failed", "summary": "the test itself broke", "cards": [], "error": S.redact(str(exc).split("\n")[0], 200)}
    if item["type"] in ("agent", "workflow", "wffault", "golden", "aisec", "aiqual"):
        t = threading.Thread(target=work, daemon=True)
        t.start()
        t.join()
    else:
        work()
    if "stopped" in box:
        raise box["stopped"]
    return box["res"]


def _run_item(cid, item, ctx, progress):
    """Run one test. A failure that looks like the network (timeout, gateway error) is retried after a short wait; a wrong answer or a missing element never is."""
    tries = 0
    while True:
        res = S._run_item_once(cid, item, ctx, progress)
        if tries < len(S.RETRY_WAITS) and S.transient_failure(item, res) and not (S.CTL.get(cid) or {}).get("stop"):
            w = S.RETRY_WAITS[tries]
            tries += 1
            S.say(cid, f"A temporary network problem stopped this test. Trying again in {w} seconds (retry {tries} of {len(S.RETRY_WAITS)}). It is only reported if it keeps happening.", "text")
            S.audit(cid, "retry", f"{item.get('tc') or item['id']}: retry {tries}", "atlas")
            S._nap(cid, w)
            continue
        break
    if tries:
        res["retries"] = tries
        if res["status"] == "passed":
            res["flaky"] = True
            res["summary"] += f" (passed after {tries} retr{'y' if tries == 1 else 'ies'}: the site had a temporary problem)"
    if S.transient_failure(item, res):
        res["status"] = "blocked"
        res["summary"] = "the site could not be reached (or kept answering with a gateway error), so this could not be tested. It is not reported as a bug."
    return S.verified(item, res)


def _card_lines(res):
    out, cards = [], res.get("cards", [])
    for x in cards[:4]:
        out += explain.plain_lines(x)
    if len(cards) > 4 or res.get("more"):
        out.append(f"... and {len(cards) - 4 + (res.get('more') or 0)} more problems like these (see the report)")
    return out


def _flow_issue(cid, item, res, buttons=None):
    f = next((x for x in res["steps"] if x["status"] == "failed"), None)
    lines = []
    if f:
        lines.append(f"Step {f['n']}: {f['do']} {f.get('target') or f.get('value') or ''} -> {f['detail']}")
        if f.get("hint"):
            lines.append("The page showed: " + (", ".join(f["hint"]["buttons"][:8]) or "no buttons"))
            if f["hint"].get("error_shown"):
                lines.append(f"The page also showed this message: “{f['hint']['error_shown']}”")
    for e in res.get("api_errors", []):
        lines.append(f"The site's own API answered {e['status']} on {e['method']} {e['path']} while this ran")
    dg = res.get("diagnosis")
    if dg:
        lines.insert(0, f"{S.VERDICT.get(dg.get('verdict'), 'Not sure')}: {dg.get('plain', '')}")
        if dg.get("for_developer"):
            lines.append("For the developer: " + dg["for_developer"])
    S._issue(cid, item, f"Problem in: {item['title']}", lines + S._bug_lines(res), buttons)


def _bug_lines(res):
    new = [b for b, n in res.get("bugs", []) if n]
    old = [b for b, n in res.get("bugs", []) if not n]
    return ([f"Saved as {', '.join(new)} in the Bugs tab, with screenshot and evidence"] if new else []) + ([f"Same cause as {', '.join(old)}: added to it, no duplicate"] if old else [])


def _announce(cid, item, i, n):
    """Say what is about to be tested: the feature, why, and what will be done."""
    kind = {"api": "API checks", "apiwrite": "API create/update", "apidoc": "Documented API", "golden": "AI answers", "aisec": "AI security", "aiqual": "AI quality", "wffault": "Workflow broken-file check", "explore": "Explorer agent", "pagecheck": "Page quality", "sitecheck": "Site health", "controls": "Buttons and links", "authcheck": "Login security", "signupcheck": "Sign-up", "loadcheck": "Load", "rolecheck": "Role comparison", "crossbrowser": "Cross-browser", "visual": "Visual comparison", **S.secext.LABELS, "flow": "Screen / flow", "agent": "Agent", "workflow": "Staged workflow", **studio_ext.LABELS}[item["type"]]
    lines = []
    if item.get("area"):
        lines.append(f"Area: {item['area']}")
    if item.get("promise"):
        lines.append(f"Checks: {item['promise']}")
    if item["type"] == "flow":
        lines.append("What I will do: " + " → ".join(S.steps_text(item["steps"][:7])) + (" …" if len(item["steps"]) > 7 else ""))
    if item["type"] == "api":
        lines.append(f"{item.get('n', 0)} read-only checks: login needed, open to visitors, JSON, shape, speed, leaks")
    if item["type"] == "apidoc":
        lines.append(f"{len(item.get('eps', []))} API calls that the technical document names: does each exist, need a login, answer JSON, answer fast (read-only)")
    if item["type"] == "apiwrite" and item.get("own_cases"):
        lines.append(f"{item.get('n', 0)} data-call tests Atlas thought of for this product" + (". Test records are marked ATLAS-TEST" if item.get("writes") else " (read-only)"))
    elif item["type"] == "apiwrite":
        lines.append(f"{item.get('n', 0)} requests that save data: a correct one, missing field, wrong type, empty, very long, script text, no login. Test records are marked ATLAS-TEST")
    S.say(cid, f"{i}/{n}  {item['title']}", "now", label=kind, lines=lines)


def _save_run(cid, run):
    """The run's file is written when the run starts and after every result, so a run that is cut off (server restart, crash) still shows what it did."""
    try:
        store.save_run(S.API.cdir(cid), run)
    except Exception as exc:                                               # noqa: BLE001  a run must go on even if one save fails; the next save writes it again
        S.log_problem(cid, "saving the run", exc)


def recover_runs():
    """At start-up: a run file still saying 'running' belongs to a run the server lost. Mark it 'interrupted' (its partial results stay),
    and tell that project's chat it can go on from where it stopped."""
    lost = set()
    for d in S.DATA.iterdir() if S.DATA.exists() else []:
        if not d.is_dir() or d.name.startswith("_") or not any((d / x).exists() for x in ("atlas.db", "studio_runs", "studio.json")):
            continue
        try:
            for r in store.runs_where_state(d, ("running", "paused", "paused_by_user")):
                r["state"], r["ended"] = "interrupted", int(r.get("updated") or time.time())
                store.save_run(d, r)
                lost.add(d.name)
        except Exception as exc:                                              # noqa: BLE001  one broken project must not stop the server from starting
            S.log_problem(d.name, "checking for cut-off runs", exc)
    for d in S.DATA.iterdir() if S.DATA.exists() else []:
        try:
            if d.is_dir() and not d.name.startswith("_") and (d / "atlas.db").exists() and S.API and S.API.conn(d.name):
                ck = S.build_checkpoint(d.name)
                if ck and not any(m.get("title") == "The build was cut off" and m.get("ts", 0) >= ck["at"] for m in S.state(d.name)["msgs"][-5:]):
                    S.say(d.name, "The server was restarted while your test suite was being built. " + ("The site was already explored and the AI had read the documents."
                        if ck["stage"] == "brief" else "The site was already explored.") + " I can go on from there, without exploring (or paying for the AI) again.",
                        "card", title="The build was cut off", buttons=[S.btn("Go on with the build", "build_resume", "pri"), S.btn("Start the build over", "build_fresh")])
        except Exception as exc:                                              # noqa: BLE001
            S.log_problem(d.name, "checking for a cut-off build", exc)
    for cid in lost:
        try:
            if S.API and S.API.conn(cid) and S.stopped_run(cid):
                run, left = S.stopped_run(cid)
                S.say(cid, f"The server was restarted while “{run.get('name') or 'a run'}” was going. {len(run.get('results') or [])} test(s) had finished; {len(left)} had not started yet. Nothing is lost.",
                    "card", title="The run was cut off", buttons=[S.btn(f"Continue: run the {len(left)} test(s) that are left", "resume_run", "pri"), S.btn("Run the whole suite again", "run")])
                S.save(cid)
        except Exception as exc:                                                     # noqa: BLE001  (a broken project must not stop the server from starting)
            S.log_problem(cid, "offering to continue a cut-off run", exc)
            pass


def stopped_run(cid):
    """(the latest run, ids of its tests that never ran) when the latest run was cut off or stopped part-way; None otherwise."""
    runs = S._runs_old_to_new(cid)
    if not runs:
        return None
    r = runs[-1]
    if r.get("state") not in ("interrupted", "stopped"):
        return None
    have = {i["id"] for i in S.state(cid)["suite"]}
    planned = r.get("ids") or ([i["id"] for i in S.state(cid)["suite"]] if r.get("scope") == "all" else [])
    done = {x.get("item") for x in r.get("results") or [] if x.get("status") not in ("waiting",)}
    left = [i for i in planned if i in have and i not in done]
    return (r, left) if left else None


def resume_run(cid):
    got = S.stopped_run(cid)
    if not got:
        return S.say(cid, "There is no cut-off run to continue. The last run finished (or there was none).", "text", buttons=[S.btn("Start testing everything", "run", "pri")])
    run, left = got
    done = len(run.get("results") or [])
    S._start(cid, "studio", lambda p: S.run_suite(cid, p, only=left, kind="resume", note=f"Continues {run.get('name') or 'the stopped run'}: {done} test(s) had finished before it was cut off"),
           f"Continue the stopped run ({len(left)} test(s) left)")


def run_suite(cid, progress, only=None, kind=None, note=""):
    """A yes given for “this time” on a live site lasts for this run only (and for the run that continues it)."""
    S.drop_this_time(cid)                                                     # left over from a run that never ended
    held = {}
    try:
        return _run_suite(cid, progress, only, kind, note, held)
    except BaseException as exc:
        held["error"] = exc
        raise
    finally:
        _close_run(cid, held)
        S.drop_this_time(cid)


def _close_run(cid, held):
    """However a run ends (finished, an error, Stop from anywhere), nothing of it stays behind: no run left “running”, no Stop flags that the next job would trip over,
    no helper browsers that go on testing."""
    ctl, run, helpers, exc = (held.get(k) for k in ("ctl", "run", "helpers", "error"))
    if run is None or cid in S.GONE:
        return
    try:
        if ctl is not None:
            if exc is not None:
                ctl["stop"] = True                                             # the helpers read this: they must be told before the flags are gone
                if helpers:
                    helpers.stop()
            if S.CTL.get(cid) is ctl:
                S.CTL.pop(cid, None)
        if run.get("state") in ("running", "paused", "paused_by_user"):
            run["state"], run["ended"] = "stopped", int(time.time())
            if exc is not None and not isinstance(exc, core.JobStopped):
                run["error"] = S.redact(str(exc).split("\n")[0], 160)
            S._save_run(cid, run)
            S.save(cid)
    except Exception as problem:                                               # noqa: BLE001  never hide why the run ended
        S.log_problem(cid, "closing the run", problem)


def _run_suite(cid, progress, only, kind, note, held):
    from playwright.sync_api import sync_playwright
    progress("Starting the run")                                              # Stop pressed just before (while tests were being written) ends it here
    c = S.API.conn(cid)
    email, pw = S.login_or_ask(cid, c)
    s = S.state(cid)
    S.prune_generated(cid)                                                    # automatic checks that can never apply are removed before they waste a run (no AI)
    items = [i for i in s["suite"] if only is None or i["id"] in set(only)]            # an empty list means "nothing", never "everything"
    if not items:
        S.say(cid, "I found nothing in the suite that matches. Tell me another name, or start everything.", "text", buttons=[S.btn("Start testing everything", "run", "pri")])
        return {}
    d = S.load_json(S.API.cdir(cid) / "discovery.json", None)
    rid = uuid.uuid4().hex[:8]
    s.pop("input_mode", None)                                              # every run asks again who provides the inputs
    before = S._runs_old_to_new(cid)
    kind = kind if kind in S.RUN_KINDS else ("partial" if only else "scheduled" if S.unattended(cid) else "rerun" if any(r.get("scope") == "all" for r in before) else "full")
    no = max([r.get("no", 0) for r in before] + [len(before)]) + 1
    run = {"id": rid, "no": no, "kind": kind, "name": f"Run {no} · {S.RUN_KINDS[kind]}", "note": note, "unattended": S.unattended(cid), "state": "running", "idx": 0, "total": len(items),
           "started": int(time.time()), "results": [], "scope": "some" if only else "all", "suite_size": len(s["suite"]), "ids": [i["id"] for i in items],
           "env": (next((e["name"] for e in S.envs_of(c) if e["url"] == c["url"]), "Main")), "url": c["url"]}
    s["run"] = held["run"] = run
    if kind == "resume" and before and before[-1].get("write_once") and before[-1].get("url") == c["url"] and s.get("allow_write") is None:
        s["allow_write"], s["write_once"], run["write_once"] = True, rid, True      # the same run goes on
    S._save_run(cid, run)
    S.CMDS[cid] = queue.Queue()
    ctl = held["ctl"] = S.CTL[cid] = {"pause": False, "stop": False, "skip": set(), "go": threading.Event(), "ids": [i["id"] for i in items]}
    S.save(cid)
    S.audit(cid, "run_started", f"{len(items)} items, scope {'some' if only else 'all'}", "tester")
    S.say(cid, f"Testing {len(items)} item{'s' if len(items) != 1 else ''}, one by one. "
        + ("I stop at each problem so that you can decide." if S.state(cid).get("pause_on_bug") else
           "I note every problem and carry on, so you do not have to watch. Say “stop at each problem” if you want to decide as we go."), "text")
    if any(i.get("writes") or S.changes_records(cid, i) for i in items):
        S._ok_write(cid)
    S.ask_permissions(cid, items)
    ctx = {"c": c, "d": d, "email": email, "pw": pw, "hooks": S._hooks(cid), "run": rid}
    stopped, agents_ok, idx = False, None, 0
    with sync_playwright() as pw_:
        ctx["pw_"] = pw_
        br = pw_.chromium.launch(headless=True)
        page = readguard.new_context(br, s.get("allow_write"), viewport={"width": 1366, "height": 800}).new_page()
        signed = False
        for w in (0,) + S.RETRY_WAITS:
            if w:
                S.say(cid, f"The login page did not answer. Trying again in {w} seconds.", "text")
                S._nap(cid, w)
            try:
                signed = discover.ui_login(page, c["url"], email, pw)
            except Exception as exc:                                  # noqa: BLE001
                if not S.TRANSIENT.search(str(exc)):
                    br.close()
                    raise
                signed = False
                last_err = str(exc).split("\n")[0]
            if signed:
                break
        if not signed:
            br.close()
            raise RuntimeError(("the site did not open" if email == S.NO_LOGIN else "could not sign in through the login form") + (f" ({S.redact(last_err, 120)})" if "last_err" in dir() else ""))
        ctx["page"] = page
        if not s.get("allow_write"):
            readguard.guard_of(page.context).learn = False                    # the sign-in is known; from here only opened pages teach the guard
        studio_ext.remember_signed_in(ctx)
        ctx["br"] = br
        helpers, n_help = None, S.parallel_workers(cid)
        ahead = S._helper_items(cid, items, ctl) if n_help else []
        if len(ahead) >= 2:
            try:
                helpers = held["helpers"] = S.Helpers(cid, ctx, ahead, min(n_help, len(ahead))).start()
                helpers.show = progress if hasattr(progress, "shot") else None
                S.say(cid, f"{min(n_help, len(ahead))} extra browsers run {len(ahead)} read-only tests ahead of me, so this run is faster. Results still come here one by one, in order.", "text")
            except Exception as exc:                                              # noqa: BLE001  no helpers: everything runs in the main browser
                S.log_problem(cid, "starting the helper browsers", exc)
                helpers = None
        try:
            while idx < len(items) and not stopped:
                item = items[idx]
                run["idx"] = idx
                if ctl["stop"]:
                    stopped = True
                    break
                if time.time() - run["started"] > S.MAX_RUN_MINUTES * 60:
                    S.say(cid, f"I stopped because this run reached the time limit of {S.MAX_RUN_MINUTES} minutes. The results so far are saved. Start again to test the rest.", "text")
                    S.audit(cid, "run_time_limit", f"{S.MAX_RUN_MINUTES} minutes")
                    stopped = True
                    break
                if ctl["pause"]:
                    run["state"] = "paused_by_user"
                    S.save(cid)
                    S.say(cid, f"Paused before “{item['title']}”. Nothing is running now. Press Resume when you are ready, or tell me to skip it.", "text",
                        buttons=[S.btn("Resume", "resume", "pri"), S.btn("Skip the next test", "skip_next"), S.btn("Stop the run", "stop", "bad")])
                    while ctl["pause"] and not ctl["stop"]:
                        ctl["go"].wait(3)
                        ctl["go"].clear()
                    run["state"] = "running"
                    if ctl["stop"]:
                        stopped = True
                        break
                    S.say(cid, "Resumed.", "text")
                ctx["hooks"]["allow_write"] = bool(s.get("allow_write"))
                ctx["hooks"]["allow_signout"] = bool(s.get("allow_signout"))          # a yes taken back in Settings holds from the next test on
                if s.get("allow_write"):
                    readguard.may_write(ctx["page"])                              # a yes given during the run holds for this browser too
                if hasattr(progress, "job"):
                    progress.job["item"] = item["title"]                         # the live picture is labelled with the test it was taken in
                progress(f"{idx + 1}/{len(items)} · {item['title']}")
                S.op_detail(cid, f"Test {idx + 1} of {len(items)}: {item['title']}")
                if hasattr(progress, "emit"):
                    progress.emit({"kind": "item", "n": idx + 1, "of": len(items), "title": item["title"]})
                S._announce(cid, item, idx + 1, len(items))
                skip_reason = None
                if item["id"] in ctl["skip"] and not ctl.get("skip_if_fails"):
                    skip_reason = "you asked me to skip it"
                elif item["type"] == "flow" and manual_mod.load(S.API.cdir(cid))["settings"].get("require_approval") and (manual_mod.load(S.API.cdir(cid))["cases"].get(item.get("tc") or item["id"], {}).get("approval") != "approved"):
                    skip_reason = "this test case is not approved yet (the project runs approved cases only)"
                elif item.get("writes") and not s.get("allow_write"):
                    skip_reason = "it creates test data and you chose read-only"
                elif not s.get("allow_write") and S.changes_records(cid, item):
                    skip_reason = "it uploads files or continues records on the site, and this project is read-only"
                elif item.get("form_typing") and not s.get("allow_write"):
                    skip_reason = "it types awkward values into a form (some forms save by themselves when you leave a field) and you chose read-only"
                elif item["type"] in ("agent", "workflow", "wffault", "golden", "aisec", "aiqual"):
                    if agents_ok is None:
                        agents_ok = S._ok_agents(cid)
                    if not agents_ok:
                        skip_reason = "agent tests were not approved"
                if skip_reason:
                    run["results"].append({"item": item["id"], "title": item["title"], "type": item["type"], "status": "skipped", "summary": skip_reason})
                    S._save_run(cid, run)
                    S.say(cid, f"Skipped: {skip_reason}.", "result", status="skipped")
                    idx += 1
                    continue
                pre = helpers.take(item["id"]) if helpers else None
                res = pre if pre is not None else studio_ext.confirm(cid, item, ctx, progress, S._run_item(cid, item, ctx, progress))
                S.save_proof(cid, rid, item, res)
                ctx["blocked_row"] = ctx.get("blocked_row", 0) + 1 if res["status"] == "blocked" else 0
                if item["type"] == "flow" and res["status"] == "passed" and res.get("end_url"):
                    S._remember_end_page(cid, item, res["end_url"], c["url"])
                if item["type"] == "flow" and res.get("healed"):
                    S._offer_heal(cid, item, res["healed"])
                if item["type"] == "flow" and res["status"] == "failed" and (res.get("diagnosis") or {}).get("verdict") == "test_problem" and not res.get("api_errors"):
                    res["status"] = "test_problem"                        # the test is wrong, not the product: note it and keep going
                    res["summary"] = "test problem (not a product bug): " + (res["diagnosis"].get("plain") or "")[:200]
                elif item["type"] == "flow" and res["status"] == "failed" and (res.get("diagnosis") or {}).get("verdict") in ("data_missing", "unclear") and not res.get("api_errors"):
                    res["status"] = "needs_review"                        # not certain, so not a bug: a person looks at it
                    res["summary"] = f"needs a look, not reported as a bug ({S.VERDICT[res['diagnosis']['verdict']].lower()}): " + (res["diagnosis"].get("plain") or "")[:400]
                keep = {k: v for k, v in res.items() if k in ("status", "summary", "case_status", "batch", "steps", "api_errors", "diagnosis", "error", "retries", "flaky", "proof", "healed", "skipped_why", "film", "visual", "validation", "review", "seen", "checked")}
                run["results"] = [r for r in run["results"] if r["item"] != item["id"]] + [{"item": item["id"], "title": item["title"], "type": item["type"], **keep}]
                try:
                    S.record_created(cid, item, res, rid)
                except Exception as exc:                                         # noqa: BLE001
                    S.log_problem(cid, "remembering the test data this test created", exc)
                    pass
                if item["type"] in ("pagecheck", "sitecheck", "controls", "crossbrowser", "visual", "authcheck", "signupcheck", "loadcheck", *S.secext.TYPES) and res.get("cards") and res["status"] != "failed":
                    try:
                        got = S.record_api_bugs(cid, item, res["cards"], rid, c["url"])
                        res["summary"] += "".join([""]) + f" Bugs: {', '.join(sorted({b['id'] for b, _ in got}))[:120]}."
                        run["results"][-1]["summary"] = res["summary"]
                    except Exception as exc:                              # noqa: BLE001  the run goes on, but nobody may think there were no bugs
                        S.log_problem(cid, f"saving the bugs found by {item['id']}", exc)
                        res["summary"] += f" ATTENTION: {len(res['cards'])} finding(s) could not be saved as bugs ({S.redact(str(exc), 100)}); see Settings > Problems Atlas hit."
                        run["results"][-1]["summary"] = res["summary"]
                        run["results"][-1].pop("checked", None)          # findings that are in no bug must not count as checked and clean
                if item["type"] == "visual" and ctx.pop("visual_diff", False):
                    S.say(cid, "Some pages look different from their saved pictures (red marks show where; see the run report). If the change was planned, accept it as the new normal.", "card", title="Visual changes",
                        lines=[f"{r['path']}: {r['diff']}% different" for r in res.get("visual", []) if r["state"] == "different"][:8], buttons=[S.btn("Accept the new look", "visual_accept", "pri")])
                if res["status"] == "failed" and item["id"] in ctl["skip"]:
                    S.say(cid, f"This one failed, but you asked me to skip it, so I noted it and moved on: {res['summary'][:160]}", "result", status="failed")
                    run["state"] = "running"
                    S.save(cid)
                    S._save_run(cid, run)
                    idx += 1
                    continue
                if res["status"] == "failed":
                    hold = bool(s.get("pause_on_bug")) and not S.unattended(cid)    # waiting at a bug is only what the tester asked for: a run must not sit unnoticed
                    run["state"] = "paused" if hold else "running"
                    S.save(cid)
                    S._save_run(cid, run)                                 # Atlas may wait hours for an answer: a restart must not lose what is already known
                    saved = []
                    try:
                        if item["type"] == "flow":
                            b = S.record_flow_bug(cid, item, res, rid)
                            saved = [b] if b else []
                        elif res.get("cards"):
                            if item["type"] in ("agent", "workflow", "wffault"):                # judged by general rules and seen once: a person confirms them
                                for x in res["cards"]:
                                    x["confidence"] = "unverified"
                            saved = [x for x in S.record_api_bugs(cid, item, res["cards"], rid, c["url"])]
                    except Exception as exc:                                  # noqa: BLE001
                        S.log_problem(cid, f"saving the bug found by {item['id']}", exc)
                        S.say(cid, f"I could not save this problem as a bug ({S.redact(str(exc), 120)}). It is still in the run report.", "text")
                        saved = []
                    res["bugs"] = [(b["id"], new) for b, new in saved]
                    extra = [S.btn("Open the full report", "open_report", batch=res["batch"])] if res.get("batch") else []
                    later = None if hold else [S.btn("Run this again", "run_items", ids=[item["id"]])] + extra     # nothing waits on this card
                    if item["type"] == "flow":
                        S._flow_issue(cid, item, res, later)
                    else:
                        S._issue(cid, item, f"Problem in: {item['title']}", (S._card_lines(res) or [res.get("error") or res["summary"]]) + S._bug_lines(res),
                               later or [S.btn("Continue", "continue", "pri"), S.btn("Run this again", "retry"), S.btn("Skip it", "skip")] + extra + [S.btn("Stop the run", "stop", "bad")])
                    if not hold:
                        idx += 1
                        if ctx["blocked_row"] >= S.BLOCKED_STOP:
                            S.say(cid, f"The last {S.BLOCKED_STOP} tests could not reach the site, so I stopped instead of reporting false problems. Check that the site is up, then start again.", "text")
                            S.audit(cid, "run_stopped_site_down", f"{S.BLOCKED_STOP} blocked in a row")
                            stopped = True
                        continue
                    while True:
                        k = S._wait(cid).get("cmd")
                        if k in ("continue", "skip"):
                            run["state"] = "running"
                            idx += 1
                            break
                        if k == "retry":
                            run["state"] = "running"
                            break
                        if k == "repair":
                            run["state"] = "running"
                            S.op_detail(cid, f"Rewriting “{item['title']}”")
                            if S.repair_item(cid, item, res):
                                break                                        # run the rewritten test again
                            run["state"] = "paused"
                            S.say(cid, "What now?", "text", buttons=[S.btn("Continue", "continue", "pri"), S.btn("Skip it", "skip"), S.btn("Stop the run", "stop", "bad")])
                        if k == "stop":
                            stopped = True
                            break
                    continue
                shown = next((checked.judged(r)["status"] for r in run["results"] if r["item"] == item["id"]), res["status"])
                S.say(cid, ("Nothing shows what this check looked at. " if shown == "unproven" else "") + res["summary"], "result", status=shown)
                run["state"] = "running"
                S.save(cid)
                S._save_run(cid, run)
                idx += 1
                if ctx["blocked_row"] >= S.BLOCKED_STOP:
                    S.say(cid, f"The last {S.BLOCKED_STOP} tests could not reach the site, so I stopped instead of reporting false problems. Check that the site is up, then start again.", "text", buttons=[S.btn("Start testing everything", "run", "pri")])
                    S.audit(cid, "run_stopped_site_down", f"{S.BLOCKED_STOP} blocked in a row")
                    stopped = True
        except core.JobStopped:                                   # Stop while a test was working: that test is dropped, what is finished stays
            stopped = True
            ctl["stop"] = True                                    # the helper browsers read this and stop too
        if helpers:
            helpers.stop()
        br.close()
    S.CTL.pop(cid, None)
    fixed = S._mark_fixed(cid, run)
    read = checked.judged_run(run)["results"]                  # a whole-site check with nothing to show for its "passed" is not counted as passed
    ok = sum(1 for r in read if r["status"] == "passed")
    hollow = sum(1 for r in read if r["status"] == "unproven")
    bad = sum(1 for r in run["results"] if r["status"] == "failed")
    waiting = sum(1 for r in run["results"] if r["status"] == "waiting")
    look = sum(1 for r in run["results"] if r["status"] in ("needs_review", "unstable"))
    run["state"], run["ended"] = ("stopped" if stopped else "done"), int(time.time())
    S.audit(cid, "run_" + run["state"], f"{ok} passed, {bad} problems")
    store.save_run(S.API.cdir(cid), run)
    ai = f"AI use in this session: {brain.USAGE['calls']} calls" if brain.USAGE["calls"] else "No AI calls used."
    tp = [r for r in run["results"] if r["status"] == "test_problem"]
    sk = [r for r in run["results"] if r["status"] == "skipped"]
    perm = [r for r in sk if "allow" in (r.get("summary") or "").lower() and "skipped" in (r.get("summary") or "").lower()]
    sk = [r for r in sk if r not in perm]
    head = f"{ok} passed, {bad} had problems" + (f", {waiting} waiting for your decision (not finished)" if waiting else "") + (f", {look} need a look (not reported as bugs)" if look else "")
    head += "".join(f", {m} {words}" for st, words in (("blocked", "could not reach the site"), ("unverified", "could not be proven")) if (m := sum(1 for r in run["results"] if r["status"] == st)))
    if hollow:
        head += f", {hollow} not proven (nothing shows what was checked)"
    lines = [head]
    if tp:
        lines.append(f"{len(tp)} test problem{'s' if len(tp) != 1 else ''}: the test itself was wrong, not the site (for example it looked on the wrong page). Not reported as bugs: "
                     + ", ".join(r["item"] for r in tp[:8]) + ("…" if len(tp) > 8 else ""))
    if sk:
        lines.append(f"{len(sk)} skipped: " + "; ".join(f"{r['item']}: {(r.get('summary') or '')[:70]}" for r in sk[:3]) + ("…" if len(sk) > 3 else ""))
    if perm:
        lines.append(f"{len(perm)} waiting for your permission: " + ", ".join(r["item"] for r in perm) + " (press the “Yes, allow them” button above, then run it)")
    lines.append(ai)
    redo = [r["item"] for r in tp + sk]
    if redo:
        s0 = S.state(cid)
        s0["redo_ids"] = redo
    buttons = ([S.btn(f"Fix and re-run the {len(redo)} that did not run cleanly", "redo_unclean", "pri")] if redo else []) + [S.btn("Test everything again", "run"), S.btn("Is anything new on the site?", "check_changes")]
    S.say(cid, "Stopped." if stopped else "Finished.", "card", title="Result", lines=lines, buttons=buttons)
    unfound = (run.get("unfound") or [])[:8]
    if unfound:                                                              # asked once, after the run, never in the middle of it
        S.say(cid, f"{len(unfound)} button{'s' if len(unfound) != 1 else ''} or field{'s' if len(unfound) != 1 else ''} could not be found during the run. If the site calls one of them something else, "
                   "type its real name (only the words you see on it). Leave a box empty when the thing is really missing, or when the test was wrong about it.", "form", name="teach_names",
              fields=[{"name": f"n{i}", "label": f"“{u['label']}” (test {u['item']})" if u.get("item") else f"“{u['label']}”", "placeholder": "Real name on the page (optional)"} for i, u in enumerate(unfound)],
              submit="Use these names", unfound=unfound)
    S.save(cid)
    return {"ok": ok, "failed": bad, "run": rid}
