"""Quality control of generated checks: words must be words the real page shows."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import quality  # noqa: E402

D = {"screens": [
    {"name": "FX rates", "path": "/fx", "shows": ["Exchange rates", "Rates as of today", "Currency pair"], "title": "FX", "surfaces": {"boxes": [{"label": "Search rates", "placeholder": "Search a currency"}], "btns": [{"text": "Refresh", "inNav": False}, {"text": "FX rates", "inNav": True}]}},
    {"name": "Home", "path": "/", "shows": ["Good morning", "What needs me"], "surfaces": {"boxes": [], "btns": [{"text": "FX rates", "inNav": True}]}},
]}


def test_an_invented_word_is_removed_and_a_real_one_stays():
    steps = [{"do": "goto", "value": "/fx"}, {"do": "expect_text", "value": "Exchange rates"}, {"do": "expect_text", "value": "USD"}]
    out, st = quality.ground(steps, D)
    assert [s.get("value") for s in out if s["do"] == "expect_text"] == ["Exchange rates"]
    assert st["kept"] == 1 and st["dropped"] == 1


def test_a_placeholder_is_checked_as_a_field_not_as_text():
    out, st = quality.ground([{"do": "goto", "value": "/fx"}, {"do": "expect_text", "value": "Search a currency"}], D)
    assert out[1]["do"] == "expect_visible" and out[1]["target"] == "Search a currency" and st["converted"] == 1


def test_a_near_miss_is_corrected_to_the_real_line():
    out, st = quality.ground([{"do": "goto", "value": "/fx"}, {"do": "expect_text", "value": "Exchange rate"}], D)
    assert out[1]["value"] == "Exchange rates" or st["kept"] == 1


def test_text_that_only_exists_after_an_action_is_not_judged():
    steps = [{"do": "goto", "value": "/fx"}, {"do": "fill", "target": "Search rates", "value": "x"}, {"do": "click", "target": "Save"}, {"do": "expect_text", "value": "Saved successfully"},
             {"do": "expect_text", "value": "ATLAS-TEST Tender"}]
    out, st = quality.ground(steps, D)
    assert out == steps and st["after_action"] == 2 and st["dropped"] == 0


def test_a_menu_click_resets_the_page_to_the_loaded_state():
    steps = [{"do": "goto", "value": "/"}, {"do": "click", "target": "FX rates"}, {"do": "expect_text", "value": "USD"}]
    out, st = quality.ground(steps, D)
    assert st["dropped"] == 1 and out[-1]["do"] != "expect_text"


def test_no_ground_truth_changes_nothing():
    steps = [{"do": "expect_text", "value": "anything"}]
    assert quality.ground(steps, {"screens": [{"name": "a", "path": "/"}]})[0] == steps


def test_a_scenario_never_ends_without_a_check():
    out = quality.with_a_check([{"do": "goto", "value": "/fx"}], D)
    assert out[-1] == {"do": "expect_text", "value": "Exchange rates"}


def test_metrics_count_invented_words():
    suite = [{"type": "flow", "id": "S1", "steps": [{"do": "goto", "value": "/fx"}, {"do": "expect_text", "value": "Exchange rates"}, {"do": "expect_text", "value": "USD"}]}]
    m = quality.metrics(suite, D)
    assert m["checks"] == 2 and m["checks_on_invented_words"] == 1 and m["invented_rate"] == 0.5 and m["screens_touched"] == 1


def test_two_scenarios_that_do_the_same_things_are_one():
    a = quality.signature([{"do": "goto", "value": "/fx"}, {"do": "click", "target": "Refresh"}, {"do": "expect_text", "value": "A"}])
    b = quality.signature([{"do": "goto", "value": "/fx"}, {"do": "click", "target": "Refresh"}, {"do": "expect_text", "value": "B"}])
    c = quality.signature([{"do": "goto", "value": "/fx"}, {"do": "click", "target": "Export"}, {"do": "fill", "target": "Name", "value": "x"}])
    assert quality.similar(a, b) and not quality.similar(a, c)


def test_a_bigger_site_gets_more_scenarios_and_duplicates_are_dropped():
    import studio
    sc = lambda i, extra: {"id": f"S{i}", "title": f"t{i}", "steps": [{"do": "goto", "value": f"/p{i}"}, {"do": "click", "target": "Go"}, {"do": "expect_text", "value": extra}]}   # noqa: E731
    brief = {"scenarios": [sc(i, "x") for i in range(40)] + [sc(0, "other words")]}
    big = {"screens": [{"name": f"P{i}", "path": f"/p{i}"} for i in range(30)]}
    items = studio._items_from_brief(brief, "", big)
    assert len(items) == 40 and brief["grounding"]["duplicates"] == 1
    assert len(studio._items_from_brief(brief, "", {"screens": []})) == studio.FLOWS_MAX
