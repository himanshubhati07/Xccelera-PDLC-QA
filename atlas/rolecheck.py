"""Role comparison: the same screens opened by two different users, side by side.

Needs a second login (saved in the Credentials tab as a "login" with a name such as "Viewer"). For the main user and for each role login we
sign in, open every distinct screen and note what happened: open, closed ("you do not have access"), sent back to the login, or broken.
The first run is only a record: the tester looks at it and approves it as the expected picture. Later runs fail when a role can open a
screen it could not before, or loses a screen it had. A non-main role that can open an admin-looking screen is raised as a warning
every time, because that is the usual shape of a permission bug.
"""
import json
import re

import discover

ADMIN_WORDS = re.compile(r"admin|users?|roles?|team|billing|audit|company|settings|permission|security|api keys?|access", re.I)
MAX_SCREENS = 25


def key_of(s):
    return (s.get("path") or "/") + (s.get("route") or "")


def distinct(screens):
    seen, out = set(), []
    for s in screens:
        k = key_of(s)
        if s.get("path") and not s.get("error") and k not in seen:
            seen.add(k)
            out.append(s)
    return out[:MAX_SCREENS]


def probe_screen(page, base, s):
    """What does this user get on this screen? Returns (state, note): open | closed | login | broken."""
    try:
        page.goto(base + s["path"] + (s.get("route") or ""), wait_until="domcontentloaded", timeout=20000)
        page.wait_for_timeout(900)
        if s.get("via") and not s.get("route") and s["path"] in ("/", ""):                 # a menu-driven page: the screen is a menu entry
            try:
                page.get_by_text(s["via"], exact=True).first.click(timeout=3500)
                page.wait_for_timeout(1000)
            except Exception:                                                              # noqa: BLE001
                return "closed", "the menu entry is not shown to this user"
        try:
            page.wait_for_load_state("networkidle", timeout=8000)
        except Exception:                                                                  # noqa: BLE001
            pass
        if discover.is_login_page(page):
            return "login", "sent back to the login page"
        body = page.inner_text("body")[:6000]
        if discover.DENIED.search(body[:1500]) and len(body) < 900:
            line = next((ln.strip() for ln in body.splitlines() if discover.DENIED.search(ln)), "")
            return "closed", line[:100] or "access denied"
        return "open", ""
    except Exception as exc:                                                               # noqa: BLE001
        return "broken", str(exc).split("\n")[0][:100]


def probe_user(page, base, screens, progress=lambda m: None):
    out = {}
    for i, s in enumerate(screens):
        progress(f"{i + 1}/{len(screens)} {s.get('name') or s['path']}")
        out[key_of(s)] = probe_screen(page, base, s)
    return out


def matrix(per_user, screens):
    """per_user: {role: {key: (state, note)}} -> rows [{key, name, states: {role: state}, notes: {role: note}}]"""
    rows = []
    for s in screens:
        k = key_of(s)
        rows.append({"key": k, "name": s.get("name") or s["path"], "states": {r: v.get(k, ("missing", ""))[0] for r, v in per_user.items()},
                     "notes": {r: v.get(k, ("", ""))[1] for r, v in per_user.items()}})
    return rows


def judge(rows, main_role, baseline=None):
    """Returns (problems, warnings). problems fail the check; warnings are listed but do not fail it."""
    problems, warnings = [], []
    for r in rows:
        for role, st in r["states"].items():
            if role == main_role:
                continue
            if st == "open" and ADMIN_WORDS.search(r["name"]):
                warnings.append(f"“{role}” can open “{r['name']}”. Is that meant for this role?")
            if st == "broken":
                problems.append(f"“{role}”: “{r['name']}” did not load ({r['notes'].get(role, '')})")
    if baseline:
        for r in rows:
            was = baseline.get(r["key"]) or {}
            for role, st in r["states"].items():
                old = was.get(role)
                if old and old != st:
                    problems.append(f"“{role}”: “{r['name']}” was {old}, now {st}")
    return problems, warnings


def snapshot(rows):
    return {r["key"]: dict(r["states"]) for r in rows}


def save_baseline(path, rows):
    path.write_text(json.dumps(snapshot(rows), indent=1), encoding="utf-8")


def load_baseline(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:                                                                      # noqa: BLE001
        return None
