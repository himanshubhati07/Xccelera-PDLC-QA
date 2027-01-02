"""Quality control for generated test cases: every word a check expects must be a word the real page shows.

The AI writes scenarios from a map of the site. It sometimes writes the check from memory ("USD", "From exchange rates") instead of from
what the page says. A check on a word that is not on the page fails for the wrong reason and teaches the tester to ignore failures.
This module compares each check with the words recorded while exploring the site and fixes or removes the ones that cannot be true.
"""
import difflib
import re

SHOWN_CHECKS = ("expect_text", "expect_visible")


def norm(t):
    t = str(t or "").lower().replace("\u2026", " ").replace("...", " ")
    return re.sub(r"[^a-z0-9%$]+", " ", t).strip()


def screen_index(discovery):
    """name/path -> {'text': [lines], 'fields': [labels and placeholders], 'buttons': [labels]} plus the same for the whole site."""
    scr, allw = {}, {"text": [], "fields": [], "buttons": []}
    for s in (discovery or {}).get("screens", []):
        if s.get("error"):
            continue
        sf = s.get("surfaces") or {}
        d = {"text": list(s.get("shows") or []) + ([s["title"]] if s.get("title") else []) + list(sf.get("chips") or []),
             "fields": [x for b in sf.get("boxes", []) for x in (b.get("label"), b.get("placeholder")) if x] + [c.get("label") for c in sf.get("checks", []) if c.get("label")],
             "buttons": [b.get("text") for b in sf.get("btns", []) if b.get("text")]}
        for key in (s.get("name"), s.get("path"), s.get("via")):
            if key:
                scr[key] = d
        for k in allw:
            allw[k] += d[k]
    return scr, allw


def is_nav_click(st, scr, navs):
    """A click that only moves to another screen (a menu item, a tab), so the page is again in the state the explorer saw."""
    t = str(st.get("target") or st.get("value") or "")
    return t in scr or t in navs


def nav_labels(discovery):
    return {b.get("text") for s in (discovery or {}).get("screens", []) for b in (s.get("surfaces") or {}).get("btns", []) if b.get("inNav") and b.get("text")}


def has_ground_truth(discovery):
    return any((s.get("shows") for s in (discovery or {}).get("screens", [])))


def _hit(v, lines):
    nv = norm(v)
    if not nv:
        return None
    for ln in lines:
        nl = norm(ln)
        if nl and (nv in nl or (len(nl) >= 8 and nl in nv)):
            return ln
    return None


def _close(v, lines):
    nv = norm(v)
    pool = {norm(x): x for x in lines if norm(x)}
    m = difflib.get_close_matches(nv, list(pool), n=1, cutoff=0.74)
    return pool[m[0]] if m else None


def ground(steps, discovery):
    """Returns (steps, stats). A check whose words are on the page stays. One that matches only a field name or a button becomes expect_visible.
    One that is nearly a real line is corrected to that line. One that matches nothing is removed. Nothing is changed without ground truth."""
    stats = {"checked": 0, "kept": 0, "fixed": 0, "converted": 0, "dropped": 0}
    if not has_ground_truth(discovery):
        return steps, {**stats, "skipped": "no page words were recorded yet"}
    scr, allw = screen_index(discovery)
    navs = nav_labels(discovery)
    cur, out, dirty = None, [], False
    for st in steps:
        do, v = st.get("do"), st.get("value")
        if do == "goto":
            path = str(v or "").split("#")[0] or "/"
            cur = scr.get(str(v)) or scr.get(path) or cur
            dirty = False
        elif do == "click":
            cur = scr.get(str(st.get("target") or v)) or cur
            if is_nav_click(st, scr, navs):
                dirty = False
            else:
                dirty = True                                           # a button was pressed: the page may now show text the explorer never saw
        elif do in ("fill", "press", "upload"):
            dirty = True
        if do not in SHOWN_CHECKS or not str(v or "").strip():
            out.append(st)
            continue
        if dirty or "ATLAS-TEST" in str(v):
            stats["after_action"] = stats.get("after_action", 0) + 1   # text that only exists after the action (a new record, an error message): cannot be judged from the loaded page
            out.append(st)
            continue
        stats["checked"] += 1
        here = cur or allw
        for pool in (here, allw):
            if _hit(v, pool["text"]):
                stats["kept"] += 1
                out.append(st)
                break
            fld = _hit(v, pool["fields"] + pool["buttons"])
            if fld:
                stats["converted"] += 1
                out.append({**st, "do": "expect_visible", "target": fld, "value": ""})
                break
            near = _close(v, pool["text"] + pool["fields"] + pool["buttons"])
            if near and pool is here:
                stats["fixed"] += 1
                out.append({**st, "value": near})
                break
        else:
            if do == "expect_text":
                stats["dropped"] += 1                                  # an invented word: it can only fail for the wrong reason
                continue
            out.append(st)
    return out, stats


def with_a_check(steps, discovery):
    """A scenario must still prove something. If grounding removed every check, end it with a check on a real heading of the last screen it visited."""
    if any(s.get("do", "").startswith("expect") for s in steps):
        return steps
    scr, allw = screen_index(discovery)
    cur = None
    for st in steps:
        if st.get("do") in ("goto", "click"):
            cur = scr.get(str(st.get("target") or st.get("value") or "")) or scr.get(str(st.get("value") or "").split("#")[0] or "/") or cur
    words = [w for w in ((cur or allw)["text"]) if 3 < len(w) < 60]
    return steps + ([{"do": "expect_text", "value": words[0]}] if words else [])


def metrics(suite, discovery):
    """Numbers that show whether generation got better: how many checks name words that are really on the page, the mix of kinds, duplicates and coverage."""
    flows = [i for i in suite if i.get("type") == "flow"]
    n_checks = ok = placeholder = unknown = 0
    if has_ground_truth(discovery):
        scr, allw = screen_index(discovery)
        navs = nav_labels(discovery)
        for it in flows:
            cur, dirty = None, False
            for st in it.get("steps", []):
                do, v = st.get("do"), st.get("value")
                if do == "goto":
                    cur, dirty = scr.get(str(v)) or scr.get(str(v).split("#")[0] or "/") or cur, False
                elif do == "click":
                    cur = scr.get(str(st.get("target") or v)) or cur
                    dirty = not is_nav_click(st, scr, navs)
                elif do in ("fill", "press", "upload"):
                    dirty = True
                if do in SHOWN_CHECKS and str(v or "").strip() and not dirty and "ATLAS-TEST" not in str(v):
                    n_checks += 1
                    pool = cur or allw
                    if _hit(v, pool["text"]) or _hit(v, allw["text"]):
                        ok += 1
                    elif _hit(v, pool["fields"] + allw["fields"]):
                        placeholder += 1
                    else:
                        unknown += 1
    sigs = [tuple((s.get("do"), norm(s.get("target") or s.get("value"))) for s in it.get("steps", [])) for it in flows]
    var = {}
    for it in flows:
        var[it.get("variant") or "positive"] = var.get(it.get("variant") or "positive", 0) + 1
    touched = {k for it in flows for st in it.get("steps", []) for k in (str(st.get("value") or "").split("#")[0], str(st.get("target") or "")) if k}
    scr_list = [s for s in (discovery or {}).get("screens", []) if not s.get("error")]
    names = [s.get("name") for s in scr_list]
    touched_screens = sum(1 for s in scr_list if {s.get("name"), s.get("path"), s.get("via")} & touched)
    return {"scenarios": len(flows), "checks": n_checks, "checks_on_real_words": ok, "checks_on_field_names_only": placeholder, "checks_on_invented_words": unknown,
            "invented_rate": round(unknown / n_checks, 3) if n_checks else None, "duplicates": len(sigs) - len(set(sigs)), "variants": var,
            "screens_touched": touched_screens, "screens": len(names)}


def _typed(step):
    """The sort of thing a step types. Saving a name and saving an empty one press the same buttons and are different tests."""
    v = str(step.get("value") if step.get("value") is not None else "")
    if not v:
        return "empty"
    if not v.strip():
        return "blank"
    if len(v) > 60:
        return "very long"
    if re.search(r"[<>\"';{}\\]|[^\x00-\x7f]", v):
        return "odd characters"
    if ("@" in v or "mail" in str(step.get("target", "")).lower()) and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", v):
        return "not an address"
    if re.fullmatch(r"-\d+(\.\d+)?|0+", v):
        return "zero or below"
    return "ordinary"


def signature(steps):
    """What a scenario does: the pages it opens, the things it presses, the fields it fills and the sort of value it puts there. The exact words do not count."""
    return frozenset((st.get("do"), norm(st.get("target") or st.get("value"))) + ((_typed(st),) if st.get("do") == "fill" else ())
                     for st in steps if st.get("do") in ("goto", "click", "fill", "upload") and (st.get("target") or st.get("value")))


def similar(a, b, limit=0.85):
    """Two scenarios that do almost the same things (more than 85% of their steps are the same)."""
    if not a or not b:
        return False
    return len(a & b) / len(a | b) >= limit
