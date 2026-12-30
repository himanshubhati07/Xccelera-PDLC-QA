"""The suite items for the security extras (seccheck.py) and for privacy and compliance (compliance.py): how they run, and how
they look in the test case list. Installed into the studio like studio_ext."""
import agents
import compliance
import seccheck
import sitecheck
import studio_ext
from core import go

S = None
TYPES = ("seccheck", "compliance")
LABELS = {"seccheck": "Security extras", "compliance": "Privacy and compliance"}

SEC_ITEM = {"id": "SEC-extra", "type": "seccheck", "title": "Security extras: secrets in the page, error details, other websites reading data, sign-out ends the login, upload boxes, too many requests",
            "area": "Whole site", "promise": "no secret keys in what the browser downloads, errors show no server internals, other websites cannot read data with the login, "
                                            "an old login stops working after sign-out, upload boxes refuse program files, and floods of requests are slowed down"}
COMP_ITEM = {"id": "COMP-privacy", "type": "compliance", "title": "Privacy and compliance: cookie consent, privacy policy and terms, personal numbers shown openly, your own data, AI says it is an AI",
             "area": "Whole site", "promise": "tracking only after a yes, a privacy policy and terms can be reached, no full card / Aadhaar / PAN numbers are shown, "
                                              "users can download their data and delete their account, and the AI chat says it is an AI whose answers can be wrong"}


def install(studio):
    global S
    S = studio
    S.EXEC.update({"seccheck": _exec_seccheck, "compliance": _exec_compliance})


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


def _result(f, what_ok):
    cards, proof, notes = f.cards, f.proof, f.notes
    out = {"status": "passed", "n_ok": len(proof), "transient": False, "cards": cards, "proof_lines": proof,
           "summary": (f"{len(cards)} finding(s) logged as bugs (the run goes on)" if cards else what_ok) + (". Not checked: " + "; ".join(notes) if notes else "")}
    if not proof and not cards:
        out["status"], out["summary"] = "skipped", "Not checked: " + ("; ".join(notes) or "nothing could be tried")
    return out


def _exec_seccheck(cid, item, ctx, progress):
    s, c, d = S.state(cid), ctx["c"], ctx.get("d") or {}
    base, eps, hdr = c["url"], d.get("endpoints", []), _headers(ctx)
    f = Found()
    add, cards, notes = f.add, f.cards, f.notes
    studio_ext.stay_signed_in(cid, ctx, progress, now=True)
    add(seccheck.check_sources(ctx["page"], base, _paths(d, seccheck.MAX_PAGES), progress))
    add(seccheck.error_pages(base, eps, hdr))
    add(seccheck.cors(base, eps, hdr))
    uploads = [sc["path"] for sc in d.get("screens", []) if (sc.get("surfaces") or {}).get("files") and sc.get("path")]
    add(seccheck.uploads(ctx["page"], base, uploads, bool(uploads) and S._ok_write(cid), progress))
    add(seccheck.rate_limit(base, eps, hdr, S.ask_permission(cid, "allow_load")))
    if ctx.get("email") and ctx.get("email") != S.NO_LOGIN:
        add(seccheck.session_after_signout(ctx["br"], base, ctx["email"], ctx.get("pw"), eps, S.discover.ui_login, progress))
        studio_ext.stay_signed_in(cid, ctx, progress, now=True)                  # some sites end every login of the account on sign-out
    else:
        notes.append("the site is tested without a login, so signing out was not tried")
    S.audit(cid, "security_extras", f"{len(cards)} finding(s)", "atlas")
    return _result(f, "no secrets in the page, errors stay calm, other websites are kept out and the login ends on sign-out")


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
            continue
    for p in seccheck._endpoint_paths(d.get("endpoints", []), 6):
        code, _, body = seccheck.http(base.rstrip("/") + p, hdr, limit=400_000)
        if code and code < 300:
            sources.append((p, body))
    sources += _ai_answers(cid)
    add(compliance.scan_personal(sources))
    if ctx.get("email") and ctx.get("email") != S.NO_LOGIN:
        add(compliance.data_rights(texts))
    else:
        notes.append("the site is tested without a login, so the user's own data controls were not looked for")
    chat = next((e for e in agents.detect(d.get("screens", []), d.get("endpoints", [])) if e.get("kind") == "chat" and e.get("path")), None)
    if chat:
        add(compliance.ai_disclosure(ctx["page"], base, chat["path"], progress))
    S.audit(cid, "compliance_check", f"{len(cards)} finding(s)", "atlas")
    return _result(f, "cookies, privacy links, personal numbers, own-data controls and the AI label are fine")


def case_row(cid, it):
    steps = {"seccheck": ["Open up to 6 pages and the site's own scripts; look for secret keys, passwords and internal addresses",
                          "Open a wrong page address and a wrong data-call address; read the error",
                          "Ask up to 3 data calls as another website (Origin header) with the login",
                          "Read the settings of every upload box; with permission for test records, choose a file called ATLAS-TEST.exe (never submitted)",
                          f"With permission for load checks, call one read-only data call {seccheck.RATE_N} times quickly",
                          "In a separate window: sign in, keep a copy of the login, sign out, then try the copy"],
             "compliance": ["Open the site in a fresh private window; look at the cookies before any choice",
                            "Press reject (or only necessary) in the cookie question, reload, look at the cookies again",
                            "Look for working privacy-policy and terms-of-use links on the public pages",
                            "Read the pages and data-call answers for full card, Aadhaar, PAN or social-security numbers",
                            "Look for a download of one's own data and a way to delete the account",
                            "Read the AI chat page: does it say it is an AI, and that answers can be wrong?"]}[it["type"]]
    return {"id": it["id"], "item": it["id"], "module": "Whole site", "scenario": it["title"],
            "preconditions": "Signed in; the upload and too-many-requests parts need the permissions for test records and load checks" if it["type"] == "seccheck" else "Signed in (a fresh private window is used for cookies)",
            "steps": steps, "expected": it.get("promise", ""), "priority": "P1", "test_data": "made-up values only; nothing is submitted or saved",
            "kind": LABELS[it["type"]], "variant": "negative", "new": bool(it.get("new"))}
