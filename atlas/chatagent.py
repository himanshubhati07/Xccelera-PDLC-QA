"""The chat, like a normal assistant: whatever is typed gets an answer or an action, and it never blocks.

A typed message goes through three steps:
  1. secrets: a password or code is taken here, in code. It is never shown in the chat and never sent to the AI.
  2. short commands (stop, pause, skip, a number, the words of a button) are done at once.
  3. everything else goes to the AI together with the question that is waiting, the cards on screen, what is running and the conversation.
     The AI only chooses; the code below checks each choice and does it. A permission is never given without the tester's own yes.

Shared state and helpers are reached through S (the studio module)."""
import json
import re
import threading
import time
import uuid

import activity
import agents
import brain
import explorer_ext
import planner
import studio as S

# ------------------------------------------------------------------ words
YES_ONLY = re.compile(r"(?i)^\s*(continue|go on|proceed|next|ok|okay|yes|haan|ha|aage|aage badho|chalo|theek hai|resume)\s*[.!]*\s*$")
ALL_RX = re.compile(r"(?i)^\s*(?:(?:test|select|tick|take|do|run)\s+)?(?:all|everything|all of (?:it|them))(?:\s+please)?\s*[.!]*\s*$|^\s*(?:go|go ahead|start|proceed|build it)\s*[.!]*\s*$")
AFFIRM = re.compile(r"\b(yes|yeah|yep|yup|ok|okay|sure|allow(ed)?|go ahead|do it|approve[d]?|create|confirm(ed)?|agreed?|proceed|use it|haan|ha|kar do|karo|i own|i have permission)\b", re.I)
NEGATE = re.compile(r"\b(no|nope|not|never|dont|don't|do not|stop|cancel|mat|nahi|nahin|without)\b", re.I)
NOT_A_VALUE = {"skip", "stop", "cancel", "help", "yes", "no", "ok", "okay", "what", "why", "how", "generate", "later", "back", "continue", "pause", "resume", "retry", "status", "hello", "hi", "thanks", "idk", "none", "nothing"}
SECRET_WORD = r"(?:password|passwd|pwd|passcode|otp|one[- ]time code|verification code|auth(?:entication)? code|code|pin|api[ _-]?key|secret|token|key)"
SECRET_IN_TEXT = re.compile(r"(?i)\b(" + SECRET_WORD + r"\s*(?:is|hai|:|=)\s*)([^\s,;]+)")
URL_RX = re.compile(r"\bhttps?://[^\s<>\"')]+|\b(?:[a-z0-9-]+\.)+(?:com|in|io|ai|net|org|app|dev|co|tech|cloud|local)(?::\d+)?(?:/[^\s<>\"')]*)?\b|\blocalhost:\d+(?:/\S*)?|\b127\.0\.0\.1:\d+(?:/\S*)?", re.I)

# buttons that give Atlas a permission: they need the tester's own yes, never a guess
CONSENT = {"write_yes", "write_live", "write_safe", "allow_load", "allow_signup", "allow_auth", "allow_signout", "autoapprove_on", "hitl_atlas", "approve", "api_host_yes", "heal_yes",
           "visual_accept", "roles_accept", "access_public"}
# buttons the AI may press by name when no card offers them
ACTIONS = {"build": "build (or update) the test suite", "build_fresh": "throw the suite away and build it again", "run": "test everything", "check_changes": "look for new things on the site",
           "variants": "write missing positive/negative/edge scenarios", "ideas": "think of more tests", "understand": "work out what the site is about",
           "show_understanding": "show what Atlas understood", "test_map": "show the kinds of testing covered", "find_playbooks": "find playbooks and roles", "gap_report": "compare documents with the app",
           "doc_api_tests": "write API tests from documents", "edge_cases": "add edge cases on fields", "negatives": "write and run negative scenarios", "redo_unclean": "fix and re-run tests that did not run cleanly",
           "resume_run": "continue a stopped run", "mail_draft": "draft an e-mail report", "wf_resume": "continue a staged workflow after approval", "add_role_login": "add a login for another role",
           "plan": "show all scenarios as a tick list", "build_resume": "go on with a cut-off build", "update_run": "update the suite and run everything", "explore_form": "ask for a goal for the explorer agent"}


ASKS = re.compile(r"(?i)^(what|why|how|when|where|which|who|will|would|should|does|did|is|are|can|could|may|do (you|they|we)|if|kya|kyu|kyun|kaise)\b|\b(if|whether|what happens)\b")
# a whole message that only asks about the work in hand is answered at once from the facts; anything richer goes to the AI
LOCAL_TALK = re.compile(r"(?i)^\s*(?:(?:what(?:'s| is| are| r)?|whats)\s+(?:you |it |atlas )?(?:doing|happening|going on)(?:\s+(?:right now|now|atm))?|(?:run )?status|progress|how (?:long|much (?:is )?left)(?:\s+(?:now|more|will it take))?|where are you|are you (?:stuck|running|working)(?:\s+(?:now|on it))?|(?:show (?:me )?(?:the )?)?(?:screen ?shot|screen)|retry|try again|run (?:it|this) again|why (?:did )?(?:it|this|that)(?: test)? fail(?:ed)?|kya (?:kar|ho) (?:rahe|raha)(?: ho| hai)?|abhi kya(?: ho raha hai)?|kitna (?:time|baaki)(?: hai)?)\s*[?.!]*\s*$")


def _looks_secret(t):
    """One word that is plausibly a password, code or key, not a reply in words."""
    if not t or re.search(r"\s", t) or t.lower().strip(".!?") in NOT_A_VALUE or len(t) < 4:
        return False
    return bool(re.search(r"\d", t) or re.search(r"[^A-Za-z0-9.!?']", t) or (re.search(r"[a-z]", t) and re.search(r"[A-Z]", t[1:])) or len(t) >= 16)


# words that stand where a value would ("the password is wrong", "code: later") without being one
ORDINARY = NOT_A_VALUE | set(
    "not wrong incorrect invalid expired missing unknown unavailable available same different old new changed correct the a an my your our in on with there here "
    "required needed ready saved something anything nope nah wait dunno password pwd passcode otp code pin token key secret resend sorry coming empty blank yours mine that "
    "this it forgotten forgot lost private confidential broken locked reset pending tomorrow soon gone fine good working failing slow important me you build run test "
    "explore plan all go start login logout open show tell check done again".split())


def _answering(t):
    """While one value is being waited for, a single word is that value (a password can be any word), unless it is plainly an ordinary reply."""
    word = t.lower().strip(".!?,")
    if not t or re.search(r"\s", t) or len(t) < 3 or word in ORDINARY or (t.endswith("?") and not re.search(r"\d", t)):
        return False
    return not (S.STOP_RX.match(t) or S.SKIP_RX.match(t) or S.PAUSE_RX.match(t) or S.RESUME_RX.match(t))


def _hidden(m):
    """Is what follows “password is / password:” a secret? m: a SECRET_IN_TEXT match."""
    value, rest = m.group(2), m.string[m.end():].strip(" .!,").lower()
    if value.lower().strip(".,!?\"'") in ORDINARY:
        return False
    if re.match(r"(?i)code\b", m.group(1)) and re.search(r"(?i)(status|error|http|response|source|country|zip|postal|product|discount|coupon)\s*$", m.string[:m.start()]):
        return False
    return _looks_secret(value) or m.group(1).rstrip()[-1] in ":=" or rest in ("", "please", "pls", "thanks", "thank you", "ok")


def secret_in(text):
    """The value in "the password is X", or None when the sentence only talks about a password."""
    m = next((m for m in SECRET_IN_TEXT.finditer(text) if _hidden(m)), None)
    if not m or (text.rstrip().endswith("?") and not _looks_secret(m.group(2))):
        return None
    return m.group(2) if _looks_secret(m.group(2)) else m.group(2).strip(".,!")


def mask(text):
    """The same words with anything said to be a password, code or key hidden."""
    return SECRET_IN_TEXT.sub(lambda m: m.group(1) + "••••" if _hidden(m) else m.group(0), text)


def _form(cid, name, fresh=12):
    """The newest open form of this name among the latest messages."""
    return next((m for m in reversed(S.state(cid)["msgs"][-fresh:]) if m.get("kind") == "form" and m.get("name") == name), None)


def _close(cid, m, note):
    with S.LOCK:
        m.update(kind="text", text=note, fields=[], buttons=[])
    S.save(cid)


def _waiting(cid):
    return cid in S.WAITING and cid in S.CMDS


# ------------------------------------------------------------------ 1. secrets
def _say_user(cid, shown, quiet):
    if not quiet:
        S.say(cid, shown, "text", who="user")


def named_role(lead):
    """The words before an e-mail name a role ("admin:", "Viewer") rather than only lead up to it ("use this with")."""
    role = URL_RX.sub("", lead).strip(" :,-")
    return bool(role) and len(role.split()) <= 3 and not re.match(r"(?i)(use|log ?in|sign ?in|my|the|here|it|creds?|credentials?|test|for|with|url|site|on)\b", role)


def sign_in_with(cid, text, found, quiet=False):
    """A project with no login yet and one login given in the chat: that is the one to sign in with. True when it was taken."""
    c = S.API.conn(cid) or {}
    if len(found) != 1 or named_role(found[0][0]) or S.live(cid) or (c.get("email") and (S.API.creds(c) or ("", ""))[1]):
        return False
    _lead, email, password = found[0]
    url = next((u.rstrip(".,;") for u in URL_RX.findall(text.replace(password, " ").replace(email, " "))), "") or c.get("url", "")
    if not url:
        return False
    _say_user(cid, text.replace(password, "••••"), quiet)
    S.submit_access(cid, {"url": url, "email": email, "password": password, "remember": bool(re.search(r"(?i)\b(remember|save it)\b", text))})
    return True


def take_secrets(cid, text, quiet=False):
    """A password, code or login typed in the chat box instead of a card. True when the message was used up here."""
    t = text.strip()
    q = activity.question(cid)
    # (a) a run or build waits for one secret value
    if q and q["kind"] == "form" and q["name"] == "secret":
        code = re.fullmatch(r"\d[\d -]{2,10}\d", t)
        value = re.sub(r"[ -]", "", t) if code else secret_in(t) or (t if _answering(t) else "")
        if not value:
            named = re.match(r"(?i)^\s*(?:use|value\s*:?)\s+(\S+)\s*$", t)
            value = named.group(1) if named and _answering(named.group(1)) else ""
        if value:
            _say_user(cid, "(I typed the value; it is not kept in the chat)", quiet)
            msg = S.state(cid)["msgs"][q["n"]]
            _close(cid, msg, "(secret: given in the chat, the value is not kept)")
            S.answer(cid, {"cmd": "secret", "value": value, "save": False}, q["n"])
            S.say(cid, "Got it. Carrying on.", "text")
            return True
        return False
    if ONLY_ASKS.match(t):                                  # “why do you need a login for shop.com?” is a question, not an address or a login
        return False
    # (b) the login of one more role, typed in pieces
    role_form = S.state(cid)["msgs"][q["n"]] if q and q["name"] == "role_login_run" else _form(cid, "role_login", 6)
    if role_form and role_form.get("fields"):
        return _take_role(cid, role_form, t, quiet)
    # a card whose work has ended (restart, stop) still shows on screen: what is typed for it must not travel anywhere
    old = None if q else (_form(cid, "secret", 4) or _form(cid, "role_login_run", 4))
    if old and (secret_in(t) or _looks_secret(t)):
        _say_user(cid, "(I typed a value; it is not kept)", quiet)
        _close(cid, old, "(this question is over: the work it belonged to has ended)")
        S.say(cid, "That question is over: the work it belonged to has ended, so I did not use or keep what you typed. Start the test again and I ask afresh.", "text")
        return True
    # (b) the address and login form is open: take what was typed in the box into it
    form = _form(cid, "access")
    if not form:
        return False
    have = {f["name"]: f.get("value") or "" for f in form.get("fields", [])}
    draft = dict(S.state(cid).get("draft_access") or {})
    logins = S.logins_in_text(t)
    got = {}
    if logins:
        got.update(email=logins[0][1], password=logins[0][2])
        if len(logins) > 1 or named_role(logins[0][0]):
            S.take_logins(cid, logins)                                # named roles are kept for the role checks too; the first one signs in now
    url = next((u for u in URL_RX.findall(t) if "@" not in u and not any(u in x[1] for x in logins)), "")
    if url and not re.search(r"@" + re.escape(url.split("/")[0]), t):
        got["url"] = url.rstrip(".,;")
    email = re.search(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", t)
    if email and "email" not in got:
        got["email"] = email.group(0)
    pw = secret_in(t)
    if pw and "password" not in got:
        got["password"] = pw
    need_pw = "password" in have and bool(got.get("email") or draft.get("email") or have.get("email"))
    if not got and need_pw and _answering(t) and not _is_button(cid, t):
        got["password"] = t
    if not got:
        return False
    shown = t
    for secret in [x[2] for x in logins] + [got.get("password")]:
        if secret:
            shown = shown.replace(secret, "••••")
    _say_user(cid, mask(shown), quiet)
    merged = {**{k: v for k, v in have.items() if k in ("url", "email") and v}, **{k: v for k, v in draft.items() if v}, **got}
    remember = bool(re.search(r"\b(remember|save it|yaad)\b", t, re.I))
    if not merged.get("url"):
        S.state(cid)["draft_access"] = {k: v for k, v in merged.items() if k != "password"}
        S.say(cid, "Noted. What is the website address?", "text")
        return True
    if merged.get("email") and not merged.get("password") and "password" in have:
        S.state(cid)["draft_access"] = {"url": merged["url"], "email": merged["email"]}
        S.say(cid, f"Noted: {merged['email']} on {merged['url']}. Now type the password here (it is hidden and never sent to the AI), or say “skip” if the site has no login.", "text")
        return True
    S.state(cid).pop("draft_access", None)
    values = {"url": merged["url"]}
    if merged.get("password"):
        values.update(email=merged.get("email", ""), password=merged["password"], remember=remember)
    S.submit_access(cid, values)
    return True


def _is_button(cid, t):
    word = t.lower().rstrip(".!")
    return any((b["label"] or "").lower().rstrip(".!") == word for c in activity.open_cards(cid) for b in c["buttons"])


_PASSWORDS = {}                                   # a password typed before the user name: kept in memory only, never in the project's files


def _take_role(cid, form, t, quiet):
    logins = S.logins_in_text(t)
    if logins and form.get("name") == "role_login_run":
        return False                                      # the chat saves it and answers the waiting run (take_logins)
    draft = dict(S.state(cid).get("draft_role") or {})
    email = re.search(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", t)
    password = logins[0][2] if logins else secret_in(t)
    if not password and not email and (_looks_secret(t) or (draft.get("email") and _answering(t))):
        password = t
    if not email and not password:
        return False
    if email:
        draft["email"] = email.group(0)
    if password:
        _PASSWORDS[cid] = password
    shown = mask(t).replace(password, "••••") if password else t
    _say_user(cid, shown, quiet)
    values = {f["name"]: f.get("value") or "" for f in form["fields"]}
    if not draft.get("email"):
        S.state(cid)["draft_role"] = draft
        S.say(cid, "Noted, the password is hidden. What is the login e-mail or user name?", "text")
        return True
    if not _PASSWORDS.get(cid):
        S.state(cid)["draft_role"] = draft
        S.say(cid, f"Noted: {draft['email']}. Now type the password here (it is hidden and never sent to the AI), or say “skip”.", "text")
        return True
    S.state(cid).pop("draft_role", None)
    role = (logins[0][0] if logins else "") or values.get("role") or draft.get("role") or draft["email"].split("@")[0]
    values = {"role": role, "email": draft["email"], "password": _PASSWORDS.pop(cid)}
    S.handle(cid, {"type": "form", "name": form["name"], "values": values, "msg": form["n"]}, quiet=True)
    return True


# ------------------------------------------------------------------ 2. short commands
def _press(cid, n, button, quiet=True):
    """Press one button of a card, the way the page would."""
    msg = S.state(cid)["msgs"][n]
    b = next((x for x in msg.get("buttons") or [] if x.get("action") == button), None)
    if not b:
        return False
    extra = {k: v for k, v in b.items() if k not in ("label", "style", "action")}
    waiting = _waiting(cid) and S.ASKING.get(cid) == n
    if waiting and (re.fullmatch(r"opt_\d+", button) or button.startswith("wf_pick_") or button in S.ACTION_TEXT):
        if button.startswith("wf_pick_"):
            S.handle(cid, {"type": "action", "action": button, "msg": n}, quiet=True)
        else:
            S.say(cid, f"→ {b['label']}", "text")
            S.answer(cid, {"cmd": {"skip_agents": "skip"}.get(button, button)}, n)
        return True
    if b.get("url") or button in ("open_report", "open_tab", "open_url"):
        S.say(cid, f"Press “{b['label']}” on the card above to open it.", "text")
        return True
    S.handle(cid, {"type": "action", "action": button, "msg": n, **extra}, quiet=True)
    return True


def skip_question(cid):
    """Whatever is being asked right now: leave it out and carry on. Returns False when nothing was asked."""
    q = activity.question(cid)
    if q:
        msg = S.state(cid)["msgs"][q["n"]]
        skip = (next((b for b in q["buttons"] if re.match(r"(?i)\s*(skip|not now|leave)", b["label"] or "")), None)
                or next((b for b in q["buttons"] if re.match(r"(?i)\s*no\s*([.!]?$|[,:]?\s*(thanks|do not|don't|keep|leave))", b["label"] or "")), None))
        if skip:
            return _press(cid, q["n"], skip["action"])
        if q["kind"] == "form":
            _close(cid, msg, "(skipped)")
        S.answer(cid, {"cmd": "answer", "value": "", "opener": ""} if q["name"] == "answer" else {"cmd": "skip"}, q["n"])
        S.say(cid, "Skipped. I note it in this test and carry on.", "text")
        return True
    for name, note in (("access", "Left out for now. Tell me the website address whenever you are ready."), ("role_login", "No extra login added."),
                       ("explore", "No goal given."), ("teach_names", "Fine, nothing changed.")):
        form = _form(cid, name, 6)
        if form:
            _close(cid, form, "(skipped)")
            S.state(cid).pop("draft_access", None)
            S.say(cid, note, "text")
            return True
    return False


def generate(cid):
    """“Make it yourself”: a sample file or sample inputs can be made; a real password, code or login cannot."""
    q = activity.question(cid)
    waiting_file = S.state(cid).get("waiting_file")
    if q and (q["kind"] == "need_file" or waiting_file):
        msg = S.state(cid)["msgs"][q["n"]]
        label = msg.get("label") or (waiting_file or {}).get("label") or "sample"
        types = [t.strip().lstrip(".") for t in str(msg.get("accept") or "").split(",") if t.strip()] or re.findall(r"\(\.(\w+)\)", msg.get("text", ""))
        fmt = next((f for f in types if f in agents.MAKEABLE), "" if types else "pdf")
        if not fmt:
            S.say(cid, f"I cannot make a {', '.join('.' + t for t in types)} file myself. Upload one, or say “skip”.", "text")
            return True
        name, data, _ = agents.sample_file(fmt, label)
        folder = S.API.cdir(cid) / "auto" / uuid.uuid4().hex[:6]
        folder.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(data)
        S.say(cid, f"I made a small sample .{fmt} file for “{label}” myself and use it now. It is a made-up sample, so results that depend on real contents prove little.", "text")
        S.answer(cid, {"cmd": "file", "path": str(folder / name), "paths": [str(folder / name)]}, q["n"])
        return True
    if q:
        auto = next((b for b in q["buttons"] if b["action"] == "in_auto"), None)
        if auto:
            return _press(cid, q["n"], "in_auto")
        if q["name"] == "secret":
            S.say(cid, f"I cannot make that up: “{(q['fields'][0] or {}).get('label', 'the value')}” has to be the real one. Type it here (it stays hidden), or say “skip” and I carry on without it.", "text")
            return True
        if q["name"] == "role_login_run":
            S.say(cid, "I cannot invent a login: it has to be a real account. Type the e-mail and password here (the password stays hidden), or say “skip”.", "text")
            return True
        if q["name"] == "answer":
            S.say(cid, "I cannot know what the site calls it. Type the words you see on the page, or say “skip”.", "text")
            return True
    if _form(cid, "access", 6):
        S.say(cid, "I cannot invent a login: it has to be a real account on your site. Type “email password” here, or say there is no login and that you have permission to test it.", "text")
        return True
    return False


GEN_RX = re.compile(r"(?i)^\s*(?:please\s+)?(?:(?:you\s+)?(?:generate|make|create|prepare)\s+(?:it|one|them|a sample|the file)?\s*(?:yourself|urself|automatically|for me)?|do it yourself|auto[- ]?generate|khud\s+(?:banao|bana lo|kar lo))(?:\s+(?:please|pls))?\s*[.!]*\s*$")


JUST_YES = re.compile(r"(?i)^\s*(yes|yeah|yep|yup|haan)\s*[.!]*\s*$")
JUST_NO = re.compile(r"(?i)^\s*(no|nope|nahi)\s*[.!]*\s*$")


def _yes_or_no(cid, q, t):
    """A waiting yes/no permission card answered with the word itself."""
    yes, no = JUST_YES.match(t), JUST_NO.match(t)
    if not (yes or no):
        return False
    labelled = [(b, re.match(r"(?i)\s*(yes|no)\b", b["label"] or "")) for b in q["buttons"]]
    hit = next((b for b, m in labelled if m and m.group(1).lower() == ("yes" if yes else "no")), None)
    return bool(hit) and _press(cid, q["n"], hit["action"])


PAUSE_EACH = re.compile(r"(?i)^\s*(?:please\s+)?(?:stop|pause|wait)\s+(?:at|on|after)\s+(?:each|every|the first|a)\s+(?:bug|problem|failure|issue)s?(?:\s+please)?\s*[.!]*\s*$")
CARRY_ON = re.compile(r"(?i)^\s*(?:please\s+)?(?:(?:do not|don't|dont|never)\s+(?:stop|pause|wait)\s+(?:at|on|for)\s+(?:bugs|problems|failures|issues|each (?:bug|problem))|"
                      r"(?:keep going|carry on|continue)\s+(?:past|through|after)\s+(?:bugs|problems|failures|issues))\s*[.!]*\s*$")
# a message that only asks for information
ONLY_ASKS = re.compile(r"(?i)^\s*(why|what|how|who|which|when|where)\b(?:[^.!]|[.!](?!\s))*\?\s*$")   # a dot inside shop.com or 2.5 does not end the question


def pause_on_bugs(cid, on):
    S.state(cid)["pause_on_bug"] = on
    S.save(cid)
    S.say(cid, "I will stop at each problem and wait for you." if on else "I will note every problem and carry on.", "text")
    if not on and S.state(cid)["run"].get("state") == "paused" and cid in S.CMDS:
        S.answer(cid, {"cmd": "continue"})
    return True


def fast(cid, text):
    """A short command, done without asking the AI. True when handled."""
    t = text.strip()
    s = S.state(cid)
    live, q = S.live(cid), activity.question(cid)
    if PAUSE_EACH.match(t):
        return pause_on_bugs(cid, True)
    if CARRY_ON.match(t):
        return pause_on_bugs(cid, False)
    if S.STOP_RX.match(t):
        if S.talk_live(cid, t):
            return True
        if S.queued(cid):
            S.drop_queue(cid)
            return True
        return bool(activity.activity(cid)["state"] == "idle") and bool(S.say(cid, "Nothing is running right now.", "text"))
    if GEN_RX.match(t) and generate(cid):
        return True
    if S.SKIP_RX.match(t):
        if skip_question(cid):
            return True
        return bool(live and S.control(cid, "skip_next"))
    if q and S.answer_waiting(cid, t):
        return True
    if q and _yes_or_no(cid, q, t):
        return True
    if q and q["name"] == "answer" and not brain.available():          # no AI to read it: the words typed are the name asked for
        _close(cid, S.state(cid)["msgs"][q["n"]], f"(you answered: {t})")
        S.answer(cid, {"cmd": "answer", "value": t, "opener": ""}, q["n"])
        return True
    exact = t.lower().rstrip(".!")
    for c in activity.open_cards(cid):                                # the words of a button, typed
        hit = next((b for b in c["buttons"] if (b["label"] or "").lower().rstrip(".!") == exact), None)
        if hit:
            return _press(cid, c["n"], hit["action"])
    if live and (S.PAUSE_RX.match(t) or S.RESUME_RX.match(t)) and not (s["run"].get("state") == "paused" and S.YES.match(t)):
        return S.talk_live(cid, t)
    plan = planner.open_plan(cid)
    if plan and ALL_RX.match(t):
        planner.submit(cid, plan["name"], {"picked": "all"}, plan["n"])
        return True
    if s["run"].get("state") == "paused" and cid in S.CMDS:
        if YES_ONLY.match(t):
            S.answer(cid, {"cmd": "continue"})
            return True
        if re.match(r"(?i)^\s*(no|stop)\s*[.!]*\s*$", t):
            S.answer(cid, {"cmd": "stop"})
            return True
    local = bool(LOCAL_TALK.match(t))
    if (local or (not brain.available() and len(t.split()) <= 9)) and S.talk_live(cid, t):   # "what are you doing?", "why did it fail?", "show me the screen"
        return True
    if local and activity.activity(cid)["state"] in ("working", "waiting", "paused", "stopping"):        # a job that is not a run (building, exploring): say it at once
        S.say(cid, activity.sentence(cid), "text")
        return True
    return False


# ------------------------------------------------------------------ 3. the AI chooses, the code checks and does
SYSTEM = ("You are Atlas, an assistant that tests websites by chatting, like a capable colleague. You never leave the tester stuck: every message gets a useful answer, an action, or one clear question. "
          "If the tester answers a waiting question in their own words, or gives the information differently from how the card asks, use it. If they change their mind or ask for something else, do that. "
          "Never claim something is running, done or found unless the facts given to you say so. Never invent passwords, codes or logins.")


def _facts(cid, text):
    s = S.state(cid)
    c = S.API.conn(cid) or {}
    a = activity.activity(cid)
    cards = activity.open_cards(cid)
    items = [{"id": i["id"], "title": i["title"][:90], "area": i.get("area", ""), "type": i["type"]} for i in s["suite"]][:150]
    now = {k: a[k] for k in ("state", "title", "detail", "queued")}
    return (f"Project {c.get('name')} ({c.get('url') or 'no address yet'}). Documents: {[d.get('name') for d in S.docs_of(cid)]}.\n"
            f"WHAT IS HAPPENING NOW (the truth): {json.dumps(now)}\n"
            f"CARDS ON SCREEN the tester can act on (waiting=true means all work is stopped until it is answered): {json.dumps(cards, ensure_ascii=False)[:3500]}\n"
            f"SUITE ITEMS: {json.dumps(items, ensure_ascii=False)[:7000]}\n" + S._chat_context(cid))


def _prompt(cid, text):
    return (_facts(cid, text) + f"\nThe tester wrote: {text!r}\n\n"
            "Decide what to say and what to do. Return JSON: {\"reply\": \"short, friendly, plain English; answer questions fully here\", \"actions\": [ ... ]}\n"
            "actions (use none when a reply is enough):\n"
            '- {"do":"press","card":n,"button":"action id"}  press a button of a card on screen\n'
            '- {"do":"fill","card":n,"values":{"field name":"value"}}  fill and send a form card (never a password or code: the tester types those and the code takes them)\n'
            '- {"do":"skip"}  leave out what is being asked and carry on\n'
            '- {"do":"generate"}  make the asked file or sample inputs yourself\n'
            f'- {{"do":"action","name":one of {json.dumps(ACTIONS)}}}\n'
            '- {"do":"run_items","ids":["suite item ids"]}  test only these (use when they name a feature, page or area that is in the suite)\n'
            '- {"do":"control","what":"stop|pause|resume|skip_next"}\n'
            '- {"do":"plan","focus":"optional feature or area"}  show every testing scenario as a tick list to choose from (use when they want to see, choose or plan what will be tested)\n'
            '- {"do":"choose","card":n,"picked":"all" or {"group key":["ids to keep"]},"extra":"their own scenarios"}  send an open tick list as they described it (groups left out stay fully ticked)\n'
            '- {"do":"add_scenarios","text":"what they want tested, in their words"}  write new test scenarios for something not in the suite (a functionality, a case, a flow they describe)\n'
            '- {"do":"explore","goal":"goal in their words","start":"/optional-page"}  do one task on the site and check it\n'
            '- {"do":"url","value":"address"}  they gave the website address\n'
            '- {"do":"pause_on_bugs","on":true or false}  stop and wait at each bug found, or (the normal way) note it and carry on\n'
            "Never press a permission button (create data, load, sign-up, login security, approve, auto-approve, 'I own it') unless the tester's message itself says yes to exactly that.")


def _consented(text):
    """The tester's own yes. A question or an "if" that only mentions the word is not a yes."""
    t = text.strip().lower()
    if NEGATE.search(t) or "?" in t or ASKS.search(t):
        return False
    return bool(AFFIRM.search(t))


def _do(cid, text, act):
    """One action the AI chose, checked and carried out. Returns a sentence to add when it was not done, else None."""
    s = S.state(cid)
    do = str(act.get("do") or "")
    if do == "press":
        try:
            n = int(act.get("card"))
            msg = s["msgs"][n]
            b = next(x for x in msg.get("buttons") or [] if x.get("action") == act.get("button"))
        except (TypeError, ValueError, IndexError, StopIteration):
            return "That button is not on screen any more."
        consent = b["action"] in CONSENT or (re.fullmatch(r"opt_\d+", b["action"]) and re.match(r"(?i)yes\b", b["label"]))
        if consent and not _consented(text):
            return f"I need your own yes for that: press “{b['label']}” or type it."
        _press(cid, n, b["action"])
    elif do == "fill":
        try:
            n = int(act.get("card"))
            msg = s["msgs"][n]
            assert msg.get("kind") == "form"
        except (TypeError, ValueError, IndexError, AssertionError):
            return "That form is not open any more."
        fields = {f["name"]: f for f in msg.get("fields") or []}
        vals = {k: f.get("value") for k, f in fields.items() if f.get("value") not in (None, "") and f.get("type") != "password"}
        for k, v in (act.get("values") or {}).items():
            f = fields.get(k)
            if not f or f.get("type") == "password" or msg.get("name") == "secret":
                continue
            if f.get("type") == "checkbox":
                if v in (True, "true", "on", 1) and (k == "public" or _consented(text)):
                    vals[k] = True
                continue
            vals[k] = str(v)
        if msg.get("name") == "access":
            if vals.get("public") and not vals.get("allowed"):
                return "Testing sends many requests to a site, so for a site without a login I need you to say that you own it or have permission to test it."
            if not vals.get("url"):
                return "I still need the website address."
            if vals.get("public"):
                send = {"url": vals["url"], "public": True, "allowed": True}
            elif vals.get("email"):
                s["draft_access"] = {"url": vals["url"], "email": vals["email"]}
                return f"Now type the password for {vals['email']} here (it is hidden and never sent to the AI)."
            else:
                send = {"url": vals["url"]}
            S.submit_access(cid, send)
        elif any(f.get("type") == "password" for f in fields.values()):
            S.state(cid)["draft_role"] = {k: vals[k] for k in ("role", "email") if vals.get(k)}
            return "Now type the password here (it is hidden and never sent to the AI), or say “skip”."
        else:
            if msg.get("name") in S.JOB_FORMS and not _waiting(cid):
                return "Nothing is waiting for that form any more."
            S.handle(cid, {"type": "form", "name": msg.get("name"), "values": vals, "msg": n}, quiet=True)
    elif do == "skip":
        if not skip_question(cid) and not (S.live(cid) and S.control(cid, "skip_next")):
            return "There is nothing to skip right now."
    elif do == "generate":
        if not generate(cid):
            return "Nothing is asking for a file or input right now."
    elif do == "action":
        name = str(act.get("name") or "")
        if name not in ACTIONS:
            return None
        if name == "build_fresh" and not re.search(r"(?i)\b(again|fresh|scratch|start over|rebuild|redo|throw)\b", text):
            name = "build"
        S.handle(cid, {"type": "action", "action": name}, quiet=True)
    elif do == "run_items":
        ids = [i for i in act.get("ids") or [] if any(x["id"] == i for x in s["suite"])]
        if not ids:
            return "I found no such test in the suite."
        S.handle(cid, {"type": "action", "action": "run_items", "ids": ids}, quiet=True)
    elif do == "control":
        what = str(act.get("what") or "")
        if what == "stop":
            if not (S.control(cid, "stop") or S.stop_work(cid)):
                return "Nothing is running right now."
        elif what in ("pause", "resume", "skip_next"):
            if not S.control(cid, what):
                return "Nothing is running right now."
    elif do == "choose":
        plan = planner.open_plan(cid)
        if not plan:
            return "There is no open tick list."
        planner.submit(cid, plan["name"], {"picked": act.get("picked"), "extra": act.get("extra") or ""}, plan["n"])
    elif do == "plan":
        planner.show(cid, str(act.get("focus") or ""))
    elif do == "add_scenarios":
        planner.add(cid, str(act.get("text") or text))
    elif do == "explore":
        goal = str(act.get("goal") or "").strip()
        if goal:
            explorer_ext.submit(cid, {"goal": goal, "start": act.get("start") or "", "write": False})
    elif do == "pause_on_bugs":
        pause_on_bugs(cid, bool(act.get("on")))
    elif do == "url":
        url = str(act.get("value") or "").strip()
        if url and url.split("//")[-1].split("/")[0].lower() in text.lower():
            S.submit_access(cid, {"url": url})
        else:
            return "I could not read a website address in that."
    return None


def think(cid, text):
    """Let the AI read the message with everything Atlas knows, then do what it chose."""
    with brain.project(cid), brain.nowait():
        r = brain.ask_json(_prompt(cid, text), SYSTEM, timeout=120)
    if cid in S.GONE:
        return
    r = r if isinstance(r, dict) else {"reply": str(r)}
    acts = [a for a in r.get("actions") or [] if isinstance(a, dict)][:4]
    if ONLY_ASKS.match(text):                                          # “why do you need this?” gets an answer; it must not move anything on
        acts = [a for a in acts if a.get("do") not in ("press", "skip", "control", "generate", "fill", "choose")]
    if not acts and r.get("intent") in ("run_all", "run_some", "redo_unclean", "whats_new", "build"):       # the short form of an answer
        name = {"run_all": "run", "redo_unclean": "redo_unclean", "whats_new": "check_changes", "build": "build"}.get(r["intent"])
        acts = [{"do": "action", "name": name}] if name else [{"do": "run_items", "ids": r.get("ids")}]
    reply = str(r.get("reply") or "").strip()
    if reply:
        S.say(cid, mask(reply), "text")
    notes = []
    for a in acts:
        try:
            note = _do(cid, text, a)
        except Exception as exc:                                      # noqa: BLE001  one action that cannot be done never loses the conversation
            S.log_problem(cid, f"doing what the chat chose ({a.get('do')})", exc)
            note = f"I could not do that: {S.redact(str(exc).split(chr(10))[0], 140)}"
        if note:
            notes.append(note)
    if notes:
        S.say(cid, " ".join(dict.fromkeys(notes)), "text")
    elif not reply and not acts:
        S.say(cid, "I am not sure what you would like. You can tell me a page or feature to test, ask what is running, or press a button below.", "text")


# ------------------------------------------------------------------ one message at a time per project
_QUEUE, _BUSY, _GUARD = {}, set(), threading.Lock()


def _answer(cid, text):
    try:
        if brain.available():
            think(cid, text)
        else:
            with brain.project(cid):
                S._route(cid, text)
    except Exception as exc:                                          # noqa: BLE001  the chat itself must never die
        if cid in S.GONE:
            return
        S.log_problem(cid, "answering a typed message", exc)
        S.say(cid, f"I could not ask the AI just now ({S.redact(str(exc).split(chr(10))[0], 160)}). Nothing was lost. The buttons and the / commands still work.", "text")


def _work(cid):
    while True:
        with _GUARD:
            if not _QUEUE.get(cid):
                _BUSY.discard(cid)
                activity.THINKING.pop(cid, None)
                return
            text = _QUEUE[cid].pop(0)
        activity.THINKING[cid] = time.time()
        if cid not in S.GONE:
            _answer(cid, text)


def later(cid, text):
    """Queue a message for the AI. Messages of one project are answered in the order they were typed."""
    with _GUARD:
        _QUEUE.setdefault(cid, []).append(text)
        if cid in _BUSY:
            return
        _BUSY.add(cid)
        activity.THINKING[cid] = time.time()
    threading.Thread(target=_work, args=(cid,), daemon=True).start()
