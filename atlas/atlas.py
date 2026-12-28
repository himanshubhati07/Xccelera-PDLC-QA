"""Step 2 - CATEGORISE. Turn the flat endpoint list into the API Atlas: Tab > Feature > Endpoint.

Rules, in this order:
  1. An endpoint seen on 60% or more of the pages (and at least 3) is "Shared by every page" (layout calls such as /me).
  2. An endpoint seen on some pages belongs to the FIRST page that calls it (the page name is the tab).
  3. An endpoint the browser never saw but the OpenAPI file lists goes to "API only - <tag>".
  4. The tester can move any endpoint to another tab; the choice is saved and survives a re-discovery.
Feature = the resource name inside the path (/api/v1/runs/{id}/events -> "runs").
"""
import re

from core import bare_path, slug

SHARED, API_ONLY = "Shared by every page", "API only"
PREFIX = re.compile(r"^/(api|rest)(/v\d+)?(?=/)", re.I)


def feature_of(path):
    segs = [s for s in PREFIX.sub("", bare_path(path)).split("/") if s and not s.startswith("{")]
    return segs[0] if segs else "(root)"


def build(endpoints, screens, overrides=None):
    overrides = overrides or {}
    n_ok = len([s for s in screens if not s.get("error")])
    cut = max(3, int(n_ok * 0.6 + 0.999)) if n_ok else 10**9
    tabs = {}
    for e in endpoints:
        key = f"{e['method']} {e['path']}"
        if key in overrides:
            tab, kind = overrides[key], "moved"
        elif e["screens"] and len(e["screens"]) >= cut:
            tab, kind = SHARED, "shared"
        elif e["screens"]:
            tab, kind = e["screens"][0], "screen"
        else:
            tab, kind = f"{API_ONLY} - {e['tag'] or feature_of(e['path'])}", "api-only"
        e = {**e, "key": key, "tab": tab, "feature": feature_of(e["path"]), "kind": kind,
             "safe": e["method"] == "GET"}
        tabs.setdefault(tab, {"name": tab, "kind": kind if kind != "moved" else "screen", "features": {}})
        tabs[tab]["features"].setdefault(e["feature"], []).append(e)
    out = []
    for t in sorted(tabs.values(), key=lambda t: ({"screen": 0, "shared": 1, "api-only": 2}.get(t["kind"], 0), t["name"].lower())):
        feats = [{"name": f, "endpoints": sorted(v, key=lambda x: (x["path"], x["method"]))} for f, v in sorted(t["features"].items())]
        out.append({"name": t["name"], "slug": slug(t["name"]), "kind": t["kind"], "features": feats,
                    "count": sum(len(f["endpoints"]) for f in feats)})
    return out


def summary(tabs, endpoints):
    return {"tabs": len(tabs), "endpoints": len(endpoints), "safe_get": sum(1 for e in endpoints if e["method"] == "GET"),
            "writes": sum(1 for e in endpoints if e["method"] != "GET"),
            "seen_in_browser": sum(1 for e in endpoints if "browser" in e["sources"]),
            "openapi_only": sum(1 for e in endpoints if e["sources"] == ["openapi"])}
