"""How a staged workflow is tested: a fresh test record of its own, finding the workflow pages, the approval policy, and the run stage by stage.

Moved out of checks.py. Shared state, constants and helpers are reached through S (the studio module),
so tests that replace studio.<name> still reach this code."""
import queue
import re
import shutil
import time
import aieval
import agentrun
import agents
import explain
import discover
import flowrun

import flowtrace
import studio as S


def _remember_end_page(cid, item, url, base):
    """Where a passed scenario ended (for example the page of the record it just created): a good place to run the staged workflow."""
    from urllib.parse import urlparse
    u = urlparse(url)
    if u.netloc and u.netloc != urlparse(base).netloc:
        return
    path = u.path + (f"?{u.query}" if u.query else "")
    if len(path.strip("/").split("/")) < 2 or path.rstrip("/") in ("/login", "/portfolio", "/dashboard"):
        return                                                    # a list or home page, not the page of one record
    s = S.state(cid)
    s.setdefault("flow_urls", {})[item["id"]] = {"path": path, "writes": bool(item.get("writes")), "at": int(time.time())}
    if len(s["flow_urls"]) > 20:
        for k in sorted(s["flow_urls"], key=lambda k: s["flow_urls"][k]["at"])[:-20]:
            s["flow_urls"].pop(k)
    S.save(cid)


def unique_names(steps, tag=None):
    """A test record gets a name nobody used before (the site warns about duplicates and changes its button). Text typed for a name/title/reference, and the check that looks for it, get the same suffix."""
    tag = tag or time.strftime("%m%d-%H%M")
    old = {str(x.get("value")) for x in steps if x.get("do") == "fill" and "ATLAS-TEST" in str(x.get("value") or "") and re.search(r"name|title|reference|ref\b", str(x.get("target") or ""), re.I)
           and not re.search(r"client|project|company|vendor", str(x.get("target") or ""), re.I)}
    out = []
    for x in steps:
        v = str(x.get("value") or "")
        if v in old and x.get("do") in ("fill", "expect_text"):
            x = {**x, "value": f"{v} {tag}"}
        out.append(x)
    return out


def record_noun(entry):
    """What the workflow's page is about, from the site's own words: 'Tenders › detail' -> 'tender', 'Orders' -> 'order'. Falls back to 'record'."""
    w = re.sub(r"[^a-z ]", " ", str((entry or {}).get("tab", "")).lower()).split()
    w = [x for x in w if x not in ("detail", "details", "page", "view", "home", "all")]
    n = w[0] if w else "record"
    return n[:-1] if n.endswith("s") and len(n) > 3 and not n.endswith("ss") else n


def create_test_record(cid, ctx, progress=None):
    """Make a test record the way the tester would: run the scenario that creates one (it already knows how to fill the form, choose or type a new client, tick a system...)
    and take the page it ends on. Needs the tester's yes to create test records. Returns the page path, or ''."""
    from playwright.sync_api import sync_playwright
    from urllib.parse import urlparse
    noun = S.record_noun(ctx.get("entry"))
    made = [i for i in S.state(cid)["suite"] if i["type"] == "flow" and i.get("steps") and re.search(r"creat|new|add", i["title"] + " " + i.get("promise", ""), re.I)]
    cand = [i for i in made if re.search(noun, i["title"] + " " + i.get("promise", ""), re.I)]
    if not cand and noun == "record":
        cand = made                                  # the page's subject is unknown: any scenario that creates something
    if not cand:
        return ""
    cand.sort(key=lambda i: (not i.get("writes"), len(i["steps"])))
    if not S._ok_write(cid):
        S.say(cid, "Creating a test record needs your permission to create test records, and you chose read-only.", "text")
        return ""
    item, base = cand[0], ctx["c"]["url"].rstrip("/")
    S.say(cid, f"No unused page that shows the workflow was found, so I create a test record (a new {noun}) the way you would: I run “{item['title']}”. The records are named ATLAS-TEST and are listed in Test data.", "text")
    S.op_detail(cid, f"Creating a test {noun}: running “{item['title']}” (it fills the form the way you would, and ends on the page of the new {noun})")
    with sync_playwright() as pw_:
        br = pw_.chromium.launch(headless=True)
        try:
            page = br.new_context(viewport={"width": 1366, "height": 800}).new_page()
            signed = False
            for w in (0,) + S.RETRY_WAITS + (15,):                       # the site's login page can be slow for a moment: try again before giving up
                if w:
                    S.say(cid, f"The login page did not answer. Trying again in {w} seconds.", "text")
                    S._nap(cid, w)
                try:
                    signed = discover.ui_login(page, base, ctx["email"], ctx["pw"])
                except Exception as exc:                               # noqa: BLE001
                    if not S.TRANSIENT.search(str(exc)):
                        raise
                if signed:
                    break
            if not signed:
                S.say(cid, "I could not sign in to create a test record (the login page did not answer or did not accept the login), so I could not make one.", "text")
                S.op_detail(cid, "The test record could not be created: asking you for a test page")
                return ""
            hooks = S._hooks(cid)
            r = flowrun.run_flow(page, base, S.unique_names(S.td_vars(item["steps"], S.td_values(cid))), progress, getattr(progress, "shot", None), hooks)
            if not r["ok"]:
                bad = next((x for x in r["steps"] if x["status"] == "failed"), None)
                S.say(cid, "The scenario that creates a record did not finish, so I could not make a test record" + (f": step {bad['n']} ({bad['do']} {bad.get('target') or bad.get('value') or ''}) failed: {bad['detail'][:160]}" if bad else "."), "text")
                S.op_detail(cid, f"The test {noun} could not be created: asking you for a test page")
                return ""
            u = urlparse(page.url)
            path = u.path + (f"?{u.query}" if u.query else "")
            if discover.stepper_info(page, strict=False) is None:
                page.wait_for_timeout(3000)
            if discover.stepper_info(page, strict=False) is None:
                S.say(cid, f"The record was created, but its page ({path}) does not show the workflow strip.", "text")
                return ""
            S.td_created(cid, "record", path, f"created by the scenario “{item['title']}” for the workflow test", item["id"], S.state(cid)["run"].get("id", ""))
            return path
        except Exception as exc:                                       # noqa: BLE001
            S.say(cid, f"Making a test record stopped with an error: {S.redact(str(exc).splitlines()[0], 160)}", "text")
            return ""
        finally:
            br.close()


def find_workflow_pages(cid, ctx, entry, verify=None, limit=24, progress=None):
    """Look at the REAL site for pages that show the staged workflow (a row of numbered stages). Read-only: pages are only opened.
    verify=path (or a list of paths) checks just those pages. Returns [{path, label, stages}] (the page Atlas saw while exploring comes first)."""
    if isinstance(verify, str):
        verify = [verify]
    from playwright.sync_api import sync_playwright
    base = ctx["c"]["url"].rstrip("/")
    d = ctx["d"]
    first_seg = (entry.get("path") or "/").strip("/").split("/")[0]
    out, seen = [], set()
    with sync_playwright() as pw_:
        br = pw_.chromium.launch(headless=True)
        try:
            page = br.new_context(viewport={"width": 1366, "height": 800}).new_page()
            if not discover.ui_login(page, base, ctx["email"], ctx["pw"]):
                return []
            queue = list(verify) if verify else [entry.get("path")] + [sc["path"] for sc in d.get("screens", []) if sc.get("path")][:10]
            queue = [q for q in queue if q]
            while queue and len(seen) < (len(verify) if verify else limit):
                path = queue.pop(0)
                if path in seen:
                    continue
                seen.add(path)
                if progress:
                    progress(f"looking for the workflow page: {path}")
                if cid and S.API is not None:
                    S.op_detail(cid, f"Looking for a page that shows the workflow: {len(seen)} of up to {limit} pages checked (now {path})")
                try:
                    page.goto(base + path, wait_until="load", timeout=25000)
                    page.wait_for_timeout(900)
                    if hasattr(progress, "shot"):
                        progress.shot(page.screenshot(type="jpeg", quality=55), f"looking for the workflow strip: {path}")
                except Exception:                                      # noqa: BLE001
                    continue
                st = discover.stepper_info(page, strict=False)
                if st is None:
                    page.wait_for_timeout(2500)                          # a page that has just been opened may still be drawing its strip
                    st = discover.stepper_info(page, strict=False)
                if st and len(st) >= 4:
                    try:
                        label = page.evaluate("() => (document.querySelector('h1,h2') || {}).innerText || document.title")
                    except Exception:                                  # noqa: BLE001
                        label = ""
                    out.append({"path": path, "label": (label or path).strip()[:60], "stages": len(st), "fresh": not (st[0].get("done") or any(x.get("done") for x in st[1:2])),
                                "done": sum(1 for x in st if x.get("done")), "waiting": any(re.search(r"approv|needs|waiting for|review", x.get("state") or "", re.I) and not x.get("done") for x in st),
                                "states": [(x["name"], x.get("state") or "") for x in st]})
                if verify:
                    continue
                try:
                    links = page.evaluate(S.WF_LINKS_JS)
                except Exception:                                      # noqa: BLE001
                    links = []
                nxt = [l["h"].split("#")[0] for l in links if l["h"].split("#")[0] not in seen and l["h"].split("#")[0] not in queue]
                nxt.sort(key=lambda h: (0 if h.strip("/").split("/")[0] == first_seg else 1))
                queue += nxt[:12]
        finally:
            br.close()
    return out


def approval_policy(cid):
    """Auto-approve is OFF unless the tester turned it on, and it only ever works on a site marked as a TEST site. `active` is the only thing the runner trusts."""
    c = S.API.conn(cid) or {}
    marked = S._host(c.get("url", "")) in (c.get("safe_hosts") or [])
    return {"on": bool(c.get("auto_approve")), "test_site": marked, "active": bool(c.get("auto_approve")) and marked}


TEXT_FORMATS = ("csv", "txt", "md", "json", "tsv")


def broken_file(fmt, label, folder):
    """A file with the right name but no usable content: empty for a text format, junk text for any other (a picture, a drawing, a spreadsheet, a PDF).
    Returns (file name, what it is in plain words)."""
    ext = agents.sample_ext(fmt) if fmt else "bin"
    out = f"ATLAS-TEST-broken-{re.sub(r'[^A-Za-z0-9]+', '_', label)[:24].strip('_') or 'file'}.{ext}"
    folder.mkdir(parents=True, exist_ok=True)
    if ext in TEXT_FORMATS:
        (folder / out).write_bytes(b"")
        return out, f"an empty .{ext} file"
    (folder / out).write_bytes(f"ATLAS-TEST broken file. This is not a real .{ext} file: Atlas checks that the product refuses it.\n".encode())
    return out, f"a .{ext} file that holds only a line of text (not a real .{ext})"


CAUGHT = ("agent_input_rejected", "agent_stage_failed", "agent_mismatch")


def judge_fault(bt, asked):
    """(status, summary) of a run that was given broken files. Caught at the first stage = passed; a later stage started or a person was asked to approve = failed."""
    runs = bt.get("runs", [])
    first = runs[0] if runs else {}
    why = [f.get("detail") or f.get("title", "") for f in first.get("findings", []) if f.get("symptom") in CAUGHT]
    notes = " ".join(bt.get("notes", []))
    if asked:
        why.append(f"the page warned before going on: “{asked[0][:160]}”")
    if why:
        return "passed", "the broken file was caught at the first stage: " + "; ".join(str(w) for w in why)[:300]
    if len(runs) >= 2 or "human gate" in notes.lower():
        return "failed", (f"the workflow took the broken file and went on to “{runs[1].get('label', 'the next stage')}”" if len(runs) >= 2
                          else "the workflow took the broken file and went on until it asked a person to approve") + ": nothing said the file could not be read"
    return "needs_review", "the first stage neither refused the broken file nor went on (" + (notes[:200] or "no message on the page") + "). A person should look at the page."


def _exec_workflow_fault(cid, item, ctx, progress):
    """Give the first stage broken files on a NEW test record of Atlas's own and check the product catches them instead of passing them on.
    Never uses the tester's record or the one the normal workflow test uses; never approves anything."""
    e, d = S._entry(cid, item["entry"])
    if not e:
        return {"status": "skipped", "summary": "the workflow page is gone - explore again"}
    plan_inputs = agents.plan(e)["inputs"]
    slots = [i for i in plan_inputs if i["kind"] == "file"]
    if not slots:
        return {"status": "skipped", "summary": "the first stage of this workflow takes no file, so there is no broken file to give it"}
    noun = S.record_noun(e)
    S.op_detail(cid, f"Creating a new test {noun} for the broken-file check (the normal workflow test keeps its own)")
    target = S.create_test_record(cid, ctx, progress)
    if not target:
        return {"status": "blocked", "summary": f"could not be tested: Atlas could not make a new test {noun} (the reason is in the chat)"}
    S.audit(cid, "workflow_fault_target", target, "atlas")
    up = S.API.cdir(cid) / "uploads"
    given, said = {"target": {"value": target}}, []
    for sl in slots:
        name, what = broken_file(sl.get("format") or "", sl["label"], up)
        given[sl["name"]] = {"files": [name]}
        said.append(f"{sl['label']}: {what}")
    S.say(cid, f"Broken-file check on {target}: the first stage gets " + "; ".join(said) + ". A good product refuses them or says they cannot be read. Atlas presses no approval.", "text")
    ins = S.API.resolve_inputs(ctx["c"], plan_inputs, given)
    asked = []
    had = getattr(progress, "ask", None)

    def _ask(question, options):                                     # the page's own "use it anyway?" question: it noticed the bad file; Atlas never says yes
        asked.append(str(question))
        return None
    progress.ask = _ask
    try:
        bt = agentrun.run_batch(ctx["c"]["url"], ctx["email"], ctx["pw"], e, ins, [], S.WORKFLOW_WAIT_S, S.API.usage_paths(d), True, progress, cid)
    finally:
        if had is not None:
            progress.ask = had
        elif hasattr(progress, "ask"):
            delattr(progress, "ask")
    status, summary = judge_fault(bt, asked)
    cards = []
    if status == "failed":
        cards = [explain.explain({"symptom": "agent_bad_input_passed", "priority": "P1", "title": f"Broken file passed on: {e.get('label', '')[:60]}",
                                  "detail": f"{'; '.join(said)}. {summary}", "tab": e.get("tab", ""), "feature": "workflow", "path": target}, base=ctx["c"]["url"])]
    return {"status": status, "batch": bt.get("id"), "summary": f"Broken file at the first stage ({target}): {summary}", "cards": cards, "fault_target": target}


def _exec_workflow(cid, item, ctx, progress):
    e, d = S._entry(cid, item["entry"])
    if not e:
        return {"status": "skipped", "summary": "the workflow page is gone - explore again"}
    s = S.state(cid)
    ctx["entry"], noun = e, S.record_noun(e)
    target = None
    s["pending_resume"] = False
    resume = bool(s.pop("wf_resume", False))
    saved = s.get("workflow_target")
    if resume:
        made_by_atlas = [v["path"] for v in sorted(s.get("flow_urls", {}).values(), key=lambda v: -v["at"]) if v["writes"]] + [c["name"] for c in reversed(S.td_of(cid)["created"]) if c.get("kind") == "record" and str(c.get("name", "")).startswith("/")]
        cands = list(dict.fromkeys(([saved] if saved else []) + made_by_atlas))[:8]
        info = [x for x in (S.find_workflow_pages(cid, ctx, e, verify=cands) if cands else []) if x.get("done", 1) > 0]       # a record with nothing done yet has nothing to continue from
        # the record to continue is the one that moved on after an approval: not waiting at a gate, and furthest along; a record still waiting for its approval comes last
        info.sort(key=lambda x: (x.get("waiting", False), -x.get("done", 0), cands.index(x["path"]) if x["path"] in cands else 99))
        if info:
            pick = info[0]
            target = pick["path"]
            where = ", ".join(f"{n}: {st}" for n, st in pick.get("states", [])[:7])
            S.say(cid, f"Continuing on {target}. " + ("It is still waiting for an approval, so I stop there and tell you. " if pick.get("waiting") else "") + f"Its stages: {where}. I add no files and take over from the stage it has reached.", "text")
            s["workflow_target"] = target
            S.save(cid)
        if not target:
            return {"status": "skipped", "summary": f"nothing to continue: I found no {noun} made by Atlas that is part-way. Run the workflow first (“run the workflow”)."}
        saved = None
    if saved:
        chk = S.find_workflow_pages(cid, ctx, e, verify=saved)
        if chk and chk[0].get("fresh", True):
            target = saved
            S.say(cid, f"I use the test page you chose before: {saved} (it still shows the workflow).", "text")
        elif chk:
            S.say(cid, f"The page you chose before ({saved}) was already used: its first stage has its files. Atlas never replaces files, so I need a new, empty test {noun}.", "text")
        else:
            S.say(cid, f"The page you chose before ({saved}) no longer shows the workflow. I look on the real site again.", "text")
        if not target:
            s["workflow_target"] = None
            S.save(cid)
    if not target:
        recent = [v["path"] for v in sorted(s.get("flow_urls", {}).values(), key=lambda v: -v["at"]) if v["writes"]][:5]       # only pages Atlas made itself: the workflow adds files and presses Continue, so never an existing record
        if recent:
            S.op_detail(cid, "Checking the pages the earlier scenarios ended on")
            ok = [x for x in S.find_workflow_pages(cid, ctx, e, verify=recent) if x.get("fresh", True)]
            if ok:
                target = ok[0]["path"]
                S.say(cid, f"I use the page the earlier scenario ended on: {target} ({ok[0]['label']}), which shows the workflow.", "text")
                s["workflow_target"] = target
                S.save(cid)
    if not target:
        S.op_detail(cid, f"Creating a test {noun} of my own (I never pick an existing {noun}, and I never ask for an address)")
        made = S.create_test_record(cid, ctx, progress)
        if made:
            target = made
            s["workflow_target"] = made
            S.save(cid)
            S.audit(cid, "workflow_target_created", made, "atlas")
    if not target:
        return {"status": "blocked", "summary": "could not be tested: Atlas could not make a test record to run the workflow on (the reason is in the chat). Press “Run this again” to try again."}
    given = {"target": {"value": target}, **({"resume": {"value": "yes"}} if resume else {})}
    if not resume:
        slots = [i for i in agents.plan(e)["inputs"] if i["kind"] == "file"]
        if slots:
            mode = S.input_mode(cid, "the files for the first stage (" + (", ".join(i["label"] for i in slots[:3])) + ")")
            if mode == "skip":
                return {"status": "skipped", "summary": "skipped: you chose to skip the tests that need inputs"}
            if mode == "own":
                S.say(cid, f"The first stage needs {len(slots)} different file{'s' if len(slots) != 1 else ''}: " + "; ".join(f"{sl['label']} ({', '.join(S.accepted_types(sl.get('accept'), sl.get('format') or '')) or 'any type'})" for sl in slots) + ". I ask for them one by one.", "text")
                chosen = {}
                k = 0
                while k < len(slots):
                    sl = slots[k]
                    paths = S.ask_file(cid, sl["label"], sl.get("format") or "", sl.get("accept") or "", sl.get("multiple"), (k + 1, len(slots)), can_back=k > 0)
                    if paths == S.BACK:
                        k = max(k - 1, 0)
                        continue
                    if not paths:
                        return {"status": "skipped", "summary": f"skipped: no file was given for “{sl['label']}”"}
                    chosen[sl["name"]] = paths
                    k += 1
                while True:                                            # nothing has been sent to the product yet: look it over, change anything, or cancel
                    desc = [f"{sl['label']}: " + ", ".join(S.Path(x).name for x in chosen[sl["name"]]) for sl in slots]
                    opts = ["Go ahead: run the workflow with these files"] + [f"Change “{sl['label']}”" for sl in slots] + ["Cancel: upload nothing"]
                    pick = S.choose(cid, "Here is what I will give the first stage. Nothing has been uploaded yet.", opts, lines=["Here is what I will give the first stage. Nothing has been uploaded yet."] + desc + [""],
                                  title="Check the files before I use them", wait_text="Waiting for you: confirm the files, change one, or cancel")
                    if pick == 0:
                        break
                    if pick is None or pick == len(opts) - 1:
                        return {"status": "skipped", "summary": "cancelled by you before anything was uploaded"}
                    sl = slots[pick - 1]
                    again = S.ask_file(cid, sl["label"], sl.get("format") or "", sl.get("accept") or "", sl.get("multiple"), (pick, len(slots)))
                    if again and again != S.BACK:
                        chosen[sl["name"]] = again
                up = S.API.cdir(cid) / "uploads"
                up.mkdir(exist_ok=True)
                for sl in slots:
                    names = []
                    for path in chosen[sl["name"]]:
                        nm = re.sub(r"[^A-Za-z0-9._-]", "_", S.Path(path).name)
                        if not (up / nm).exists():
                            shutil.copy(path, up / nm)                  # a file reused from an earlier upload
                        names.append(nm)
                    given[sl["name"]] = {"files": names}
            else:
                for sl in slots:
                    given[sl["name"]] = {"mode": "auto"}
                S.say(cid, "Atlas makes small sample files for the first stage. If the product says a file was not read, give real files next time (choose “I will provide them”).", "text")
    ins = S.API.resolve_inputs(ctx["c"], agents.plan(e)["inputs"], given)
    def _ask(question, options):
        """Let the page's own decision (for example 'Use it anyway') go to the tester. Nobody there (unattended): no button is pressed."""
        return S.choose(cid, question, options, wait_text="Waiting for you: the product did not count what was given. Choose what Atlas should do")
    progress.ask = _ask
    S.op_detail(cid, f"Running the staged workflow on {target}: " + ("continuing from the stage it has reached (no files added)" if resume else "adding sample files, then pressing Continue stage by stage") + " (the live picture shows it)")
    try:                                                              # the agent flow is drawn alongside; a problem drawing it never stops the test
        live = flowtrace.workflow_live(S.API.cdir(cid), cid, item.get("id", ""), ctx.get("run", ""), f"Workflow: {e.get('label', '')[:70]}", [x["name"] for x in e.get("stages", [])])
        flowtrace.first_inputs(live.tr, ins)
    except Exception as exc:                                          # noqa: BLE001
        S.log_problem(cid, "starting the agent flow of the workflow run", exc)
        live = None
    had = {k: getattr(progress, k) for k in ("emit", "stage_done") if hasattr(progress, k)}

    def emit(ev):
        if ev.get("kind") == "run" and live:
            try:
                live.start(ev.get("label", ""))
            except Exception:                                         # noqa: BLE001
                pass
        if had.get("emit"):
            had["emit"](ev)
    def stage_done(r):
        if live:
            try:
                live.stage_done(r)
            except Exception:                                         # noqa: BLE001
                pass
    progress.emit, progress.stage_done = emit, stage_done
    try:
        bt = agentrun.run_batch(ctx["c"]["url"], ctx["email"], ctx["pw"], e, ins, [], S.WORKFLOW_WAIT_S, S.API.usage_paths(d), True, progress, cid)
    finally:
        for k in ("emit", "stage_done"):                              # the same progress serves the next tests: give it back as it was
            if k in had:
                setattr(progress, k, had[k])
            elif hasattr(progress, k):
                delattr(progress, k)
    gates = 0
    while S.approval_policy(cid)["active"] and any("human gate" in n.lower() for n in bt.get("notes", [])) and gates < S.MAX_AUTO_GATES:
        ok, note = agentrun.approve_waiting_gate(ctx["c"]["url"], ctx["email"], ctx["pw"], target, True, progress)
        S.audit(cid, "auto_approve" if ok else "auto_approve_failed", f"{target}: {note}", "policy")
        if not ok:
            S.say(cid, "Auto-approve is on, but I could not approve the gate: " + note + " Decide it yourself, then press “I approved it: continue from where it is”.")
            break
        gates += 1
        S.say(cid, f"Auto-approve is on for this test site, so Atlas approved gate {gates}: {note}", "text")
        ins2 = S.API.resolve_inputs(ctx["c"], agents.plan(e)["inputs"], {"target": {"value": target}, "resume": {"value": "yes"}})
        nxt = agentrun.run_batch(ctx["c"]["url"], ctx["email"], ctx["pw"], e, ins2, [], S.WORKFLOW_WAIT_S, S.API.usage_paths(d), True, progress, cid)
        done_notes = [n.replace("human gate", "gate (approved automatically)").replace("Atlas never approves", "approved by the auto-approve policy") for n in bt.get("notes", [])]
        nxt["runs"] = [r for r in bt.get("runs", [])] + [r for r in nxt.get("runs", []) if not str(r.get("label", "")).lower().startswith("where it stands")]
        nxt["notes"] = done_notes + nxt.get("notes", [])
        bt = nxt
    res = S._batch_result(bt, ctx["c"])
    try:
        if not live:
            raise RuntimeError("the agent flow was not started")
        final = flowtrace.first_inputs(flowtrace.from_workflow(cid, item.get("id", ""), [x["name"] for x in e.get("stages", [])], bt, ctx.get("run", ""), live.tr["name"]), ins)
        final["atlas_ai"] = flowtrace.atlas_ai(S.API.cdir(cid), live.tr["started"], time.time())
        live.replace(final)
        res["trace"] = live.tr["id"]
        t = live.tr["totals"]
        S.say(cid, f"Agent flow of this run: {t['done']} of {t['steps']} stages done" + (f", waiting for a person at “{t['waiting_person']}”" if t["waiting_person"] else "")
              + f", {t['seconds']:g} s" + (f", {t['tokens_in'] + t['tokens_out']:,} tokens" if t["tokens_in"] + t["tokens_out"] else "")
              + (f", ${t['cost']:.4f} ({t['cost_source']})" if t["cost"] is not None else ", cost not reported by the product") + ".", "text",
              buttons=[S.btn("Open the agent flow", "open_tab", "pri", tab="flows", trace=live.tr["id"])])
    except Exception as exc:                                              # noqa: BLE001
        S.log_problem(cid, "drawing the agent flow of the workflow run", exc)
    try:
        val = aieval.workflow_validation(bt, [x["name"] for x in e.get("stages", [])])
        S.ai_save_run(cid, aieval.new_run("workflow", S.env_view(cid)["active"], sorted({m for r in bt.get("runs", []) for m in r.get("models", [])}), [], {"validation": val}))
        res["validation"] = val
        bad = [v["check"] for v in val if v["status"] == "fail"]
        res["summary"] += f" · workflow checks: {sum(v['status'] == 'pass' for v in val)} of {len(val)} passed" + (f" (failed: {', '.join(bad)})" if bad else "")
        if any("human gate" in n.lower() for n in bt.get("notes", [])) and res["status"] == "passed":
            res["status"] = "waiting"                                  # not finished and not passed: it is waiting for a person
            s["pending_resume"] = True                                 # the continue button stays usable (chat chips and the card) until it is pressed
            res["summary"] = f"NOT FINISHED: stopped at a human decision after {len(bt.get('runs', []))} of {len(e.get('stages') or []) or '?'} stages. It is waiting for you. " + res["summary"]
        if any("human gate" in n.lower() for n in bt.get("notes", [])):
            link = ctx["c"]["url"].rstrip("/") + target
            S.say(cid, "The workflow stopped at a human decision (approval or sign-off). Atlas never approves. Decide it yourself in the product, then I carry on from there.", "card", title="Waiting for a human decision",
                lines=[n for n in bt.get("notes", []) if "gate" in n.lower()][:2] + [f"Page: {link}", "How to approve:",
                       "1. Press “Open the page” below (it opens the product in a new tab; sign in if it asks).",
                       "2. In the stage strip at the top, the stage that waits shows “Awaiting approval”. Scroll down to the gate section named above.",
                       "3. Check what it shows and press the approve button there. This is your decision; Atlas never presses it.",
                       "4. Come back here and press “I approved it: continue from where it is”."],
                buttons=[S.btn("Open the page", "open_url", "pri", url=link), S.btn("I approved it: continue from where it is", "wf_resume")])
        done_n, total_n = len(bt.get("runs", [])), len(e.get("stages") or [])
        if res["status"] != "passed" and not any("human gate" in n.lower() for n in bt.get("notes", [])) and (not total_n or done_n < total_n):
            s["wf_stall"] = {"summary": res["summary"][:300], "done": done_n, "total": total_n, "notes": [str(n)[:200] for n in bt.get("notes", [])[:3]], "page": target}
            S.say(cid, "The workflow stopped before the last stage and nothing is waiting for an approval. I did not understand what this stage needs, so I will not guess.", "card", title="I am not sure what the next stage needs",
                lines=[f"Stages finished: {done_n}" + (f" of {total_n}" if total_n else ""), *[n for n in bt.get("notes", [])[:3]],
                       "Look at the page in the product. If the stage needs something from you (a file, a value, a choice), do it there and press “continue”. If the product itself is stuck or wrong, report it as an issue."],
                buttons=[S.btn("I did it myself: continue from where it is", "wf_resume", "pri"), S.btn("Report it as an issue", "wf_issue")])
    except Exception as exc:                                              # noqa: BLE001
        S.log_problem(cid, "telling where the workflow stopped", exc)
        pass
    return res
