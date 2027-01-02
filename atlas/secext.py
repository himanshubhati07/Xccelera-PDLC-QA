"""The suite items for the security extras (seccheck.py) and for privacy and compliance (compliance.py): how they run, and how
they look in the test case list. Installed into the studio like studio_ext."""
import agents
import checked
import compliance
import revokecheck
import seccheck
import sitecheck
import studio_ext
from core import go

S = None
TYPES = ("seccheck", "compliance", "revokecheck")
LABELS = {"seccheck": "Security extras", "compliance": "Privacy and compliance", "revokecheck": "Security (access taken away)"}

SEC_ITEM = {"id": "SEC-extra", "type": "seccheck", "title": "Security extras: secrets in the page, error details, other websites reading data, sign-out ends the login, upload boxes, too many requests",
            "area": "Whole site", "promise": "no secret keys in what the browser downloads, errors show no server internals, other websites cannot read data with the login, "
                                            "an old login stops working after sign-out, upload boxes refuse program files, and floods of requests are slowed down"}
COMP_ITEM = {"id": "COMP-privacy", "type": "compliance", "title": "Privacy and compliance: cookie consent, privacy policy and terms, personal numbers shown openly, your own data, AI says it is an AI",
             "area": "Whole site", "promise": "tracking only after a yes, a privacy policy and terms can be reached, no full card / Aadhaar / PAN numbers are shown, "
                                              "users can download their data and delete their account, and the AI chat says it is an AI whose answers can be wrong"}

REVOKE_ITEM = {"id": "ACCESS-revoked", "type": "revokecheck", "title": "Access taken away: a turned-off user, or a removed role, really loses access, also in a login that is already open",
               "area": "Whole site", "promise": "when a user is turned off, their open login stops working and they cannot sign in again; when a role is taken away, "
                                                "what it allowed stops at once, not only at the next sign-in"}


def install(studio):
    global S
    S = studio
    S.EXEC.update({"seccheck": _exec_seccheck, "compliance": _exec_compliance, "revokecheck": _exec_revokecheck})


def _headers(ctx):
    auth = next((v for k, v in (ctx.get("api_headers") or {}).items() if k.lower() == "authorization"), None)
    return seccheck.login_headers(ctx["page"].context.cookies(), ctx["c"]["url"], auth)


def _paths(d, n):
    return [sc["path"] for sc in (d or {}).get("screens", []) if sc.get("path") and not sc.get("error")][:n]


class Found:
    """The cards, proof lines and notes of one check, gathered from its parts (each part returns (cards, proof) or (cards, proof, notes))."""
    def __init__(self):
        self.cards, self.proof, self.notes = [], [], []

    def add(self, res):
        self.cards.extend(res[0])
        self.proof.extend(res[1])
        if len(res) > 2:
            self.notes.extend(res[2])


def _result(f, what_ok=""):
    """what_ok = what the parts that ran have shown; without it the proof lines are the summary."""
    cards, proof, notes = f.cards, f.proof, f.notes
    what_ok = what_ok or "; ".join(proof)
    out = {"status": "passed", "n_ok": len(proof), "transient": False, "cards": cards, "proof_lines": proof,
           "summary": (f"{len(cards)} finding(s) logged as bugs (the run goes on)" if cards else what_ok[:500]) + (". Not checked: " + "; ".join(notes) if notes else "")}
    if not proof and not cards:
        out["status"], out["summary"] = "skipped", "Not checked: " + ("; ".join(notes) or "nothing could be tried")
    return out


def _exec_seccheck(cid, item, ctx, progress):
    with checked.recording() as rec:
        out, cards = _security(cid, ctx, progress)
    return {**out, "checked": rec.result(cards)}


def _security(cid, ctx, progress):
    s, c, d = S.state(cid), ctx["c"], ctx.get("d") or {}
    base, eps, hdr = c["url"], d.get("endpoints", []), _headers(ctx)
    f = Found()
    add, cards, notes, signed_out = f.add, f.cards, f.notes, False
    studio_ext.stay_signed_in(cid, ctx, progress, now=True)
    said = []                                                       # only what a part really showed goes into the summary

    def part(res, words):
        add(res)
        if res[1] and not res[0]:
            said.append(words)
    part(seccheck.check_sources(ctx["page"], base, _paths(d, seccheck.MAX_PAGES), progress), "no secrets in the page")
    part(seccheck.error_pages(base, eps, hdr), "errors stay calm")
    part(seccheck.cors(base, eps, hdr), "other websites are kept out")
    uploads = [sc["path"] for sc in d.get("screens", []) if (sc.get("surfaces") or {}).get("files") and sc.get("path")]
    up = seccheck.uploads(ctx["page"], base, uploads, bool(uploads) and S._ok_write(cid), progress)
    part(up, "an upload box refused a program file" if any("was refused" in p for p in up[1]) else "the upload boxes list the file types they take")
    part(seccheck.rate_limit(base, eps, hdr, S.ask_permission(cid, "allow_load")), "quick repeated calls are slowed down")
    if not ctx.get("email") or ctx.get("email") == S.NO_LOGIN:
        checked.na("x_session")
        notes.append("the site is tested without a login, so signing out was not tried")
    elif not S.ask_permission(cid, "allow_signout"):
        checked.skip("x_session")
        notes.append("signing out was not tried: it needs your permission for the sign-out check (Settings > Permissions)")
    else:
        tried = seccheck.session_after_signout(ctx["br"], base, ctx["email"], ctx.get("pw"), eps, S.discover.ui_login, progress)
        add(tried)
        signed_out = bool(tried[1]) and not tried[0]                             # proven only when the old login was refused
        studio_ext.stay_signed_in(cid, ctx, progress, now=True)                  # some sites end every login of the account on sign-out
    S.audit(cid, "security_extras", f"{len(cards)} finding(s)", "atlas")
    if signed_out:
        said.append("the login ends on sign-out")
    return _result(f, ", ".join(said)), cards


def _ai_answers(cid):
    out = []
    try:
        for run in S.ai_runs(cid)[:3]:
            for r in (S.ai_run_get(cid, run["id"]) or {}).get("rows", [])[:40]:
                if r.get("actual"):
                    out.append((f"AI answer to “{str(r.get('question') or r.get('prompt') or '')[:50]}”", str(r["actual"])))
    except Exception:                                                              # noqa: BLE001  no AI runs is fine
        pass
    return out


def _exec_compliance(cid, item, ctx, progress):
    with checked.recording() as rec:
        out, cards = _privacy(cid, ctx, progress)
    return {**out, "checked": rec.result(cards)}


def _privacy(cid, ctx, progress):
    c, d = ctx["c"], ctx.get("d") or {}
    base, hdr = c["url"], _headers(ctx)
    f = Found()
    add, cards, notes = f.add, f.cards, f.notes
    add(compliance.consent(ctx["br"], base, progress))
    add(compliance.legal_links(ctx["br"], base, sitecheck.fetch_status, ["/"] + ([d["login"]["path"]] if isinstance(d.get("login"), dict) and d["login"].get("path") else []), progress))
    studio_ext.stay_signed_in(cid, ctx, progress, now=True)
    texts, sources = [" ".join(sc.get("shows") or []) for sc in d.get("screens", [])], []
    for p in _paths(d, compliance.MAX_PAGES):
        try:
            go(ctx["page"], base.rstrip("/") + p, wait_until="domcontentloaded", timeout=30000)
            ctx["page"].wait_for_timeout(1200)
            t = ctx["page"].inner_text("body")[:30000]
            texts.append(t)
            sources.append((p, t))
        except Exception:                                                          # noqa: BLE001
            checked.skip(("c_card", "c_aadhaar", "c_pan", "c_ssn"))          # this page's numbers were not read
            continue
    for p in seccheck._endpoint_paths(d.get("endpoints", []), 6):
        code, _, body = seccheck.http(base.rstrip("/") + p, hdr, limit=400_000)
        if not code or code >= 500:
            checked.skip(("c_card", "c_aadhaar", "c_pan", "c_ssn"))
        if code and code < 300:
            sources.append((p, body))
    sources += _ai_answers(cid)
    add(compliance.scan_personal(sources))
    if ctx.get("email") and ctx.get("email") != S.NO_LOGIN:
        add(compliance.data_rights(texts))
    else:
        checked.skip(("c_export", "c_delete"))
        notes.append("the site is tested without a login, so the user's own data controls were not looked for")
    chat = next((e for e in agents.detect(d.get("screens", []), d.get("endpoints", [])) if e.get("kind") == "chat" and e.get("path")), None)
    if chat:
        add(compliance.ai_disclosure(ctx["page"], base, chat["path"], progress))
    else:
        checked.na(("c_ai_label", "c_ai_note"))
    S.audit(cid, "compliance_check", f"{len(cards)} finding(s)", "atlas")
    return _result(f), cards


def _exec_revokecheck(cid, item, ctx, progress):
    """A test user signs in; the tester takes access away in the site's own admin screen and presses Done; the old and a new login are tried again."""
    skip = lambda why: {"status": "skipped", "n_ok": 0, "transient": False, "cards": [], "proof_lines": [], "summary": "Not checked: " + why}
    if S.unattended(cid):
        return skip("it needs you to take access away from a test user during the run (a run by itself never asks). Run it once while you are here.")
    if not ctx.get("email") or ctx.get("email") == S.NO_LOGIN:
        return skip("the site is tested without a login, so there is no access to take away.")
    users = S.gather_role_logins(cid, ctx, progress)
    if not users:
        return skip("it needs the login of a test user whose access you may take away for a moment (add one in the Credentials tab, or give one when asked).")
    pick = 0
    if len(users) > 1:
        pick = S.choose(cid, "Which test user may I use? You will take its access away for a moment and give it back afterwards.", [f"{lab} ({mail})" for lab, mail, _ in users] + ["Skip this check"],
                        title="Access taken away: choose a test user", wait_text="Waiting for you: choose a test user")
        if pick is None or pick >= len(users):
            return skip("you chose to skip it.")
    label, mail, pw = users[pick]
    d = ctx.get("d") or {}
    b, why = revokecheck.before(ctx["br"], ctx["c"]["url"], mail, pw, d.get("screens", []), d.get("endpoints", []), S.discover.ui_login, progress)
    if not b:
        return skip(why + ".")
    opened = [s.get("name") or s["path"] for s in b.screens][:6] + b.calls[:3]
    k = S.choose(cid, f"Now take access away from “{label}” ({mail}) in the site's own admin screen, then press a button here. Do not delete the user: you give the access back afterwards.",
                 ["Done: I turned this user off (no access at all)", "Done: I took one role or right away", "Skip this check"],
                 lines=[f"Signed in as “{label}”. That login can open now: {', '.join(opened) or 'nothing Atlas could see'}.",
                        "Turn the user off (or block / deactivate it), or take one role away from it. Atlas does not change users itself.",
                        "Then I try the login that is already open, and a new sign-in, again."],
                 title="Take access away from a test user", wait_text=f"Waiting for you: take access away from {label}")
    if k not in (0, 1):
        b.close()
        return skip("you chose to skip it." if k == 2 else "nobody answered.")
    S.audit(cid, "access_revoked_by_tester", f"“{label}”: {'turned off' if k == 0 else 'a role taken away'}", "tester")
    f = Found()
    with checked.recording() as rec:
        f.add(revokecheck.after(b, ctx["br"], ctx["c"]["url"], mail, pw, "off" if k == 0 else "role", S.discover.ui_login, progress))
    S.say(cid, f"Done with “{label}”. Please give its access back now in the admin screen (turn it on again, or give the role back), so the next runs can use it.", "text")
    return {**_result(f), "checked": rec.result(f.cards)}


def case_row(cid, it):
    steps = {"seccheck": ["Open up to 6 pages and the site's own scripts; look for secret keys, passwords and internal addresses",
                          "Open a wrong page address and a wrong data-call address; read the error",
                          "Ask up to 3 data calls as another website (Origin header) with the login",
                          "Read the settings of every upload box; with permission for test records, choose a file called ATLAS-TEST.exe (never submitted)",
                          f"With permission for load checks, call one read-only data call {seccheck.RATE_N} times quickly",
                          "With permission for the sign-out check, in a separate window: sign in, keep a copy of the login, sign out, then try the copy"],
             "compliance": ["Open the site in a fresh private window; look at the cookies before any choice",
                            "Press reject (or only necessary) in the cookie question, reload, look at the cookies again",
                            "Look for working privacy-policy and terms-of-use links on the public pages",
                            "Read the pages and data-call answers for full card, Aadhaar, PAN or social-security numbers",
                            "Look for a download of one's own data and a way to delete the account",
                            "Read the AI chat page: does it say it is an AI, and that answers can be wrong?"],
             "revokecheck": ["Sign in as a test user in a separate window; note the screens and data calls it opens; keep that window open",
                             "The tester turns that user off, or takes one role away, in the site's own admin screen",
                             "Try the open login again, then sign in again as the same user",
                             "The tester gives the access back"]}[it["type"]]
    return {"id": it["id"], "item": it["id"], "module": "Whole site", "scenario": it["title"],
            "preconditions": {"seccheck": "Signed in; the upload, too-many-requests and sign-out parts need the permissions for test records, load checks and the sign-out check",
                              "compliance": "Signed in (a fresh private window is used for cookies)",
                              "revokecheck": "A test user whose access the tester may take away for a moment; the tester is there to do it"}[it["type"]],
            "steps": steps, "expected": it.get("promise", ""), "priority": "P1", "test_data": "made-up values only; nothing is submitted or saved",
            "kind": LABELS[it["type"]], "variant": "negative", "new": bool(it.get("new"))}
