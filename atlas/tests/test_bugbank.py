"""The bug bank: Atlas must find every planted bug and raise no false alarm on the parts that are made right."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import authcheck, bugbank, bugbank_site as site, compliance, revokecheck, seccheck, sitecheck, testgen   # noqa: E402,E401
import controls, pagecheck   # noqa: E402,E401

CODES = {"controls": set(controls.CAUSES), "api": set(testgen.CHECKS), "site": set(sitecheck.CAUSES), "page": set(pagecheck.CAUSES), "security": set(seccheck.CAUSES),
         "login": set(authcheck.CAUSES), "revoke": set(revokecheck.CAUSES), "privacy": set(compliance.CAUSES)}


def test_every_planted_bug_names_a_symptom_a_check_really_has():
    ids = [p[0] for p in site.PLANTED]
    assert len(ids) == len(set(ids)) >= 25
    for pid, check, code, _where, what, also in site.PLANTED:
        assert code in CODES[check], (pid, code)
        assert all(a in set().union(*CODES.values()) for a in also), pid
        assert what and what == what.strip()
    assert set(bugbank.KNOWN_GAPS) <= set(ids)


def test_the_score_counts_found_missed_and_false_alarms():
    planted = [("X1", "api", "AUTH", "/api/a", "a", ()), ("X2", "site", "s_img", "/team", "b", ("p_console",)), ("X3", "site", "s_csp", None, "c", ())]
    f = [{"code": "AUTH", "path": "/api/a?x=1"}, {"code": "p_console", "path": "/team"}, {"code": "AUTH", "path": "/api/b"}, {"code": "s_h1", "path": "/team"}]
    s = bugbank.score(f, planted)
    assert s["found"] == ["X1", "X2"] and [m["id"] for m in s["missed"]] == ["X3"] and s["found_share"] == 67
    assert [x["path"] for x in s["false_alarms"]] == ["/api/b", "/team"]


def test_a_paging_check_replaces_the_value_the_address_already_has():
    assert testgen.with_query("/api/items", "limit", "-1") == "/api/items?limit=-1"
    assert testgen.with_query("/api/items?limit=10", "limit", "-1") == "/api/items?limit=-1"
    assert testgen.with_query("/api/items?q=a&limit=10", "page", "-1") == "/api/items?q=a&limit=10&page=-1"


@pytest.fixture(scope="module")
def measured():
    return bugbank.run()


def test_atlas_finds_every_planted_bug(measured):
    missed = {m["id"] for m in measured["missed"]}
    assert missed <= set(bugbank.KNOWN_GAPS), bugbank.card_text(measured)
    assert measured["facts"]["signed_in"] and measured["facts"]["api_cases"] > 50


def test_atlas_raises_no_false_alarm_on_what_is_made_right(measured):
    assert not measured["false_alarms"], bugbank.card_text(measured)
