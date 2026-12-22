import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import flowrun  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

PAGE = """<body><form onsubmit="event.preventDefault();setTimeout(()=>{document.getElementById('m').textContent='Wrong email or password'},1200)">
<input name=email><button>Sign in</button></form><div id=m class="msg-error"></div></body>"""


def test_a_late_error_message_in_other_words_counts_as_the_refusal_the_test_wanted():
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page()
        pg.set_content(PAGE)
        pg.click("button")
        status, detail = flowrun.do_step(pg, "http://x", {"do": "expect_text", "value": "failed"}, wait_ms=3000)
        assert status == "passed" and "Wrong email or password" in detail
        pg.set_content("<body><p>Welcome back</p></body>")
        status, _ = flowrun.do_step(pg, "http://x", {"do": "expect_text", "value": "failed"}, wait_ms=1000)
        assert status == "failed"                                                  # no error message at all is still a failure
        status, _ = flowrun.do_step(pg, "http://x", {"do": "expect_text", "value": "Dashboard"}, wait_ms=1000)
        assert status == "failed"                                                  # an ordinary text is never replaced by an error message
        b.close()


def test_a_check_with_no_text_is_skipped_not_run():
    import flowrun
    for do in ("expect_text", "expect_no_text", "expect_url"):
        for empty in (None, "", "undefined"):
            assert flowrun.do_step(None, "http://x", {"do": do, "value": empty})[0] == "skipped"
