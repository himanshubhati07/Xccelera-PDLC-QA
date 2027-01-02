"""Building and updating the test suite: exploring, the AI brief, generated items, what is new on the site, documents versus the site.

Moved out of studio.py. Shared state, constants and helpers are reached through S (the studio module),
so tests that replace studio.<name> still reach this code."""
import collections
import re
import time
import caseinfo
import edgegen
import quality as gen_quality
import agents
import apiagent
import crossbrowser
import pagecheck
import rolecheck
import authcheck
import sitecheck
import controls
import explorer_ext, studio_ext
import brain
import core
import docs as docs_mod
import impact
import testgen

import planner
import studio as S

def real_gaps(cid, brief):
    """The 'not covered yet' lines worth showing, and where they come from (documents, or only the AI's own look at the site)."""
    lines = [g for g in (brief or {}).get("gaps", []) if isinstance(g, str) and g.strip() and not S.GAP_JUNK.search(g)][:8]
    return lines, bool([d for d in S.docs_of(cid) if d.get("text")])


def _brief_prompt(c, d, tabs, docs, entries, focus=None, understood=""):
    gap_what = "important things the documents describe that you did NOT write a scenario for" if any(x.get("text") for x in docs or []) else "important parts of the site (pages, forms, features) that you did NOT write a scenario for"
    screens = "\n".join(f"- {s['name']}  {s['path']}" + (f"  (the address does not change: open it by clicking “{s['via']}” in the menu)" if s.get("via") else "") + (f"\n    the page really shows these words (use ONLY these for checks): {' | '.join(s['shows'][:25])}" if s.get("shows") else "") for s in d.get("screens", [])[:70])
    feats = "\n".join(f"- {t['name']}: " + ", ".join(f['name'] for f in t['features'][:8]) for t in tabs[:30])
    found = "\n".join(f"- {e['kind']}: {e['label']} (page {e['path']})" for e in entries[:15])
    head = (f"Write scenarios ONLY for these NEW things on the site (everything else is already tested):\n{focus}\n\n" if focus else "")
    return f"""{head}Product: {c['name']} ({c['url']}).

SITE MAP (pages the tester can open, found by exploring the {"site as a visitor: it has NO login, so never write a sign-in step or a “logged in” precondition" if d.get("public") else "logged-in site"}):
{screens}

API FEATURES SEEN BY TAB:
{feats}

AGENT ENTRY POINTS FOUND:
{found or '(none)'}

{S.known_bugs_text(c['id'])}{S.td_block(c['id'])}FORMS (found by OPENING each form read-only, never submitting; use these exact labels):
{S.forms_text(d) or '(none)'}
TABS (clicked read-only, to see what each one shows):
{S.tabs_text(d) or '(none)'}
A scenario that creates something must fill EVERY field its form needs (a Client or Project field usually has to be chosen or typed: write {{"do":"fill","target":"Client","value":"ATLAS-TEST Client"}}), then press the form's OWN submit button by its exact label, then check the result on the page that follows.

{understood}DOCUMENTS (the user guide is the main source; the others add detail):
{docs_mod.pack(docs) or '(no documents were given: base everything on the site map)'}

Write the test plan as JSON:
{{"summary": "2-3 plain sentences: what this product does and who uses it",
 "scenarios": [   // at most {max(S.FLOWS_MAX, min(60, 2 * len(d.get("screens", []))))}; the user journeys and screens the documents promise, in the order a user meets them
   {{"id": "S1", "title": "short plain title", "area": "tab or section name = the module", "promise": "the sentence or feature in the documents this checks (short)", "writes": false,
     "priority": "P0 (login, data loss, security) | P1 (core flow) | P2 (normal) | P3 (cosmetic)", "preconditions": "what must be true before (logged in as ..., an order exists ...)",
     "test_data": "data used, or none", "expected": "the expected result in one plain sentence",
     "kind": "positive (the normal, correct use) | negative (wrong or missing input, something not allowed: the product must refuse politely) | edge (very long text, special characters, boundary values, duplicates)",
     "steps": [ {{"do":"goto","value":"/path from the SITE MAP"}}, {{"do":"click","target":"visible label"}}, {{"do":"expect_text","value":"text a user would see"}} ]}} ],
 "gaps": ["{gap_what} (one short line each, at most 8; never write a line about missing documents)"],
 "agent_prompts": [ {{"text": "a realistic question a real user would ask the product's chat agent, taken from the documents", "expect": "what a good answer contains"}} ]   // at most {S.PROMPTS_MAX}
}}
{S.STEPS_HELP}
Other people use this site too. Never check a record, a name, a price, a count or a date that is only there today (a guest's booking, "December 2026", "Messages 18"): check headings, labels, column names, buttons and messages, or a record the scenario itself creates.
Coverage rule: for every important form or feature write the normal use (positive). For a form with required fields or limits ALSO write at least one negative scenario (a required field left empty, an invalid value, something the user may not do) and, where it makes sense, one edge scenario (a very long name, special characters like <>&\" and accents, a duplicate name). A negative or edge scenario passes when the product refuses or handles it politely: end it with an expect_text of the error message a user would see, or an expect_no_text of the success message. Mark each scenario with its "kind"."""


def known_bugs_text(cid):
    """Bugs found before, so the next suite re-checks them (a fixed bug that comes back is the most common regression)."""
    try:
        bugs = S.bugs_of(cid)
    except Exception as exc:                                              # noqa: BLE001
        S.log_problem(cid, "reading the bugs to re-check them", exc)
        return ""
    rows = [f"- {b['id']} ({b['status']}, {b['severity']}): {b['title']}" + (f" [{b.get('module')}]" if b.get("module") else "") for b in bugs[-12:] if b.get("confidence") != "unverified"]
    return ("BUGS FOUND BEFORE ON THIS SITE (write one scenario that re-checks each fixed or open bug on its page, so a return of the problem is caught):\n" + "\n".join(rows) + "\n\n") if rows else ""


def forms_text(d):
    """The forms Atlas opened on the site (read-only, never submitted), as text for the AI: exact labels, what is required, the form's own buttons."""
    out = []
    for sc in d.get("screens", []):
        for x in sc.get("deep") or []:
            fields = []
            for b in x.get("boxes", []):
                lab = b.get("label") or b.get("placeholder") or b.get("name")
                fields.append(f"{lab}" + (" (required)" if b.get("required") else "") + (f" [choose one of: {', '.join(b['options'][:5])}]" if b.get("options") else (f" [placeholder: {b['placeholder']}]" if b.get("placeholder") and b.get("placeholder") != lab else "")))
            fields += [f"{c['label']} ({c.get('kind') or 'option'})" for c in x.get("checks", [])]
            btns = [b["text"] for b in x.get("btns", []) if b.get("inDialog") and b["text"] and not re.search(r"^close", b["text"], re.I)]
            files = [f.get("label") or f.get("name") or "file" for f in x.get("files", [])]
            out.append(f"- On {sc['path']}, the button “{x['via']}” opens a form. Fields: {'; '.join(fields[:15]) or 'none'}{' and more' if len(fields) > 15 else ''}." + (f" File fields: {', '.join(files)}." if files else "") + (f" The form's own buttons: {', '.join(btns)}." if btns else ""))
    return "\n".join(out[:25])


def tabs_text(d):
    out = []
    for sc in d.get("screens", []):
        if sc.get("tabs"):
            out.append(f"- On {sc['path']} there are tabs: " + "; ".join(f"“{t['name']}”" + (f" (shows: {', '.join(t['buttons'][:4] + t['fields'][:3])})" if (t["buttons"] or t["fields"]) else "") for t in sc["tabs"]))
    return "\n".join(out[:20])


def td_block(cid):
    v = S.td_values(cid)
    return ("TEST DATA the tester wants used (write {{name}} in a fill step's value to use one; never invent other data for these):\n" + "\n".join(f"- {k}" for k in v) + "\n\n") if v else ""


def steps_text(steps):
    """The steps as a tester would read them."""
    out = []
    for x in steps:
        d, t, v = x.get("do"), x.get("target"), x.get("value")
        out.append({"goto": f"Open the page {v}", "click": f"Click “{t or v}”", "fill": f"Type “{v}” into {t}", "press": f"Press {v}", "expect_text": f"Check that “{v}” is shown",
                    "expect_no_text": f"Check that “{v}” is NOT shown", "expect_url": f"Check that the address contains {v}", "expect_visible": f"Check that “{t or v}” is visible", "expect_healthy": "Check that the page still works (no crash message, not blank)", "submit_form": "Press the form's main button without filling anything", "expect_refused": "Check that the product refused the empty form (disabled button, an invalid field or a message)", "expect_invalid": f"Check that “{t}” refuses the value (the browser marks it invalid)", "expect_valid": f"Check that “{t}” accepts this value (it is exactly at the allowed limit)",
                    "upload": f"Add a {x.get('file') or ''} file to “{t}”", "wait": f"Wait {v} seconds"}.get(d, f"{d} {t or v or ''}".strip()))
    return out


def _module_code(name):
    w = re.sub(r"[^A-Za-z0-9 ]", "", name or "GEN").split()
    return ("".join(x[0] for x in w[:3]) if len(w) > 1 else (w[0][:3] if w else "GEN")).upper()


def _items_from_brief(brief, prefix="", discovery=None):
    out, counters, g_total, sigs = [], {}, {}, []
    cap = max(S.FLOWS_MAX, min(60, 2 * len((discovery or {}).get("screens", []))))          # a bigger site gets more scenarios
    for i, sc in enumerate((brief or {}).get("scenarios", [])[:cap]):
        steps = [x for x in sc.get("steps", []) if isinstance(x, dict) and x.get("do") and not (x.get("do") == "goto" and str(x.get("value", "")).startswith("/api/"))]      # an API address is not a page a person can open
        sig, variant = gen_quality.signature(steps), S.variant_of(f"{sc.get('title', '')} {sc.get('promise', '')}", sc.get("kind"))
        if any(v == variant and gen_quality.similar(sig, old) for old, v in sigs):   # the AI often writes the same journey twice with new words
            g_total["duplicates"] = g_total.get("duplicates", 0) + 1
            continue
        sigs.append((sig, variant))
        if discovery:
            steps, g = gen_quality.ground(steps, discovery)                  # a check may only name words the real page shows (the AI writes some from memory)
            steps = gen_quality.with_a_check(steps, discovery)
            for k, v in g.items():
                if isinstance(v, int):
                    g_total[k] = g_total.get(k, 0) + v
        if not steps:
            continue
        mod = sc.get("area") or "General"
        code = S._module_code(mod)
        counters[code] = counters.get(code, 0) + 1
        pr = str(sc.get("priority") or "P2")[:2].upper()
        out.append({"id": f"{prefix}{sc.get('id') or 'S' + str(i + 1)}", "tc": f"{'NEW-' if prefix else ''}TC-{code}-{counters[code]:03d}", "type": "flow",
                    "title": sc.get("title") or "Scenario", "area": mod, "promise": sc.get("promise", ""), "writes": bool(sc.get("writes")), "steps": steps,
                    "priority": pr if pr in ("P0", "P1", "P2", "P3") else "P2", "preconditions": sc.get("preconditions") or "Logged in with the test account",
                    "test_data": sc.get("test_data") or "none", "expected": sc.get("expected") or sc.get("promise") or "The checks in the last steps pass",
                    "steps_text": S.steps_text(steps), "new": bool(prefix),
                    "variant": S.variant_of(f"{sc.get('title', '')} {sc.get('promise', '')}", sc.get("kind"))})
    if isinstance(brief, dict) and g_total:
        brief["grounding"] = g_total
    return out


def reground_suite(cid):
    """Clean the scenarios already in the suite: every expected word is compared with the real pages (no AI, nothing is run). Returns the counts."""
    d = S.load_json(S.API.cdir(cid) / "discovery.json", None) or {}
    s = S.state(cid)
    before = gen_quality.metrics(s["suite"], d)
    total = {}
    for it in s["suite"]:
        if it.get("type") != "flow" or not it.get("steps"):
            continue
        steps, g = gen_quality.ground(it["steps"], d)
        steps = gen_quality.with_a_check(steps, d)
        for k, v in g.items():
            if isinstance(v, int):
                total[k] = total.get(k, 0) + v
        if steps != it["steps"]:
            it["steps"], it["steps_text"] = steps, S.steps_text(steps)
            it["regrounded"] = int(time.time())
    S.save(cid)
    return {"before": before, "after": gen_quality.metrics(s["suite"], d), "changes": total, "no_ground_truth": not gen_quality.has_ground_truth(d)}


def edge_items(cid, d, have):
    """Edge and boundary scenarios from the fields the explorer saw (no AI). `have` = items already in the suite, so nothing is added twice."""
    seen = {i.get("title") for i in have}
    n = sum(1 for i in have if str(i.get("id", "")).startswith("EDGE-"))
    out = []
    for it in edgegen.make_items(d) + edgegen.make_role_items(d) + edgegen.make_negative_items(d):
        if it["title"] in seen:
            continue
        seen.add(it["title"])                                        # the same page reached two ways gives the same test once
        n += 1
        out.append({"id": f"EDGE-{n}", "tc": f"TC-EDG-{n:03d}", **it, "steps_text": S.steps_text(it["steps"]), "new": False})
    return out


def build_checkpoint(cid):
    """What a cut-off build already finished: {"stage": "explored"|"brief", "at": time} (stage "brief" also keeps the AI's answer). None when there is nothing to reuse."""
    ck = S.state(cid).get("build_ckpt")
    if not ck or time.time() - ck.get("at", 0) > S.BUILD_CKPT_HOURS * 3600 or not (S.API.cdir(cid) / "discovery.json").exists():
        return None
    return ck


def _ckpt(cid, stage, **extra):
    s = S.state(cid)
    s["build_ckpt"] = {"stage": stage, "at": int(time.time()), **extra}
    S.save(cid)


def fault_item(wf):
    """The broken-file check of a staged workflow whose first stage takes files; None when it takes none."""
    if not any(i["kind"] == "file" for i in agents.plan(wf)["inputs"]):
        return None
    return {"id": "AGENT-workflow-fault", "type": "wffault", "title": "Workflow: a broken file at the first stage is caught, not passed on",
            "area": wf["tab"], "entry": wf["id"], "writes": True,
            "expected": "The first stage refuses the broken file or says it cannot be read; the next stage does not start with it"}


# ------------------------------------------------------------------ the checks Atlas has built in (one item each for the whole site)
BUILTIN_ORDER = ("pagecheck", "sitecheck", "controls", "seccheck", "compliance", "authcheck", "signupcheck", "loadcheck", "rolecheck", "revokecheck", "crossbrowser", "visual")
BUILTIN_WHAT = {"pagecheck": "page quality: fits phone and tablet, accessibility, speed (Core Web Vitals), console errors",
                "sitecheck": "site health and browser security: broken links and pictures, headings, https, security headers, cookies",
                "controls": "buttons, links and menus: each one is pressed and what it should do is checked (links open their page, back/forward/up, switchers, tabs; nothing does nothing or ends in an error)",
                "authcheck": "login security: wrong passwords again and again, wrong second-step codes, blocking of guessing (asks permission before it runs)",
                "signupcheck": "sign-up: weak passwords and bad e-mail addresses refused, a real account gets its e-mail (asks permission before it runs)",
                "loadcheck": "load: many people at the same time, the site stays fast and error-free (asks permission before it runs)",
                "rolecheck": "roles: every login opens the screens its role may open and nobody sees more than they should (Atlas asks for a login per role, or makes one by sign-up)",
                "crossbrowser": "cross-browser: pages look and behave the same in Firefox and Safari",
                "visual": "visual comparison: a page that suddenly looks different is caught",
                "seccheck": "security extras: secret keys in the page or scripts, server details in errors, other websites reading data (CORS), the login ends on sign-out, upload boxes refuse program files, floods of requests are slowed down",
                "revokecheck": "access taken away: a turned-off user, or a removed role, loses access at once, also in a login that is already open (you take the access away when asked)",
                "compliance": "privacy and compliance: tracking cookies only after a yes, privacy policy and terms links, full card / Aadhaar / PAN numbers not shown, download own data and delete account, the AI chat says it is an AI"}


def builtin_item(cid, d, kind):
    """The suite item of one built-in check, or None when it cannot be made (no page could be opened; roles without a second login)."""
    shown = [sc for sc in (d or {}).get("screens", []) if not sc.get("error") and sc.get("path")]
    if not shown or kind not in BUILTIN_ORDER:
        return None
    if kind == "pagecheck":
        return {"id": "PAGE-quality", "type": "pagecheck", "title": "Page quality: fits phone and tablet, accessibility (axe-core), Core Web Vitals, load time, console errors", "area": "Whole site",
                "n": min(len(shown), pagecheck.MAX_PAGES), "promise": "every page works on small screens and for screen readers, loads fast and has a clean console"}
    if kind == "sitecheck":
        return {"id": "SITE-health", "type": "sitecheck", "title": "Site health and browser security: broken links, pictures, headings, email fields, phone menu, https, security headers, cookies", "area": "Whole site",
                "n": min(len(shown), sitecheck.MAX_PAGES), "promise": "no link leads nowhere, every picture loads, pages have a heading and a description, and the menu works on a phone; the site uses https, sends the browser-protection headers and keeps its cookies safe"}
    if kind == "controls":
        return {"id": "UI-controls", "type": "controls", "title": "Buttons, links and menus: each one is pressed and what it should do is checked", "area": "Whole site",
                "n": min(len(shown), controls.MAX_PAGES) * 8, "promise": "every link opens its page, back, forward and up go where they should, a switcher shows the chosen item, tabs show their content, and no control does nothing or ends in an error"}
    if kind == "authcheck":
        return {"id": "AUTH-security", "type": "authcheck", "title": "Login security: wrong passwords again and again, and wrong second-step codes", "area": "Whole site",
                "n": authcheck.MAX_WRONG + authcheck.MAX_CODES + 1, "promise": "a wrong password or a wrong code never lets anybody in, never crashes the sign-in, and repeated guessing gets slowed down or blocked"}
    if kind == "signupcheck":
        return dict(S.SIGNUP_ITEM)
    if kind == "loadcheck":
        return dict(S.LOAD_ITEM)
    if kind == "seccheck":
        return dict(S.SEC_ITEM)
    if kind == "compliance":
        return dict(S.COMP_ITEM)
    if kind == "revokecheck":
        return None if (d or {}).get("public") else dict(S.REVOKE_ITEM)          # a site without a login has no access to take away
    if kind == "rolecheck":
        if not S.role_logins(cid, (S.API.creds(S.API.conn(cid)) or ("",))[0]) and len(S.wanted_roles(cid)) < 2:
            return None                                                 # one kind of user and no extra login: nothing to compare
        return {"id": "ROLES-compare", "type": "rolecheck", "title": "Role comparison: every saved user opens the same screens, and nobody sees more than they should", "area": "Whole site",
                "n": min(len(shown), rolecheck.MAX_SCREENS), "promise": "a lower role cannot open admin screens, and no role gains or loses a screen without anyone noticing"}
    if kind == "crossbrowser":
        return {"id": "XB-compare", "type": "crossbrowser", "title": "Cross-browser: pages look and behave the same in Firefox and Safari (WebKit)", "area": "Whole site",
                "n": min(len(shown), crossbrowser.MAX_PAGES) * 2, "promise": "no page works only in Chrome"}
    return {"id": "VIS-compare", "type": "visual", "title": "Visual comparison: pages look the same as last time", "area": "Whole site", "n": min(len(shown), crossbrowser.MAX_PAGES),
            "promise": "an unplanned change in how a page looks is caught"}


def build_suite(cid, progress, resume=False, ask_scope=False):
    """Explore, read the documents with the AI, write the suite. After each slow stage a checkpoint is saved, so a build
    cut off by a restart or a stop goes on from there (resume=True) instead of exploring and paying for the AI again."""
    c = S.API.conn(cid)
    email, pw = S.login_or_ask(cid, c, need_url=True)
    docs0 = S.docs_of(cid)
    S.op_start(cid, "Building your test suite", ["Explore the site like a user (read-only)", "Understand what the site is (what it does, roles, AI, workflows)", f"Read {len(docs0)} document{'s' if len(docs0) != 1 else ''}", "Write test cases from the documents (the AI part)", "Put the test suite together"])
    S.say(cid, "Starting. First I explore the site like a user would (read-only) so I know every page and API.", "text")
    progress("Exploring the site")
    S.op_step(cid, 0, "opening pages and watching which APIs they call")
    _plain = progress

    def progress(m, _p=_plain):                                       # noqa: F811  (keeps the job log AND the banner up to date)
        _p(m)
        S.op_step(cid, 0, str(m)[:90])
    progress.emit, progress.shot = _plain.emit, _plain.shot
    ck = S.build_checkpoint(cid) if resume else None
    if ck:
        S.say(cid, "Going on with the build that was cut off: the site was already explored" + (" and the AI already read the documents" if ck["stage"] == "brief" else "") + ", so that part is not done (or paid for) again.", "text")
    else:
        S.state(cid).pop("build_ckpt", None)
        S._explore(cid, c, progress)
        S._ckpt(cid, "explored")
    d = S.load_json(S.API.cdir(cid) / "discovery.json", None)
    tabs = S.tabs_of(cid, d)
    entries = agents.detect(d["screens"], d["endpoints"])
    one_page = len(d["screens"]) <= 1
    menu_site = any(x.get("via") for x in d["screens"])                 # pages opened by clicking the menu: such sites often load all data in one call, so few calls is normal
    thin = (len(d["screens"]) >= 6 and len(d["endpoints"]) < len(d["screens"]) and not menu_site) or one_page
    S.say(cid, f"Explored: {len(d['screens'])} pages, {len(d['endpoints'])} API calls, {len(entries)} places an agent can be started."
        + (" Only ONE page was found, and its calls look like the login page's own. The login may not have worked, or the site shows no menu. Check the login in the Credentials tab, then explore again. I will not trust this map." if one_page else
           " That is fewer API calls than pages, which usually means the site loaded slowly while I looked. Say “rebuild the suite” to explore again before you rely on this map." if thin else
           (" The pages open by clicking the menu (their address does not change) and share very few API calls, which is normal for a single-page app that loads its data once." if menu_site and len(d["endpoints"]) < len(d["screens"]) else "")), "text",
        **({"buttons": [S.btn("Explore again (rebuild the suite)", "build", "pri")]} if thin else {}))
    S.ask_other_hosts(cid, d)
    brief, docs, read = None, S.docs_of(cid), {}          # read: the documents the AI's brief was really written from
    S.op_step(cid, 0, f"done: {len(d['screens'])} pages, {len(d['endpoints'])} API calls")
    import mapflow, understand as understand_mod
    u = understand_mod.load(S.API.cdir(cid)) if ck and ck["stage"] in ("understood", "brief") else None
    if not u:
        S.op_step(cid, 1, "reading what exploring saw: pages, buttons, forms, API calls, workflow stages")
        try:
            u = mapflow.run_understanding(cid, lambda m: S.op_step(cid, 1, str(m)[:90]), d, docs, entries)
            mapflow.say_understanding(cid, u)
            if not (ck and ck["stage"] == "brief"):
                S._ckpt(cid, "understood")
        except core.JobStopped:
            raise
        except Exception as exc:                                      # noqa: BLE001  (the suite is still built without it)
            S.log_problem(cid, "working out what the site is about", exc)
            u = None
    S.op_step(cid, 1, "done" if u else "skipped: the suite is built from the pages alone")
    if ask_scope and not S.unattended(cid) and not S.state(cid).get("scope") and not (ck and ck["stage"] == "brief"):
        planner.show_scope(cid, d)                                   # the tester ticks what the suite covers; this job ends, their answer starts the next
        S.op_end(cid, True, "Choose what to test in the list below")
        return {"scope": "asked"}
    S.op_step(cid, 2, ", ".join(f"{x['name']} ({max(1, len(x['text']) // 1000)}k characters)" for x in docs) or "no documents: the suite is built from the site only")
    if ck and ck["stage"] == "brief":
        brief, read = ck.get("brief"), ck.get("doc_sig") or {}
    elif brain.available():
        progress("Reading the documents and writing the scenarios")
        S.op_step(cid, 3, "the AI is reading your documents and writing scenarios. This usually takes 1 to 5 minutes: nothing is stuck")
        S.say(cid, f"Now I read {len(docs)} document{'s' if len(docs) != 1 else ''} and write step-by-step scenarios from what they promise. This takes a few minutes: the banner above shows what I am doing.", "text")
        try:
            brief = brain.ask_json(S._brief_prompt(c, d, tabs, docs, entries, understood=understand_mod.brief_text(u) + planner.scope_text(cid)), S.BRIEF_SYSTEM)
            read = {n: h for n, h in S._doc_sig(cid).items() if n in {x["name"] for x in docs}}
            S._ckpt(cid, "brief", brief=brief, doc_sig=read)
        except core.JobStopped:
            raise
        except Exception as exc:                                      # noqa: BLE001
            S.log_problem(cid, "the AI reading the documents for the suite", exc)
            S.say(cid, f"The AI part failed ({S.redact(str(exc), 160)}), so I will build the suite from the site only.", "text")
    else:
        S.say(cid, "The AI part is not available on this computer, so I build the suite from the site only.", "text")
    S.op_step(cid, 4, "grouping API checks and adding the scenarios")
    suite = []
    cases = testgen.make_cases(tabs, public=d.get("public"), keep=S.API.cdir(cid))
    for t in tabs:
        ids = [x["id"] for x in cases if x["tab"] == t["name"]]
        if ids:
            suite.append({"id": f"API-{S.slug(t['name'])}", "type": "api", "title": f"API checks: {t['name']}", "area": t["name"], "cases": ids, "n": len(ids)})
    for t in tabs:
        eps = [e["key"] for f in t["features"] for e in f["endpoints"] if apiagent.testable(e) == ""]
        if eps:
            wc = apiagent.make_cases([e for f in t["features"] for e in f["endpoints"] if e["key"] in eps])
            suite.append({"id": f"APIW-{S.slug(t['name'])}", "type": "apiwrite", "title": f"API create/update tests: {t['name']}", "area": t["name"], "endpoints": eps, "n": len(wc),
                          "writes": True, "promise": "calls that save data refuse bad input politely" + ("" if d.get("public") else " and need a login")})
    for kind in BUILTIN_ORDER:
        it = builtin_item(cid, d, kind)
        if it:
            suite.append(it)
    suite += S._items_from_brief(brief, "", d)
    suite += S.edge_items(cid, d, suite)
    chat = next((e for e in entries if e["kind"] == "chat"), None)
    if chat:
        pl = agents.plan(chat)
        mine = [{"key": f"doc{i}", "label": "From the documents", "text": p["text"], "expect": p.get("expect", "")} for i, p in enumerate((brief or {}).get("agent_prompts", [])[:S.PROMPTS_MAX])]
        base = [{"key": v["key"], "label": v["label"], "text": v["text"], "expect": v.get("expect", "")} for v in pl["variants"] if v.get("on")]
        prompts = (mine + base)[:8]
        suite.append({"id": "AGENT-chat", "type": "agent", "title": f"Agent chat: {chat['label']} ({len(prompts)} prompts)", "area": chat["tab"], "entry": chat["id"], "prompts": prompts})
    for n, wf in enumerate([e for e in entries if e["kind"] == "workflow"][:6]):               # every staged workflow of the site is its own test, not only the first
        suite.append({"id": "AGENT-workflow" if n == 0 else f"AGENT-workflow-{n + 1}", "type": "workflow", "title": f"Workflow: {wf['label'][:70]}", "area": wf["tab"], "entry": wf["id"]})
    first_wf = next((e for e in entries if e["kind"] == "workflow"), None)
    if first_wf and fault_item(first_wf):
        suite.append(fault_item(first_wf))
    try:
        more, said = studio_ext.suite_items(cid, {"c": c, "d": d, "email": email, "pw": pw}, progress)
        suite += more
        if said:
            S.say(cid, said, "text")
    except Exception as exc:                                       # noqa: BLE001
        S.say(cid, f"I could not read the playbooks and roles ({S.redact(str(exc).splitlines()[0] if str(exc) else type(exc).__name__, 140)}). The rest of the suite is ready; say “find playbooks” to try again.", "text")
    s = S.state(cid)
    s["suite"], s["brief"] = suite + explorer_ext.kept(s["suite"]), brief
    s["doc_sig"], s["updates"], s["pending_new"] = read, 0, None          # a document the AI never read counts as new at the next update
    s.pop("build_ckpt", None)                                       # finished: nothing left to go on with
    S.save(cid)
    try:
        S.build_doc_api_items(cid)                                   # API calls the technical document names and the site map does not know
        suite = S.state(cid)["suite"]
    except Exception as exc:                                              # noqa: BLE001
        S.log_problem(cid, "adding the API calls named in the technical document", exc)
        pass
    if brief:
        try:
            S.build_variant_items(cid, progress)                     # every feature gets a positive, a negative and an edge scenario where it can have one
            suite = S.state(cid)["suite"]
        except core.JobStopped:
            raise
        except Exception as exc:                                          # noqa: BLE001
            S.log_problem(cid, "writing the missing positive, negative and edge scenarios", exc)
    if S.state(cid).get("scope"):
        s = S.state(cid)
        full = len(s["suite"])
        s["suite"] = suite = planner.keep_in_scope(cid, s["suite"])
        S.save(cid)
        if full > len(suite):
            S.say(cid, f"I kept the {len(suite)} tests you ticked and left out {full - len(suite)} you did not.", "text")
    S._suite_card(cid, suite, brief)
    try:
        mapflow.say_map(cid)
    except Exception as exc:                                              # noqa: BLE001
        S.log_problem(cid, "checking the suite against every kind of testing", exc)
    if ask_scope and S.state(cid)["suite"] and not S.unattended(cid):
        planner.show(cid)                                             # every written scenario as a tick list: take all, some, or add their own
    return {"items": len(suite)}


def ask_other_hosts(cid, d):
    """The pages use an API on an address of another owner (shop.com asks xyz.onrender.com). It is listed, and tested only after the tester says that it is theirs."""
    c = S.API.conn(cid) or {}
    asked = set(c.get("api_hosts") or []) | set(c.get("not_api_hosts") or [])
    new = [(h, o) for h, o in (d.get("other_hosts") or {}).items() if h not in asked][:4]
    for h, o in new:
        S.say(cid, f"The pages also get data from {h} ({o['calls']} call{'s' if o['calls'] != 1 else ''}, for example {o['example']}). I have not tested it, because its address does not belong to this site. Is it this product's own API, and may I test it?",
            "card", title="An API on another address", lines=[f"Address: {h}", "Yes: I explore the site again and test those calls too (reading only, unless you allow test records).", "No: I leave it alone and never ask again."],
            buttons=[S.btn("Yes, it is ours: test it", "api_host_yes", "pri", host=h), S.btn("No, leave it alone", "api_host_no", host=h)])


def answer_other_host(cid, host, yes):
    c, d = dict(S.API.conn(cid) or {}), S.load_json(S.API.cdir(cid) / "discovery.json", None) or {}
    if host not in (d.get("other_hosts") or {}):
        return False
    key, drop = ("api_hosts", "not_api_hosts") if yes else ("not_api_hosts", "api_hosts")
    c[key] = sorted(set(c.get(key) or []) | {host})
    c[drop] = [h for h in c.get(drop) or [] if h != host]
    S.API.save_conn(c)
    S.audit(cid, "api_host_allowed" if yes else "api_host_refused", host, "tester")
    S.say(cid, f"OK: {host} belongs to this product. Press “Rebuild the suite” and I test its calls too." if yes else f"OK: I leave {host} alone.", "text", **({"buttons": [S.btn("Rebuild the suite", "build", "pri")]} if yes else {}))
    return True


def _explore(cid, c, progress):
    """Look at the site (read-only). A temporary network problem is retried; a wrong password is not."""
    for w in (0,) + S.RETRY_WAITS:
        if w:
            S.say(cid, f"The site did not answer. Trying again in {w} seconds.", "text")
            S._nap(cid, w)
        try:
            return S.API.do_discover(c, False, True)(progress)
        except Exception as exc:                                       # noqa: BLE001
            if not S.TRANSIENT.search(str(exc)) or w == S.RETRY_WAITS[-1]:
                raise


def _api_note(cid, api_groups):
    """'0 API groups' alone reads like 'no API found'. When exploring did see calls, say what they were and why none became a check."""
    eps = S.load_json(S.API.cdir(cid) / "discovery.json", {}).get("endpoints") or []
    if api_groups or not eps:
        return []
    names = ", ".join(sorted({e["path"].split("?")[0].rstrip("/").rsplit("/", 1)[-1] or e["path"] for e in eps})[:6])
    if all(str(e.get("method", "GET")).upper() != "GET" for e in eps):
        why = "all of them are POST calls (the page sending something in the background, such as tracking or cookie consent). Testing them would write data on the site, so I made no API check. Add the API document and I write them with care"
    else:
        why = "none of them could be turned into a safe check. Add the API document and I write them from it"
    return [f"APIs: while exploring I saw {len(eps)} call{'s' if len(eps) != 1 else ''} ({names}); {why}."]


def _suite_card(cid, suite, brief):
    n = {k: sum(1 for i in suite if i["type"] == k) for k in ("api", "flow", "agent", "workflow")}
    checks = sum(i.get("n", 0) for i in suite if i["type"] == "api")
    gaps, has_docs = S.real_gaps(cid, brief)
    S.say(cid, "Your test suite is ready.", "card", title="Test suite",
        lines=([brief["summary"]] if brief and brief.get("summary") else [])
        + S._api_note(cid, n["api"])
        + [f"{n['api']} API groups ({checks} checks), {n['flow']} step-by-step scenarios, {n['agent']} agent chat test, {n['workflow']} staged workflow" + (f", {sum(1 for i in suite if i['type'] == 'playbook')} playbook runs (each asks before it spends money)" if any(i["type"] == "playbook" for i in suite) else "")]
        + ([f"Checked every expected word against the real pages: {brief['grounding'].get('kept', 0)} confirmed, {brief['grounding'].get('converted', 0) + brief['grounding'].get('fixed', 0)} corrected, {brief['grounding'].get('dropped', 0)} removed because the page never shows them"]
           if brief and brief.get("grounding", {}).get("checked") else [])
        + [f"{i + 1}. {x['title']}" for i, x in enumerate(suite)][:40]
        + ([f"Not covered yet ({'from the documents' if has_docs else 'my own list from exploring the site; no documents were given'}): {g}" for g in gaps] if brief else [])
        + ["You can start everything, or tell me what to test, for example: “test the Rules tab” or “check the new features”."],
        buttons=[S.btn("Start testing everything", "run", "pri"), S.btn("Documents versus the application", "gap_report"), S.btn("Rebuild the suite", "build")])


def _screen_keys(d):
    return {s["path"]: s["name"] for s in d.get("screens", [])}


def _ep_keys(d):
    return {f"{e['method']} {e['path']}" for e in d.get("endpoints", [])}


def check_changes(cid, progress):
    c = S.API.conn(cid)
    email, pw = S.login_or_ask(cid, c)
    f = S.API.cdir(cid) / "discovery.json"
    old = S.load_json(f, None)
    if not old:
        S.say(cid, "I have no earlier picture of this site to compare with. Build the test suite first.", "text", buttons=[S.btn("Build my test suite", "build", "pri")])
        return {}
    S.say(cid, "Looking at the site again (read-only) to see what changed since the suite was built.", "text")
    S.save_json(S.API.cdir(cid) / "discovery.prev.json", old)
    S._explore(cid, c, progress)
    new = S.load_json(f, None)
    dff = impact.diff(old, new)
    s = S.state(cid)
    pend = _note_new(s, dff, new)
    S.save(cid)                                                      # kept until its tests are written: the next look compares with this one
    if not impact.total(dff):
        waiting = len(pend.get("pages", {})) + len(pend.get("eps", []))
        if waiting:
            S.say(cid, f"Nothing changed since my last look, but {waiting} new page(s) or API call(s) found earlier still have no tests.", "text",
                  buttons=[S.btn("Test the new things", "test_new", "pri"), S.btn("Not now", "not_now")])
        else:
            S.say(cid, "Nothing new: the pages and APIs are the same as when the suite was built.", "text")
        return {"changes": 0}
    tabs = S.tabs_of(cid, new)
    cmap = {x["id"]: x["endpoint"] for x in testgen.make_cases(tabs, public=new.get("public"), keep=S.API.cdir(cid))}
    hit = impact.impacted(S.state(cid)["suite"], dff, cmap)
    lines = ([f"New page: {n} ({p})" for p, n in dff["added_pages"].items()] + [f"Page not found anymore: {n} ({p})" for p, n in dff["gone_pages"].items()]
             + [f"Page changed: {v['name']} ({p}): " + impact._page_reason(v)[9:-1] for p, v in dff["changed_pages"].items()]
             + [f"New API call: {k}" for k in dff["added_eps"][:25]] + [f"API call removed: {k}" for k in dff["gone_eps"][:15]] + [f"API call changed: {k}: " + impact._ep_reason(v)[9:-1] for k, v in list(dff["changed_eps"].items())[:15]])
    if hit:
        lines += [f"Existing test affected: {h['title']}: {h['reasons'][0]}" for h in hit[:12]]
    new_n = len(dff["added_pages"]) + len(dff["added_eps"])
    S.say(cid, "I found changes.", "card", title=f"{new_n} new things, {len(dff['gone_pages']) + len(dff['gone_eps'])} gone, {len(dff['changed_pages']) + len(dff['changed_eps'])} changed · {len(hit)} existing tests affected", lines=lines,
        buttons=([S.btn("Test the new things" + (" and the affected tests" if hit else ""), "test_new", "pri")] if new_n else []) + ([S.btn("Re-test the affected tests", "retest_impacted", "" if new_n else "pri")] if hit else []) + [S.btn("Not now", "not_now")])
    _note_new(s, dff, new, [h["id"] for h in hit])
    S.save(cid)
    return {"changes": impact.total(dff), "impacted": len(hit)}


def _note_new(s, dff, d, impacted=()):
    """Merge what a comparison found into what still waits for its tests (never overwrite it). A page or call leaves the list only when
    its tests were written (build_new_items) or the site no longer has it. Returns the list."""
    old = s.get("pending_new") or {}
    pages = {p: n for p, n in {**(old.get("pages") or {}), **dff["added_pages"]}.items() if p in _screen_keys(d)}
    eps = [k for k in dict.fromkeys([*(old.get("eps") or []), *dff["added_eps"]]) if k in _ep_keys(d)]
    hit = list(dict.fromkeys([*(old.get("impacted") or []), *impacted]))
    s["pending_new"] = {"pages": pages, "eps": eps, "gone": dff["gone_pages"], "impacted": hit} if pages or eps or hit else None
    return s["pending_new"] or {}


def _has_test(suite, d, path):
    """Does a scenario really open this page: by its address, or by clicking the menu entry that shows it?"""
    via = next((x.get("via") for x in d.get("screens", []) if x.get("path") == path), "")
    bare = lambda v: re.sub(r"[?#].*$", "", str(v or "")).rstrip("/") or "/"               # noqa: E731
    return any(st.get("do") == "goto" and (st.get("value") == path or "#" not in path and bare(st.get("value")) == bare(path)) or via and st.get("do") == "click" and st.get("target") == via
               for i in suite if i.get("type") == "flow" for st in i.get("steps") or [])


def build_new_items(cid, progress, new_docs=()):
    """Scenarios and API checks for only what is new, appended to the suite for good (earlier additions stay as normal tests). Each update gets its own id prefix (U1-, U2-, …)."""
    s = S.state(cid)
    pend = s.get("pending_new") or {}
    c = S.API.conn(cid)
    d = S.load_json(S.API.cdir(cid) / "discovery.json", None)
    tabs = S.tabs_of(cid, d)
    entries = agents.detect(d["screens"], d["endpoints"])
    n = s["updates"] = s.get("updates", 0) + 1
    prefix = f"U{n}-"
    for i in s["suite"]:
        i["new"] = False                                              # what an earlier update added is a normal test now
    new_items = []
    eps = set(pend.get("eps", []))
    every = [x for x in testgen.make_cases(tabs, public=d.get("public"), keep=S.API.cdir(cid)) if x["endpoint"] in eps]
    have_cases = {k for i in s["suite"] if i["type"] == "api" for k in i.get("cases", [])}
    cases = [x for x in every if x["id"] not in have_cases]                 # an earlier try may have added them already
    written = False                                                        # did the AI answer with scenarios?
    if cases:
        new_items.append({"id": f"{prefix}API", "type": "api", "title": f"API checks: {len(cases)} new calls", "area": "new", "cases": [x["id"] for x in cases], "n": len(cases), "new": True})
    focus = "\n".join([f"- new page {n_} at {p}" for p, n_ in pend.get("pages", {}).items()] + [f"- new API call {k}" for k in sorted(eps)[:20]] + [f"- new document {x}" for x in new_docs])
    if focus and brain.available():
        progress("Writing scenarios for the new things")
        try:
            docs = [x for x in S.docs_of(cid) if x["name"] in set(new_docs)]          # only a NEW document is sent to the AI again: the old ones were read when the suite was built
            brief = brain.ask_json(S._brief_prompt(c, d, tabs, docs, entries, focus), S.BRIEF_SYSTEM)
            have = [gen_quality.signature(i.get("steps", [])) for i in s["suite"] if i["type"] == "flow"]
            titles = {str(i["title"]).strip().lower() for i in s["suite"]}
            ideas = S._items_from_brief(brief, prefix, d)
            written = bool(ideas)
            for it in ideas:
                if str(it["title"]).strip().lower() in titles or any(gen_quality.similar(gen_quality.signature(it.get("steps", [])), h) for h in have):
                    continue                                              # the AI wrote a journey the suite already has
                new_items.append({**it, "new": True})
        except core.JobStopped:
            raise
        except Exception as exc:                                      # noqa: BLE001
            S.say(cid, f"The AI part could not write scenarios for the new things ({S.redact(str(exc), 120)}); I test their APIs only, and try again at the next update.")
    s["suite"] += new_items
    if written:
        sig = S._doc_sig(cid)
        s["doc_sig"] = {**(s.get("doc_sig") or {}), **{x: sig[x] for x in new_docs if x in sig}}
    if pend:                                                               # what now has its tests leaves the list; the rest waits for the next try
        pages = {p: n_ for p, n_ in (pend.get("pages") or {}).items() if not (written and _has_test(s["suite"], d, p))}
        left = [k for k in pend.get("eps") or [] if not written and not any(x["endpoint"] == k for x in every)]
        s["pending_new"] = {**pend, "pages": pages, "eps": left} if pages or left or pend.get("impacted") else None
    S.save(cid)
    S.say(cid, f"I added {len(new_items)} new test item{'s' if len(new_items) != 1 else ''} for the new things and start them now.", "text")
    return [i["id"] for i in new_items]


def _doc_sig(cid):
    import hashlib
    return {d["name"]: hashlib.md5(str(d.get("text", "")).encode("utf-8", "ignore")).hexdigest()[:12] for d in S.docs_of(cid)}


def _best_label(was, added):
    import difflib
    if len(added) == 1:
        return added[0]
    best = max(added, key=lambda a: difflib.SequenceMatcher(None, was.lower(), a.lower()).ratio(), default="")
    return best if best and difflib.SequenceMatcher(None, was.lower(), best.lower()).ratio() >= 0.6 else ""


def apply_site_changes(suite, dff):
    """No AI. A button or label that was renamed on a page is renamed in the steps of the existing tests that use it on that page; a test that opens a page that is gone is
    flagged. Returns (changed, stale): changed = [{item, was, now}], stale = [item ids]."""
    changed, stale = [], []
    renames = {p: {w: S._best_label(w, v["added"]) for w in v["removed"] if v["added"]} for p, v in dff["changed_pages"].items()}
    renames = {p: {w: n for w, n in m.items() if n} for p, m in renames.items()}
    gone = {S.norm_path(p) for p in dff["gone_pages"]}
    for it in suite:
        if it.get("type") != "flow":
            continue
        cur, hit, was_stale = "", [], None
        for st in it.get("steps", []):
            if st.get("do") == "goto":
                cur = S.norm_path(str(st.get("value") or ""))
                if cur in gone:
                    was_stale = cur
            m = renames.get(cur) or {}
            for f in ("target", "value"):
                v = st.get(f)
                if isinstance(v, str) and v in m and st.get("do") in ("click", "expect_text", "expect_visible", "fill", "expect_no_text"):
                    hit.append({"item": it["id"], "was": v, "now": m[v], "title": it["title"]})
                    st[f] = m[v]
        if hit:
            it["steps_text"] = S.steps_text(it["steps"])
            it["updated"] = True
            changed += hit
        it["stale"] = f"The page {was_stale} is not on the site any more." if was_stale else ""
        if was_stale:
            stale.append(it["id"])
    return changed, stale


def _ran_before(cid):
    return any(r.get("scope") == "all" for r in S._runs_old_to_new(cid))


def update_suite(cid, progress):
    """“Rebuild” without starting again: look at the site again (no AI), keep every test, rename what was renamed, flag what points to a page that is gone, and write tests
    (AI) only for what is new on the site or in a new document. Nothing new = no AI call at all."""
    s = S.state(cid)
    old = S.load_json(S.API.cdir(cid) / "discovery.json", None)
    if not s["suite"] or not old:
        return S.build_suite(cid, progress)                              # nothing to update yet: the first build is the full one
    c = S.API.conn(cid)
    email, pw = S.login_or_ask(cid, c, need_url=True)
    S.op_start(cid, "Updating your test suite", ["Look at the site again (read-only)", "Compare it with the suite", "Write tests only for what is new"])
    S.say(cid, "I look at the site again, read-only, and compare it with what I already know. Every test you have stays; I only add what is new and fix what changed.", "text")
    S.op_step(cid, 0, "opening pages and watching which APIs they call")
    S.save_json(S.API.cdir(cid) / "discovery.prev.json", old)
    try:
        S._explore(cid, c, progress)
    finally:                                                             # what is new is noted even when Stop is pressed: the next look no longer sees it as new
        new = S.load_json(S.API.cdir(cid) / "discovery.json", None) or old
        dff = impact.diff(old, new)
        pend = _note_new(s, dff, new)
        S.save(cid)
    S.op_step(cid, 1, "comparing")
    sig = S._doc_sig(cid)
    new_docs = sorted(n for n, h in sig.items() if (s.get("doc_sig") or {}).get(n) != h)
    changed, stale = S.apply_site_changes(s["suite"], dff)
    had = {x["id"] for x in s["suite"]}
    S.prune_generated(cid)
    S.refresh_api_items(cid)
    new_n = len(pend.get("pages", {})) + len(pend.get("eps", []))          # found now, and found earlier with no tests yet
    added = []
    ai_before = brain.USAGE["calls"]
    if new_n or new_docs:
        S.op_step(cid, 2, f"{new_n} new thing(s)" + (f", {len(new_docs)} new document(s)" if new_docs else ""))
        added = S.build_new_items(cid, progress, new_docs)
    if any(x["type"] in ("pagecheck", "sitecheck") for x in s["suite"]):         # checks added to Atlas after this suite was built: no AI needed
        have = {x["type"] for x in s["suite"]}
        for kind in ("controls", "seccheck", "compliance", "authcheck", "signupcheck", "loadcheck", "rolecheck", "revokecheck"):
            it = builtin_item(cid, new, kind) if kind not in have else None
            if it:
                s["suite"].append({**it, "new": True})
    if not any(x["type"] == "wffault" for x in s["suite"]):                 # the broken-file check was added to Atlas after this suite was built
        wf = next((x for x in s["suite"] if x["type"] == "workflow"), None)
        e = S._entry(cid, wf["entry"])[0] if wf else None
        it = fault_item(e) if e else None
        if it:
            s["suite"].append({**it, "new": True})
    if s.get("scope"):                                                      # what the tester left unticked does not come back by updating
        keep = {x["id"] for x in planner.keep_in_scope(cid, [x for x in s["suite"] if x["id"] not in had])}
        s["suite"] = [x for x in s["suite"] if x["id"] in had or x["id"] in keep]
        added = [i for i in added if i in had or i in keep]
    s["doc_sig"] = {n: h for n, h in (s.get("doc_sig") or {}).items() if n in sig}          # a document counts as read only once its tests were written
    touched = sorted({x["item"] for x in changed})
    s["last_update"] = {"at": int(time.time()), "added": added, "changed": touched, "stale": stale}
    S.save(cid)
    import mapflow, understand as understand_mod
    if new_n or new_docs or not understand_mod.load(S.API.cdir(cid)):             # the picture of the site changes only when the site or the documents did
        try:
            mapflow.say_understanding(cid, mapflow.run_understanding(cid, progress, new, use_ai=bool(new_n or new_docs)))       # nothing new = no AI call
        except core.JobStopped:
            raise
        except Exception as exc:                                              # noqa: BLE001
            S.log_problem(cid, "working out what the site is about", exc)
    S.op_end(cid, True)
    ai = brain.USAGE["calls"] - ai_before
    lines = []
    if added:
        lines.append(f"{len(added)} new test item{'s' if len(added) != 1 else ''} added for {new_n} new thing{'s' if new_n != 1 else ''} on the site" + (f" and {len(new_docs)} new document{'s' if len(new_docs) != 1 else ''}" if new_docs else "") + ".")
    for x in changed[:8]:
        lines.append(f"Updated: {x['title'][:60]}: “{x['was']}” is now called “{x['now']}” on the page.")
    if len(changed) > 8:
        lines.append(f"…and {len(changed) - 8} more renamed labels.")
    if stale:
        lines.append(f"{len(stale)} test{'s' if len(stale) != 1 else ''} open a page that is not on the site any more: {', '.join(stale[:6])}. They are kept; look at them before the next run.")
    if dff["gone_eps"]:
        lines.append(f"{len(dff['gone_eps'])} API call{'s' if len(dff['gone_eps']) != 1 else ''} not seen any more (their checks will say so).")
    pend = s.get("pending_new") or {}
    unread = [n for n, h in sig.items() if s["doc_sig"].get(n) != h]
    if pend.get("pages") or pend.get("eps") or unread:
        what = [f"{len(v)} {w}" for v, w in ((pend.get("pages"), "new page(s)"), (pend.get("eps"), "new API call(s)"), (unread, "new or changed document(s)")) if v]
        lines.append("Still without tests: " + ", ".join(what) + ". They stay on my list; update the suite again to write their tests (it needs the AI).")
    if not lines:
        lines = ["Nothing is new or changed: the suite is up to date."]
    lines.append(f"{len(s['suite'])} test items in the suite now. AI use: {ai} call{'s' if ai != 1 else ''}" + (" (nothing new to write)." if not ai else "."))
    ids = added + [i for i in touched if i not in added]
    gaps = S.variant_gaps(cid)
    if gaps:
        lines.append(f"{len(gaps)} feature{'s' if len(gaps) != 1 else ''} still miss a positive, a negative or an edge scenario (for example {gaps[0]['name']}: {', '.join(gaps[0]['missing'])}). "
                     "Press the button to write only those (one AI call).")
    S.say(cid, "The suite is updated.", "card", title="Suite updated", lines=lines,
        buttons=([S.btn("Run the new and changed tests", "run_updated", "pri")] if ids else []) + [S.btn("Re-run the whole suite", "run", "" if ids else "pri")]
                + ([S.btn("Write the missing positive, negative and edge scenarios", "variants")] if gaps else []) + [S.btn("Start over (rebuild everything)", "build_fresh")])
    if new_n or new_docs:
        try:
            mapflow.say_map(cid)
        except Exception as exc:                                              # noqa: BLE001
            S.log_problem(cid, "checking the suite against every kind of testing", exc)
    return {"added": len(added), "changed": len(changed), "stale": len(stale), "ai_calls": ai}


def _gap_file(cid):
    return S.API.cdir(cid) / "gap_report.json"


def gap_report_of(cid):
    return S.load_json(S._gap_file(cid), None)


def _gap_prompt(c, d, suite, docs):
    screens = "\n".join(f"- {x['name']}  {x['path']}" for x in d.get("screens", [])[:80])
    items = "\n".join(f"- {i['id']} | {i.get('tc', '')} | {i['title']} | area: {i.get('area', '')} | checks: {i.get('promise', '')}" for i in suite[:90])
    return f"""Product: {c['name']} ({c['url']}).

SITE MAP (pages found by exploring the {"site as a visitor: it has NO login, so never write a sign-in step or a “logged in” precondition" if d.get("public") else "logged-in site"}):
{screens}

TEST ITEMS (what the suite tests today):
{items or '(none)'}

DOCUMENTS:
{docs_mod.pack(docs)}

List every feature, page or flow the DOCUMENTS describe, and compare each with the site. Return JSON:
{{"features": [   // at most 40, in the order of the documents
   {{"name": "short plain name", "document": "which document or section describes it", "screen": "the exact path from the SITE MAP that shows this feature, or null if no page matches",
     "covered_by": ["ids of TEST ITEMS that really test this feature; empty list if none"], "note": "one short plain sentence"}} ]}}"""


def docs_vs_app(cid, progress):
    c = S.API.conn(cid)
    d = S.load_json(S.API.cdir(cid) / "discovery.json", None)
    docs = S.docs_of(cid)
    if not d:
        S.say(cid, "I have no picture of the site yet. Build the test suite first.", "text", buttons=[S.btn("Build my test suite", "build", "pri")])
        return {}
    suite = S.state(cid)["suite"]
    paths = {x["path"]: x["name"] for x in d.get("screens", [])}
    feats = []
    if docs and brain.available():
        progress("Comparing the documents with the application")
        r = brain.ask_json(S._gap_prompt(c, d, suite, docs), S.GAP_SYSTEM, timeout=300)
        ids = {i["id"] for i in suite}
        for f in (r.get("features") or [])[:40]:
            name = (f.get("name") or "").strip()
            if not name:
                continue
            scr = f.get("screen") if f.get("screen") in paths else None
            cov = [i for i in (f.get("covered_by") or []) if i in ids]
            feats.append({"name": name, "document": f.get("document", ""), "screen": scr, "screen_name": paths.get(scr, ""), "covered_by": cov, "note": f.get("note", ""),
                          "status": "missing_in_app" if not scr else ("tested" if cov else "not_tested")})
    used = {f["screen"] for f in feats if f["screen"]}
    if feats:
        undocumented = [{"path": p, "name": n} for p, n in paths.items() if p not in used and p not in ("/", "/login")]
    else:                                                   # no AI or no documents: a plain word check only
        text = " ".join(x.get("text", "") for x in docs).lower()
        undocumented = [{"path": p, "name": n} for p, n in paths.items() if docs and not any(w in text for w in re.findall(r"[a-z]{4,}", n.lower()))]
    rep = {"at": int(time.time()), "features": feats, "undocumented": undocumented, "docs": [x["name"] for x in docs], "pages": len(paths),
           "counts": {k: sum(1 for f in feats if f["status"] == k) for k in ("tested", "not_tested", "missing_in_app")}}
    S.save_json(S._gap_file(cid), rep)
    n = rep["counts"]
    if not feats:
        why = "There are no documents yet, so there is nothing to compare." if not docs else "The AI part is not available on this computer, so I could only do a word check."
        S.say(cid, why, "card", title="Documents versus the application", lines=[f"{len(undocumented)} page(s) of the site are not mentioned in the documents: " + ", ".join(u["name"] for u in undocumented[:10])] if undocumented else [why])
        return rep
    lines = [f"The documents describe {len(feats)} features: {n['tested']} are tested, {n['not_tested']} exist on the site but have no test, {n['missing_in_app']} were not found on the site."]
    lines += [f"No test yet: {f['name']} ({f['screen_name']})" for f in feats if f["status"] == "not_tested"][:10]
    lines += [f"In the documents but not found on the site: {f['name']}. Ask the team: removed, renamed, or not built?" for f in feats if f["status"] == "missing_in_app"][:10]
    lines += [f"On the site but not in the documents: {u['name']} ({u['path']})" for u in undocumented[:8]]
    S.say(cid, "Here is how the documents and the real application compare.", "card", title="Documents versus the application", lines=lines,
        buttons=([S.btn("Write tests for the untested features", "gap_tests", "pri")] if n["not_tested"] else []) + [S.btn("Start testing everything", "run")])
    return rep


def build_gap_items(cid, progress):
    """Scenarios only for the documented features that exist on the site but have no test yet; appended to the suite."""
    s = S.state(cid)
    rep = S.gap_report_of(cid) or {}
    todo = [f for f in rep.get("features", []) if f["status"] == "not_tested"]
    if not todo:
        S.say(cid, "Every documented feature that exists on the site already has a test.", "text")
        return []
    c = S.API.conn(cid)
    d = S.load_json(S.API.cdir(cid) / "discovery.json", None)
    tabs = S.tabs_of(cid, d)
    entries = agents.detect(d["screens"], d["endpoints"])
    focus = "\n".join(f"- {f['name']} (page {f['screen']}; the documents say: {f['note'] or f['document']})" for f in todo[:20])
    progress("Writing tests for the untested features")
    brief = brain.ask_json(S._brief_prompt(c, d, tabs, S.docs_of(cid), entries, focus), S.BRIEF_SYSTEM)
    new_items = S._items_from_brief(brief, "GAP-", d)
    # earlier gap tests stay as they are: their results and bugs hang on the id, so no id is ever given to another test
    titles = {i.get("title") for i in s["suite"] if str(i["id"]).startswith("GAP-")}
    used = {k: {i.get(k) for i in s["suite"]} for k in ("id", "tc")}
    fresh = [i for i in new_items if i["title"] not in titles]
    for i in fresh:
        i["new"] = True
        for k in ("id", "tc"):
            first, n = i[k], 1
            while i[k] in used[k]:
                n += 1
                i[k] = f"{first}-{n}"
            used[k].add(i[k])
    if not fresh:
        S.say(cid, "The tests for these features are already in the suite, so I wrote no new ones.", "text")
        return []
    s["suite"] = s["suite"] + fresh
    S.save(cid)
    S.say(cid, f"I wrote {len(fresh)} new test case{'s' if len(fresh) != 1 else ''} for the untested features and start them now.", "text")
    return [i["id"] for i in fresh]


VARIANT_KINDS = ("positive", "negative", "edge")
VARIANT_ROUND = 20             # features per AI round


def variant_gaps(cid, retry=False):
    """Features (or, before Atlas has worked the site out, modules) whose browser scenarios lack a positive, a negative or an edge case:
    [{key, name, where, missing}]. A kind already asked for once is not asked again (no token is spent twice on it) unless retry is set."""
    s = S.state(cid)
    flows = {i["id"] for i in s["suite"] if i["type"] == "flow"}
    rows = [r for r in S.structured(cid, with_api=False) if r.get("item") in flows]
    have = collections.defaultdict(set)
    feats = caseinfo.features(cid, S.API.cdir(cid))
    if feats:
        for r in rows:
            if r.get("feature_id"):
                have[r["feature_id"]].add(r.get("variant") or "positive")
        groups = [(f["id"], f["name"], ", ".join(sorted(f["paths"]))[:160] or f["what"][:160]) for f in feats]
    else:
        for r in rows:
            have["area:" + str(r.get("module") or "")].add(r.get("variant") or "positive")
        groups = [("area:" + m, m, "") for m in sorted({str(r.get("module") or "") for r in rows} - {""})]
    tried = s.get("variant_tried") or {}
    out = []
    for key, name, where in groups:
        miss = [v for v in VARIANT_KINDS if v not in have[key] and (retry or v not in tried.get(key, []))]
        if miss:
            out.append({"key": key, "name": name, "where": where, "missing": miss})
    return out


def _next_tc(suite, code):
    nums = [int(m.group(1)) for i in suite for m in [re.search(rf"(?:^|-)TC-{re.escape(code)}-(\d+)$", str(i.get("tc") or ""))] if m]
    return max(nums, default=0) + 1


def build_variant_items(cid, progress, retry=False):
    """One AI round that writes only the MISSING kinds (positive / negative / edge) for the features that lack them, appended to the suite.
    Nothing already in the suite is changed or written again. Returns the new item ids."""
    gaps = variant_gaps(cid, retry)[:VARIANT_ROUND]
    if not gaps or not brain.available():
        return []
    s = S.state(cid)
    c = S.API.conn(cid)
    d = S.load_json(S.API.cdir(cid) / "discovery.json", None) or {}
    tabs = S.tabs_of(cid, d)
    entries = agents.detect(d.get("screens", []), d.get("endpoints", []))
    lines = "\n".join(f"- {g['name']}" + (f" (pages {g['where']})" if g["where"] else "") + f": write {' and '.join(g['missing'])}" for g in gaps)
    focus = ("Each feature below is missing some kinds of scenario. Write ONLY the missing kinds, one scenario for each, and set \"area\" to the feature name EXACTLY as it is written here. "
             "positive = the normal, correct use; negative = wrong or missing input, or something the user may not do, ending with a check of the refusal message the page really shows; "
             "edge = very long text, special characters, the smallest or largest value, an empty list, a duplicate. "
             "Leave a kind out only when the feature has nothing a person can type, choose or press for it. "
             "Never write a scenario that signs in with a wrong password, asks for a password reset or creates an account: Atlas has separate checks for those that run only with the tester's permission.\n" + lines)
    progress("Writing the missing positive, negative and edge scenarios")
    brief = brain.ask_json(S._brief_prompt(c, d, tabs, S.docs_of(cid), entries, focus), S.BRIEF_SYSTEM)
    want = {g["name"].strip().lower(): g for g in gaps}
    old_sigs = [gen_quality.signature(i.get("steps") or []) for i in s["suite"] if i["type"] == "flow"]
    n = max([int(m.group(1)) for i in s["suite"] for m in [re.match(r"VAR-(\d+)$", str(i["id"]))] if m], default=0)
    got, new_items = set(), []
    for it in S._items_from_brief(brief, "VAR-", d):
        g = want.get(str(it.get("area") or "").strip().lower())
        sig = gen_quality.signature(it["steps"])
        if not g or it["variant"] not in g["missing"] or (g["key"], it["variant"]) in got or any(gen_quality.similar(sig, o) for o in old_sigs):
            continue                                              # only what was asked for, once, and never a journey the suite already has
        got.add((g["key"], it["variant"]))
        old_sigs.append(sig)
        n += 1
        code = S._module_code(it["area"])
        it.update({"id": f"VAR-{n}", "tc": f"TC-{code}-{_next_tc(s['suite'] + new_items, code):03d}", "new": True})
        if g["key"].startswith("FEAT-"):
            it["feature_id"] = g["key"]                           # written for this feature: the Requirement column says so
        new_items.append(it)
    tried = s.setdefault("variant_tried", {})
    for g in gaps:
        tried[g["key"]] = sorted(set(tried.get(g["key"], [])) | set(g["missing"]))
    s["suite"] += new_items
    S.save(cid)
    left = sum(len(g["missing"]) for g in gaps) - len(new_items)
    S.say(cid, f"I wrote {len(new_items)} missing scenario{'s' if len(new_items) != 1 else ''} (positive, negative or edge) for {len({k for k, _ in got})} feature{'s' if len({k for k, _ in got}) != 1 else ''}."
          + (f" For {left} more, the feature has nothing to type or choose, or the scenario would repeat one the suite already has." if left > 0 else ""), "text",
          buttons=[S.btn("Run them now", "run_items", "pri", ids=[i["id"] for i in new_items])] if new_items else [])
    return [i["id"] for i in new_items]


def build_negative_items(cid, progress):
    """A second AI round only for NEGATIVE scenarios (bad, missing or oversized input, wrong order, wrong user) on the forms and pages the explorer found."""
    s = S.state(cid)
    c = S.API.conn(cid)
    d = S.load_json(S.API.cdir(cid) / "discovery.json", None) or {}
    tabs = S.tabs_of(cid, d)
    entries = agents.detect(d.get("screens", []), d.get("endpoints", []))
    forms = S.forms_text(d) or "(no forms were seen: use the pages and their buttons)"
    focus = ("Write ONLY negative scenarios (kind: negative), at least 12, about what should be REFUSED: a required field left empty, a value in the wrong format, a value that is too long or too short, "
             "a duplicate name, an action in the wrong order, a page the user must not reach. Each scenario ends with a check of the refusal message the page REALLY shows. "
             f"Forms and fields found on the site:\n{forms}")
    progress("Writing negative scenarios")
    brief = brain.ask_json(S._brief_prompt(c, d, tabs, S.docs_of(cid), entries, focus), S.BRIEF_SYSTEM)
    new_items = S._items_from_brief(brief, "NEG-", d)
    for i in new_items:
        i["new"], i["variant"] = True, "negative"
    s["suite"] = [i for i in s["suite"] if not str(i["id"]).startswith("NEG-")] + new_items
    S.save(cid)
    S.say(cid, f"I wrote {len(new_items)} negative scenarios (things the product must refuse).", "text")
    return [i["id"] for i in new_items]
