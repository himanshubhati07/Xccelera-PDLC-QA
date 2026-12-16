"""Tests for the newer parts of the QA Testing dashboard itself: login, manual test cases, delete safety,
cost classification, skip reasons and the cost switches of a run.

Every test starts its own dashboard server on a spare port with its own data files, so nothing here touches the real
manual cases, projects or reports, and nothing here starts a run or spends money.
"""
import base64
import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _start(tmp_path, **extra):
    port = _free_port()
    env = {**os.environ, "PORT": str(port), "HOST": "127.0.0.1", "PYTHONIOENCODING": "utf-8", "SEED_PROJECTS": "0",
           "LOW_MEMORY": "0", "MANUAL_CASES_FILE": str(tmp_path / "manual_cases.json"), **extra}
    proc = subprocess.Popen([sys.executable, str(ROOT / "studio" / "server.py")], cwd=ROOT, env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    url = f"http://127.0.0.1:{port}"
    for _ in range(60):
        try:
            urllib.request.urlopen(url + "/api/info", timeout=1)
            return proc, url
        except OSError:
            time.sleep(0.5)
    proc.kill()
    raise RuntimeError("The dashboard did not start")


@pytest.fixture
def dashboard(tmp_path):
    proc, url = _start(tmp_path)
    yield url
    proc.terminate()
    try:
        proc.wait(timeout=10)      # let the port go before the next test module picks one
    except subprocess.TimeoutExpired:
        proc.kill()


@pytest.fixture
def locked_dashboard(tmp_path):
    proc, url = _start(tmp_path, DASHBOARD_PASSWORD="s3cret-for-tests")
    yield url
    proc.terminate()
    try:
        proc.wait(timeout=10)      # let the port go before the next test module picks one
    except subprocess.TimeoutExpired:
        proc.kill()


def _call(url, path, body=None, headers=None):
    """Returns (status, json). Sends a POST when body is given, else a GET."""
    req = urllib.request.Request(url + path, data=None if body is None else json.dumps(body).encode(),
                                 method="GET" if body is None else "POST", headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            raw = r.read()
            return r.status, (json.loads(raw) if raw else {})
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return e.code, json.loads(raw)
        except ValueError:
            return e.code, {}


def _basic(password, user="qa"):
    return {"Authorization": "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()}


# --------------------------------------------------------------------------------------------- login
@pytest.mark.tc("TC-DSH-011")
@pytest.mark.p1
@pytest.mark.security
def test_dashboard_without_a_password_setting_stays_open(dashboard):
    status, _ = _call(dashboard, "/api/status")
    assert status == 200, f"With no DASHBOARD_PASSWORD the dashboard must stay open on your own computer (got HTTP {status})"


@pytest.mark.tc("TC-DSH-012")
@pytest.mark.p1
@pytest.mark.security
def test_dashboard_asks_for_the_password_when_one_is_set(locked_dashboard):
    assert _call(locked_dashboard, "/api/status")[0] == 401, "A page without the password was served"
    assert _call(locked_dashboard, "/api/status", headers=_basic("wrong"))[0] == 401, "A wrong password was accepted"
    assert _call(locked_dashboard, "/api/manual-cases", {}, headers=_basic("wrong"))[0] == 401, "A POST with a wrong password was accepted"
    assert _call(locked_dashboard, "/api/status", headers=_basic("s3cret-for-tests"))[0] == 200, "The right password was refused"
    assert _call(locked_dashboard, "/api/info")[0] == 200, "/api/info must stay open for the host's health check"


# ------------------------------------------------------------------------------ manual test cases
@pytest.mark.tc("TC-DSH-013")
@pytest.mark.p1
@pytest.mark.functional
def test_manual_case_needs_a_title_steps_and_an_expected_result(dashboard):
    base = {"project": "pdlc", "title": "OTP is blocked after three wrong tries", "steps": ["Ask for an OTP", "Type a wrong code"],
            "expected": "The request is cancelled."}
    for field in ("title", "steps", "expected"):
        bad = {**base, field: "" if field != "steps" else []}
        status, data = _call(dashboard, "/api/manual-cases", bad)
        assert status == 400 and not data.get("ok"), f"A case without '{field}' was saved (HTTP {status})"
    assert _call(dashboard, "/api/manual-cases", {**base, "priority": "P9"})[0] == 400, "A bad priority was saved"


@pytest.mark.tc("TC-DSH-014")
@pytest.mark.p1
@pytest.mark.functional
def test_manual_case_full_cycle_create_mark_and_delete(dashboard):
    case = {"project": "pdlc", "title": "OTP is blocked after three wrong tries", "priority": "P1", "type": "security",
            "steps": ["Ask for an OTP", "Type a wrong code three times"], "expected": "The request is cancelled."}
    status, data = _call(dashboard, "/api/manual-cases", case)
    assert status == 200 and data["case"]["id"].startswith("TC-MAN-"), f"Case not created: {data}"
    cid = data["case"]["id"]
    assert [c["id"] for c in _call(dashboard, "/api/manual-cases?project=pdlc")[1]] == [cid], "The new case is not in the list"

    assert _call(dashboard, "/api/manual-cases/result", {"project": "pdlc", "id": cid, "status": "failed"})[0] == 400, \
        "A Failed result was saved without saying what went wrong"
    status, data = _call(dashboard, "/api/manual-cases/result", {"project": "pdlc", "id": cid, "status": "failed", "note": "Fourth try still worked"})
    assert status == 200 and data["case"]["results"][-1]["status"] == "failed", f"Result not saved: {data}"

    assert _call(dashboard, "/api/manual-cases/delete", {"project": "pdlc", "id": cid})[0] == 400, "Deleted without confirmation"
    assert _call(dashboard, "/api/manual-cases/delete", {"project": "pdlc", "id": cid, "confirmed": True})[1].get("ok"), "Confirmed delete failed"
    assert _call(dashboard, "/api/manual-cases?project=pdlc")[1] == [], "The case is still listed after deleting it"


# ------------------------------------------------------------------------------------ delete safety
@pytest.mark.tc("TC-DSH-015")
@pytest.mark.p1
@pytest.mark.security
@pytest.mark.parametrize("path", ["/api/projects/delete", "/api/test-projects/delete", "/api/prompt-cases/delete",
                                  "/api/report-delete", "/api/prompt-lab/delete", "/api/studio/e2e/delete",
                                  "/api/manual-cases/delete", "/api/docs/delete"])
def test_every_delete_needs_the_confirmed_flag(dashboard, path):
    status, data = _call(dashboard, path, {"id": "x", "project": "pdlc", "started": 1, "job": "abcdef"})
    assert status in (400, 404) and not data.get("ok"), f"{path} acted without 'confirmed' (HTTP {status}): {data}"


@pytest.mark.tc("TC-DSH-019")
@pytest.mark.p1
@pytest.mark.security
@pytest.mark.parametrize("name", ["../README.md", "README.md", "TEST_CASES_PDLC.md", "..\\\\README.md"],
                         ids=["path-trick", "readme", "not-a-studio-report", "windows-path-trick"])
def test_a_report_delete_only_removes_listed_studio_reports(dashboard, name):
    before = {p.name for p in (ROOT / "docs").iterdir()} | {p.name for p in ROOT.iterdir()}
    status, data = _call(dashboard, "/api/docs/delete", {"name": name, "confirmed": True})
    after = {p.name for p in (ROOT / "docs").iterdir()} | {p.name for p in ROOT.iterdir()}
    assert status == 404 and not data.get("ok"), f"{name!r} was not refused (HTTP {status}): {data}"
    assert before == after, f"A file disappeared: {before - after}"


# -------------------------------------------------------------------------- cost and skip reasons
def _item(markers=(), skip_reasons=()):
    """A tiny stand-in for a collected pytest item, enough for the plugin's classifier."""
    def fn():
        pass
    skips = [SimpleNamespace(kwargs={"reason": r}) for r in skip_reasons]
    return SimpleNamespace(
        function=fn,
        get_closest_marker=lambda name: SimpleNamespace() if name in markers else None,
        iter_markers=lambda name=None: skips if name == "skipif" else [])


@pytest.mark.tc("TC-DSH-016")
@pytest.mark.p1
@pytest.mark.functional
def test_tests_that_can_cost_money_are_told_apart_from_free_ones():
    from utils import studio_plugin as sp
    assert sp._cost(_item()) == "", "A plain test was marked as costing money"
    assert sp._cost(_item(markers=("ai_e2e",))) == "paid", "A paid AI test was not marked"
    assert sp._cost(_item(skip_reasons=("uses AI: set STUDIO_E2E_AI=1",))) == "paid"
    assert sp._cost(_item(skip_reasons=("starts a REAL run. Set STUDIO_E2E_FULL=1",))) == "paid"
    assert sp._costk(_item(skip_reasons=("starts a REAL run. Set STUDIO_E2E_FULL=1",))) == "full", "A real full run was not told apart"
    assert sp._cost(_item(skip_reasons=("writes data: set STUDIO_E2E_WRITE=1",))) == "write", "A write test was not marked"


@pytest.mark.tc("TC-DSH-017")
@pytest.mark.p2
@pytest.mark.functional
def test_the_reason_of_a_skipped_test_is_kept():
    from utils import studio_plugin as sp
    skipped = SimpleNamespace(longrepr=("tests/x.py", 12, "Skipped: needs STUDIO_E2E_AI=1"))
    assert sp._skip_reason(skipped) == "needs STUDIO_E2E_AI=1", "The 'Skipped: ' prefix was not removed"
    known = SimpleNamespace(wasxfail="KNOWN BUG: schema is public", longrepr=None)
    assert sp._skip_reason(known) == "KNOWN BUG: schema is public", "The known-issue reason was lost"


@pytest.mark.tc("TC-DSH-018")
@pytest.mark.p1
@pytest.mark.security
def test_the_cost_switches_of_a_run_are_always_set_and_default_to_off():
    sys.path.insert(0, str(ROOT / "studio"))
    import server
    off = server.cost_switches("studio-demo", {})
    assert off == {"STUDIO_E2E_AI": "0", "STUDIO_E2E_WRITE": "0", "STUDIO_E2E_FULL": "0"}, \
        f"With no switch on, every cost switch must be explicitly 0 so .env cannot turn one on: {off}"
    on = server.cost_switches("studio-demo", {"st_ai": True})
    assert on["STUDIO_E2E_AI"] == "1" and on["STUDIO_E2E_FULL"] == "0" and on["STUDIO_E2E_WRITE"] == "0"
    assert server.cost_switches("pdlc", {"st_ai": True}) == {}, "The Studio switches must not touch the PDLC project"


@pytest.mark.regression
def test_generated_tests_are_collected_for_a_project_folder_with_a_hyphen(tmp_path):
    """A project such as 'elv-tender-ai' is not a valid package name, so the generated tests must not need a relative import."""
    sys.path.insert(0, str(ROOT / "studio"))
    try:
        import autogen
    finally:
        sys.path.pop(0)
    site = tmp_path / "elv-tender-ai"
    site.mkdir()
    (site / "common.py").write_text("import pytest\nVALUE = 7\n", encoding="utf-8")
    (site / "test_one.py").write_text(autogen.IMPORT_COMMON + "\n\ndef test_uses_common():\n    assert VALUE == 7\n", encoding="utf-8")
    (site / "__init__.py").write_text("", encoding="utf-8")
    (tmp_path / "none.ini").write_text("[pytest]\n", encoding="utf-8")
    out = subprocess.run([sys.executable, "-m", "pytest", str(site), "-q", "-p", "no:cacheprovider", "-p", "no:logging",
                          "--rootdir", str(tmp_path), "-c", str(tmp_path / "none.ini")], cwd=tmp_path, capture_output=True, text=True, timeout=120)
    assert "1 passed" in out.stdout, out.stdout[-600:] + out.stderr[-300:]

