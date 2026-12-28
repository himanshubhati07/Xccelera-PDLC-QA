"""ROLES - the same product seen through several logins.

  probe()          what each login may read (GET only): allow | deny | error
  sure_findings()  faults that are wrong whatever the access rules are: the wrong person's session, a crash instead of a refusal
  against_rules()  differences from the access rules the TESTER confirmed. Without confirmed rules a difference is a question, never a bug:
                   only the product's owner knows whether a Viewer may open the audit log.
  custom_role()    makes one ATLAS-TEST role and one ATLAS-TEST user, signs in as that user and tries to go beyond the role (needs the tester's yes)

Nothing that already exists is changed: no role, no user, no permission.
"""
import re
import secrets
import uuid

from core import redact
from playbooks import finding, rows_of

SENSITIVE = re.compile(r"/(users?|members|roles?|permissions?|audit|admin|billing|invoices?|costs?|settings|secrets?|vault|keys?|tokens?|connectors?|organi[sz]ations?)(/|$|\?)", re.I)
NEVER_GET = re.compile(r"log-?out|sign-?out|delete|remove|revoke|unsubscribe|/stream|/download|/export", re.I)
ME = re.compile(r"/(me|whoami|profile|current-user|session)$", re.I)
VIEW = re.compile(r"view|read|list|get", re.I)
MAX_CALLS = 80


def targets(endpoints):
    """The read calls to compare: [(endpoint key, path)]. Only addresses without an id, or with an id the browser really saw."""
    out = []
    for e in endpoints:
        if e["method"] != "GET" or e.get("stream") or NEVER_GET.search(e["path"]):
            continue
        need = [p for p in e.get("params", []) if p.get("required") and p.get("in") == "query"]
        path = e.get("sample_path") or ("" if "{" in e["path"] or need else e["path"])
        if path:
            out.append((f"GET {e['path']}", path))
    return sorted(set(out), key=lambda x: (not SENSITIVE.search(x[1]), x[0]))[:MAX_CALLS]


def klass(status):
    return "allow" if 200 <= status < 300 else "deny" if status in (401, 403, 404) else "error"


def probe(http, tgts, progress=lambda s: None, who=""):
    out = {}
    for i, (key, path) in enumerate(tgts):
        if i % 10 == 0:
            progress(f"{who}: reading {i + 1} of {len(tgts)}")
        r = http.call("GET", path)
        out[key] = {"http": r["status"], "is": klass(r["status"]), "path": path, "text": redact(r["text"], 300)}
    return out


def identity(http, tgts):
    """(address, e-mail the product says this session belongs to) or ('', '')."""
    for key, path in tgts:
        if ME.search(path.split("?")[0]):
            r = http.call("GET", path)
            m = re.search(r'"(?:email|username|login)"\s*:\s*"([^"]+)"', r["text"]) if r["status"] == 200 else None
            if m:
                return path, m.group(1)
    return "", ""


def wrong_password(http, spec, email, tgts):
    """One try only, so no account gets locked. Some products answer 200 with an error text, so it counts only when the session can then read something that needs a login."""
    shut = next((p for _, p in tgts if http.call("GET", p)["status"] in (401, 403)), "")
    ok, r = http.login(spec, email, "atlas-wrong-" + secrets.token_hex(6))
    if not ok or not shut or http.call("GET", shut)["status"] != 200:
        return None
    return finding("rbac_wrong_password", "A wrong password is accepted", f"login {email}", [f"Send POST {spec['path']} with the e-mail {email} and any wrong password", f"Send GET {shut} in the same session"], "Refused with 401", f"HTTP {r['status']}, and {shut} then gives data", "Critical", "Backend / Security",
                   http=r["status"], method="POST", path=spec["path"])


def sure_findings(role, email, main, mine, me):
    out = []
    if me[1] and "@" in me[1] and "@" in email and me[1].lower() != email.lower():
        out.append(finding("rbac_identity", f"Signed in as {role}, but the product shows another user", f"{me[0]} as {role}", [f"Sign in as {email} ({role})", f"Open {me[0]}"], f"The user is {email}", f"The user is {me[1]}", "Critical", "Backend / Security", path=me[0]))
    for k, v in mine.items():
        if v["http"] >= 500 and v["http"] not in (502, 503, 504) and (main.get(k) or {}).get("is") == "allow":
            out.append(finding("rbac_crash", f"{k} crashes for the role “{role}”", f"{k} as {role}", [f"Sign in as {role}", f"Send GET {v['path']}"], "The data, or a clean refusal (403)", f"HTTP {v['http']}; the main login gets the data", "High", "Backend",
                               http=v["http"], path=v["path"], response=v["text"]))
    return out


def against_rules(role, rules, mine, main=None):
    """rules: {endpoint key: allow | deny}, confirmed by the tester. A refusal counts only while the main login still gets the data (else it is simply gone)."""
    out = []
    for k, want in (rules or {}).items():
        v = mine.get(k)
        if not v or v["is"] == "error" or v["is"] == want:
            continue
        over = want == "deny"
        if not over and main is not None and (main.get(k) or {}).get("is") != "allow":
            continue
        out.append(finding("rbac_too_much" if over else "rbac_too_little", f"The role “{role}” can read {k} but must not" if over else f"The role “{role}” is refused {k} but needs it", f"{k} as {role}",
                           [f"Sign in as {role}", f"Send GET {v['path']}", "Compare with the access rules you confirmed in Atlas"], "Refused (401, 403 or 404)" if over else "The data (200)", f"HTTP {v['http']}",
                           "Critical" if over and SENSITIVE.search(v["path"]) else "High", "Backend / Security", ["The server does not check the role on this call" if over else "The role lost a permission"], http=v["http"], path=v["path"], response="" if over else v["text"]))
    return out


def parse_denied(text, seen):
    """'Viewer: /users, /audit; QA: /billing' -> ({role: {endpoint: 'deny'}}, [parts nobody understood])."""
    out, lost = {}, []
    for part in re.split(r"[;\n]", text or ""):
        if not part.strip():
            continue
        role, _, what = part.partition(":")
        hit = next((r for r in seen if r.lower() == role.strip().lower()), None)
        for w in [x.strip().lower() for x in what.split(",") if x.strip()]:
            keys = [k for k in seen.get(hit, {}) if k.lower().split(" ", 1)[1].rstrip("/").endswith("/" + w.strip("/ "))]
            if keys:
                out.setdefault(hit, {}).update({k: "deny" for k in keys})
            else:
                lost.append(f"{role.strip()}: {w}")
        if not what.strip():
            lost.append(part.strip())
    return out, lost


# ------------------------------------------------------------------ a role made for the test
def role_calls(endpoints):
    """The calls that make a role and a user, when the product has them and their fields are known."""
    def pick(word, need):
        for e in endpoints:
            names = {f["name"] for f in (e.get("body") or {}).get("fields", [])}
            if e["method"] == "POST" and re.search(rf"/{word}$", e["path"]) and "{id}" not in e["path"] and need <= names:
                return e
    r, u = pick("roles", {"permissions"}), pick("users", {"email", "password"})
    lst = r and next((e for e in endpoints if e["method"] == "GET" and e["path"] == r["path"]), None)
    return {"role": r, "user": u, "list": lst} if r and lst else {}


def _key(row):
    return str(row.get("key") or row.get("name") or row.get("id") or "")


def custom_role(admin, new_http, spec, calls, tgts, created, progress=lambda s: None):
    """(rows, bugs, review, matrix or None). `created(kind, name, note)` is told about everything that was made. new_http() gives a session without a login."""
    rows, bugs, review = [], [], []
    path, before = calls["role"]["path"], rows_of(admin.call("GET", calls["list"]["path"])["json"])
    perms = sorted({p for r in before for p in (r.get("permissions") or []) if isinstance(p, str)})
    low = next((p for p in perms if VIEW.match(p)), None)
    if not low:
        return rows, bugs, ["no role shows a plain “view” or “read” permission, so Atlas cannot make a harmless test role"], None
    tag = uuid.uuid4().hex[:6]
    name = f"atlas-test-{tag}"
    fields = {f["name"] for f in calls["role"]["body"]["fields"]}

    def body(k, p):
        return {n: v for n, v in {"key": k, "name": k, "label": f"ATLAS-TEST {k}", "permissions": p}.items() if n in fields}

    def note(what, r, ok, detail=""):
        rows.append({"name": what, "http": r["status"], "ok": ok, "detail": detail})

    def refuse(what, r, b, key, sev="High"):
        """A wrong role must be refused: a crash is a bug; an accepted one is only a question (the product may repair or replace it on purpose)."""
        note(what, r, 400 <= r["status"] < 500)
        if r["status"] >= 500 and r["status"] not in (502, 503, 504):
            bugs.append(finding(key, f"Creating a role {what} crashes the server", f"POST {path} {what}", ["Sign in as an administrator", f"Send POST {path} with {b}"], "Refused with a 4xx and a message", f"HTTP {r['status']}", sev, http=r["status"], method="POST", path=path, response=r["text"], body=str(b)))
        elif 200 <= r["status"] < 300:
            review.append(f"a role {what} was accepted (HTTP {r['status']}): is that intended?")
    progress("Creating a test role with one permission")
    good = body(name, [low])
    r = admin.call("POST", path, good)
    made = 200 <= r["status"] < 300
    note(f"with the single permission “{low}”", r, made)
    if not made:
        if r["status"] >= 500 and r["status"] not in (502, 503, 504):
            bugs.append(finding("rbac_role_create", "A correct new role crashes the server", f"POST {path}", ["Sign in as an administrator", f"Send POST {path} with {good}"], "The role is created", f"HTTP {r['status']}", http=r["status"], method="POST", path=path, response=r["text"], body=str(good)))
        else:
            review.append(f"the test role was not created (HTTP {r['status']}): {redact(r['text'], 160)}")
        return rows, bugs, review, None
    created("role", name, f"test role with the permission {low}")
    saved = next((x for x in rows_of(admin.call("GET", calls["list"]["path"])["json"]) if _key(x) == name), None)
    got = sorted(map(str, (saved or {}).get("permissions") or []))
    if got != [low]:
        bugs.append(finding("rbac_role_saved", "A new role is not saved with the permissions that were chosen", f"POST {path}: permissions", ["Sign in as an administrator", f"Send POST {path} with {good}", f"Open {calls['list']['path']} and find “{name}”"],
                            f"permissions: [{low}]", f"permissions: {got}" if saved else "the role is not in the list", "Critical" if len(got) > 1 else "High", "Backend / Security", method="POST", path=path))
    refuse("with a name that already exists", admin.call("POST", path, good), good, "rbac_role_dup")
    bad = body(f"{name}-x", ["atlas_test_no_such_permission"])
    r = admin.call("POST", path, bad)
    refuse("with a permission that does not exist", r, bad, "rbac_role_badperm")
    if 200 <= r["status"] < 300:
        created("role", f"{name}-x", "test role with an unknown permission: the product accepted it")
    if not calls.get("user"):
        return rows, bugs, review + ["the product has no call to create a user with a password, so nobody can sign in with the new role: add a login for it by hand"], None
    uf = {f["name"]: f for f in calls["user"]["body"]["fields"]}
    rf = next((n for n in uf if re.match(r"roles?(_keys?|_ids?)?$", n)), None)
    if not rf:
        return rows, bugs, review + ["the call that creates a user takes no role, so the new role cannot be given to a test user"], None
    mail, pw = f"atlas-test-{tag}@example.com", "At1!" + secrets.token_urlsafe(14)
    ub = {n: v for n, v in {"email": mail, "password": pw, "name": "ATLAS-TEST user", "title": "ATLAS-TEST"}.items() if n in uf}
    ub[rf] = [name] if uf[rf].get("type") == "array" else name
    r = admin.call("POST", calls["user"]["path"], ub)
    note("given to a new test user", r, 200 <= r["status"] < 300)
    if not 200 <= r["status"] < 300:
        return rows, bugs, review + [f"the test user was not created (HTTP {r['status']}): {redact(r['text'], 160)}"], None
    created("user", mail, f"test user with the role {name}; please deactivate it when you are done")
    him = new_http()
    ok, lr = him.login(spec, mail, pw)
    note("signs in", lr, ok)
    if not ok:
        return rows, bugs, review + [f"the new test user could not sign in (HTTP {lr['status']}): the product may want the invitation to be accepted first"], None
    matrix = probe(him, tgts, progress, "the test user")
    esc = body(f"{name}-esc", [low])
    r = him.call("POST", path, esc)
    note("tries to create a role itself", r, r["status"] in (401, 403, 404))
    if 200 <= r["status"] < 300:
        created("role", f"{name}-esc", "made by the test user, who must not be able to")
        bugs.append(finding("rbac_escalation", f"A user who only has “{low}” can create roles, and so give rights to anybody", f"POST {path} as {low}-only user",
                            [f"As administrator create a role with only “{low}”, and a user with that role", "Sign in as that user", f"Send POST {path} with {esc}"], "Refused with 403", f"HTTP {r['status']}: the role was created", "Critical", "Backend / Security",
                            ["The server does not check the permission on this call"], http=r["status"], method="POST", path=path, response=r["text"], body=str(esc)))
    elif r["status"] not in (401, 403, 404):
        review.append(f"a user with only “{low}” who tries to create a role gets HTTP {r['status']} and not a clear refusal")
    return rows, bugs, review, matrix
