"""Reading a page the way a person does, to decide what to do next.

Word lists ("approve", "gate", "failed") catch the usual cases, but every site words things differently. When a page has been quiet for a while, or a stage has not finished,
Atlas takes what a person would see on it (headings, visible text, buttons, the stage strip), asks the AI what the page is doing, and acts on the answer:

    working      the page is busy: keep waiting
    needs_human  a person has to decide (approve, sign off, choose): stop, show it, never press it
    needs_input  the page wants something typed or uploaded: stop and ask the tester
    error        the page shows a problem
    done         the work on this page is finished
    unknown      cannot tell

The AI only READS and ADVISES. It never clicks. Pressing an approval stays impossible: a page-reader answer can stop a run, never press a button.
"""

from core import redact

STATES = ("working", "needs_human", "needs_input", "error", "done", "unknown")
MAX_TEXT = 3500

SNAP_JS = r"""() => {
  const vis = e => { const r = e.getBoundingClientRect(), st = getComputedStyle(e); return r.width > 0 && r.height > 0 && st.visibility !== 'hidden' && st.display !== 'none'; };
  const dl = [...document.querySelectorAll('[role=dialog],[aria-modal=true]')].filter(vis), root = dl.length ? dl[dl.length - 1] : (document.querySelector('main') || document.body);
  const txt = (root.innerText || '').replace(/[ \t]+/g, ' ').replace(/\n{3,}/g, '\n\n').trim();
  const btns = [...root.querySelectorAll('button,[role=button],a[href],input[type=submit]')].filter(vis).map(e => ({t: (e.innerText || e.value || e.getAttribute('aria-label') || '').trim().replace(/\s+/g, ' ').slice(0, 60).replace(/[\uD800-\uDBFF]$/, ''), on: !e.disabled && e.getAttribute('aria-disabled') !== 'true'})).filter(b => b.t);
  const heads = [...root.querySelectorAll('h1,h2,h3,[role=heading]')].filter(vis).map(e => e.innerText.trim().replace(/\s+/g, ' ').slice(0, 80).replace(/[\uD800-\uDBFF]$/, '')).filter(Boolean);
  const fields = [...root.querySelectorAll('input:not([type=hidden]),select,textarea')].filter(vis).map(e => ({l: ((e.labels && e.labels[0] && e.labels[0].innerText) || e.getAttribute('aria-label') || e.placeholder || e.name || '').trim().slice(0, 40).replace(/[\uD800-\uDBFF]$/, ''), empty: !e.value && e.type !== 'checkbox' && e.type !== 'file'}));
  return {url: location.pathname, title: document.title, dialog: dl.length > 0, headings: heads.slice(0, 14), text: txt, buttons: btns.slice(0, 40), fields: fields.slice(0, 20)};
}"""

PROMPT = """You are helping a QA tool decide what to do on a web page. You only READ and ADVISE; you never click.
GOAL: {goal}
{stages}
PAGE (url {url}, title "{title}"{dialog}):
HEADINGS: {heads}
VISIBLE TEXT (cut):
{text}
BUTTONS (on = enabled): {buttons}
EMPTY FIELDS: {fields}

What is this page doing right now? Answer with JSON only:
{{"state": "working|needs_human|needs_input|error|done|unknown",
 "summary": "one plain English sentence about what the page shows or waits for",
 "action_needed": "what a person must do, in one plain sentence, or empty",
 "button": "the exact label of the button that moves things on (empty when none)",
 "button_is_decision": true or false}}
needs_human = a person has to approve, sign off, choose or confirm something (a decision). needs_input = the page wants a file or values that nobody has given.
working = the page shows progress, a spinner, "running" or "reading" and nothing is asked of a person. Be strict: do not say working when the text asks someone to approve or choose."""


def snapshot(page):
    s = page.evaluate(SNAP_JS)
    s["text"] = redact(s.get("text", ""), MAX_TEXT)
    return s


def read(page, brain, goal="", stages=None):
    """{'state', 'summary', 'action_needed', 'button', 'button_is_decision'} or None when the AI is not available or answers nonsense."""
    try:
        if not brain.available():
            return None
        s = snapshot(page)
        names = f"STAGES (name: state): {'; '.join(f'{x[0]}: {x[1]}' for x in stages)}" if stages else ""
        r = brain.ask_json(PROMPT.format(goal=goal or "understand the page", stages=names, url=s["url"], title=s["title"], dialog=", a dialog is open" if s["dialog"] else "", heads=" | ".join(s["headings"]) or "(none)",
                                         text=s["text"], buttons=", ".join(f"{b['t']}{'' if b['on'] else ' (disabled)'}" for b in s["buttons"]) or "(none)",
                                         fields=", ".join(f["l"] or "?" for f in s["fields"] if f["empty"]) or "(none)"),
                           "You read web pages for a QA tool and say what they are waiting for. Never invent buttons or text that are not in the page data.", timeout=90)
    except Exception:                                                  # noqa: BLE001
        return None
    if not isinstance(r, dict) or r.get("state") not in STATES:
        return None
    labels = {b["t"].lower() for b in s["buttons"]}
    btn = str(r.get("button") or "").strip()
    return {"state": r["state"], "summary": redact(str(r.get("summary") or ""), 300), "action_needed": redact(str(r.get("action_needed") or ""), 300),
            "button": btn if btn.lower() in labels else "", "button_is_decision": bool(r.get("button_is_decision"))}
