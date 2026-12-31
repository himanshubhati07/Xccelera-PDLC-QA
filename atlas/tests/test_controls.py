"""Buttons, links and menus: each control is pressed and what it should do is checked; a problem becomes a bug with a picture, and the test cases get one row per control."""
import sys
import types
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import caseinfo   # noqa: E402
import controls   # noqa: E402
import studio   # noqa: E402


def _st(url="http://x/a", text=1, n=100, pop=0, opened=0, me="", h1="A", invalid=False):
    return {"url": url, "text": text, "n": n, "pop": pop, "open": opened, "me": me, "h1": h1, "invalid": invalid}


def _seen(before=None, after=None, **k):
    return {"errors": [], "bad": [], "reads": 0, "popup": "", "picker": False, "asked": "", "nav": None, "wrote": [], "before": before or _st(), "after": after or before or _st(), **k}


def _c(name="Refresh", href="", role="", popup="", submit=False, area="main", selected=False):
    return {"i": 0, "name": name, "tag": "button", "role": role, "href": href, "blank": False, "download": False, "area": area, "popup": popup, "off": False, "submit": submit, "here": False, "selected": selected}


def test_what_each_control_should_do_is_known_from_its_kind():
    assert controls.kind_of(_c("Back")) == "back" and controls.kind_of(_c("Forward")) == "forward" and controls.kind_of(_c("Up", href="http://x/")) == "up"
    assert controls.kind_of(_c("Orders", href="http://x/orders")) == "link" and controls.kind_of(_c("General", role="tab")) == "tab"
    assert controls.kind_of(_c("Project: A", popup="menu")) == "menu" and controls.kind_of(_c("Save", submit=True)) == "form" and controls.kind_of(_c("Next")) == "button"
    assert controls.why_not(_c("Delete project"), "http://x") and controls.why_not(_c("Sign out"), "http://x") and controls.why_not(_c("Docs", href="https://other.com/a"), "http://x")
    assert controls.why_not(_c("Me", href="http://x/logout"), "http://x") and not controls.why_not(_c("Refresh"), "http://x")
    assert controls.ctl_id("/a", "Save", "") == controls.ctl_id("/a", "Save", "") != controls.ctl_id("/b", "Save", "")


def test_a_control_that_does_nothing_or_breaks_is_a_finding_and_one_that_acts_is_not():
    j = lambda kind, c, seen, **k: controls.judge(kind, c, seen, "/a", **k)[::2]          # noqa: E731  (status, code)
    assert j("button", _c(), _seen()) == ("failed", "k_dead")
    assert j("button", _c(), _seen(errors=["TypeError: x is null"])) == ("failed", "k_broken")
    assert j("button", _c(), _seen(after=_st(text=2))) == ("passed", None)
    assert j("button", _c(), _seen(reads=1)) == ("passed", None), "a refresh that loads the same data again did something"
    assert j("button", _c(), _seen(after=_st(pop=1))) == ("passed", None)
    assert j("button", _c(), _seen(wrote=["POST http://x/api/save"], errors=["TypeError: Failed to fetch"])) == ("skipped", None), "a save Atlas stopped is no error of the site"
    assert j("form", _c(submit=True), _seen(before=_st(invalid=True))) == ("passed", None), "a form that asks for its fields first works"
    assert j("tab", _c(role="tab", selected=True), _seen()) == ("passed", None) and j("tab", _c(role="tab"), _seen()) == ("failed", "k_tab")


def test_links_and_history_must_go_where_they_should():
    link = _c("Orders", href="http://x/orders")
    j = lambda kind, c, seen, want=None: controls.judge(kind, c, seen, "/a", want)[::2]    # noqa: E731
    assert j("link", link, _seen(after=_st(url="http://x/orders"))) == ("passed", None)
    assert j("link", link, _seen(after=_st(url="http://x/team"))) == ("failed", "k_wrongpage")
    assert j("link", link, _seen(after=_st(url="http://x/orders"), nav=404)) == ("failed", "k_wrongpage")
    assert j("link", link, _seen()) == ("failed", "k_dead")
    assert j("back", _c("Back"), _seen(after=_st(url="http://x/b")), "/b") == ("passed", None)
    assert j("back", _c("Back"), _seen(), "/b") == ("failed", "k_back")
    assert j("up", _c("Up"), _seen(after=_st(url="http://x/")), ["/", "/home"]) == ("passed", None)
    assert j("forward", _c("Forward"), _seen(after=_st(url="http://x/c")), "/b") == ("failed", "k_forward")
    assert controls._parent("/orders/7") == "/orders" and controls._parent("/orders") is None


def test_a_problem_becomes_a_bug_with_its_picture(tmp_path):
    cid = tmp_path.name
    studio.API = types.SimpleNamespace(cdir=lambda c: tmp_path, conn=lambda c: {"id": c, "name": "P", "url": "https://x.test"})
    item = {"id": "UI-controls", "type": "controls", "title": "Buttons and links", "area": "Whole site"}
    pic = b"\xff\xd8\xff\xe0 a test picture"
    card = controls._card_for("k_dead", "/dashboard", "Refresh numbers", "nothing happened when it was pressed", pic)
    other = controls._card_for("k_dead", "/dashboard", "Export later", "nothing happened when it was pressed", pic)
    (b, new), (b2, new2) = studio.record_api_bugs(cid, item, [card, other], "r1", "https://x.test")
    assert new and new2 and b["id"] != b2["id"], "two dead buttons on one page are two bugs"
    assert b["screenshot"] == f"{b['id']}.jpg" and (studio._evidence_dir(cid) / b["screenshot"]).read_bytes() == pic
    assert "Refresh numbers" in b["title"] and b["steps"][1] == "Press “Refresh numbers”" and b["severity"] == "Medium"


def test_the_test_cases_get_one_row_per_control_with_its_own_result(tmp_path):
    cid = tmp_path.name
    saved = {"id": cid, "name": "Shop", "url": "https://shop.example.com", "email": "a@b.c", "cred_prefix": ""}
    studio.API = types.SimpleNamespace(cdir=lambda c: tmp_path, conn=lambda c: dict(saved), creds=lambda c: ("a@b.c", "pw"))
    studio.ST.pop(cid, None)
    item = {"id": "UI-controls", "type": "controls", "title": "Buttons, links and menus: each one is pressed", "area": "Whole site"}
    studio.state(cid)["suite"] = [item]
    rows = studio.structured(cid)
    assert len(rows) == len(caseinfo.SUBCHECKS["controls"]), "before the first run: one row per kind of check"
    ok, dead = controls.ctl_id("/a", "Orders", "http://x/orders"), controls.ctl_id("/a", "Refresh", "")
    studio.save_json(tmp_path / "controls.json", [{"id": ok, "page": "/a", "name": "Orders", "kind": "link", "expected": controls.EXPECT["link"]},
                                                  {"id": dead, "page": "/a", "name": "Refresh", "kind": "button", "expected": controls.EXPECT["button"]}])
    studio._save_run(cid, {"id": "r1", "no": 1, "kind": "full", "name": "Run 1", "state": "done", "started": 1000, "ended": 1100, "scope": "all",
                           "results": [{"item": "UI-controls", "title": item["title"], "status": "passed", "summary": "2 controls",
                                        "case_status": {ok: {"status": "passed", "said": "it opened /orders"}, dead: {"status": "failed", "said": "nothing happened", "endpoint": "/a › Refresh"}}}]})
    studio.store.save_bugs(tmp_path, [{"id": "BUG-001", "item": "UI-controls", "affected": ["UI-controls"], "status": "new", "key": "api:k_dead:/a › Refresh", "runs": ["r1"], "title": "Refresh does nothing"}])
    table = {r[0]: r for r in studio.case_table(cid)}
    assert set(table) == {ok, dead}
    assert table[ok][11] == "Passed" and table[ok][10] == "it opened /orders" and table[ok][4] == "Functional"
    assert table[dead][11] == "Failed" and table[dead][14] == "BUG-001" and "Link “Orders” on /a" in table[ok][2]


def test_the_check_is_part_of_every_suite():
    import suitebuild
    assert "controls" in suitebuild.BUILTIN_ORDER and "controls" in studio.EXEC
    it = suitebuild.builtin_item("x", {"screens": [{"path": "/a"}]}, "controls")
    assert it["id"] == "UI-controls" and it["type"] == "controls"
