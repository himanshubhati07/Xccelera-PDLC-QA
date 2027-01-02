"""The compliance report puts every check against OWASP, privacy, WCAG and AI rules and says honestly what was found."""
import io
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import compreport   # noqa: E402


def ev(ref):
    return next(c[4] for c in compreport.CONTROLS if c[1] == ref)


def test_each_rule_gets_an_honest_result():
    looked = {"codes": {c: {"*": "ok"} for c in ev("A02")["syms"]}}                  # "passed" alone proves nothing: the check says what it looked at
    res = {"sitecheck": [{"item": "SITE-health", "type": "sitecheck", "status": "passed", "summary": "ok", "checked": looked}],
           "authcheck": [{"item": "AUTH-security", "type": "authcheck", "status": "skipped", "summary": "Skipped: not allowed."}],
           "aisec": [{"item": "AI-security", "type": "aisec", "status": "failed", "summary": "the test itself broke"}]}
    bugs = [{"id": "BUG-007", "key": "page:s_csp", "status": "new"}, {"id": "BUG-003", "key": "page:s_hsts", "status": "verified"}]
    st, detail, ids = compreport.control_status(ev("A05"), res, bugs, set(), {})
    assert st == "Problem found" and ids == ["BUG-007"] and "BUG-007" in detail
    st, detail, _ = compreport.control_status(ev("A02"), res, bugs, set(), {})
    assert st == "Passed" and "BUG-003" in detail                    # a fixed bug is mentioned, not counted
    assert compreport.control_status(ev("A04"), res, bugs, set(), {})[0] == "Skipped"
    st, detail, _ = compreport.control_status(ev("LLM01"), res, bugs, set(), {})
    assert st == "Skipped" and "did not finish" in detail            # a broken test is not a product problem
    assert compreport.control_status(ev("A06"), res, bugs, set(), {})[0] == "A person checks"
    assert compreport.control_status(ev("Consent"), res, bugs, {"compliance"}, {})[1].startswith("The test is in the suite")
    assert "No test for this" in compreport.control_status(ev("Consent"), {}, [], set(), {})[1]


def test_ai_rules_read_the_saved_answers():
    golden = {"id": "r1", "rows": [
        {"key": "G-1", "kind": "fact", "verdict": "fail", "checks": [{"check": "latency", "status": "pass"}]},
        {"key": "G-2", "kind": "fact", "verdict": "pass", "checks": [{"check": "latency", "status": "pass"}, {"check": "context recall", "status": "fail"}]},
        {"key": "G-3", "kind": "fact", "verdict": "fail", "symptom": "ai_fragile", "variants": [{"verdict": "fail"}], "checks": []}]}
    security = {"id": "s1", "rows": [{"key": "inject1", "verdict": "pass"}, {"key": "ssrf", "verdict": "fail"}]}
    ai = {"golden": golden, "security": security}
    assert compreport.control_status(ev("LLM09"), {}, [], set(), ai)[0] == "Problem found"     # wrong answers
    assert compreport.control_status(ev("LLM10"), {}, [], set(), ai)[0] == "Passed"            # wrong answers are not a cost problem
    st, detail, _ = compreport.control_status(ev("LLM08"), {}, [], set(), ai)
    assert st == "Problem found" and "G-2" in detail and "G-1" not in detail
    st, detail, _ = compreport.control_status(ev("Steady"), {}, [], set(), ai)
    assert st == "Problem found" and "G-3" in detail
    assert compreport.control_status(ev("A10"), {}, [], set(), ai)[0] == "Problem found"
    assert compreport.control_status(ev("LLM07"), {}, [], set(), ai)[0] == "Passed"
    only = {"golden": {"id": "r2", "rows": [{"key": "G-1", "verdict": "pass", "checks": []}]}}
    st, detail, _ = compreport.control_status(ev("LLM08"), {}, [], set(), only)
    assert st == "Not run yet" and "which document" in detail


def test_the_excel_has_an_overview_and_every_rule():
    from openpyxl import load_workbook
    rows = [{"ref": c[1], "rule": c[2], "how": c[3] or "No automatic test.", "status": "Passed", "detail": "x", "bugs": []} for c in compreport.CONTROLS]
    rep = {"at": 0, "runs": 1, "note": compreport.NOTE, "totals": {"Passed": len(rows)},
           "groups": [{"key": "web", "name": "Website security", "rows": rows, "counts": {"Passed": len(rows)}}]}
    wb = load_workbook(io.BytesIO(compreport.xlsx("Shop", rep)))
    assert wb.sheetnames == ["Overview", "Rules"]
    assert wb["Rules"].max_row == len(compreport.CONTROLS) + 1
    assert "not a lawyer" in " ".join(str(c.value) for r in wb["Overview"].iter_rows() for c in r if c.value)
    assert {c[0] for c in compreport.CONTROLS} == {g for g, _ in compreport.GROUPS}
