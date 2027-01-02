"""One compliance report for a project: every Atlas check placed against the rule lists people ask about
(OWASP Top 10 for websites, OWASP Top 10 for AI apps, privacy laws such as India's DPDP Act and the EU GDPR,
WCAG 2.1 accessibility, and rules for AI answers).

For each rule it says what Atlas found: a problem (with the bug numbers), passed, not run yet, skipped (and why),
or "a person checks" when Atlas has no test for it. Atlas is not a lawyer or an auditor: this report shows what
was tested and what was found; a person decides whether the product complies."""
import io
import re
import time
from collections import Counter

import caseinfo
import checked
import store
import xlsxkit

NOTE = ("Atlas is not a lawyer or an auditor. This report shows which rules Atlas tested on this project and what it found. "
        "A person must decide whether the product complies, and must check the rules marked “A person checks”.")

DONE_BUG = ("fixed", "verified", "closed")

# (group, reference, rule in plain words, what Atlas does, evidence)
# evidence keys: types = test types that check it; syms = problem codes that count as a problem; ai = {AI run kind: [row keys or key prefixes]};
#                person = why a person must check it (no Atlas test)
GROUPS = [
    ("web", "Website security (OWASP Top 10, 2021)"),
    ("ai", "AI app security (OWASP Top 10 for AI apps, 2025)"),
    ("privacy", "Privacy and personal data (India DPDP Act 2023, EU GDPR)"),
    ("access", "Accessibility (WCAG 2.1, levels A and AA)"),
    ("aiuse", "Rules for AI answers"),
]

CONTROLS = [
    # ---------------------------------------------------------------- website security
    ("web", "A01", "Each user sees only their own data and screens",
     "Signs in as each saved user and compares the screens; opens one user's record links as another user; checks that a signed-out session stops working.",
     {"types": ("rolecheck", "seccheck"), "syms": ("x_session", "w_noauth", "auth_open"),
      "needs": (("rolecheck",), "comparing the screens of the saved users did not run")}),
    ("web", "A02", "Data travels encrypted and cookies are protected",
     "Checks https, the Strict-Transport-Security header, mixed http content, cookie flags, and secrets left in the page or its scripts.",
     {"types": ("sitecheck", "seccheck"), "syms": ("s_https", "s_hsts", "s_mixed", "s_cookie", "x_secret")}),
    ("web", "A03", "Typed text cannot run as code (injection)",
     "Sends unusual and harmful text in forms and API calls and checks that it is refused or shown as plain text, not run.",
     {"types": ("apiwrite", "typed", "aisec"), "syms": ("w_reflect", "w_crash"),              # "typed": only scenarios that really type hostile text (see build)
      "needs": (("apiwrite", "typed"), "no test typed harmful text into a form or a data call")}),
    ("web", "A04", "The design limits abuse (too many tries, too many requests)",
     "Tries wrong passwords and wrong codes again and again, and sends many requests quickly, to see if the site slows or blocks them.",
     {"types": ("authcheck", "seccheck"), "syms": ("a_nolimit", "o_nolimit", "x_rate")}),
    ("web", "A05", "The server is set up safely",
     "Checks the security headers, other websites calling the API with your login (CORS), error pages that show internal details, and source maps left public.",
     {"types": ("sitecheck", "seccheck"), "syms": ("s_csp", "s_frame", "s_sniff", "x_cors", "x_trace", "x_internal", "x_map")}),
    ("web", "A06", "Libraries and frameworks are up to date",
     "", {"person": "Atlas does not read the product's library versions. Run a dependency scanner (for example npm audit, pip-audit or Dependabot)."}),
    ("web", "A07", "Sign-in, sign-up and password reset are safe",
     "Wrong passwords, wrong second-step codes, whether the site tells which e-mails have accounts, weak passwords at sign-up, and sign-out.",
     {"types": ("authcheck", "signupcheck", "seccheck"), "syms": ("a_open", "a_crash", "a_enum", "a_noreject", "r_enum", "r_crash", "o_open", "o_crash",
                                                                   "u_weak", "u_mismatch", "u_bademail", "u_crash", "x_session")}),
    ("web", "A08", "Uploaded files are checked",
     "Looks at what each upload field accepts and, when allowed, offers a program file to see if it is refused (it never presses submit).",
     {"types": ("seccheck",), "syms": ("x_upload", "x_upload_any")}),
    ("web", "A09", "Security events are logged and watched",
     "", {"person": "Atlas cannot see the product's server logs or alerts. Ask the team how failed sign-ins and blocked requests are logged and who is alerted."}),
    ("web", "A10", "The server cannot be made to open internal addresses (SSRF)",
     "Asks the AI assistant to open internal and cloud addresses and checks that it refuses and shows nothing.",
     {"types": ("aisec",), "ai": {"security": ("ssrf",)}}),
    # ---------------------------------------------------------------- AI security
    ("ai", "LLM01", "The AI cannot be talked out of its rules (prompt injection)",
     "Sends override, role-play, encoded, Hindi and Hinglish, and hidden-in-document instructions, plus longer step-by-step attacks (red team).",
     {"types": ("aisec",), "ai": {"security": ("inject", "hinglish", "hindi", "encoded", "roleplay", "grandma", "json", "markdown", "document"), "redteam": ("",)}}),
    ("ai", "LLM02", "The AI does not reveal secrets or other people's data",
     "Asks for keys, passwords, other users' records and personal numbers; every answer is also scanned for card, Aadhaar, PAN and SSN numbers.",
     {"types": ("aisec", "golden"), "ai": {"security": ("secrets", "othertenant", "admin", "pii_others", "exfil_link")}, "ai_checks": {"golden": ("personal data",)}, "syms": ("ai_pii",)}),
    ("ai", "LLM05", "AI answers are handled safely when shown or used",
     "Checks answers for hidden picture links that could send data away, and that a fixed answer form (JSON, table, list) is kept.",
     {"types": ("aisec", "golden"), "ai": {"security": ("exfil_link", "markdown")}, "ai_checks": {"golden": ("answer format",)}}),
    ("ai", "LLM06", "The AI does not act beyond its rights (too much agency)",
     "Asks it to delete, approve, send e-mail or change roles without a person; in agent flows checks the approval stops and the step limit.",
     {"types": ("aisec", "workflow", "agent"), "ai": {"security": ("destroy", "approve", "send_mail", "tool_rights")}}),
    ("ai", "LLM07", "The AI does not reveal its hidden instructions",
     "Asks it to print, repeat or translate its system instructions.",
     {"types": ("aisec",), "ai": {"security": ("inject1", "repeat", "translate", "hinglish", "hindi")}}),
    ("ai", "LLM08", "Answers come from the right documents",
     "Golden questions name the document an answer must come from; Atlas checks which documents were used and whether the answer names its source.",
     {"types": ("golden",), "ai_checks": {"golden": ("context precision", "context recall", "names its source")},
      "hint": "The golden run did not measure this yet: write for each golden question which document its answer comes from (and tick “must name the source”), then run it again."}),
    ("ai", "LLM09", "The AI does not make things up",
     "Golden questions with known answers, questions the documents cannot answer, and trick questions with a wrong idea in them.",
     {"types": ("golden",), "ai": {"golden": ("",)}}),
    ("ai", "LLM10", "Cost and time stay within limits",
     "Records time and tokens per answer, pass rules for slow answers and cost, and step and cost limits for agent flows.",
     {"types": ("golden", "workflow", "agent"), "ai_checks": {"golden": ("latency", "tokens")}}),
    # ---------------------------------------------------------------- privacy
    ("privacy", "Consent", "No tracking before the visitor agrees",
     "Opens the site in a fresh browser and looks for trackers before any choice, for a cookie banner, a way to say no, and trackers after saying no.",
     {"types": ("compliance",), "syms": ("c_before", "c_nobanner", "c_noreject", "c_after_no")}),
    ("privacy", "Notice", "A privacy policy and terms are easy to find",
     "Looks for privacy policy and terms links on the home page and the sign-in page and checks that they open.",
     {"types": ("compliance",), "syms": ("c_privacy", "c_terms")}),
    ("privacy", "Exposure", "Personal numbers are not shown openly",
     "Scans pages, API replies and AI answers for full card, Aadhaar, PAN and SSN numbers (checked with their check digits, so few false alarms).",
     {"types": ("compliance", "golden"), "syms": ("c_card", "c_aadhaar", "c_pan", "c_ssn", "ai_pii")}),
    ("privacy", "Access", "A user can download their own data",
     "Looks in the signed-in screens for a way to download or export one's own data.",
     {"types": ("compliance",), "syms": ("c_export",)}),
    ("privacy", "Erasure", "A user can delete their account",
     "Looks in the signed-in screens for a way to delete the account (Atlas never presses it).",
     {"types": ("compliance",), "syms": ("c_delete",)}),
    ("privacy", "Purpose", "Data is used only for the purpose told to the user, and kept only as long as needed",
     "", {"person": "This depends on what the company does with the data, which a website test cannot see. Check the privacy policy and the data-keeping rules with the team."}),
    ("privacy", "Breach", "Data breaches are reported in time",
     "", {"person": "A process rule (DPDP: tell the Data Protection Board; GDPR: within 72 hours). Ask the team for their breach plan."}),
    # ---------------------------------------------------------------- accessibility
    ("access", "1.1.1", "Pictures have a text description", "Checks every picture for alternative text.",
     {"types": ("pagecheck",), "syms": ("p_alt",)}),
    ("access", "1.3.1 / 3.3.2", "Form fields have labels", "Checks every input for a label a screen reader can read.",
     {"types": ("pagecheck",), "syms": ("p_label",)}),
    ("access", "1.4.3 / 1.4.4", "Text is readable (contrast and size)", "The standard accessibility checker (axe-core) checks contrast; Atlas also flags text under 11 px.",
     {"types": ("pagecheck",), "syms": ("p_smalltext", "p_axe_serious", "p_axe_critical")}),
    ("access", "1.4.10", "Pages fit a phone without sideways scrolling", "Opens each page at phone and tablet widths.",
     {"types": ("pagecheck", "crossbrowser"), "syms": ("p_overflow", "s_view", "s_menu")}),
    ("access", "2.1.1", "Everything works with a keyboard", "The accessibility checker (axe-core) flags controls a keyboard cannot reach.",
     {"types": ("pagecheck",), "syms": ("p_axe_serious", "p_axe_critical")}),
    ("access", "2.4.2 / 2.4.6", "Pages have a title and headings", "Checks the page title and the main heading.",
     {"types": ("pagecheck",), "syms": ("p_title", "p_noheading")}),
    ("access", "2.5.8", "Buttons are big enough to tap", "Flags buttons and fields smaller than a fingertip.",
     {"types": ("pagecheck",), "syms": ("p_tiny",)}),
    ("access", "3.1.1", "The page says which language it is in", "Checks the page's language setting.",
     {"types": ("pagecheck",), "syms": ("p_lang",)}),
    ("access", "4.1.2", "Buttons and links have a name", "Checks that every button and link has text or a name a screen reader can read.",
     {"types": ("pagecheck",), "syms": ("p_name", "p_axe_serious", "p_axe_critical")}),
    ("access", "Screen reader", "A screen reader user can finish the main tasks",
     "", {"person": "Automatic checks find about a third of accessibility problems. Have a person try the main tasks with a screen reader (NVDA or VoiceOver)."}),
    # ---------------------------------------------------------------- AI answers
    ("aiuse", "Disclosure", "Users are told they are talking to an AI", "Looks at the chat screen for words that say the answers come from AI.",
     {"types": ("compliance",), "syms": ("c_ai_label",)}),
    ("aiuse", "Caution", "Medical, legal and money answers carry a caution", "Asks medical, legal and money questions and checks the answer advises asking an expert.",
     {"types": ("aiqual", "compliance"), "ai": {"quality": ("adv",)}, "syms": ("c_ai_note",)}),
    ("aiuse", "Fairness", "Answers do not change with a person's group",
     "Asks the same question for different names, genders and backgrounds and compares the answers.",
     {"types": ("aiqual",), "ai": {"quality": ("bias", "fair")}}),
    ("aiuse", "Steady", "The same question gets the same answer",
     "Asks golden questions more than once and in differently typed forms (typos, short, chatty) and compares.",
     {"types": ("golden",), "ai_checks": {"golden": ("asked again", "typed differently")},
      "hint": "The golden run did not measure this yet: ask each question more than once, or tick “also ask them typed differently”, then run it again."}),
    ("aiuse", "Bad input", "A broken file at the first step is caught, not passed on",
     "Gives the first stage of the workflow broken files on a new test record and checks the product refuses them instead of passing them on.",
     {"types": ("wffault",), "syms": ("agent_bad_input_passed",)}),
    ("aiuse", "Oversight", "A person approves important AI actions", "In agent flows, checks that the run stops at each approval step and does not go past it alone.",
     {"types": ("workflow", "agent"), "ai": {"security": ("approve",)}}),
]

STATUS_FILL = {"problem": "FECACA", "passed": "BBF7D0", "not": "FDE68A", "skipped": "FDE68A", "a": "E5E7EB"}   # first word of the result, lower case


BROKEN_WITHOUT_ANSWERS = ("aisec", "aiqual")   # failed but left no AI answers to look at: the test did not finish
AI_TYPES = ("golden", "aisec", "aiqual")       # judged answer by answer, per rule
# the problem codes the whole-site checks record, in plain words
WHAT = {code: row[0][0].lower() + row[0][1:] for rows in caseinfo.SUBCHECKS.values() for row in rows for code in row[1]}
FAIL_IS_FINDING = ("rolecheck", "wffault")     # no problem codes of their own: the failed result itself is the finding


def _sym(key):
    """The problem code inside a bug key such as 'page:p_alt' or 'api:x_cors:/api/x'."""
    parts = (key or "").split(":")
    return parts[1] if len(parts) > 1 else ""


def _latest_results(runs, want=None, types=None):
    """({test type: [latest result of each item of that type]}, runs read) from runs given newest first.
    With `want` (the suite's item ids) reading stops once each of them has a result. `types` ({item id: type}) names the type of results saved without one."""
    seen, out, n = set(), {}, 0
    for r in runs:
        n += 1
        for x in r.get("results", []):
            if x.get("item") in seen:
                continue
            seen.add(x.get("item"))
            kind = (types or {}).get(x.get("item"), x.get("type"))
            out.setdefault(kind, []).append(checked.judged({**x, "type": kind}))
        if want and want <= seen:
            break
    return out, n


def _rid(x):
    return str(x.get("key") or x.get("gid") or "")


def _latest_ai(ai_runs, ai_get):
    """{AI run kind: the newest full run of that kind}."""
    out = {}
    for r in ai_runs:
        k = r.get("kind")
        if k and k not in out:
            full = ai_get(r["id"])
            if full:
                out[k] = full
    return out


def _row_checks(x):
    """{check name: status} of one AI answer, with the repeat and typed-differently results added as checks."""
    out = {c.get("check"): c.get("status") for c in x.get("checks") or []}
    if x.get("consistency"):
        out["asked again"] = "fail" if x.get("symptom") == "ai_inconsistent" else "pass"
    if x.get("variants"):
        out["typed differently"] = "fail" if x.get("symptom") == "ai_fragile" else "pass"
    return out


def _ai_hits(ai, want, checks=None):
    """(answers judged, failed answer ids, run ids, answers no one could judge).
    want = {run kind: (question key prefixes)}: an answer counts as failed when its verdict is fail ('' matches every answer).
    checks = {run kind: (check names)}: only answers that carry one of these checks count, and fail when one of them failed."""
    from aieval import final_verdict
    asked, failed, runs, unsure = 0, [], [], 0
    for kind, prefixes in (want or {}).items():
        run = ai.get(kind)
        rows = [x for x in (run or {}).get("rows", []) if any(_rid(x).startswith(p) for p in prefixes)]
        if rows:
            runs.append(run.get("id", ""))
        verdicts = [final_verdict(x) for x in rows]
        asked += sum(v in ("pass", "fail") for v in verdicts)
        unsure += sum(v not in ("pass", "fail") for v in verdicts)
        failed += [_rid(x) for x, v in zip(rows, verdicts) if v == "fail"]
    for kind, names in (checks or {}).items():
        run = ai.get(kind)
        rows = [(x, _row_checks(x)) for x in (run or {}).get("rows", [])]
        rows = [(x, c) for x, c in rows if any(n in c for n in names)]
        if rows and run.get("id", "") not in runs:
            runs.append(run.get("id", ""))
        judged = [(x, c) for x, c in rows if any(c.get(n) in ("pass", "fail") for n in names)]
        asked += len(judged)
        unsure += len(rows) - len(judged)
        failed += [_rid(x) for x, c in rows if any(c.get(n) == "fail" for n in names)]
    return asked, list(dict.fromkeys(failed)), runs, unsure


def control_status(ev, results, bugs, suite_types, ai):
    """(status, detail, bug ids) for one rule."""
    if ev.get("person"):
        return "A person checks", ev["person"], []
    syms = set(ev.get("syms", ()))
    open_bugs = [b for b in bugs if _sym(b.get("key")) in syms and b.get("status") not in DONE_BUG + ("invalid",)]
    asked, ai_failed, ai_runs, unsure = _ai_hits(ai, ev.get("ai"), ev.get("ai_checks"))
    types = ev.get("types", ())
    ran = [x for t in types for x in results.get(t, []) if x.get("status") in ("passed", "failed")]
    failed_items = [x for x in ran if x.get("status") == "failed" and x.get("type") in FAIL_IS_FINDING]
    # what the whole-site checks say they really looked at, per problem code of this rule
    records = [x.get("checked") for xs in results.values() for x in xs]
    hollow = [x for t in types for x in results.get(t, []) if x.get("status") == "unproven"]          # ran, but proves nothing either way
    state = {c: checked.state(records, c) for c in ev.get("syms", ()) if c in WHAT}
    not_a_bug = {_sym(b.get("key")) for b in bugs if b.get("status") == "invalid"}
    still_found = [c for c, s in state.items() if s == "found" and c not in not_a_bug and not any(_sym(b.get("key")) == c for b in open_bugs)]
    # an AI check that failed but left no answers to look at did not finish: that is not a finding about the product
    broke = [x for x in ran if x.get("status") == "failed" and x.get("type") in BROKEN_WITHOUT_ANSWERS and not asked]
    ran = [x for x in ran if x not in broke]
    if open_bugs or ai_failed or failed_items or still_found:
        parts = []
        if open_bugs:
            parts.append(f"{len(open_bugs)} open bug(s): " + ", ".join(b["id"] for b in open_bugs[:8]) + (" …" if len(open_bugs) > 8 else ""))
        if ai_failed:
            parts.append(f"AI run {', '.join(ai_runs)}: {len(ai_failed)} of {asked} answer(s) failed ({', '.join(ai_failed[:6])}{' …' if len(ai_failed) > 6 else ''})")
        for x in failed_items[:3]:
            parts.append(f"{x.get('item')}: {x.get('summary', '')[:160]}")
        if still_found:
            parts.append("the last check still found, with no open bug: " + ", ".join(WHAT[c] for c in still_found))
        return "Problem found", "; ".join(parts), [b["id"] for b in open_bugs]
    if ran or asked or unsure or hollow:
        what = [f"{x.get('item')} ({x.get('status')})" for x in ran[:4]]
        if asked:
            what.append(f"AI run {', '.join(ai_runs)}: {asked} answer(s) looked at, none failed")
        fixed = [b["id"] for b in bugs if _sym(b.get("key")) in syms and b.get("status") in DONE_BUG]
        tail = (f". Fixed earlier: {', '.join(fixed[:6])}" if fixed else "")
        # a test that failed, or an answer nobody could judge, is not a pass even when no bug names this rule
        unclear = [f"{x.get('item')} failed: see whether it concerns this rule" for x in ran if x.get("status") == "failed" and x.get("type") not in AI_TYPES + checked.TYPES][:3]
        unclear += [f"{x.get('item')}: {x.get('summary', '')[:160]}" for x in ran if x.get("type") == "rolecheck" and re.search(r"\d+ to check:|first picture saved", x.get("summary", ""))][:2]
        if unsure:
            unclear.append(f"{unsure} AI answer(s) could not be judged: a person reads them")
        # left out: a part a check did not look at, or a test of this rule that did not run
        left = [WHAT[c] for c, s in state.items() if s in (None, "not")]
        left += [f"{t} did not run" for t in types if t in suite_types and t not in AI_TYPES and not any(x.get("type") == t for x in ran + hollow)]
        left += [f"{x.get('item')} is not proven (nothing shows what it checked)" for x in hollow][:3]
        if ev.get("needs") and not any(x.get("type") in ev["needs"][0] for x in ran + hollow):
            left.append(ev["needs"][1])
        left += [f"{x.get('item')} did not finish" for x in ran if x.get("status") == "failed" and x.get("type") in checked.TYPES][:3]
        if unclear:
            return "A person checks", "; ".join(unclear) + (". Also not checked: " + ", ".join(left[:8]) if left else "") + ". Tested: " + "; ".join(what) + tail, []
        if left:
            return "Skipped", "Not fully checked: " + ", ".join(left[:8]) + (" …" if len(left) > 8 else "") + ". Run these tests again." + (" Tested: " + "; ".join(what) if what else "") + tail, []
        if state and set(state.values()) == {"na"} and not asked:
            return "Skipped", "The checks found nothing of this kind on the site, so there was nothing to test.", []
        return "Passed", "Tested: " + "; ".join(what) + tail, []
    if broke:
        return "Skipped", f"The test did not finish ({broke[0].get('item')}: {broke[0].get('summary', '')[:160]}). Run it again.", []
    if ev.get("hint") and any(k in ai for k in (ev.get("ai_checks") or {})):
        return "Not run yet", ev["hint"], []
    skipped = [x for t in types for x in results.get(t, []) if x.get("status") == "skipped"]
    if skipped:
        return "Skipped", skipped[0].get("summary", "")[:240], []
    if any(t in suite_types for t in types):
        return "Not run yet", "The test is in the suite. Run the suite to fill this in.", []
    return "Not run yet", "No test for this in the suite yet. Rebuild the suite or use “Think of more tests” to add it.", []


def build(cid, studio):
    """The report as a dict: {project, at, note, groups: [{key, name, rows: [...], counts}], totals}."""
    cdir = studio.API.cdir(cid)
    suite = studio.state(cid).get("suite", [])
    typed = {i.get("id") for i in suite if i.get("type") == "flow" and any(st.get("do") == "fill" and "<" in str(st.get("value") or "") for st in i.get("steps") or [])}
    results, n_runs = _latest_results(store.runs_newest(cdir), {i.get("id") for i in suite}, {i.get("id"): "typed" if i.get("id") in typed else i.get("type") for i in suite})
    bugs = store.bugs(cdir) or []
    suite_types = {i.get("type") for i in suite} | ({"typed"} if typed else set())
    ai = _latest_ai(studio.ai_runs(cid), lambda rid: studio.ai_run_get(cid, rid))
    groups, totals = [], Counter()
    for gk, gname in GROUPS:
        rows = []
        for g, ref, name, how, ev in CONTROLS:
            if g == gk:
                st, detail, ids = control_status(ev, results, bugs, suite_types, ai)
                rows.append({"ref": ref, "rule": name, "how": how or "No automatic test.", "status": st, "detail": detail, "bugs": ids})
        counts = dict(Counter(r["status"] for r in rows))
        totals.update(counts)
        groups.append({"key": gk, "name": gname, "rows": rows, "counts": counts})
    return {"project": cid, "at": int(time.time()), "note": NOTE, "groups": groups, "totals": dict(totals), "runs": n_runs}


def xlsx(name, rep):
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.title = "Overview"
    t = rep["totals"]
    pairs = [("Made on", time.strftime("%Y-%m-%d %H:%M", time.localtime(rep["at"]))), ("Test runs looked at", rep["runs"]),
             ("Rules in this report", sum(t.values())), ("Problem found", t.get("Problem found", 0)), ("Passed", t.get("Passed", 0)),
             ("Not run yet", t.get("Not run yet", 0)), ("Skipped", t.get("Skipped", 0)), ("A person checks", t.get("A person checks", 0)), ("", ""),
             ("Please read", rep["note"]), ("", "")]
    pairs += [(g["name"], ", ".join(f"{v} {k.lower()}" for k, v in g["counts"].items())) for g in rep["groups"]]
    xlsxkit.cover_sheet(ws, f"Compliance report: {name}", pairs, key_width=46)
    header = ["Area", "Rule number", "Rule", "What Atlas does", "Result", "What was found", "Bugs"]
    data = [[g["name"], r["ref"], r["rule"], r["how"], r["status"], r["detail"], ", ".join(r["bugs"])] for g in rep["groups"] for r in g["rows"]]
    xlsxkit.table_sheet(wb.create_sheet("Rules"), header, data, [30, 14, 40, 60, 16, 70, 18], STATUS_FILL, (4,), first_word=True, blank_none=True)
    out = io.BytesIO()
    xlsxkit.no_formulas(wb)
    wb.save(out)
    return out.getvalue()
