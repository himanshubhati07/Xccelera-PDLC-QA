"""Bug report documents built from one run: a SHORT e-mail (to copy), and the FULL details as Markdown / HTML / PDF.

The same real problem often fails on many pages (e.g. the newsletter box has no label on 90 pages). So the documents
group failures into distinct problems: "problem X - affects N pages" with the list of pages, how to see it, and the fix.
"""
import base64
import html
import re
from datetime import datetime

import report as R

TOP_IN_EMAIL = 8          # problems named in the short e-mail
PAGE_SIZE = 200          # long lists are shown 200 at a time in the popup (downloads list everything)
MAX_PAGES_LISTED = 12     # pages / links listed per problem in the full report


def _label(test: str, err: str, f: dict):
    """-> (group key, title, plain sample line) for one failing test."""
    w = f.get("where") or {}
    first = (err or "").strip().splitlines()[0] if (err or "").strip() else ""
    if test == "test_external_link_responds" and w.get("link"):
        return ("link", w["link"]), "Broken link: " + w["link"], first
    m = re.search(r"(/\S*) returned HTTP (\d{3})", err or "")
    if m:
        return ("http", m.group(1), m.group(2)), f"Page not found (HTTP {m.group(2)}): {m.group(1)}", first
    lines = [l.strip()[2:] for l in (err or "").splitlines() if l.strip().startswith("- ")]
    if lines and re.match(r"^\w*Error: \S+:\s*$", first):                                           # one failing test can list several separate problems
        return None, None, lines
    first_clean = re.sub(r"^(playwright\._impl\._errors\.)?\w*Error:\s*", "", first)
    txt = re.sub(r"https?://\S+|/[\w\-./%]+", "<page>", first_clean)
    txt = re.sub(r"\d+", "N", txt)[:110]
    return ("text", test, txt), R.pretty(f["id"]).split(" (")[0] + ": " + txt, first


def groups(entry: dict):
    """-> list of problem dicts, biggest first."""
    proj = R.project_of(entry)
    rows = entry.get("results") or []
    R.enrich_where(proj.get("id"), rows)
    out = {}

    def add(key, title, line, f):
        g = out.setdefault(key, {"title": title, "sample": line, "fails": [], "pages": [], "found_on": [], "shot": None})
        g["fails"].append(f)
        w = f.get("where") or {}
        for p in ([w["page"]] if w.get("page") and not w.get("link") else []):
            if p not in g["pages"]:
                g["pages"].append(p)
        for p in w.get("found_on") or []:
            if p not in g["found_on"]:
                g["found_on"].append(p)
        if not g["shot"] and f.get("shot"):
            g["shot"] = f["shot"]

    for f in rows:
        if f["outcome"] != "failed":
            continue
        test = f["id"].split("::")[-1].split("[")[0]
        key, title, extra = _label(test, f.get("error", ""), f)
        if key is not None:
            add(key, title, extra, f)
            continue
        for line in extra:                              # list of "- problem" lines
            norm = re.sub(r"\[.*", "", line)
            norm = re.sub(r"\d+", "N", norm).strip(" :")
            norm = re.sub(r"^N image\(s\) did not load", "Images did not load", norm)
            add(("line", norm), norm[:1].upper() + norm[1:], line, f)
    res = []
    for g in out.values():
        kind, why, fix, simple, impact = R.explain(g["sample"])
        sample_f = dict(g["fails"][0], error=g["sample"])
        res.append({**g, "kind": kind, "why": why, "fix": fix, "simple": simple, "impact": impact,
                    "how": R.how_to_check(kind, sample_f), "count": len(g["fails"]),
                    "affected": g["pages"] or g["found_on"]})
    res.sort(key=lambda g: -g["count"])
    return res


def _head(entry):
    proj = R.project_of(entry)
    when = datetime.fromtimestamp(entry["started"]).strftime("%d %b %Y, %H:%M")
    return proj, when


def short_email(entry: dict) -> dict:
    """A short plain-text e-mail. The long details go in the attached PDF."""
    proj, when = _head(entry)
    gs = groups(entry)
    n = entry.get("failed", 0)
    subject = (f"[QA] {len(gs)} problem(s) found on {proj['name']} - {when}" if n
               else f"[QA] All tests passed on {proj['name']} - {when}")
    L = ["Hi team,", "",
         f"We ran automated tests on {proj['name']} ({proj['url']}) on {when}.",
         f"Result: {entry['passed']} passed, {n} failed, {entry.get('other', 0)} skipped (out of {entry['total']} tests).", ""]
    if gs:
        L.append(f"The {n} failed checks come from {len(gs)} distinct problem(s). The main ones:")
        for i, g in enumerate(gs[:TOP_IN_EMAIL], 1):
            where = f" - {len(g['affected'])} page(s)" if len(g["affected"]) > 1 else ""
            L.append(f"{i}. {g['title']}{where}")
            if g["simple"]:
                L.append(f"   In simple words: {g['simple']}")
        if len(gs) > TOP_IN_EMAIL:
            L.append(f"...and {len(gs) - TOP_IN_EMAIL} more (see the report).")
        L += ["", "Full details (page links, steps to see each problem, suggested fix) are in the attached report (PDF)."]
    else:
        L.append("No problems were found in this run.")
    L += ["", "Regards,", "QA"]
    return {"subject": subject, "body": "\n".join(L)}


def markdown(entry: dict) -> str:
    proj, when = _head(entry)
    gs = groups(entry)
    L = [f"# Bug report - {proj['name']}", "",
         f"- **Site:** {proj['url']}", f"- **When:** {when}",
         f"- **Result:** {entry['passed']} passed, {entry.get('failed', 0)} failed, {entry.get('other', 0)} skipped "
         f"({entry['total']} tests)",
         f"- **Distinct problems:** {len(gs)}", ""]
    if not gs:
        L.append("No problems were found in this run.")
    for i, g in enumerate(gs, 1):
        L += [f"## {i}. {g['title']}", "", f"**Type:** {g['kind']}  ", f"**Affects:** {g['count']} check(s)", ""]
        L.append(f"**What happened:** {g['why']}")
        if g["simple"]:
            L += ["", f"**In simple words:** {g['simple']}"]
        if g["impact"]:
            L += ["", f"**Why it matters:** {g['impact']}"]
        if g["how"]:
            L += ["", f"**See it yourself:** {g['how']}"]
        L += ["", f"**Suggested fix:** {g['fix']}"]
        lw = g["found_on"] if g["found_on"] and not g["pages"] else g["pages"]
        if lw:
            label = "Pages where the link is" if g["found_on"] and not g["pages"] else "Pages affected"
            L += ["", f"**{label}:**", ""]
            L += [f"- {p}" for p in lw]
        L += ["", f"Technical detail: `{(g['sample'] or '')[:200]}`", ""]
    return "\n".join(L)


def full_html(entry: dict, with_images: bool = True, shot_loader=None, all_pages: bool = True) -> str:
    """all_pages=True (downloads/PDF): every page listed. False (popup preview): first few + a click-to-open rest."""
    proj, when = _head(entry)
    gs = groups(entry)
    e = html.escape
    cards = []
    for i, g in enumerate(gs, 1):
        lw = g["found_on"] if g["found_on"] and not g["pages"] else g["pages"]
        label = "Pages where the link is" if g["found_on"] and not g["pages"] else "Pages affected"
        pages = ""
        if lw:
            item = lambda p: f'<li><a href="{e(p)}">{e(p)}</a></li>'
            if all_pages or len(lw) <= MAX_PAGES_LISTED:
                pages = f'<div class="blk"><b>{label} ({len(lw)}):</b><ul>{"".join(item(p) for p in lw)}</ul></div>'
            else:
                rest = ""
                for a in range(MAX_PAGES_LISTED, len(lw), PAGE_SIZE):        # "pages" of 200, each opens on click (no script needed)
                    chunk = lw[a:a + PAGE_SIZE]
                    rest += (f'<details><summary>Show {a + 1} - {a + len(chunk)} of {len(lw)}</summary>'
                             f'<ul>{"".join(item(p) for p in chunk)}</ul></details>')
                pages = f'<div class="blk"><b>{label} ({len(lw)}):</b><ul>{"".join(item(p) for p in lw[:MAX_PAGES_LISTED])}</ul>{rest}</div>'
        row = lambda k, v: f'<div class="blk"><b>{k}:</b> {e(v)}</div>' if v else ""
        img = ""
        if with_images and g["shot"] and shot_loader and i <= 10:     # keep the file small: screenshots for the top problems
            uri = shot_loader(g["shot"])
            if uri:
                img = f'<div class="blk"><img src="{uri}" alt="screenshot"></div>'
        cards.append(f'<div class="card"><h2>{i}. {e(g["title"])}</h2><span class="tag">{e(g["kind"])}</span>'
                     f'<span class="cnt">{g["count"]} check(s)</span>'
                     f'{row("What happened", g["why"])}{row("In simple words", g["simple"])}{row("Why it matters", g["impact"])}'
                     f'{row("See it yourself", g["how"])}{row("Suggested fix", g["fix"])}{pages}{img}'
                     f'<div class="tech">{e((g["sample"] or "")[:200])}</div></div>')
    body = "".join(cards) or '<div class="card ok">No problems were found in this run.</div>'
    return f"""<!doctype html><html><head><meta charset="utf-8"><title>Bug report - {e(proj['name'])}</title><style>
body{{font:14px/1.5 Segoe UI,Arial,sans-serif;color:#101828;max-width:820px;margin:24px auto;padding:0 16px}}
h1{{margin:0 0 4px}} .meta{{color:#475467;margin-bottom:16px}}
.card{{border:1px solid #e4e7ec;border-left:5px solid #b42318;border-radius:10px;padding:12px 16px;margin:14px 0;page-break-inside:avoid}}
.card.ok{{border-left-color:#027a48;font-weight:700}} h2{{font-size:16px;margin:0 0 6px}}
.tag{{background:#fef3f2;color:#b42318;font-weight:700;font-size:12px;padding:2px 9px;border-radius:99px}}
.cnt{{color:#667085;font-size:12px;margin-left:8px}} .blk{{margin-top:7px}} ul{{margin:4px 0 0 18px;padding:0}}
a{{color:#3538cd;word-break:break-all}} img{{max-width:100%;border:1px solid #d0d5dd;border-radius:8px}}
.tech{{margin-top:8px;font:12px Consolas,monospace;background:#f2f4f7;border-radius:8px;padding:6px 9px;color:#b42318;white-space:pre-wrap}}
</style></head><body><h1>Bug report - {e(proj['name'])}</h1>
<div class="meta">{e(proj['url'])} &middot; {e(when)} &middot; {entry['passed']} passed, {entry.get('failed', 0)} failed,
{entry.get('other', 0)} skipped ({entry['total']} tests) &middot; {len(gs)} distinct problem(s)</div>{body}</body></html>"""


def data_uri(path):
    try:
        if path.exists() and path.stat().st_size < 400_000:
            return "data:image/png;base64," + base64.b64encode(path.read_bytes()).decode()
    except OSError:
        pass
    return None
