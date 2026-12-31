"""How good is Atlas, measured: run its own checks on the bug bank (bugbank_site.py) and keep the score.

    python atlas/bugbank.py          prints the score card
    python atlas/bugbank.py --json   the same as JSON

Found      = a planted bug that a check reported.
Missed     = a planted bug no check reported.
False alarm = a finding on the bug bank that is not one of the planted bugs (the rest of the site is made correctly).
No AI is used and nothing outside this computer is touched: the bug bank runs on 127.0.0.1 and lives in memory.
"""
import contextlib
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import atlas as atlas_mod                                                                 # noqa: E402
import authcheck                                                                          # noqa: E402
import bugbank_site as site                                                               # noqa: E402
import compliance                                                                         # noqa: E402
import controls                                                                           # noqa: E402
import discover                                                                           # noqa: E402
import pagecheck                                                                          # noqa: E402
import revokecheck                                                                        # noqa: E402
import seccheck                                                                           # noqa: E402
import sitecheck                                                                          # noqa: E402
import testgen                                                                            # noqa: E402

KNOWN_GAPS = {}                                                                     # planted bugs Atlas is known to miss, with the reason
CHECK_NAMES = {"controls": "buttons and links", "api": "data-call checks", "site": "site health", "page": "page quality", "security": "security checks",
               "login": "login security", "revoke": "access taken away", "privacy": "privacy check"}


def _finding(check, code, path, detail):
    return {"check": check, "code": code, "path": str(path or ""), "detail": str(detail or "")[:200]}


def _cards(check, cards):
    return [_finding(check, c.get("key"), (c.get("developer") or {}).get("path") or (c.get("where") or {}).get("endpoint"), c.get("actual")) for c in cards or []]


def _guarded(notes, what, fn, *a):
    """One check that breaks is a note, never the end of the whole measurement."""
    try:
        return fn(*a)
    except Exception as exc:                                                              # noqa: BLE001
        notes.append(f"{what} stopped: {str(exc).splitlines()[0][:160] if str(exc) else type(exc).__name__}")
        return None


def collect(progress=lambda m: None):
    """(findings, notes, facts). Explores the bug bank like a real project and runs every check that needs no AI."""
    findings, notes, facts = [], [], {}
    srv, base = site.start()
    try:
        progress("Exploring the bug bank")
        d = discover.browse(base, site.USER, site.PASSWORD)
        facts.update(signed_in=d["signed_in"], screens=len(d["screens"]), calls=len(d["endpoints"]))
        if not d["signed_in"]:
            notes.append("Atlas could not sign in to the bug bank, so most checks could not run")
        tabs = atlas_mod.build(d["endpoints"], d["screens"], {})
        shapes = {e["key"]: e.get("shape") for t in tabs for f in t["features"] for e in f["endpoints"]}
        cases = testgen.make_cases(tabs)
        site.update()                                                                     # the next release: the drift bugs appear after exploring
        progress(f"Running {len(cases)} data-call checks")
        res = testgen.run_cases(base, d["login"], site.USER, site.PASSWORD, cases, shapes)
        facts["api_cases"] = len(res)
        facts["api_not_judged"] = sum(r["status"] == "skipped" for r in res)
        findings += [_finding("api", r["check"], r.get("path") or r["endpoint"].split(" ", 1)[-1], r.get("detail")) for r in res if r["status"] == "failed"]

        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            br = pw.chromium.launch(headless=True)
            ctx = br.new_context(viewport={"width": 1366, "height": 800})
            page = ctx.new_page()
            if not discover.ui_login(page, base, site.USER, site.PASSWORD):
                notes.append("the browser could not sign in for the page checks")
            screens = d["screens"]
            progress("Site health")
            r = _guarded(notes, "site health", sitecheck.run, page, base, screens)
            findings += _cards("site", r[0] if r else [])
            progress("Page quality")
            r = _guarded(notes, "page quality", pagecheck.run, page, base, screens)
            findings += _cards("page", r[0] if r else [])
            progress("Buttons, links and menus")
            r = _guarded(notes, "buttons and links", controls.run, page, base, screens)
            findings += _cards("controls", r[0] if r else [])
            if r:
                facts["controls"] = len(r[1])
                facts["controls_pictures"] = sum(bool(c.get("shot")) for c in r[0])
                facts["controls_rows"] = [(x["page"], x["name"], x["kind"], x["status"], x["said"][:90]) for x in r[1]]

            progress("Security")
            heads = seccheck.login_headers(ctx.cookies(), base)
            paths = [s["path"] for s in screens if not s.get("error")]
            for what, fn, args in (("secret search", seccheck.check_sources, (page, base, paths)),
                                   ("error pages", seccheck.error_pages, (base, d["endpoints"], heads)),
                                   ("other websites", seccheck.cors, (base, d["endpoints"], heads)),
                                   ("signing out", seccheck.session_after_signout, (br, base, site.USER, site.PASSWORD, d["endpoints"], discover.ui_login))):
                r = _guarded(notes, what, fn, *args)
                if r:
                    findings += _cards("security", r[0])
                    notes += [f"{what}: {n}" for n in (r[2] if len(r) > 2 else [])]

            progress("Privacy")
            sources = []
            for p in paths:
                with contextlib.suppress(Exception):
                    discover.go(page, base + p, wait_until="domcontentloaded")
                    sources.append((p, page.inner_text("body")))
            r = _guarded(notes, "privacy", compliance.scan_personal, sources)
            findings += _cards("privacy", r[0] if r else [])

            progress("Login security")
            lp = br.new_context().new_page()
            r = _guarded(notes, "login security", authcheck.password_checks, lp, base, site.USER)
            if r:
                findings += _cards("login", r[0])
                notes += [f"login security: {n}" for n in r[2]]
            lp.context.close()

            progress("Access taken away")
            b, why = revokecheck.before(br, base, site.TESTER, site.TESTER_PW, screens, d["endpoints"], discover.ui_login)
            if b is None:
                notes.append(f"access taken away: {why}")
            else:
                site.turn_off(site.TESTER)                                                # what the tester does in the real check
                r = _guarded(notes, "access taken away", revokecheck.after, b, br, base, site.TESTER, site.TESTER_PW, "off", discover.ui_login)
                if r:
                    findings += _cards("revoke", r[0])
                    notes += [f"access taken away: {n}" for n in r[2]]
            br.close()
    finally:
        srv.shutdown()
    return findings, notes, facts


def _matches(f, p):
    _id, _check, code, where, _what, also = p
    return (f["code"] == code or f["code"] in also) and (where is None or where in f["path"])


def score(findings, planted=None):
    planted = planted or site.PLANTED
    found = {p[0]: [f for f in findings if _matches(f, p)] for p in planted}
    false = [f for f in findings if not any(_matches(f, p) for p in planted)]
    hit = [p for p in planted if found[p[0]]]
    return {"planted": len(planted), "found": [p[0] for p in hit],
            "missed": [{"id": p[0], "check": CHECK_NAMES[p[1]], "what": p[4], "known": KNOWN_GAPS.get(p[0], "")} for p in planted if not found[p[0]]],
            "false_alarms": false, "found_share": round(100 * len(hit) / len(planted)) if planted else 0}


def run(progress=lambda m: None):
    t0 = time.time()
    findings, notes, facts = collect(progress)
    out = score(findings)
    out.update(notes=notes, facts=facts, findings=len(findings), seconds=round(time.time() - t0))
    return out


def card_text(s):
    lines = [f"Bug bank score: {len(s['found'])} of {s['planted']} planted bugs found ({s['found_share']}%), {len(s['false_alarms'])} false alarm(s). Took {s['seconds']} s."]
    if s["missed"]:
        lines.append("Missed:")
        lines += [f"  {m['id']} ({m['check']}): {m['what']}" + (f" [known gap: {m['known']}]" if m.get("known") else "") for m in s["missed"]]
    if s["false_alarms"]:
        lines.append("False alarms (reported, but the bug bank is right there):")
        lines += [f"  {f['code']} on {f['path'] or 'the site'}: {f['detail']}" for f in s["false_alarms"]]
    if s["notes"]:
        lines.append("Notes:")
        lines += [f"  {n}" for n in s["notes"]]
    return "\n".join(lines)


if __name__ == "__main__":
    result = run(lambda m: print("...", m, file=sys.stderr))
    print(json.dumps(result, indent=1) if "--json" in sys.argv else card_text(result))
