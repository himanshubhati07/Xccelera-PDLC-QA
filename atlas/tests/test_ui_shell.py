"""The app shell: projects as cards, one workspace per project with its own collapsible menu, no global Chat tab."""
import sys
import types
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
HTML = (HERE.parent / "ui" / "index.html").read_text(encoding="utf-8")


def test_the_global_menu_has_only_projects_and_each_project_has_its_own_collapsible_menu():
    assert 'data-g="projects"' in HTML and 'data-t="chat"' not in HTML and 'id="psel"' not in HTML, "no global Chat tab and no project drop-down"
    assert 'id="psb"' in HTML and 'id="psbtoggle"' in HTML and "body.sbc #psb{width:64px}" in HTML and "transition:width .25s" in HTML
    for tab in ("overview", "cases", "bugs", "reports", "manual", "ai", "chat", "docs", "map", "settings"):
        assert f'["{tab}","' in HTML, tab
    assert "Playground" in HTML and "prefers-reduced-motion" in HTML


def test_every_page_section_belongs_to_one_tab():
    for sec in ("overview", "cases", "bugs", "reports", "docs", "map", "settings"):
        assert f'data-sec="{sec}"' in HTML and f"[data-tab={sec}] [data-sec~={sec}]" in HTML, sec


def test_a_project_card_carries_what_the_card_shows(tmp_path, monkeypatch):
    import studio
    conn = {"id": "c1", "name": "Shop", "url": "https://x.test"}
    monkeypatch.setattr(studio, "API", types.SimpleNamespace(cdir=lambda c: tmp_path, conn=lambda c: conn))
    card = studio.project_card(conn)
    for key in ("cases", "bugs_open", "score", "env", "apis", "docs", "items", "last_run"):
        assert key in card, key
    assert card["cases"] == 0 and card["bugs_open"] == 0 and card["last_run"] is None
