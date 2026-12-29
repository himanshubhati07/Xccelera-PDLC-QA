"""What is this site? Atlas's understanding of the product, built from what exploring really saw.

Two steps:
  signals()   plain code, no AI, nothing guessed: every page, API, form, tab, stage, upload and document is searched for the marks of
              a feature (a login, roles and permissions, rules per attribute, a chat assistant, documents it answers from, agents,
              a staged or a user-built workflow, approvals, tools, uploads of drawings or pictures, exports, payments...). Each
              signal keeps the evidence it was found in ("the page /admin/roles shows “Roles”", "the API POST /api/workflows").
  profile()   the AI reads the evidence and writes what the product is, who uses it, its features, how access is controlled
              and how its agents work together. Every claim must name the evidence it rests on; a claim without evidence is
              kept but marked as a guess, so the tester sees what is known and what is only likely.

The result is saved per project (understanding.json) and used to write the test suite and to find what is not tested yet (testmap.py).
"""
import re
import time

from core import load_json, redact, save_json

# key: (label, pattern, where it may be found). where: p = page words and names, a = API paths, f = form fields and buttons, d = documents
SIGNALS = {
    "login": ("Sign-in", r"\b(log ?in|sign ?in|password)\b", "pf"),
    "signup": ("Sign-up (new accounts)", r"\b(sign ?up|register|create (an |your )?account|get started free)\b", "pfa"),
    "reset": ("Forgot / reset password", r"\b(forgot (your )?password|reset (your )?password)\b", "pfa"),
    "sso": ("Single sign-on (Google, Microsoft...)", r"\b(sign in with (google|microsoft|github|apple)|continue with (google|microsoft)|single sign[- ]on|\bsso\b|okta|azure ad)\b", "pf"),
    "roles": ("Roles and permissions", r"\b(roles?|permissions?|access control|user management|admin(istrator)?s?|invite (a )?(user|member)|members?|team members?)\b", "pfad"),
    "abac": ("Access by owner, team or region", r"\b(access polic(y|ies)|permission polic(y|ies)|polic(y|ies) (engine|rules?)|attribute[- ]based|access rules?|row[- ]level|departments?|regions?|branch(es)?|owner(ship)?|visibility|shared with|data scope)\b", "pfad"),
    "tenant": ("Several organisations or workspaces", r"\b(organi[sz]ations?|workspaces?|tenants?|switch (company|account|workspace))\b", "pfa"),
    "chat": ("A chat assistant", r"\b(ask (me|anything|a question)|chat|assistant|copilot|type (a|your) message|send message)\b", "pfa"),
    "rag": ("Answers from documents", r"\b(knowledge( base)?|sources?|citations?|cited|embeddings?|vectors?|semantic search|retriev\w*|from (your|the) documents)\b", "pfad"),
    "agent": ("AI agents", r"\b(agents?|ai (agent|assistant)|autonomous|run (the )?(agent|extraction|analysis)|generate|extract(ion)?|analy[sz]e)\b", "pfad"),
    "workflow": ("A workflow of steps or stages", r"\b(workflows?|pipelines?|stages?|steps?|playbooks?|runs?|orchestrat\w*)\b", "pfad"),
    "dynamic_workflow": ("Workflows the user builds", r"\b(workflow builder|new workflow|create (a )?workflow|edit workflow|add (a )?(step|node|stage)|canvas|drag( and drop)?|connect (the )?(nodes|steps))\b", "pfad"),
    "gate": ("Human approval steps", r"\b(approv(e|al|ed)|awaiting (approval|review)|sign[- ]off|human (review|in the loop)|gate|reviewer)\b", "pfad"),
    "tools": ("Tools and links to other services", r"\b(tools?|integrations?|connectors?|mcp|model context protocol|webhooks?|plugins?|api keys?)\b", "pfad"),
    "memory": ("Saved conversations", r"\b(chat history|conversation history|threads?|past (chats|conversations)|new chat)\b", "pfa"),
    "models": ("AI models named", r"\b(gpt-?\d|claude|gemini|llama|mistral|deepseek|openai|anthropic|llm|language model)\b", "pfad"),
    "image": ("Pictures or drawings are read", r"\b(images?|photos?|pictures?|drawings?|cad|dwg|dxf|floor ?plans?|diagrams?)\b", "pfd"),
    "audio": ("Audio or speech", r"\b(audio|voice|speech|microphone|record(ing)?|transcri\w+)\b", "pfd"),
    "video": ("Video", r"\b(videos?|mp4)\b", "pfd"),
    "ocr": ("Scanned documents or PDFs are read", r"\b(ocr|scann?ed|pdfs?|invoices?|receipts?)\b", "pfd"),
    "search": ("Search, filters, sorting, pages", r"\b(search|filters?|sort( by)?|pagination|next page|per page)\b", "pf"),
    "export": ("Export or download", r"\b(export|download|csv|xlsx|excel|pdf report)\b", "pfa"),
    "import": ("Import or bulk upload", r"\b(import|bulk upload|upload (a )?(csv|excel|file))\b", "pfa"),
    "notify": ("Notifications or e-mails", r"\b(notifications?|alerts?|e-?mail (me|alerts|notifications)|inbox)\b", "pfa"),
    "payment": ("Payments or billing", r"\b(payments?|checkout|billing|invoices?|subscriptions?|plans? and pricing|credit card|upi)\b", "pfa"),
    "i18n": ("Several languages", r"\b(language|english|hindi|español|français|deutsch|locale)\b", "pf"),
    "audit": ("Activity or audit log", r"\b(audit( log| trail)?|activity( log)?|history|change log)\b", "pfa"),
    "settings": ("Settings and profile", r"\b(settings|preferences|my profile|account settings)\b", "pfa"),
    "dashboard": ("Dashboards and reports", r"\b(dashboards?|reports?|analytics|charts?|kpis?)\b", "pfa"),
}

# How much a place proves: 3 = the product is built around it (an API path, a page name or address, a stage, a menu tab);
# 2 = a control a person can use (a form field, a button); 1 = only words on a page or in a document (an article can mention "agents").
STRONG, CONTROL, MENTION = 3, 2, 1


def is_article(path):
    """An article or post page (/blog/how-transformers-work): what it shows is content about a subject, not a feature of the site."""
    last = (path or "").rstrip("/").rsplit("/", 1)[-1]
    return path.count("/") >= 2 and last.count("-") >= 2 and len(last) > 18


def _texts(d, docs=()):
    """Everything exploring saw, as (where, place, text, strength) pieces. where: p page, a API, f form, d document."""
    out = []
    for sc in d.get("screens", []):
        if sc.get("error"):
            continue
        place = sc.get("path") or sc.get("name") or ""
        if is_article(place):
            out.append(("p", place, " ".join([sc.get("name", ""), sc.get("title", "")] + [str(w) for w in (sc.get("shows") or [])[:80]]), MENTION))
            continue
        out.append(("p", place, f"{sc.get('name', '')} {place.replace('/', ' ').replace('-', ' ')}", STRONG))
        out.append(("p", place, sc.get("title", "") or "", CONTROL))
        for w in (sc.get("shows") or [])[:80]:
            out.append(("p", place, str(w), MENTION))
        for t in sc.get("tabs") or []:
            out.append(("p", place, t.get("name", ""), STRONG))
            out.append(("f", place, " ".join(list(t.get("buttons", []))[:10] + list(t.get("fields", []))[:10]), CONTROL))
        for st in sc.get("stages") or []:
            out.append(("p", place, str(st.get("name", "")), STRONG))
            out.append(("f", place, " ".join(str(x) for x in (st.get("actions") or [])[:10]) + " " + " ".join((f.get("label") or "") for f in st.get("files", [])) + " "
                        + " ".join(b.get("label") or b.get("placeholder") or "" for b in st.get("boxes", [])), CONTROL))
            out.append(("p", place, str(st.get("summary", "")), MENTION))
        for x in (sc.get("deep") or []) + ([sc["surfaces"]] if isinstance(sc.get("surfaces"), dict) else []):
            labels = [b.get("label") or b.get("placeholder") or b.get("name") or "" for b in x.get("boxes", [])]
            out.append(("f", place, " ".join([x.get("via", "")] + labels + [b.get("text", "") for b in x.get("btns", [])] + [f.get("label") or "" for f in x.get("files", [])]), CONTROL))
    for e in d.get("endpoints", []):
        path = _path(e.get("path", ""))
        out.append(("a", f"{e.get('method')} {path}", f"{path.replace('/', ' ').replace('-', ' ').replace('_', ' ')} {e.get('summary') or ''} {e.get('tag') or ''}", STRONG))
    for r in (d.get("code_routes") or {}).get("pages", []):
        out.append(("p", r, r.replace("/", " ").replace("-", " "), CONTROL))
    for doc in docs or []:
        text = (doc.get("text") or "")[:40000]
        for para in re.split(r"\n\s*\n", text)[:400]:
            if para.strip():
                out.append(("d", doc.get("name", "document"), para[:600], MENTION))
    return out


def _path(p):
    """The path of an API address, without the scheme and host of another server."""
    from urllib.parse import urlparse
    return urlparse(p).path if "://" in (p or "") else (p or "")


def _evidence(where, place, text, m):
    word = m.group(0).strip()
    kind = {"p": "the page", "a": "the API", "f": "a form on", "d": "the document"}[where]
    return f"{kind} {place[:70]} shows “{word}”" if where != "a" else f"the API {place[:80]}"


def _sig(label, ev, strength):
    """ev = [(strength, text)]. found = something a person can use or the product is built around; mentioned = only words on a page."""
    ev = sorted(ev, key=lambda x: -x[0])
    top = ev[0][0] if ev else 0
    return {"label": label, "found": top >= CONTROL, "mentioned": top == MENTION, "strength": top, "evidence": [t for _s, t in ev[:6]]}


def signals(d, docs=(), entries=(), role_logins=(), two_step=False):
    """{key: {"label", "found", "mentioned", "strength", "evidence": [...]}} from what exploring saw. Plain code: the same site always gives the same answer."""
    pieces = _texts(d, docs)
    out = {}
    for key, (label, pat, where) in SIGNALS.items():
        rx = re.compile(pat, re.I)
        ev, seen = [], set()
        for w, place, text, strength in pieces:
            if w not in where:
                continue
            m = rx.search(text or "")
            if m:
                e = _evidence(w, place, text, m)
                if e not in seen:
                    seen.add(e)
                    ev.append((strength, e))
        out[key] = _sig(label, ev, 0)

    def add(key, text, strength=STRONG, label=None):
        o = out.get(key) or {"label": label or key, "evidence": [], "strength": 0}
        cur = [(o.get("strength", 0), t) for t in o.get("evidence", [])]
        out[key] = _sig(label or o["label"], [(strength, text)] + cur, 0)

    eps = d.get("endpoints", [])
    files = [(sc.get("path"), f) for sc in d.get("screens", []) for x in (sc.get("deep") or []) + (sc.get("stages") or []) + ([sc["surfaces"]] if isinstance(sc.get("surfaces"), dict) else []) for f in x.get("files", [])]
    multipart = [e for e in eps if e.get("multipart")]
    for key, label in (("upload", "File uploads"), ("stream", "Answers that stream in word by word"), ("api", "An API the pages call"), ("crud", "Records are created, changed or deleted"),
                       ("public", "Pages for visitors (no login)"), ("two_step", "Two-step sign-in (a code after the password)"), ("role_logins", "Logins for more than one role were given"),
                       ("stages", "A staged workflow (a stepper of stages)")):
        out[key] = _sig(label, [], 0)
    for p, f in files[:4]:
        add("upload", f"a file field on {p}" + (f" (accepts {f.get('accept')})" if isinstance(f, dict) and f.get("accept") else ""))
    for e in multipart[:2]:
        add("upload", f"the API {e['method']} {_path(e['path'])} takes files")
    accepts = " ".join(str(f.get("accept") or "") for _p, f in files if isinstance(f, dict)).lower()
    for key, rx in (("image", r"image|png|jpe?g|dwg|dxf|svg"), ("audio", r"audio|mp3|wav|m4a"), ("video", r"video|mp4|mov"), ("ocr", r"pdf")):
        if re.search(rx, accepts):
            add(key, f"a file field accepts {re.search(rx, accepts).group(0)} files")
    for e in [e for e in eps if e.get("stream")][:3]:
        add("stream", f"the API {e['method']} {_path(e['path'])} streams")
    if eps:
        add("api", f"{len(eps)} API calls were seen")
    for w in sorted({re.sub(r"/\{[^}]+\}|/:\w+|/\d+", "", _path(e["path"])) for e in eps if e.get("method") in ("POST", "PUT", "PATCH", "DELETE")})[:6]:
        add("crud", f"the API changes {w}")
    if d.get("public") or d.get("public_area"):
        add("public", "the site opens without a login" if d.get("public") else "some data is shown to visitors")
    if two_step:
        add("two_step", "the sign-in asked for a code")
    for r in list(role_logins)[:4]:
        add("role_logins", f"a login named “{r}”")
    for p, st in [(sc.get("path"), sc.get("stepper")) for sc in d.get("screens", []) if sc.get("stepper")][:2]:
        txt = f"the page {p} has the stages: {' → '.join(str(x.get('name') if isinstance(x, dict) else x) for x in (st or [])[:12])}"
        add("stages", txt)
        add("workflow", txt)
    for e in entries or []:                                               # agent entry points found by agents.detect
        add("chat" if e.get("kind") == "chat" else "agent", f"an agent starts from a {e.get('kind')} on {e.get('path')}: {e.get('label', '')[:60]}",
            MENTION if is_article(e.get("path", "")) else STRONG if e.get("kind") in ("chat", "upload", "api", "workflow") else CONTROL)
    if d.get("login"):
        add("login", f"the sign-in calls {d['login'].get('method')} {_path(d['login'].get('path', ''))}")
    elif d.get("public"):
        out["login"]["found"] = False                                     # a public site without its own sign-in call: the word "password" is not a login
    if not (out["chat"]["found"] or out["agent"]["found"]) and out["rag"]["strength"] < STRONG:
        out["rag"]["found"] = False                                       # without an AI part, document words alone do not make a RAG
    return out


def entities(d):
    """The kinds of record the product keeps (from API paths and page names): tenders, clients, users..."""
    skip = {"api", "v1", "v2", "v3", "auth", "me", "health", "config", "graphql", "static", "public", "internal", "app", "admin", "search", "list", "all"}
    names = {}
    for e in d.get("endpoints", []):
        for seg in _path(e.get("path", "")).split("/"):
            s = seg.lower()
            if not s or s in skip or s.startswith(("{", ":")) or re.fullmatch(r"[\d-]+|[0-9a-f]{8,}", s) or len(s) < 3:
                continue
            names[s] = names.get(s, 0) + 1
    return [n for n, _ in sorted(names.items(), key=lambda x: -x[1])][:25]


PROMPT = """You are a senior QA lead. From the EVIDENCE that Atlas collected by exploring a web product (read-only), write what the product is.
Every claim must cite the evidence numbers it rests on, like "ev": [3, 7]. If you think something is likely but have no evidence, still write it with "ev": [] — it will be shown as a guess. Never invent pages, roles or features.

Product: {name} ({url})
Pages: {pages}
Kinds of record (from the API): {entities}
Agent entry points: {entries}
Workflow stages seen: {stages}

EVIDENCE:
{evidence}

DOCUMENTS (may be empty):
{docs}

Return JSON only:
{{"purpose": "2-3 plain sentences: what the product does and for whom", "ev": [],
 "users": [{{"who": "kind of user", "does": "what they do with it", "ev": []}}],
 "features": [{{"name": "feature", "what": "one sentence", "where": "page or API", "ev": []}}],
 "access": {{"model": "none|rbac|abac|rbac+abac|unknown", "roles": ["role names seen"], "rules": "how access seems to be decided, one sentence", "ev": []}},
 "ai": {{"has_ai": true, "kinds": ["chat|rag|agent|extraction|generation|classification|workflow"], "what": "what the AI does, one or two sentences", "models": [], "ev": []}},
 "workflow": {{"exists": false, "kind": "none|static|dynamic|both", "multi_agent": false,
   "steps": [{{"name": "stage or agent", "agent": "what does the work (agent name or person)", "gets": "its input", "gives": "its output, handed to the next step", "human_gate": false}}],
   "how_it_runs": "one or two sentences: who starts it, how output moves between agents, where a person approves", "ev": []}},
 "integrations": [{{"name": "...", "ev": []}}],
 "risks": [{{"risk": "what could go badly wrong for users or the business, one sentence", "why": "short", "ev": []}}],
 "unknowns": ["what could not be seen from outside and would need a second login, a document or a person to confirm"]}}"""


def _clean(obj, n_ev):
    """Keep only evidence numbers that exist; a claim left without evidence becomes a guess."""
    if isinstance(obj, dict):
        if "ev" in obj:
            ev = [int(x) for x in (obj.get("ev") or []) if str(x).isdigit() and 1 <= int(x) <= n_ev]
            obj["ev"] = ev
            obj["guess"] = not ev
        for v in obj.values():
            _clean(v, n_ev)
    elif isinstance(obj, list):
        for v in obj:
            _clean(v, n_ev)
    return obj


def evidence_list(sig):
    """Numbered evidence lines for the AI and for the page: [(n, key, text)]."""
    out = []
    for key, s in sig.items():
        for e in s["evidence"][:4]:
            out.append((len(out) + 1, key, e))
    return out


def flags(sig, prof=None):
    """{feature: "yes" | "likely" | "no"}: yes = evidence on the site; likely = only the AI thinks so (a guess); no = nothing seen."""
    p = prof or {}
    ai = p.get("ai") or {}
    deny = {k for k in ("chat", "rag", "agent", "workflow", "dynamic_workflow", "gate", "tools") if p and ai.get("has_ai") is False}
    f = {}
    for k, s in sig.items():
        if s.get("strength", 3 if s["found"] else 0) >= STRONG or (s["found"] and k not in deny):
            f[k] = "yes"
        elif s["found"] or s.get("mentioned"):
            f[k] = "likely" if (s["found"] or not p) else "no"     # only words on a page: likely until the AI reading says otherwise
        else:
            f[k] = "no"
    wf = p.get("workflow") or {}
    acc = p.get("access") or {}
    upgrade = {"chat": "chat" in (ai.get("kinds") or []), "rag": "rag" in (ai.get("kinds") or []), "agent": bool(set(ai.get("kinds") or []) & {"agent", "extraction", "generation", "classification"}),
               "workflow": bool(wf.get("exists")), "dynamic_workflow": wf.get("kind") in ("dynamic", "both"), "gate": any(s.get("human_gate") for s in wf.get("steps") or []),
               "roles": acc.get("model") in ("rbac", "rbac+abac") or bool(acc.get("roles")), "abac": acc.get("model") in ("abac", "rbac+abac")}
    for k, v in upgrade.items():
        if v and f.get(k) == "no":
            f[k] = "likely"
    f["ai"] = "yes" if any(f.get(k) == "yes" for k in ("chat", "rag", "agent")) else ("likely" if ai.get("has_ai") or any(f.get(k) == "likely" for k in ("chat", "rag", "agent")) else "no")
    f["multi_agent"] = "yes" if wf.get("multi_agent") and f.get("workflow") == "yes" else ("likely" if wf.get("multi_agent") else "no")
    return f


def understand(c, d, docs=(), entries=(), role_logins=(), two_step=False, brain=None, progress=lambda m: None):
    """Signals (always) + the AI profile (when the AI is available). Returns the understanding dict (see the module text)."""
    sig = signals(d, docs, entries, role_logins, two_step)
    ev = evidence_list(sig)
    prof, err = None, ""
    if brain is not None:
        progress("Working out what the site is about, from what exploring saw")
        stages = "; ".join(e for s in [sig["stages"]] for e in s["evidence"]) or "(none)"
        try:
            prof = brain.ask_json(PROMPT.format(name=c.get("name", ""), url=c.get("url", ""), pages=", ".join(f"{s.get('name')} ({s.get('path')})" for s in d.get("screens", []) if not s.get("error"))[:3000],
                                                entities=", ".join(entities(d)) or "(none seen)", entries="; ".join(f"{e.get('kind')} on {e.get('path')}: {e.get('label', '')[:60]}" for e in list(entries)[:12]) or "(none)",
                                                stages=stages[:1500], evidence="\n".join(f"{n}. [{k}] {t}" for n, k, t in ev)[:14000],
                                                docs="\n\n".join(f"{x.get('name')}:\n{(x.get('text') or '')[:6000]}" for x in docs or [])[:18000] or "(none)"),
                                  "You describe web products for a QA team, strictly from evidence. Mark guesses honestly.", timeout=240)
            prof = _clean(prof if isinstance(prof, dict) else {}, len(ev))
        except Exception as exc:                                         # noqa: BLE001  (the signals alone still make a useful picture)
            err = redact(str(exc).splitlines()[0] if str(exc) else type(exc).__name__, 160)
            prof = None
    return {"at": int(time.time()), "signals": sig, "evidence": [{"n": n, "key": k, "text": t} for n, k, t in ev], "entities": entities(d), "profile": prof,
            "flags": flags(sig, prof), "by": "ai" if prof else "rules", "error": err,
            "pages": len([s for s in d.get("screens", []) if not s.get("error")]), "apis": len(d.get("endpoints", []))}


def save(folder, u):
    save_json(folder / "understanding.json", u)


def load(folder):
    """The saved understanding, with the names of what exploring saw as they are called today (a file saved earlier may carry an older name)."""
    u = load_json(folder / "understanding.json", None)
    for k, sig in ((u or {}).get("signals") or {}).items():
        if k in SIGNALS and isinstance(sig, dict):
            sig["label"] = SIGNALS[k][0]
    return u


def brief_text(u):
    """The understanding as text for the AI that writes the test suite."""
    if not u:
        return ""
    p = u.get("profile") or {}
    f = u.get("flags") or {}
    yes = [u["signals"][k]["label"] for k in u["signals"] if f.get(k) == "yes"]
    lines = ["WHAT ATLAS UNDERSTOOD ABOUT THE PRODUCT (from exploring; use it to test what matters most):"]
    if p.get("purpose"):
        lines.append(f"Purpose: {p['purpose']}")
    if yes:
        lines.append("Seen on the site: " + "; ".join(yes))
    acc = p.get("access") or {}
    if acc.get("model") and acc["model"] != "none":
        lines.append(f"Access control: {acc['model']}" + (f", roles: {', '.join(acc.get('roles') or [])}" if acc.get("roles") else "") + (f". {acc.get('rules')}" if acc.get("rules") else ""))
    wf = p.get("workflow") or {}
    if wf.get("exists"):
        lines.append(f"Workflow ({wf.get('kind')}{', several agents' if wf.get('multi_agent') else ''}): " + " → ".join(f"{s.get('name')} ({s.get('agent', '')}{', a person approves' if s.get('human_gate') else ''})" for s in wf.get("steps") or []))
        if wf.get("how_it_runs"):
            lines.append(wf["how_it_runs"])
    if p.get("risks"):
        lines.append("Biggest risks: " + "; ".join(r.get("risk", "") for r in p["risks"][:6]))
    return "\n".join(lines) + "\n\n"
