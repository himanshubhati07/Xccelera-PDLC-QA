"""Bug report builder: ek test run (history entry) se mail-ready report banata hai.

Output: HTML (screenshots embedded), plain text, .eml (Outlook/Thunderbird me draft ki tarah khulta hai).
Bhejna sirf tab hota hai jab user "Send" click kare (SMTP .env me set ho). Auto sirf report TAIYAAR hoti hai.
"""
import base64
import html
import mimetypes
import os
import re
import smtplib
import ssl
from datetime import datetime
from email.message import EmailMessage
from email.utils import make_msgid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPORTS = ROOT / "reports"

RULES = [  # (regex, kind, what happened, suggested next step)
    (r"PermissionError|OSError|WinError", "Tool issue",
     "The test tool itself hit a file/permission problem. Not a product bug.", "Re-run the test; report only if it repeats."),
    (r"strict mode violation", "Probably a test issue",
     "The test's locator matched more than one element, so the test could not decide which to use.",
     "Make the locator more specific. Not a product bug."),
    (r"Page URL expected|to_have_url", "Possible product bug",
     "After an action the page URL was different from what was expected.", "Check the navigation manually (wrong redirect?)."),
    (r"Page title expected", "Possible product bug",
     "The page title is different from the one recorded when the test was generated.",
     "Check whether the title was changed on purpose; if yes, regenerate the project's tests."),
    (r"Timeout", "Possible product bug / slow environment",
     "The page or element did not appear in time.", "Re-run once; if it repeats, check page load performance."),
    (r"to_have_count|resolved to \d+ elements", "Possible product bug",
     "The number of items on screen is different from expected.", "Compare with the product data; update test if the data legitimately changed."),
    (r"to_be_disabled|to_be_enabled|to_be_checked", "Possible product bug",
     "A button/checkbox is in a different state (enabled/disabled, on/off) than expected.", "Check the validation rule manually."),
    (r"to_have_text|to_contain_text|to_have_value|to_have_attribute", "Possible product bug",
     "A text or value on screen is different from expected.", "Compare with the expected content."),
    (r"element\(s\) not found|to_be_visible|waiting for get_by", "Possible product bug",
     "An expected element or text was not found on the page.", "Open the page and check whether it is missing or renamed."),
    (r"JavaScript errors", "Product bug",
     "The page threw a JavaScript error while loading.", "Open the browser console on that page and fix the error."),
    (r"without alt|accessible label|lang attribute|viewport", "Accessibility / quality issue",
     "A basic accessibility or mobile-friendliness check failed.", "Fix the markup (alt text / labels / lang / viewport)."),
    (r"Broken links|returned HTTP", "Product bug",
     "A page or link answered with an HTTP error.", "Fix or remove the broken link/page."),
    (r"wider than a 375px", "UI issue",
     "On a phone-width screen the page needs sideways scrolling.", "Fix the responsive layout for small screens."),
]


def explain(err: str):
    for rx, kind, why, fix in RULES:
        if re.search(rx, err or "", re.I):
            return kind, why, fix
    return "Needs a look", "See the technical error below.", "Open the screenshot / trace and reproduce manually."


def pretty(nodeid: str) -> str:
    name = nodeid.split("::")[-1]
    base = re.sub(r"\[.*\]", "", name).replace("test_", "").replace("_", " ")
    m = re.search(r"\[(.*)\]", name)
    param = "-".join(m.group(1).split("-")[1:]) if m else ""
    return base.capitalize() + (f" ({param})" if param else "")


def project_of(entry: dict) -> dict:
    return entry.get("project") or {"id": "pdlc", "name": "Xccelera AI PDLC Suite", "url": "https://pdlc-staging.xccelera.ai/"}


def _img_path(shot: str):
    return (ROOT / shot.lstrip("/")) if shot else None


def build(entry: dict, to: str = "") -> dict:
    proj = project_of(entry)
    fails = [r for r in (entry.get("results") or []) if r["outcome"] == "failed"]
    when = datetime.fromtimestamp(entry["started"]).strftime("%d %b %Y, %H:%M")
    n = len(fails)
    subject = (f"[QA Studio] {n} issue(s) found on {proj['name']} - {when}" if n
               else f"[QA Studio] All tests passed on {proj['name']} - {when}")
    br = ", ".join(entry.get("browsers") or ["chromium"]) + (" (headed)" if entry.get("headed") else " (headless)")
    cost = entry.get("cost") or {}
    cost_txt = f"Rs {cost['delta']:.2f} / {cost['calls']} model call(s)" if cost.get("done") else "not measured"
    file_of = lambda nid: nid.split("::")[0]

    # ---------- plain text
    t = [subject, "=" * len(subject), "",
         f"Project : {proj['name']} ({proj['url']})", f"When    : {when}", f"Browser : {br}",
         f"Result  : {entry['passed']} passed, {entry['failed']} failed, {entry.get('other', 0)} skipped, {entry['total']} total",
         f"Duration: {entry.get('duration', 0)}s", f"AI cost : {cost_txt}", ""]
    if entry.get("budget_hit"):
        t += [f"NOTE: run was stopped automatically - budget Rs {entry['budget_hit']['budget']} crossed.", ""]
    if not fails:
        t.append("No issues found in this run.")
    for i, f in enumerate(fails, 1):
        kind, why, fix = explain(f.get("error", ""))
        t += [f"ISSUE {i}: {pretty(f['id'])}  [{kind}]", f"  What happened : {why}", f"  Next step     : {fix}",
              f"  Technical     : {(f.get('error') or '').strip()[:300]}",
              f"  Reproduce     : pytest \"{f['id']}\"", ""]
    t += ["-- Generated by Xccelera QA Studio"]
    text = "\n".join(t)

    # ---------- html (images as data URI for browser view, cid for eml)
    def card(i, f, img_src):
        kind, why, fix = explain(f.get("error", ""))
        color = "#b42318" if "bug" in kind.lower() or "issue" in kind.lower() and "test" not in kind.lower() else "#b54708"
        im = f'<div style="margin-top:10px"><img src="{img_src}" alt="screenshot" style="max-width:560px;width:100%;border:1px solid #d0d5dd;border-radius:8px"></div>' if img_src else ""
        return f"""<div style="border:1px solid #e4e7ec;border-left:5px solid {color};border-radius:10px;padding:14px 16px;margin:12px 0;background:#fff">
<div style="font-size:15px;font-weight:700;color:#101828">{i}. {html.escape(pretty(f['id']))}</div>
<div style="margin:6px 0"><span style="background:#fef3f2;color:{color};font-weight:700;font-size:12px;padding:2px 9px;border-radius:99px">{html.escape(kind)}</span>
<span style="color:#667085;font-size:12px;margin-left:8px">{html.escape(file_of(f['id']))}</span></div>
<div style="color:#101828"><b>What happened:</b> {html.escape(why)}</div>
<div style="color:#101828;margin-top:3px"><b>Suggested next step:</b> {html.escape(fix)}</div>
<div style="margin-top:8px;font:12px Consolas,monospace;background:#f2f4f7;border-radius:8px;padding:8px 10px;white-space:pre-wrap;color:#b42318">{html.escape((f.get('error') or '').strip()[:400])}</div>
<div style="margin-top:8px;font:12px Consolas,monospace;color:#475467">Reproduce: pytest "{html.escape(f['id'])}"</div>{im}</div>"""

    def page(img_for):
        cards = "".join(card(i, f, img_for(f)) for i, f in enumerate(fails, 1)) or \
            '<div style="padding:18px;background:#ecfdf3;color:#027a48;border-radius:10px;font-weight:700">No issues found in this run 🎉</div>'
        stop = (f'<div style="background:#fffaeb;border:1px solid #fedf89;color:#b54708;padding:10px 14px;border-radius:8px;margin:10px 0">'
                f'Run stopped automatically: budget Rs {entry["budget_hit"]["budget"]} crossed.</div>') if entry.get("budget_hit") else ""
        rows = "".join(f'<tr><td style="padding:5px 14px 5px 0;color:#667085">{k}</td><td style="padding:5px 0"><b>{html.escape(v)}</b></td></tr>'
                       for k, v in [("Project", f"{proj['name']} - {proj['url']}"), ("When", when), ("Browser", br),
                                    ("Result", f"{entry['passed']} passed / {entry['failed']} failed / {entry.get('other', 0)} skipped ({entry['total']} total)"),
                                    ("Duration", f"{entry.get('duration', 0)} s"), ("AI cost", cost_txt)])
        return f"""<div style="font-family:Segoe UI,Arial,sans-serif;max-width:680px;margin:auto;color:#101828">
<div style="background:linear-gradient(135deg,#5b5bf0,#22b8cf);color:#fff;border-radius:12px;padding:18px 20px">
<div style="font-size:12px;opacity:.85;letter-spacing:.08em">XCCELERA QA STUDIO</div>
<div style="font-size:20px;font-weight:800;margin-top:4px">{html.escape(subject.replace('[QA Studio] ', ''))}</div></div>
<table style="margin:14px 0;font-size:14px">{rows}</table>{stop}
<div style="font-size:12px;font-weight:700;letter-spacing:.08em;color:#667085;margin-top:14px">{'ISSUES FOUND' if fails else 'RESULT'}</div>{cards}
<div style="color:#98a2b3;font-size:12px;margin-top:16px">Generated automatically by Xccelera QA Studio. Nothing was sent anywhere until you chose to send it.</div></div>"""

    def data_uri(f):
        p = _img_path(f.get("shot"))
        if p and p.exists() and p.stat().st_size < 600_000:
            return "data:image/png;base64," + base64.b64encode(p.read_bytes()).decode()
        return None

    html_view = page(data_uri)

    # ---------- eml
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["To"] = to or ""
    msg["From"] = os.getenv("MAIL_FROM", "qa-studio@localhost")
    msg["Date"] = datetime.now().astimezone().strftime("%a, %d %b %Y %H:%M:%S %z")
    msg.set_content(text)
    cids = {}

    def cid_for(f):
        p = _img_path(f.get("shot"))
        if p and p.exists():
            cids[f["id"]] = (make_msgid(domain="qa.studio")[1:-1], p)
            return "cid:" + cids[f["id"]][0]
        return None

    msg.add_alternative(page(cid_for), subtype="html")
    for cid, p in cids.values():
        mt = (mimetypes.guess_type(p.name)[0] or "image/png").split("/")
        msg.get_payload()[1].add_related(p.read_bytes(), maintype=mt[0], subtype=mt[1], cid=f"<{cid}>", filename=p.name)
    return {"subject": subject, "text": text, "html": html_view, "eml": msg.as_bytes(), "message": msg,
            "issues": n}


def save(entry: dict) -> dict:
    """reports/bug_reports/<started>/ me report.html / report.eml / report.txt likhta hai. URLs return karta hai."""
    out = REPORTS / "bug_reports" / str(int(entry["started"]))
    out.mkdir(parents=True, exist_ok=True)
    b = build(entry)
    (out / "report.html").write_text(b["html"], encoding="utf-8")
    (out / "report.txt").write_text(b["text"], encoding="utf-8")
    (out / "report.eml").write_bytes(b["eml"])
    base = f"/reports/bug_reports/{int(entry['started'])}"
    return {"html": f"{base}/report.html", "eml": f"{base}/report.eml", "txt": f"{base}/report.txt"}


def smtp_config() -> dict:
    return {"configured": bool(os.getenv("SMTP_HOST") and os.getenv("MAIL_FROM")),
            "to": os.getenv("MAIL_TO", ""), "from": os.getenv("MAIL_FROM", "")}


def send(entry: dict, to: str) -> str:
    """Report ko SMTP se bhejta hai (.env: SMTP_HOST/PORT/USER/PASS, MAIL_FROM, SMTP_SSL=1 optional)."""
    cfg = smtp_config()
    if not cfg["configured"]:
        raise RuntimeError("SMTP is not configured in .env (SMTP_HOST, MAIL_FROM).")
    recipients = [x.strip() for x in re.split(r"[;,]", to) if x.strip()]
    if not recipients:
        raise RuntimeError("Add at least one recipient email.")
    msg = build(entry, to=", ".join(recipients))["message"]
    host, port = os.environ["SMTP_HOST"], int(os.getenv("SMTP_PORT", "587"))
    if os.getenv("SMTP_SSL") == "1":
        server = smtplib.SMTP_SSL(host, port, context=ssl.create_default_context(), timeout=30)
    else:
        server = smtplib.SMTP(host, port, timeout=30)
        server.starttls(context=ssl.create_default_context())
    try:
        if os.getenv("SMTP_USER"):
            server.login(os.environ["SMTP_USER"], os.getenv("SMTP_PASS", ""))
        server.send_message(msg, to_addrs=recipients)
    finally:
        server.quit()
    return f"Sent to {', '.join(recipients)}"
