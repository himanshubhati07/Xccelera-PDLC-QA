"""Regression impact: what changed on the site since the suite was built, and which EXISTING tests touch exactly that.

Pure functions over two discovery pictures (old, new) and the suite; no browser, no AI.
"""
import re


def _labels(screen):
    s = (screen or {}).get("surfaces") or {}
    out = {x["text"].strip() for x in s.get("btns", []) if not x.get("inNav") and x.get("text")}
    out |= {str(x).strip() for x in s.get("chips", [])} | {str(x.get("label", x) if isinstance(x, dict) else x).strip() for x in s.get("files", [])}
    return {x for x in out if x}


def _eps(d):
    return {f"{e['method']} {e['path']}": e for e in d.get("endpoints", [])}


def _keys(e):
    sh = e.get("shape") or {}
    return set(sh.get("keys") or sh.get("item_keys") or [])


def diff(old, new):
    os_, ns_ = {s["path"]: s for s in old.get("screens", [])}, {s["path"]: s for s in new.get("screens", [])}
    changed = {}
    for p in os_.keys() & ns_.keys():
        a, b = _labels(os_[p]), _labels(ns_[p])
        if a != b:
            changed[p] = {"name": ns_[p]["name"], "added": sorted(b - a), "removed": sorted(a - b)}
    oe, ne = _eps(old), _eps(new)
    changed_eps = {}
    for k in oe.keys() & ne.keys():
        a, b = _keys(oe[k]), _keys(ne[k])
        if a != b:
            changed_eps[k] = {"added": sorted(b - a), "removed": sorted(a - b)}
    return {"added_pages": {p: s["name"] for p, s in ns_.items() if p not in os_}, "gone_pages": {p: s["name"] for p, s in os_.items() if p not in ns_}, "changed_pages": changed,
            "added_eps": sorted(ne.keys() - oe.keys()), "gone_eps": sorted(oe.keys() - ne.keys()), "changed_eps": changed_eps}


def total(d):
    return len(d["added_pages"]) + len(d["gone_pages"]) + len(d["changed_pages"]) + len(d["added_eps"]) + len(d["gone_eps"]) + len(d["changed_eps"])


def _path(p):
    return re.sub(r"[?#].*$", "", str(p or "")).rstrip("/") or "/"


def impacted(suite, d, case_endpoint):
    """Existing suite items that touch something that changed or went away. `case_endpoint`: API case id -> 'METHOD /path' in the NEW picture."""
    pages = {**{p: "was removed" for p in d["gone_pages"]}, **{p: _page_reason(v) for p, v in d["changed_pages"].items()}}
    eps = {**{k: "was removed" for k in d["gone_eps"]}, **{k: _ep_reason(v) for k, v in d["changed_eps"].items()}}
    out = []
    for it in suite:
        if it.get("new"):
            continue
        why = []
        if it["type"] == "flow":
            for st in it.get("steps", []):
                pth = _path(st.get("value")) if st.get("do") == "goto" else None
                if pth in pages:
                    why.append(f"opens {pth}, which {pages[pth]}")
                for ch in d["changed_pages"].values():
                    if st.get("do") in ("click", "expect_visible", "fill") and (st.get("target") in ch["removed"]):
                        why.append(f"uses “{st['target']}”, which is gone from the page")
        elif it["type"] == "api":
            for cid_ in it.get("cases", []):
                k = case_endpoint.get(cid_)
                if k is None:
                    why.append("has a check whose API call does not exist anymore")
                elif k in eps:
                    why.append(f"calls {k}, which {eps[k]}")
        else:
            pth = _path(it.get("path") or "")
            if pth in pages:
                why.append(f"starts on {pth}, which {pages[pth]}")
        if why:
            out.append({"id": it["id"], "title": it["title"], "reasons": sorted(set(why))[:3]})
    return out


def _page_reason(v):
    bits = ([f"got {', '.join(v['added'][:3])}"] if v["added"] else []) + ([f"lost {', '.join(v['removed'][:3])}"] if v["removed"] else [])
    return "changed (" + "; ".join(bits) + ")"


def _ep_reason(v):
    bits = ([f"now also answers with {', '.join(v['added'][:3])}"] if v["added"] else []) + ([f"no longer answers with {', '.join(v['removed'][:3])}"] if v["removed"] else [])
    return "changed (" + "; ".join(bits) + ")"
