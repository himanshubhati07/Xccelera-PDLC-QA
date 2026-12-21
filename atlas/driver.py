"""Deciding what to press next on a page, for any site: look, think, act, behind a guard.

  look   a snapshot of what a person sees (headings, text, buttons and whether each is enabled, the stage strip)
  think  the AI picks ONE of: press a button (named exactly as it is in the snapshot), wait, hand over to a person, or finish
  guard  plain code the AI cannot change: a button that decides something (approve, sign off, confirm, submit, delete, pay, send, publish, ...) is never pressed, whatever the AI says
  memory what worked on a project is written to its playbook, so the next run needs no AI call for the same step

The old word lists (Continue / Run / Read ...) stay as the quick first try. This module is what runs when they find nothing, so a site that words its buttons differently still works.
"""
import re

import pageread
from core import DATA, load_json, redact, save_json

# Buttons that DECIDE or DESTROY something. Never pressed by Atlas, never chosen by the AI. (The tester decides these.)
NEVER = re.compile(r"\b(approv\w*|reject\w*|sign[\s-]?off|sign[\s-]?out|log[\s-]?out|confirm\w*|submit\w*|finali[sz]\w*|publish\w*|send\w*|e-?mail\w*|delet\w*|remov\w*|discard\w*|archiv\w*|cancel\w*|"
                   r"pay(ment|ments|ing|s)?|purchas\w*|buy\w*|checkout|transfer\w*|invit\w*|disabl\w*|deactivat\w*|revok\w*|reset|accept\w*|agree\w*|authori[sz]\w*|certif\w*|endors\w*|gate)\b", re.I)

MAX_AI_PRESSES = 6                      # per run: the AI chooses a button at most this many times


def never_press(label):
    return bool(NEVER.search(label or ""))


# ------------------------------------------------------------------ playbook (what worked, per project)
def _file(conn_id):
    return DATA / conn_id / "playbook.json"


def playbook_get(conn_id, stage):
    if not conn_id:
        return ""
    return (load_json(_file(conn_id), {}).get(stage.strip().lower()) or {}).get("button", "")


def playbook_put(conn_id, stage, button, how):
    """Remember that on `stage` this button moved things on. Never a button the guard refuses."""
    if not conn_id or not button or never_press(button) or not (DATA / conn_id).exists():
        return
    d = load_json(_file(conn_id), {})
    d[stage.strip().lower()] = {"button": button, "how": how}
    save_json(_file(conn_id), d)


# ------------------------------------------------------------------ the decision
PROMPT = """You drive a web page for a QA tool. You only choose; a guard checks your choice and a program presses the button.
GOAL: {goal}
STAGE WE ARE ON: {stage}
{stages}
HEADINGS: {heads}
VISIBLE TEXT (cut):
{text}
BUTTONS you may choose from (exactly as written; enabled ones only): {buttons}

Choose ONE:
- "press": press one button that STARTS or CONTINUES the work of this stage (for example "Begin intake", "Read the file", "Next"). The button must be in the list above, spelled exactly.
- "wait": the page is busy (progress, "running", "reading") and nothing should be pressed.
- "human": a person has to decide something here (approve, sign off, choose, confirm), or the right button is not in the list.
- "finish": this stage is already finished and nothing more is needed on it.
Never choose a button that approves, signs off, confirms, submits, sends, publishes, deletes, pays or invites: those are decisions for a person ("human").
Return JSON only: {{"action": "press|wait|human|finish", "button": "exact label or empty", "why": "one plain English sentence"}}"""


def decide(page, brain, goal, stage, stages=None):
    """-> {'action', 'button', 'why'} after the guard, or None when the AI is not available or answers nonsense."""
    try:
        if not brain.available():
            return None
        snap = pageread.snapshot(page)
        usable = [b["t"] for b in snap["buttons"] if b["on"] and b["t"] and b["t"].lower() not in {x.lower() for x in (stages or [])}]      # the stage tabs themselves are not actions
        if not usable and not snap["text"].strip():
            return None
        r = brain.ask_json(PROMPT.format(goal=goal, stage=stage, stages=("STAGES: " + "; ".join(f"{n}: {s}" for n, s in (stages or {}).items())) if isinstance(stages, dict) else "",
                                         heads=" | ".join(snap["headings"]) or "(none)", text=snap["text"], buttons=" | ".join(usable) or "(none)"),
                           "You choose the next safe action on a web page for a QA tool. Never invent a button. Never choose a decision button.", timeout=90)
    except Exception:                                                  # noqa: BLE001
        return None
    if not isinstance(r, dict) or r.get("action") not in ("press", "wait", "human", "finish"):
        return None
    out = {"action": r["action"], "button": "", "why": redact(str(r.get("why") or ""), 240)}
    if r["action"] == "press":
        want = str(r.get("button") or "").strip()
        match = next((b for b in usable if b.lower() == want.lower()), "")
        if not match:
            return {"action": "human", "button": "", "why": f"the AI named a button that is not on the page (“{redact(want, 60)}”), so a person should look"}
        if never_press(match):
            return {"action": "human", "button": match, "why": f"“{match}” decides something, and Atlas never presses decisions: {out['why']}"}
        out["button"] = match
    return out
