"""Test data from the forms Atlas found: good values, bad values, sample records, and a list of what is still missing.

No AI is needed: the kind of a field is read from its label, then values are made by rule. Every text value starts with ATLAS-TEST so the records can be found later.
Nothing here ever sends anything to the site.
"""
import re

KINDS = [("email", r"e-?mail"), ("phone", r"phone|mobile|tel\b|contact no"), ("date", r"date|due|deadline|\bon\b$"), ("url", r"url|link|website"),
         ("number", r"amount|price|cost|budget|qty|quantity|number of|count|age|value|total|\bno\.?$"), ("name", r"name|title|client|project|company|subject|reference|ref\b")]


def kind_of(label, typ=""):
    t = (typ or "").lower()
    if t in ("email", "tel", "date", "number", "url"):
        return {"tel": "phone"}.get(t, t)
    for k, rx in KINDS:
        if re.search(rx, label or "", re.I):
            return k
    return "text"


def good(kind, label, i):
    l = (label or "value").strip()[:30]
    return {"email": f"atlas.test{i}@example.com", "phone": f"99999{i:05d}", "date": f"2030-01-{(i % 27) + 1:02d}", "url": f"https://example.com/atlas-test-{i}",
            "number": str(10 * i), "name": f"ATLAS-TEST {l} {i}", "text": f"ATLAS-TEST {l} {i}"}[kind]


def bad(kind, required):
    out = [("empty", "left empty although it is required", "")] if required else []
    out += [("too long", "300 characters", "A" * 300), ("script text", "a script and an SQL trick", "<script>alert(1)</script>' OR 1=1 --"), ("spaces only", "only spaces", "   ")]
    extra = {"email": [("wrong format", "no @ sign", "not-an-email"), ("wrong format", "two @ signs", "a@@b.com")], "phone": [("wrong format", "letters", "abcdefghij"), ("too short", "3 digits", "123")],
             "date": [("wrong format", "not a date", "31/31/2030"), ("in the past", "a date long ago", "1990-01-01")], "url": [("wrong format", "no address", "not a url")],
             "number": [("wrong type", "letters instead of a number", "abc"), ("negative", "a negative number", "-5"), ("huge", "a very large number", "99999999999999999999")]}.get(kind, [])
    return out + extra


def forms_of(d):
    """[{page, opener, fields:[{label, required, kind, options}], files:[label]}] from the discovery data."""
    out = []
    for sc in d.get("screens", []):
        for x in sc.get("deep") or []:
            fields = [{"label": b.get("label") or b.get("placeholder") or b.get("name") or "field", "required": bool(b.get("required")), "options": (b.get("options") or [])[:6],
                       "kind": kind_of(b.get("label") or b.get("placeholder") or "", b.get("type"))} for b in x.get("boxes", [])]
            out.append({"page": sc.get("path", ""), "opener": x.get("via", ""), "fields": fields, "files": [f.get("label") or f.get("name") or "file" for f in x.get("files", [])]})
    return out


def dataset(forms, n=10):
    """Good and bad values per field, and n sample records per form."""
    res = []
    for f in forms:
        recs = []
        for i in range(1, n + 1):
            recs.append({fl["label"]: (fl["options"][(i - 1) % len(fl["options"])] if fl["options"] else good(fl["kind"], fl["label"], i)) for fl in f["fields"]})
        res.append({"page": f["page"], "opener": f["opener"], "files": f["files"],
                    "fields": [{"label": fl["label"], "kind": fl["kind"], "required": fl["required"], "options": fl["options"],
                                "good": [good(fl["kind"], fl["label"], i) for i in (1, 2, 3)] if not fl["options"] else fl["options"][:3],
                                "bad": [{"why": w, "what": d, "value": v} for w, d, v in bad(fl["kind"], fl["required"])]} for fl in f["fields"]],
                    "records": recs})
    return res


def missing(forms, saved_keys, have_ext):
    """What a tester still has to provide: real files (by type) and values for fields that carry a name only a person can pick."""
    need = []
    for f in forms:
        for lab in f["files"]:
            ext = re.search(r"\b(pdf|xlsx?|docx?|csv|dxf|dwg|png|jpe?g)\b", lab, re.I)
            ext = ext.group(1).lower() if ext else ""
            if not ext or ext not in have_ext:
                need.append({"what": f"a file for “{lab}”" + (f" (.{ext})" if ext else ""), "where": f"{f['opener']} on {f['page']}", "why": "Atlas can only make simple sample files; a real one is better for upload and analysis tests."})
        for fl in f["fields"]:
            if fl["kind"] == "name" and fl["required"] and not any(fl["label"].lower() in k.lower() or k.lower() in fl["label"].lower() for k in saved_keys) and not fl["options"]:
                need.append({"what": f"a value for “{fl['label']}”", "where": f"{f['opener']} on {f['page']}", "why": "Required name field. Without your value Atlas uses ATLAS-TEST sample text, which a site with fixed lists (for example existing clients) may refuse."})
    return need[:30]


def records_csv(rec_form):
    import csv
    import io
    import xlsxkit
    out = io.StringIO()
    cols = list(rec_form["records"][0].keys()) if rec_form["records"] else []
    w = csv.writer(out)
    w.writerow(xlsxkit.csv_row(cols))
    for r in rec_form["records"]:
        w.writerow(xlsxkit.csv_row([r[c] for c in cols]))
    return out.getvalue()
