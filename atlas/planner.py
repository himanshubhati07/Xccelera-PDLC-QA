"""The scenario picker: the tester sees every kind of testing and every scenario as a tick list, takes all or some, and adds their own.

Twice: before the suite is written (which parts of the site, which kinds of testing: only that is written) and afterwards for the written tests
(which to run). Nothing waits on these cards: the job ends, and the answer starts the next one, so a card left alone blocks nothing.

Shared state and helpers are reached through S (the studio module)."""
import re

import agents
import brain
import studio as S

# key, what the tester reads, what it means
KINDS = (("look", "Page look and layout", "headings and text, nothing cut off or overlapping, phone and tablet sizes, accessibility, load speed, console errors"),
         ("buttons", "Buttons, links, menus and cards", "each one is pressed: it does what its name says, nothing is dead or broken; broken links and pictures"),
         ("positive", "Main tasks work (positive)", "the normal, correct use of every feature"),
         ("negative", "Wrong input is refused (negative)", "empty required fields, invalid values, things that must not be allowed"),
         ("edge", "Edge cases", "very long text, special characters, limits, duplicates"),
         ("api", "API checks", "the calls behind the pages: sign-in needed, valid answers, bad values refused, speed"),
         ("apiwrite", "API create and update", "calls that save data (creates test records: asks before it does)"),
         ("security", "Security and privacy", "login guessing, secrets in pages, cookies and headers, privacy links (asks before anything aggressive)"),
         ("roles", "Roles and permissions", "every role sees what it should and nothing more"),
         ("ai", "AI agents, workflows and playbooks", "answers, stages, approvals, tokens and cost (asks before it spends money)"),
         ("signup", "Sign-up", "weak passwords and bad addresses refused, a new account works (asks first)"),
         ("load", "Load", "many people at once (asks first)"),
         ("compat", "Other browsers and looks", "Firefox and Safari, and pages that suddenly look different"))
LABEL = {k: label for k, label, _w in KINDS}
BY_TYPE = {"pagecheck": ("look",), "sitecheck": ("buttons", "security"), "controls": ("buttons",), "api": ("api",), "apidoc": ("api",), "apiwrite": ("apiwrite",), "authcheck": ("security",),
           "seccheck": ("security",), "compliance": ("security",), "revokecheck": ("security", "roles"), "rbac": ("roles",), "rbacrole": ("roles",), "rolecheck": ("roles",), "agent": ("ai",),
           "workflow": ("ai",), "wffault": ("ai", "negative"), "golden": ("ai",), "aisec": ("ai", "security"), "aiqual": ("ai",), "pbdef": ("ai",), "pbstart": ("ai", "negative"), "playbook": ("ai",),
           "signupcheck": ("signup",), "loadcheck": ("load",), "crossbrowser": ("compat",), "visual": ("compat", "look")}


def kinds_of(item):
    """The kinds of testing one suite item belongs to."""
    if item.get("type") == "flow":
        return (item.get("variant") or "positive",)
    return BY_TYPE.get(item.get("type"), ("positive",))


def areas_of(cid, d):
    """The parts of the site the tester can pick: its pages, by the names they go by."""
    out, seen = [], set()
    tabs = S.tabs_of(cid, d) if d else []
    for name, detail in [(s.get("name"), s.get("path", "")) for s in (d or {}).get("screens", [])] + [(t["name"], "") for t in tabs]:
        key = str(name or "").strip().lower()
        if key and key not in seen:
            seen.add(key)
            out.append({"id": name, "label": name, "detail": detail, "on": True})
    return out[:60]


def open_plan(cid, name=None):
    """The newest tick list that is still open."""
    return next((m for m in reversed(S.state(cid)["msgs"][-30:]) if m.get("kind") == "plan" and m.get("groups") and (name is None or m.get("name") == name)), None)


def _close(cid, m, note):
    with S.LOCK:
        m.update(kind="text", text=note, groups=[], fields=[], buttons=[])
    S.save(cid)


def _retire(cid):
    """Only one tick list is open at a time: an older one would answer with stale ticks."""
    for m in S.state(cid)["msgs"]:
        if m.get("kind") == "plan" and m.get("groups"):
            m.update(kind="text", text="(an earlier tick list, replaced by the one below)", groups=[])
    S.save(cid)


def show_scope(cid, d=None):
    """Before the suite is written: which parts of the site and which kinds of testing."""
    d = d or S.load_json(S.API.cdir(cid) / "discovery.json", None) or {}
    _retire(cid)
    return S.say(cid, "Here is everything I can test on this site. Keep it all ticked, or untick what you do not want. You can add your own scenarios at the bottom.", "plan", name="plan_scope",
                 title="What should the test suite cover?", submit="Build the suite with what is ticked", extra="Anything else I should test? One per line",
                 groups=[{"key": "areas", "title": "Parts of the site", "items": areas_of(cid, d)},
                         {"key": "kinds", "title": "Kinds of testing", "items": [{"id": k, "label": label, "detail": what, "on": True} for k, label, what in KINDS]}])


def show(cid, focus=""):
    """Every written scenario as a tick list; with `focus` only the matching ones start ticked."""
    s = S.state(cid)
    if not s["suite"]:
        d = S.load_json(S.API.cdir(cid) / "discovery.json", None)
        if d:
            return show_scope(cid, d)
        S.say(cid, "I have to look at the site first. Then I show you everything I can test, and you tick what you want.", "text")
        return S.handle(cid, {"type": "action", "action": "build"}, quiet=True)
    words = set(re.findall(r"[a-z0-9]{3,}", focus.lower())) - {"test", "check", "the", "page", "feature", "only", "all"}
    groups = {}
    for i in s["suite"]:
        hay = f"{i.get('title', '')} {i.get('area', '')} {i.get('promise', '')}".lower()
        groups.setdefault(i.get("area") or "Whole site", []).append(
            {"id": i["id"], "label": i.get("title", i["id"]), "detail": ", ".join(LABEL.get(k, k) for k in kinds_of(i)), "on": not words or any(w in hay for w in words)})
    matched = sum(1 for g in groups.values() for x in g if x["on"])
    _retire(cid)
    if words and not matched:
        S.say(cid, f"There is no test for “{focus}” yet. I can write one: type it in the box at the bottom of the list.", "text")
    return S.say(cid, f"{len(s['suite'])} tests are written. Tick the ones to run, or type more scenarios at the bottom and I write and run those too.", "plan", name="plan_run",
                 title="Choose what to test", submit="Test what is ticked", extra="Add your own scenarios, one per line", groups=[{"key": a, "title": a, "items": v} for a, v in groups.items()])


def submit(cid, name, values, msg=None):
    """The tick list was sent (by the card or in words). values: {"picked": {group: [ids]} | "all", "extra": text}"""
    m = S.state(cid)["msgs"][msg] if isinstance(msg, int) and 0 <= msg < len(S.state(cid)["msgs"]) else open_plan(cid, name)
    if not m or m.get("kind") != "plan" or not m.get("groups"):
        S.say(cid, "That list is not open any more. Say “show me all scenarios” for a fresh one.", "text")
        return
    picked, extra = values.get("picked"), str(values.get("extra") or "").strip()
    have = {g["key"]: [x["id"] for x in g["items"]] for g in m["groups"]}
    if picked == "all" or picked is None:
        picked = have
    picked = {k: [i for i in (picked.get(k) if k in picked else v) if i in v] for k, v in have.items()}
    extra = S.redact(extra, 2000)
    if m["name"] == "plan_scope":
        if not picked.get("kinds") and not extra:
            S.say(cid, "Nothing is ticked. Tick at least one kind of testing, or write what you want tested.", "text")
            return
        s = S.state(cid)
        off = [a for a in have.get("areas", []) if a not in picked.get("areas", [])]
        paths = {x["id"]: x.get("detail") or "" for g in m["groups"] if g["key"] == "areas" for x in g["items"]}
        s["scope"] = {"areas": picked.get("areas", []), "areas_off": off, "paths_off": [paths[a] for a in off if paths.get(a)], "kinds": picked.get("kinds", []), "extra": extra}
        note = f"(chosen: {len(picked.get('areas', []))} of {len(have.get('areas', []))} parts of the site, {len(picked.get('kinds', []))} of {len(have.get('kinds', []))} kinds of testing" + (", plus your own scenarios" if extra else "") + ")"
        _close(cid, m, note)
        S._start(cid, "studio", lambda p: S.build_suite(cid, p, resume=True, ask_scope=True), "Build the suite with what I chose", echo=False)
        return
    ids = [i for v in picked.values() for i in v]
    if not ids and not extra:
        S.say(cid, "Nothing is ticked. Tick at least one test, or write a new scenario.", "text")
        return
    _close(cid, m, f"(chosen: {len(ids)} of {sum(len(v) for v in have.values())} tests" + (", plus your own scenarios" if extra else "") + ")")
    if extra:
        add(cid, extra, also=ids)
    else:
        S.handle(cid, {"type": "action", "action": "run_items", "ids": ids}, quiet=True)


def scope_text(cid):
    """What the tester chose, in the words the suite writer reads."""
    sc = S.state(cid).get("scope")
    if not sc:
        return ""
    out = ["\nTHE TESTER CHOSE WHAT TO TEST. Obey this:"]
    if sc.get("areas_off"):
        out.append("Write scenarios ONLY for these parts of the site: " + ", ".join(sc.get("areas") or []) + ". Nothing for: " + ", ".join(sc["areas_off"]) + ".")
    kinds = [k for k in ("positive", "negative", "edge") if k in (sc.get("kinds") or [])]
    if len(kinds) < 3:
        out.append("Write only these kinds of browser scenario: " + (", ".join(kinds) or "none") + ".")
    if sc.get("extra"):
        out.append("ALSO write at least one scenario for EACH of these requests of the tester, in their words:\n" + sc["extra"])
    return "\n".join(out) + "\n" if len(out) > 1 else ""


def keep_in_scope(cid, items):
    """Only what the tester ticked. Scenarios they typed themselves (ADD-, GOAL-) always stay."""
    sc = S.state(cid).get("scope")
    if not sc:
        return items
    kinds, off = set(sc.get("kinds") or []), {str(a).strip().lower() for a in sc.get("areas_off") or []}
    own = bool(sc.get("extra"))
    on = {str(a).strip().lower() for a in sc.get("areas") or []}
    paths = {str(p).split("?")[0].rstrip("/") or "/" for p in sc.get("paths_off") or []}

    def left_out(i):
        start = next((str(x.get("value") or "") for x in i.get("steps") or [] if x.get("do") == "goto"), "")
        if start and (start.split("?")[0].rstrip("/") or "/") in paths:       # the test starts on a page that was unticked
            return True
        area = str(i.get("area") or "").strip().lower()
        return area not in on and any(re.search(rf"\b{re.escape(o)}\b", area) for o in off)
    out = []
    for i in items:
        if str(i.get("id", "")).startswith(("ADD-", "GOAL-")):
            out.append(i)
            continue
        if left_out(i):
            continue
        if set(kinds_of(i)) & kinds or (own and i.get("type") == "flow" and not kinds & {"positive", "negative", "edge"}):
            out.append(i)
    return out


def _fresh_ids(suite, items):
    used = {k: {i.get(k) for i in suite} for k in ("id", "tc")}
    for i in items:
        for k in ("id", "tc"):
            first, n = i[k], 1
            while i[k] in used[k]:
                n += 1
                i[k] = f"{first}-{n}"
            used[k].add(i[k])
    return items


def write_scenarios(cid, text, progress):
    """New test cases for what the tester asked, in their words, added to the suite. Returns the new items."""
    s, c = S.state(cid), S.API.conn(cid)
    d = S.load_json(S.API.cdir(cid) / "discovery.json", None)
    progress("Writing the scenarios you asked for")
    S.op_start(cid, "Writing your scenarios", ["The AI writes the steps", "Check them against the real pages"])
    S.op_step(cid, 0, text[:90])
    brief = brain.ask_json(S._brief_prompt(c, d, S.tabs_of(cid, d), S.docs_of(cid), agents.detect(d["screens"], d["endpoints"]),
                                           focus=f"The tester asks for these to be tested (write one or more scenarios for EACH line, positive and, where it makes sense, negative):\n{text}"), S.BRIEF_SYSTEM)
    S.op_step(cid, 1)
    titles = {str(i.get("title", "")).lower() for i in s["suite"]}
    new = [i for i in S._items_from_brief(brief, "ADD-", d) if str(i.get("title", "")).lower() not in titles]
    for i in new:
        i["asked"] = True
    s["suite"] = s["suite"] + _fresh_ids(s["suite"], new)
    S.save(cid)
    return new


def add(cid, text, also=()):
    """The tester describes something to test (a functionality, a case, a flow): write it, then run it (with the other ticked tests, if any)."""
    text = S.redact(str(text or "").strip(), 2000)
    if not text:
        return
    d = S.load_json(S.API.cdir(cid) / "discovery.json", None)
    if not d or not S.state(cid)["suite"]:
        s = S.state(cid)
        sc = s.get("scope") or {"areas": [], "areas_off": [], "kinds": [k for k, _l, _w in KINDS], "extra": ""}
        sc["extra"] = (sc.get("extra", "") + "\n" + text).strip()
        s["scope"] = sc
        S.save(cid)
        S.say(cid, "Noted. There is no suite yet, so I add this while I build it.", "text")
        return S.handle(cid, {"type": "action", "action": "build"}, quiet=True)
    if not brain.available():
        S.say(cid, "Writing new scenarios needs the AI part, which is not available on this computer right now.", "text")
        return

    def job(progress):
        new = write_scenarios(cid, text, progress)
        if new:
            S.say(cid, f"I wrote {len(new)} new test{'s' if len(new) != 1 else ''} and run {'them' if len(new) != 1 else 'it'} now.", "card", title="Your scenarios", lines=[f"{i['title']}" for i in new][:12])
        else:
            S.say(cid, "I could not turn that into new steps on the pages I know (or such a test already exists). Tell me which page it is on, or describe it in one or two sentences.", "text")
        ids = list(also) + [i["id"] for i in new]
        return S.run_suite(cid, progress, only=ids, kind="new", note="Your own scenarios") if ids else {}
    S._start(cid, "studio", job, "Write and test: " + text.replace("\n", "; ")[:120], echo=False)
