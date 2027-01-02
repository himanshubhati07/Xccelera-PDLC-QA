"""Every chat button. A button sends {"type": "action", "action": name, ...its extra fields}; ACTIONS finds the function for the name,
and WHEN holds the few buttons that only count while a job is waiting (picked options, run controls). Each function gets
(cid, s = the project state, ev = the event, a = the action name, quiet = do not echo the tester's words) and may return what the page gets back.

Moved out of chatflow.handle. Shared state and helpers are reached through S (the studio module), so tests that replace studio.<name> still reach this code."""
import re
import urllib.parse

import explorer_ext
import mapflow
import planner
import studio_ext
import understand as understand_mod
import studio as S


def _access_public(cid, s, ev, a, quiet):
    S.access_public(cid)


def _access_login(cid, s, ev, a, quiet):
    S.ask_access(cid, login_only=True)


def _no_docs(cid, s, ev, a, quiet):
    S.say(cid, "No documents. I explore the site and build the suite from what I see.", "text", who="user")
    S.say(cid, "Ready when you are.", "text", buttons=[S.btn("Build my test suite", "build", "pri")])


def _build(cid, s, ev, a, quiet):
    if s["suite"]:
        S._start(cid, "studio", lambda p: S.update_suite(cid, p), "Update my test suite (add what is new, fix what changed)", echo=not quiet)
    else:
        s.pop("scope", None)
        S._start(cid, "studio", lambda p: S.build_suite(cid, p, ask_scope=True), "Build my test suite", echo=not quiet)


def _build_resume(cid, s, ev, a, quiet):
    if S.build_checkpoint(cid):
        S._start(cid, "studio", lambda p: S.build_suite(cid, p, resume=True, ask_scope=True), "Go on with the cut-off build", echo=not quiet)
    else:
        S.say(cid, "There is nothing to go on with (the build finished, or it was more than a day ago). Build the suite again.", "text", buttons=[S.btn("Build my test suite", "build_fresh", "pri")])


def _build_fresh(cid, s, ev, a, quiet):
    s.pop("scope", None)
    S._start(cid, "studio", lambda p: S.build_suite(cid, p, ask_scope=True), "Start over: rebuild the whole suite", echo=not quiet)


def _run_updated(cid, s, ev, a, quiet):
    lu = s.get("last_update") or {}
    ids = [i for i in (lu.get("added") or []) + (lu.get("changed") or []) if any(x["id"] == i for x in s["suite"])]
    if not ids:
        S.say(cid, "There is nothing added or changed to run. Press “Re-run the whole suite” instead.", "text", buttons=[S.btn("Re-run the whole suite", "run", "pri")])
    else:
        S._start(cid, "studio", lambda p: S.run_suite(cid, p, only=ids, kind="new", note=f"{len(lu.get('added') or [])} added, {len(lu.get('changed') or [])} changed by the last update"),
               "Run the new and changed tests", echo=not quiet)


def _update_run(cid, s, ev, a, quiet):
    def go_ur(p):
        out = S.update_suite(cid, p)
        return S.run_suite(cid, p, kind="update_run", note=f"{out.get('added', 0)} added, {out.get('changed', 0)} renamed, {out.get('stale', 0)} to look at") if S.state(cid)["suite"] else out
    S._start(cid, "studio", go_ur, "Update the suite, then run everything again", echo=not quiet)


def _run(cid, s, ev, a, quiet):
    if not s["suite"]:
        S.say(cid, "There is no suite yet. Build it first.", "text", buttons=[S.btn("Build my test suite", "build", "pri")])
    else:
        S._start(cid, "studio", lambda p: S.run_suite(cid, p), "Re-run the whole suite" if S._ran_before(cid) else "Start testing everything", echo=not quiet)


def _run_items(cid, s, ev, a, quiet):
    ids = ev.get("ids") or []
    names = [i["title"] for i in s["suite"] if i["id"] in ids]
    S._start(cid, "studio", lambda p: S.run_suite(cid, p, only=ids), "Test only: " + "; ".join(names)[:140], echo=not quiet)


def _reground(cid, s, ev, a, quiet):
    r = S.reground_suite(cid)
    ch = r["changes"]
    if r["no_ground_truth"]:
        S.say(cid, "I do not have the real words of the pages yet. Press “Is anything new on the site?” first: it explores the site again and keeps them.", "text", buttons=[S.btn("Is anything new on the site?", "check_changes")])
    else:
        S.say(cid, "Checked every expected word in the scenarios against the real pages.", "card", title="Test cases cleaned",
            lines=[f"{ch.get('checked', 0)} checks looked at the page as it loads: {ch.get('kept', 0)} confirmed, {ch.get('converted', 0) + ch.get('fixed', 0)} corrected, {ch.get('dropped', 0)} removed because the page never shows those words",
                   f"{ch.get('after_action', 0)} more checks name text that only appears after an action (a new record, an error message): left as they were",
                   f"Words not on the real page: {r['before']['checks_on_invented_words']} before, {r['after']['checks_on_invented_words']} now"])


def _negatives(cid, s, ev, a, quiet):
    def go_neg(p):
        ids = S.build_negative_items(cid, p)
        det = [i for i in S.edge_items(cid, S.load_json(S.API.cdir(cid) / "discovery.json", {}) or {}, s["suite"])]
        s["suite"] += det
        S.save(cid)
        return S.run_suite(cid, p, only=ids + [i["id"] for i in det if i.get("variant") == "negative"], kind="new", note="New edge-case scenarios") if (ids or det) else {}
    S._start(cid, "studio", go_neg, "Write and run negative scenarios", echo=not quiet)


def _edge_cases(cid, s, ev, a, quiet):
    def go_edge(p):
        d = S.load_json(S.API.cdir(cid) / "discovery.json", None) or {}
        new = S.edge_items(cid, d, s["suite"])
        if not new:
            S.say(cid, "There are no fields to try awkward values on, or the edge cases are already in the suite.", "text")
            return {}
        s["suite"] += new
        S.save(cid)
        S.say(cid, f"Added {len(new)} edge-case scenarios (awkward values typed into the fields, never saved).", "text", buttons=[S.btn("Run them now", "run_items", ids=[i["id"] for i in new])])
        return S.run_suite(cid, p, only=[i["id"] for i in new], kind="new", note="New edge-case scenarios")
    S._start(cid, "studio", go_edge, "Add and run edge cases", echo=not quiet)


def _variants(cid, s, ev, a, quiet):
    def go_var(p):
        ids = S.build_variant_items(cid, p, retry=True)
        if not ids:
            if not S.variant_gaps(cid, retry=True):
                S.say(cid, "Every feature already has a positive, a negative and an edge scenario.", "text")
            elif not S.brain.available():
                S.say(cid, "The AI part is not available on this computer, so I cannot write new scenarios now.", "text")
            return {}                                             # otherwise the round itself already said what it could not write
        return S.run_suite(cid, p, only=ids, kind="new", note="Missing positive, negative and edge scenarios")
    S._start(cid, "studio", go_var, "Write the missing positive, negative and edge scenarios", echo=not quiet)


def _ideas(cid, s, ev, a, quiet):
    S._start(cid, "studio", lambda p: mapflow.think(cid, p), "Think of more tests", echo=not quiet)


def _understand(cid, s, ev, a, quiet):
    def go_u(p):
        u = mapflow.run_understanding(cid, p)
        if not u:
            S.say(cid, "Nothing is explored yet. Build the test suite first.", "text", buttons=[S.btn("Build my test suite", "build", "pri")])
            return {}
        mapflow.say_understanding(cid, u)
        mapflow.say_map(cid)
        return {"by": u["by"]}
    S._start(cid, "studio", go_u, "Work out what the site is about", echo=not quiet)


def _show_understanding(cid, s, ev, a, quiet):
    u = understand_mod.load(S.API.cdir(cid))
    mapflow.say_understanding(cid, u) if u else S.handle(cid, {"type": "action", "action": "understand"}, quiet=True)


def _plan(cid, s, ev, a, quiet):
    planner.show(cid, str(ev.get("focus") or ""))


def _test_map(cid, s, ev, a, quiet):
    if not mapflow.say_map(cid):
        S.say(cid, "I have not worked out what the site is about yet.", "text", buttons=[S.btn("Work it out now", "understand", "pri")])


def _find_playbooks(cid, s, ev, a, quiet):
    S._start(cid, "studio", lambda p: {"items": len(studio_ext.refresh(cid, p))}, "Find playbooks and roles", echo=not quiet)


def _add_role_login(cid, s, ev, a, quiet):
    studio_ext.ask_role_login(cid)


def _api_host_answer(cid, s, ev, a, quiet):
    S.answer_other_host(cid, str(ev.get("host") or ""), a == "api_host_yes")


def _explore_form(cid, s, ev, a, quiet):
    explorer_ext.ask_goal(cid)


def _check_changes(cid, s, ev, a, quiet):
    S._start(cid, "studio", lambda p: S.check_changes(cid, p), "Is anything new on the site?", echo=not quiet)


def _test_new(cid, s, ev, a, quiet):
    def go(p):
        keep = list((s.get("pending_new") or {}).get("impacted") or [])
        ids = S.build_new_items(cid, p)
        _clear_impacted(cid)
        return S.run_suite(cid, p, only=ids + keep, kind="new", note=f"{len(ids)} new test item(s) and {len(keep)} affected existing test(s)")
    S._start(cid, "studio", go, "Test the new things", echo=not quiet)


def _replay(cid, s, ev, a, quiet):
    rid = ev.get("run") or ""
    S._start(cid, "studio", lambda p: S.replay(cid, p, rid), "Replay that run", echo=not quiet)


def _clear_impacted(cid):
    s = S.state(cid)
    pend = s.get("pending_new") or {}
    if pend:
        s["pending_new"] = {**pend, "impacted": []} if pend.get("pages") or pend.get("eps") else None
    S.save(cid)


def _retest_impacted(cid, s, ev, a, quiet):
    ids = list((s.get("pending_new") or {}).get("impacted") or [])
    _clear_impacted(cid)
    if not ids:
        return S.say(cid, "There are no affected tests to re-test. Press “Is anything new on the site?” to look again.", "text")
    S._start(cid, "studio", lambda p: S.run_suite(cid, p, only=ids, kind="new", note="Tests touched by what changed on the site"), "Re-test the affected tests", echo=not quiet)


def _doc_api_tests(cid, s, ev, a, quiet):
    def go_doc(p):
        items = S.build_doc_api_items(cid, p)
        return S.run_suite(cid, p, only=[i["id"] for i in items], kind="new", note="API checks written from the technical document") if items else {}
    S._start(cid, "studio", go_doc, "Write API tests from the documents", echo=not quiet)


def _option_picked(cid, s, ev, a, quiet):
    if S.stale_click(cid, ev.get("msg")):
        return
    lab = next((b["label"] for m in reversed(s["msgs"]) for b in m.get("buttons", []) if b.get("action") == a), a)
    S.say(cid, lab, "text", who="user")
    S.answer(cid, {"cmd": a}, ev.get("msg"))


def _wf_issue(cid, s, ev, a, quiet):
    st = s.get("wf_stall") or {}
    bug = S.bug_new(cid, {"title": f"Workflow stopped after {st.get('done', '?')} of {st.get('total') or '?'} stages without an approval or an error message",
                        "steps": ["Open the workflow page " + str(st.get("page", "")), "Start the workflow and let it run stage by stage", "Wait for the next stage to start"],
                        "expected": "Every stage starts and finishes, or the product says what it needs", "actual": st.get("summary", "") + " " + " ".join(st.get("notes", [])),
                        "severity": "High", "module": "Workflow", "by": "Atlas"})
    S.say(cid, f"Reported as {bug['id']}: {bug['title']}", "text")


def _wf_resume(cid, s, ev, a, quiet):
    wf = next((i for i in s["suite"] if i["type"] == "workflow"), None)
    if not wf:
        return S.say(cid, "There is no workflow test in this suite.", "text")
    s["wf_resume"] = True
    S.save(cid)
    S._start(cid, "studio", lambda p: S.run_suite(cid, p, only=[wf["id"]], kind="workflow"), "Continue the workflow from where it is", echo=not quiet)


def _visual_accept(cid, s, ev, a, quiet):
    S.visual_accept(cid)


def _roles_accept(cid, s, ev, a, quiet):
    S.roles_accept(cid)


def _redo_unclean(cid, s, ev, a, quiet):
    if S.live(cid):
        return S.say(cid, "A run is going right now. Wait for it to finish, or stop it first.", "text")
    S._start(cid, "studio", lambda p: S.redo_unclean(cid, p), "Fix and re-run the tests that did not run cleanly")


def _resume_run(cid, s, ev, a, quiet):
    if S.live(cid):
        return S.say(cid, "A run is going right now. Wait for it to finish, or stop it first.", "text")
    S.resume_run(cid)


def _load_answer(cid, s, ev, a, quiet):
    s["allow_load"] = a == "allow_load"
    S.audit(cid, "load_check_allowed" if s["allow_load"] else "load_check_denied", "", "tester")
    S.save(cid)
    S.say(cid, "Yes, allow it" if s["allow_load"] else "Not now", "text", who="user")
    S.say(cid, "Allowed. The next run includes the load check." if s["allow_load"] else "Fine. The load check stays skipped until you allow it.", "text",
        buttons=[S.btn("Run the load check now", "run_items", "pri", ids=["LOAD-basic"])] if s["allow_load"] else [])


def _signup_answer(cid, s, ev, a, quiet):
    s["allow_signup"] = a == "allow_signup"
    S.audit(cid, "signup_checks_allowed" if s["allow_signup"] else "signup_checks_denied", "", "tester")
    S.save(cid)
    S.say(cid, "Yes, allow them" if s["allow_signup"] else "Not now", "text", who="user")
    S.say(cid, "Allowed. The next run creates test accounts on the sign-up." + ("" if S.test_inbox(cid) else " Add a test inbox in the Credentials tab to also check the confirmation e-mail and the first sign-in.")
        if s["allow_signup"] else "Fine. The sign-up check stays skipped until you allow it.", "text",
        buttons=[S.btn("Run the sign-up check now", "run_items", "pri", ids=["AUTH-signup"])] if s["allow_signup"] else [])


def _auth_answer(cid, s, ev, a, quiet):
    s["allow_auth"] = a == "allow_auth"
    S.audit(cid, "auth_checks_allowed" if s["allow_auth"] else "auth_checks_denied", "", "tester")
    S.save(cid)
    S.say(cid, "Yes, allow them" if s["allow_auth"] else "Not now", "text", who="user")
    S.say(cid, "Allowed. I will try wrong passwords and wrong codes the next time the suite runs." if s["allow_auth"] else "Fine. The login-security check stays skipped until you allow it.", "text",
        buttons=[S.btn("Run the whole suite now", "run", "pri")] if s["allow_auth"] else [])


def _workflow_page_picked(cid, s, ev, a, quiet):
    if S.stale_click(cid, ev.get("msg")):
        return
    try:
        pick = (s.get("wf_candidates") or [])[int(a[8:])]
    except (ValueError, IndexError):
        return {"id": cid}
    S.say(cid, f"Use {pick['path']}", "text", who="user")
    S.answer(cid, {"cmd": "target", "value": pick["path"]}, ev.get("msg"))


def _heal_answer(cid, s, ev, a, quiet):
    S.heal_apply(cid, a == "heal_yes")


def _mail_draft(cid, s, ev, a, quiet):
    d = S.mail_draft(cid)
    S.say(cid, "Here is a short e-mail for your team. Nothing is sent from here: open it in your mail app and press Send there.\n\n**Subject:** " + d["subject"] + "\n\n" + d["body"],
        buttons=[S.btn("Open in my mail app", "open_url", "pri", url=d["mailto"]), S.btn("Open the full report", "open_url", url=f"/api/studio/report.html?id={urllib.parse.quote(cid)}")])


def _autoapprove_info(cid, s, ev, a, quiet):
    pol = S.approval_policy(cid)
    S.say(cid, ("**Auto-approve is ON** for this test site: when a staged workflow stops at an approval or sign-off, Atlas presses it, writes what the confirmation said in the chat and in the audit log, and carries on (at most " + str(S.MAX_AUTO_GATES) + " gates per run)."
              if pol["active"] else "**Auto-approve is OFF.** Atlas never approves on its own: a workflow stops at each approval and waits for you.") +
        "\n\nTurn it on only for a site that is yours to test. It never works on a site that is not marked as a TEST site, and a real approval in a live product cannot be undone.",
        buttons=[S.btn("Turn it OFF", "autoapprove_off", "pri")] if pol["on"] else [S.btn("Yes: this is our TEST site, approve gates automatically there", "autoapprove_on", "pri")])


def _autoapprove_switch(cid, s, ev, a, quiet):
    c2 = dict(S.API.conn(cid))
    on = a == "autoapprove_on"
    c2["auto_approve"] = on
    if on:
        c2["safe_hosts"] = sorted(set(c2.get("safe_hosts", [])) | {S._host(c2.get("url", ""))})
    S.API.save_conn(c2)
    S.audit(cid, "auto_approve_on" if on else "auto_approve_off", c2.get("url", ""), "tester")
    S.say(cid, "Auto-approve is now ON for this test site. Workflows will approve their gates and carry on by themselves." if on else "Auto-approve is now OFF. Atlas will stop at every approval again.")


def _gap_report(cid, s, ev, a, quiet):
    S._start(cid, "studio", lambda p: S.docs_vs_app(cid, p), "Compare the documents with the application", echo=not quiet)


def _gap_tests(cid, s, ev, a, quiet):
    def go_gap(p):
        ids = S.build_gap_items(cid, p)
        return S.run_suite(cid, p, only=ids, kind="new", note="Tests for what the documents say and the site does not do") if ids else {}
    S._start(cid, "studio", go_gap, "Write tests for the untested features", echo=not quiet)


def _not_now(cid, s, ev, a, quiet):
    S.say(cid, "Not now", "text", who="user")
    _clear_impacted(cid)                                             # new pages and calls stay listed: they still have no tests


def _stop(cid, s, ev, a, quiet):
    S.say(cid, "Stop", "text", who="user")


def _run_control(cid, s, ev, a, quiet):
    if a in ("resume", "skip_next") and s["run"].get("state") == "paused" and S.stale_click(cid, ev.get("msg")):
        return                                                        # it would answer the problem shown now, which was not seen
    S.say(cid, {"pause": "Pause", "resume": "Resume", "stop": "Stop the run", "skip_next": "Skip the next test"}[a], "text", who="user")
    S.control(cid, a, ev.get("msg"))


def _answer_button(cid, s, ev, a, quiet):
    if a != "stop" and S.stale_click(cid, ev.get("msg")):
        return
    S.say(cid, S.ACTION_TEXT[a], "text", who="user")
    S.answer(cid, {"cmd": {"skip_agents": "skip"}.get(a, a)}, None if a == "stop" else ev.get("msg"))       # Stop counts from any card


ACTIONS = {
    "access_public": _access_public,
    "access_login": _access_login,
    "no_docs": _no_docs,
    "build": _build,
    "build_resume": _build_resume,
    "build_fresh": _build_fresh,
    "run_updated": _run_updated,
    "update_run": _update_run,
    "run": _run,
    "run_items": _run_items,
    "reground": _reground,
    "negatives": _negatives,
    "variants": _variants,
    "edge_cases": _edge_cases,
    "ideas": _ideas,
    "understand": _understand,
    "show_understanding": _show_understanding,
    "test_map": _test_map,
    "plan": _plan,
    "find_playbooks": _find_playbooks,
    "add_role_login": _add_role_login,
    "api_host_yes": _api_host_answer,
    "api_host_no": _api_host_answer,
    "explore_form": _explore_form,
    "check_changes": _check_changes,
    "test_new": _test_new,
    "replay": _replay,
    "retest_impacted": _retest_impacted,
    "doc_api_tests": _doc_api_tests,
    "wf_issue": _wf_issue,
    "wf_resume": _wf_resume,
    "visual_accept": _visual_accept,
    "roles_accept": _roles_accept,
    "redo_unclean": _redo_unclean,
    "resume_run": _resume_run,
    "allow_load": _load_answer,
    "deny_load": _load_answer,
    "allow_signup": _signup_answer,
    "deny_signup": _signup_answer,
    "allow_auth": _auth_answer,
    "deny_auth": _auth_answer,
    "heal_yes": _heal_answer,
    "heal_no": _heal_answer,
    "mail_draft": _mail_draft,
    "autoapprove_info": _autoapprove_info,
    "autoapprove_on": _autoapprove_switch,
    "autoapprove_off": _autoapprove_switch,
    "gap_report": _gap_report,
    "gap_tests": _gap_tests,
    "not_now": _not_now,
}

# Checked in this order, only when no button above has the name. A condition may do something itself (stop_work stops the job).
WHEN = [
    (lambda cid, s, a: re.fullmatch("opt_\\d+", a) and S.live(cid), _option_picked),
    (lambda cid, s, a: a.startswith("wf_pick_") and S.live(cid), _workflow_page_picked),
    (lambda cid, s, a: a == "stop" and S.stop_work(cid), _stop),
    (lambda cid, s, a: a in ("pause", "resume", "stop", "skip_next") and S.live(cid) and S.CTL.get(cid) and (not (a == "stop" and s["run"].get("state") == "paused")), _run_control),
    (lambda cid, s, a: a in S.ACTION_TEXT and S.live(cid), _answer_button),
]


def do(cid, s, ev, quiet=False):
    """Run the button in ev. Returns what the page gets back (the project id when the button returns nothing)."""
    a = ev.get("action") or ""
    fn = ACTIONS.get(a)
    if fn is None:
        fn = next((f for test, f in WHEN if test(cid, s, a)), None)
    if fn is None and a:                                              # a button of work that has ended: say so, never do nothing
        S.say(cid, "Nothing is running that this button could stop or answer." if a in ("stop", "pause", "resume", "skip_next") else
              "That button belongs to work that has already ended. Tell me what you want to do, or use a button below.", "text")
    out = fn(cid, s, ev, a, quiet) if fn else None
    return out if out is not None else {"id": cid}
