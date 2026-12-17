"""Studio pieces that need no AI and no real site: reading documents, parsing the AI's JSON, running read-only steps."""
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
import brain, docs, fake_site, flowrun   # noqa: E402,E401


def test_documents_are_read_and_shared_fairly(tmp_path):
    (tmp_path / "a.md").write_text("# Guide\nThe Team page lists members.", encoding="utf-8")
    with zipfile.ZipFile(tmp_path / "b.docx", "w") as z:
        z.writestr("word/document.xml", "<w:p><w:t>Billing rules</w:t></w:p><w:p><w:t>Second line</w:t></w:p>")
    a, b = docs.read_doc(tmp_path / "a.md"), docs.read_doc(tmp_path / "b.docx")
    assert "Team page" in a and "Billing rules\nSecond line" in b
    packed = docs.pack([{"name": "a.md", "text": a}, {"name": "b.docx", "text": "x" * 100000}], cap=20000)
    assert "DOCUMENT: a.md" in packed and "Team page" in packed and len(packed) < 21000


def test_ai_json_is_found_inside_prose_and_fences():
    assert brain._json_in('Sure!\n```json\n{"a": [1, 2]}\n```') == {"a": [1, 2]}
    assert brain._json_in('Here: {"ok": true} done') == {"ok": True}


def test_fake_brain_is_used_when_set(monkeypatch):
    monkeypatch.setattr(brain, "IMPL", lambda p, s: '{"x": 1}')
    assert brain.ask_json("anything") == {"x": 1} and brain.available()


def test_flow_steps_are_read_only_and_report_what_the_page_offered():
    from playwright.sync_api import sync_playwright
    from discover import ui_login
    srv, base = fake_site.start()
    try:
        with sync_playwright() as pw:
            br = pw.chromium.launch()
            page = br.new_page()
            assert ui_login(page, base, fake_site.USER, fake_site.PASSWORD)
            steps = [{"do": "goto", "value": "/team"}, {"do": "expect_text", "value": "Team"}, {"do": "click", "value": "Items"}, {"do": "expect_url", "value": "/items"},
                     {"do": "click", "target": "Delete account"}, {"do": "click", "target": "No such button"}, {"do": "expect_text", "value": "never reached"}]
            r = flowrun.run_flow(page, base, steps)
            br.close()
    finally:
        srv.shutdown()
    st = [x["status"] for x in r["steps"]]
    assert st[:4] == ["passed"] * 4, r["steps"]
    assert st[4] == "skipped" and "read-only" in r["steps"][4]["detail"], "a click that could change data must not be pressed"
    assert st[5] == "failed" and r["steps"][5]["hint"]["buttons"], "a failed step must say what the page offered"
    assert len(st) == 6 and not r["ok"], "the run stops at the first failed step"
