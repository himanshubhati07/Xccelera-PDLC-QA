"""Edge and boundary scenarios written from the fields the explorer saw: no AI, so the same site always gives the same tests.

For every field that a person can type into, one scenario types awkward values (very long text, quote and tag characters) and checks the page
still works. Where the browser itself states a rule (required, an e-mail or web address, a number range) a second kind of scenario types a
value that breaks that rule and checks the field refuses it. Nothing is ever saved or submitted.
"""
import re

EDGE_MAX = 60
FIELDS_PER_SCREEN = 6
LONG = "x" * 300
SPECIAL = "<b>\"';--&%$#{{}}\u00e9\u00fc\u4e2d"


def _open(screen):
    """Steps that bring the page to this screen."""
    path = str(screen.get("path") or "/")
    if screen.get("via"):
        return [{"do": "goto", "value": path}, {"do": "click", "target": screen["via"]}]
    return [{"do": "goto", "value": path + (screen.get("route") or "")}]


def _label(b):
    return (b.get("label") or b.get("placeholder") or b.get("name") or "").strip()


def _typable(b):
    return b.get("tag") in ("input", "textarea") and not b.get("readonly") and not b.get("inDialog") and _label(b) and b.get("type") not in ("file", "checkbox", "radio", "password", "hidden")


def make_items(discovery, taken=0):
    out = []
    for sc in (discovery or {}).get("screens", []):
        if sc.get("error") or sc.get("denied"):
            continue
        boxes = [b for b in (sc.get("surfaces") or {}).get("boxes", []) if _typable(b)][:FIELDS_PER_SCREEN]
        for b in boxes:
            lab = _label(b)[:60]
            base = _open(sc)
            t0 = (b.get("type") or "").lower()
            if t0 == "number":                                     # a number box takes digits only: a huge and a tiny number are its awkward values
                odd = [("9" * 30, "a huge number"), ("-0.0000001", "a tiny negative number")]
            elif t0 in ("date", "month", "week", "time"):
                odd = []
            else:
                odd = [(LONG, "a very long text"), (SPECIAL, "quote and tag characters")]
            steps = list(base)
            for val, _why in odd:
                steps += [{"do": "fill", "target": lab, "value": val}, {"do": "press", "value": "Tab"}, {"do": "expect_healthy"}]
            if not odd:
                steps = []
            if steps:
                out.append(_item(sc, lab, "odd values (" + " and ".join(w for _v, w in odd) + ")", steps, "The page keeps working and shows no crash message when the field gets awkward text.", b.get("inForm")))
            bad = []
            t = (b.get("type") or "").lower()
            if b.get("required"):
                bad.append(("left empty", ""))
            if t == "email" or re.search(r"e-?mail", lab, re.I) and t == "email":
                bad.append(("not an e-mail address", "not-an-email"))
            if t == "url":
                bad.append(("not a web address", "not a web address"))
            if t == "number" and str(b.get("max") or "").lstrip("-").isdigit():
                bad.append(("above the highest allowed number", str(int(b["max"]) + 1)))
            if t == "number" and str(b.get("min") or "").lstrip("-").isdigit():
                bad.append(("below the lowest allowed number", str(int(b["min"]) - 1)))
            for what, val in bad:
                s2 = base + [{"do": "fill", "target": lab, "value": val}, {"do": "press", "value": "Tab"}, {"do": "expect_invalid", "target": lab}]
                out.append(_item(sc, lab, what, s2, f"The field refuses a value that is {what}.", b.get("inForm"),
                                 technique="Boundary value" if "highest" in what or "lowest" in what else "Equivalence partitioning (invalid group)"))
            good = []                                                      # the valid group and the values exactly on the border
            if t == "email":
                good.append(("a normal e-mail address", "atlas.test@example.com", "Equivalence partitioning (valid group)"))
            if t == "url":
                good.append(("a normal web address", "https://example.com", "Equivalence partitioning (valid group)"))
            lo, hi = str(b.get("min") or "").lstrip("-"), str(b.get("max") or "").lstrip("-")
            if t == "number" and lo.isdigit() and hi.isdigit():
                good.append(("a number in the middle of the range", str((int(b["min"]) + int(b["max"])) // 2), "Equivalence partitioning (valid group)"))
            if t == "number" and lo.isdigit():
                good.append(("exactly the lowest allowed number", str(int(b["min"])), "Boundary value"))
            if t == "number" and hi.isdigit():
                good.append(("exactly the highest allowed number", str(int(b["max"])), "Boundary value"))
            ml = int(b.get("maxlength") or 0)
            if t in ("", "text", "search", "tel") and 1 <= ml <= 200:
                good.append((f"exactly {ml} characters (the longest allowed)", "x" * ml, "Boundary value"))
            for what, val, tech in good:
                s3 = base + [{"do": "fill", "target": lab, "value": val}, {"do": "press", "value": "Tab"}, {"do": "expect_valid", "target": lab, "value": val}]
                out.append(_item(sc, lab, what, s3, f"The field accepts {what}.", b.get("inForm"), technique=tech, variant="positive" if tech.startswith("Equiv") else "edge"))
    return out[:EDGE_MAX]


def _item(sc, lab, what, steps, expected, in_form=False, technique="Error guessing (awkward values)", variant="edge"):
    return {"technique": technique, "type": "flow", "variant": variant, "title": f"{sc.get('name')}: the field “{lab}” with {what}", "area": sc.get("name") or "General", "promise": expected,
            "writes": False, "steps": steps, "priority": "P2", "preconditions": "Logged in with the test account", "test_data": "typed only, never saved", "expected": expected, "generated": "edge", "form_typing": bool(in_form)}


def make_role_items(discovery):
    """One scenario per screen the explorer found closed to the test user: it must stay closed, and say so in words, not crash or show a blank page.
    (Comparing two different users needs a second login from the tester; this checks the boundary of the one login Atlas has.)"""
    import discover
    out = []
    for sc in (discovery or {}).get("screens", []):
        if not sc.get("denied") or sc.get("error"):
            continue
        said = next((w for w in (sc.get("shows") or []) if discover.DENIED.search(w)), "")
        steps = _open(sc) + ([{"do": "expect_text", "value": said}] if said else [{"do": "expect_healthy"}])
        out.append({"type": "flow", "variant": "negative", "title": f"Access: “{sc.get('name')}” stays closed to this role and says so", "area": sc.get("name") or "Access", "promise": "A screen this role may not use refuses it in words.",
                    "writes": False, "steps": steps, "priority": "P1", "preconditions": "Logged in with the test account", "test_data": "none",
                    "expected": "The page tells the user they have no access; it does not crash or open the data.", "generated": "role"})
    return out


OPENER = re.compile(r"^\+?\s*(new|add|create)\b", re.I)
SHORT_OPENER = re.compile(r"^\+?\s*(new|add|create)(\s+[a-z][\w-]*){0,3}\s*\+?$", re.I)     # "New tender", "Add user", "+ Create project": a short command, not a sentence or a heading
READING_PAGE = re.compile(r"/(blog|blogs|article|articles|post|posts|news|guide|guides|learn|docs?|help|faq|story|stories)(/|$)", re.I)


def is_form_opener(text, screen_path=""):
    """A button that most likely opens a form to fill in. Article buttons ("Add & Norm", "Add the result to the history") are not."""
    t = (text or "").strip()
    return bool(OPENER.match(t) and SHORT_OPENER.match(t) and not NOT_A_FORM.search(t) and not READING_PAGE.search(screen_path or ""))
NOT_A_FORM = re.compile(r"chat|conversation|import|upload|logo|file|document|photo|image", re.I)


def make_negative_items(discovery):
    """For every button that opens a form (New..., Add..., Create...): open it and press its main button with nothing filled in. The product must refuse."""
    out = []
    for sc in (discovery or {}).get("screens", []):
        if sc.get("error") or sc.get("denied"):
            continue
        seen = set()
        for b in (sc.get("surfaces") or {}).get("btns", []):
            t = (b.get("text") or "").strip()
            if b.get("inNav") or b.get("inDialog") or b.get("disabled") or not is_form_opener(t, sc.get("path")) or t in seen:
                continue
            seen.add(t)
            steps = _open(sc) + [{"do": "click", "target": t}, {"do": "submit_form"}, {"do": "expect_refused"}]
            out.append({"type": "flow", "variant": "negative", "title": f"{sc.get('name')}: “{t}” refuses an empty form", "area": sc.get("name") or "General",
                        "promise": "A form that needs details must not be accepted when it is empty.", "writes": True, "steps": steps, "priority": "P1",
                        "preconditions": "Logged in with the test account; test data allowed (an empty form that is wrongly accepted would create an empty record)",
                        "test_data": "none: the form is left empty", "expected": "The main button is disabled, a field is marked invalid, or a message says what is missing.", "generated": "negative"})
    return out[:EDGE_MAX]
