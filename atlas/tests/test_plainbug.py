"""Bugs read in plain words: short title, “in simple words”, steps that name the real link or browser, technical words kept apart."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import plainbug  # noqa: E402

CODE_WORDS = ("expect_text", "console errors only in", "[JavaScript Error", "answers nothing", "HTTP 401: HTTP 401", "the detail")


def _clean(v):
    shown = " ".join([v["title"], v["simple"], v["actual"], " ".join(v["steps"])])
    return [w for w in CODE_WORDS if w in shown]


def test_a_dead_outside_link_names_the_site_and_the_page():
    b = {"key": "page:s_ext:the link to arxiv.org answers nothing", "title": "A link to another website does not answer. the link to arxiv.org answers nothing",
         "module": "Is the Agent Harness Dead? What Microsof", "steps": ["Open /blog/x", "Click the link named in the detail", "See that the other site does not answer"],
         "actual": "On /blog/x: the link to arxiv.org answers nothing", "evidence": {"first": {"page": "/blog/x", "detail": "the link to arxiv.org answers nothing"}, "pages": ["/blog/x"]}}
    v = plainbug.view(b, "https://site.test")
    assert v["title"] == "The link to arxiv.org on “Is the Agent Harness Dead? What Microsof…” does not open"
    assert "arxiv.org did not answer at all" in v["simple"] and v["steps"][0] == "Open https://site.test/blog/x" and "arxiv.org" in v["steps"][1]
    assert not _clean(v) and "answers nothing" in v["technical"] and v["raw_title"] == b["title"]


def test_a_firefox_only_error_is_explained_and_the_steps_fit_a_browser_bug():
    d = 'in firefox: console errors only in firefox: [JavaScript Error: "Content-Security-Policy: The page’s settings blocked a JavaScript eval (script-src)"]'
    b = {"key": "page:p_xbrowser", "title": "The page behaves differently in another browser. " + d, "module": "Home", "steps": ["Open / after signing in", "Inspect the page (developer tools > Accessibility, or a screen reader)", d],
         "actual": "On /: " + d, "evidence": {"first": {"page": "/", "detail": d}, "pages": ["/", "/blog"]}}
    v = plainbug.view(b, "https://site.test")
    assert v["title"] == "“Home” shows errors in Firefox"
    assert "security setting (Content-Security-Policy)" in v["simple"] and "2 pages" in v["simple"]
    assert v["steps"][0] == "Open https://site.test/ in Firefox" and not any("Accessibility" in x for x in v["steps"])
    assert not _clean(v) and "JavaScript Error" in v["technical"]


def test_a_failed_step_says_what_did_not_appear_and_whether_atlas_is_sure():
    b = {"key": "ui:Dashboard:expect_text:USD", "title": "Needs review: Dashboard shows total cash: step 4 failed (expect_text USD)", "steps": ["Open /"], "actual": "x", "confidence": "unverified"}
    v = plainbug.view(b)
    assert v["title"] == "Dashboard shows total cash: the text “USD” did not appear" and v["unsure"] and "not sure" in v["simple"] and not _clean(v)


def test_a_server_answer_is_said_in_words_and_a_long_title_is_cut_to_one_sentence():
    v = plainbug.view({"key": "api:open_4xx:GET /api/me", "title": "The server refused a signed-in user.", "actual": "HTTP 401: HTTP 401", "steps": []}, "https://s.test")
    assert v["actual"] == "The server asked for a sign-in (error 401)" and "GET https://s.test/api/me" == v["technical"]
    long = "The product's AI gave a wrong answer. The expected name is X, but the answer says Y, which is wrong and adds claims that nothing supports at all."
    v = plainbug.view({"key": "api:ai_wrong:G-1", "title": long, "actual": "", "steps": []})
    assert v["title"] == "The product's AI gave a wrong answer." and v["simple"] == long


def test_explain_knows_common_browser_messages():
    assert "did not load" not in plainbug.explain("nothing technical here") and plainbug.explain("hello") == ""
    assert "404 (page not found)" in plainbug.explain("Failed to load resource: the server responded with a status of 404 ()")
    assert "CORS" in plainbug.explain("blocked by CORS policy: No 'Access-Control-Allow-Origin'")
