"""Gives every hand-written PDLC test its test case ID, priority and type (see test_catalog_data.py).

* attaches the markers  tc("TC-API-001"), p1/p2/p3 and a type marker  -> pytest -m p1 , pytest -m "p1 or p2"
* warns (does not fail) when a new test has no catalogue entry yet
* `python -m utils.test_catalog` writes docs/TEST_CASES_PDLC.md (the test case document)
"""
import ast
import collections
import subprocess
import sys
from pathlib import Path

import pytest

from utils.test_catalog_data import CATALOG, TYPE_MARKER
from utils.test_catalog_details import DETAILS

ROOT = Path(__file__).resolve().parent.parent
_missing = []


def _is_pdlc(item) -> bool:
    return item.nodeid.replace("\\", "/").startswith("tests/") and "test_catalog" not in item.nodeid


def pytest_itemcollected(item):
    if not _is_pdlc(item):
        return
    fn = getattr(item, "originalname", None) or item.name.split("[")[0]
    meta = CATALOG.get(fn)
    if not meta:
        if fn not in _missing:
            _missing.append(fn)
        return
    tcid, prio, typ = meta
    item.add_marker(pytest.mark.tc(tcid))
    item.add_marker(getattr(pytest.mark, prio.lower()))
    item.add_marker(getattr(pytest.mark, TYPE_MARKER.get(typ, "functional")))


def pytest_terminal_summary(terminalreporter):
    if _missing:
        terminalreporter.write_line("Test case catalogue: no ID/priority yet for: " + ", ".join(_missing[:8])
                                    + " - add them to utils/test_catalog_data.py", yellow=True)


def _docstrings():
    out = {}
    for path in (ROOT / "tests").glob("test_*.py"):
        for n in ast.parse(path.read_text(encoding="utf-8")).body:
            if isinstance(n, ast.FunctionDef) and n.name.startswith("test_"):
                out[n.name] = (ast.get_docstring(n) or "").strip().splitlines()[0] if ast.get_docstring(n) else ""
    return out


def write_document():
    res = subprocess.run([sys.executable, "-m", "pytest", "tests", "--collect-only", "-q"],
                         capture_output=True, text=True, cwd=ROOT)
    runs, module = collections.Counter(), {}
    for line in res.stdout.splitlines():
        if "::" in line:
            f, rest = line.split("::", 1)
            fn = rest.split("[")[0]
            runs[fn] += 1
            module[fn] = Path(f).stem
    for path in (ROOT / "tests").glob("test_*.py"):      # tests deselected by default (AI) are not in the collect
        for n in ast.parse(path.read_text(encoding="utf-8")).body:
            if isinstance(n, ast.FunctionDef):
                module.setdefault(n.name, path.stem)
    docs = _docstrings()
    pretty = lambda fn: fn.replace("test_", "", 1).replace("_", " ").capitalize()
    rows = sorted(CATALOG.items(), key=lambda kv: kv[1][0])
    L = ["# Test case catalogue - Xccelera AI PDLC Suite", "",
         "Priority: **P1** critical (must always pass), **P2** high, **P3** medium. Run only critical tests: `pytest -m p1`.", "",
         "| ID | Module | Priority | Type | Title | Runs |", "|---|---|---|---|---|---|"]
    for fn, (tcid, prio, typ) in rows:
        runs_txt = str(runs[fn]) if runs.get(fn) else "AI (off by default)"
        L.append(f"| {tcid} | {module.get(fn, '?')} | {prio} | {typ} | {pretty(fn)} | {runs_txt} |")
    L.append("")
    for fn, (tcid, prio, typ) in rows:
        obj, steps, exp = DETAILS.get(fn, (docs.get(fn) or pretty(fn), "", ""))
        n = runs.get(fn, 0)
        L += [f"## {tcid} - {pretty(fn)}", "", f"- **Priority:** {prio}   **Type:** {typ}", f"- **Module:** {module.get(fn, '?')}",
              f"- **What it checks:** {obj}"]
        if steps:
            L.append("- **Steps:**")
            L += [f"  {i}. {x.strip()}" for i, x in enumerate(steps.split("|"), 1)]
        if exp:
            L.append(f"- **Expected result:** {exp}")
        L += [f"- **Automated as:** `{fn}` ({str(n) + ' run(s)' if n else 'AI (paid, off by default)'})", ""]
    try:                                                   # saved prompt test cases (dashboard > Prompt lab)
        import json
        cases = json.loads((ROOT / "test_data" / "prompt_cases.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cases = []
    if cases:
        L += ["# Prompt test cases (run from the dashboard Prompt lab)", "",
              "Each case sends one prompt through the real PDLC cycle. They are paid/AI runs and are never part of the normal test run.", "",
              "| ID | Priority | Title | Project | Must stop at | Must contain | Cost limit |", "|---|---|---|---|---|---|---|"]
        for c in cases:
            L.append(f"| {c['id']} | {c['priority']} | {c['title']} | {c.get('project') or 'site default'} | {c.get('expect_gate') or '-'} | {c.get('keywords') or '-'} | {c['max_cost']} |")
        L.append("")
        for c in cases:
            L += [f"## {c['id']} - {c['title']}", "", f"- **Prompt:** {c['prompt']}", "- **Steps:** 1. Open the site and pick the project. 2. Send the prompt. 3. Wait for the site's plan and press Kick off. "
                  "4. Follow the work item step by step (the tool never approves a gate).", f"- **Expected result:** the site understands the prompt, a work item is created"
                  + (f", the cycle stops at \"{c['expect_gate']}\"" if c.get("expect_gate") else "") + (f", the result contains: {c['keywords']}" if c.get("keywords") else "")
                  + f", total cost stays under {c['max_cost']}.", ""]
    (ROOT / "docs").mkdir(exist_ok=True)
    (ROOT / "docs" / "TEST_CASES_PDLC.md").write_text("\n".join(L), encoding="utf-8")
    return len(rows)


if __name__ == "__main__":
    print(write_document(), "test cases written to docs/TEST_CASES_PDLC.md")
