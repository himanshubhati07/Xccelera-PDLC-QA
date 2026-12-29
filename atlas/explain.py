"""Step 6 - EXPLAIN. Every failure becomes one card with two layers:

  tester    one plain sentence (English) - what happened, no jargon
  developer status, endpoint, request, response, the tab/feature where it was seen, ranked possible causes, who should look
  class     environment | flaky | test bug | product bug | agent behaviour
  copy      a ready-to-paste bug report in English (never contains a token or password)

The causes are a catalogue keyed by symptom. Add a row to CAUSES when a new kind of error teaches us something.
"""
import re

from core import full_url, redact

# symptom -> (class, tester wording in English, (unused), causes (most likely first), owner)
CAUSES = {
    "open_5xx": ("product bug",
                 "The server crashed while answering this call.",
                 "",
                 ["Unhandled exception in the endpoint handler (look at the server log for this request time)",
                  "Database or downstream service error that is not caught and turned into a clean 4xx/503",
                  "Missing or corrupt data for the signed-in user/account"], "Backend developer"),
    "open_4xx": ("environment gap",
                 "The server refused a signed-in user.",
                 "",
                 ["The test account lacks the role or permission for this call",
                  "The session expired or the login call changed",
                  "The endpoint was moved or renamed (404) - the UI may use a newer address"], "QA first, then backend"),
    "open_0": ("environment gap",
               "Could not reach the server.",
               "",
               ["The site is down or restarting", "Network, VPN or firewall blocks this machine", "Wrong address in the connection"], "DevOps"),
    "auth_open": ("product bug",
                  "Anyone can read this data without signing in.",
                  "",
                  ["The route is missing the authentication check (middleware/dependency)",
                   "A public allow-list is too broad",
                   "A cache or proxy serves the answer before the login check"], "Backend developer - security, fix first"),
    "json_bad": ("product bug",
                 "The reply is not valid JSON.",
                 "",
                 ["The endpoint returns an HTML error page or plain text (often a proxy or framework error page)",
                  "Wrong Content-Type header on a JSON body", "Response truncated by a timeout"], "Backend developer"),
    "shape_missing": ("product bug",
                      "The reply lost a field the screen depends on.",
                      "",
                      ["A recent change renamed or removed the field (breaking API change)",
                       "The field is only returned for some data and this account has none",
                       "Serializer or schema change not announced to the frontend"], "Backend developer + frontend"),
    "slow": ("flaky",
             "The call answered, but too slowly.",
             "",
             ["Heavy query without an index or pagination", "Cold start of the service or database",
              "Shared test environment is busy - repeat the run before reporting"], "Backend developer (after a repeat)"),
    "leak": ("product bug",
             "The reply shows internal details that should stay hidden.",
             "",
             ["Debug mode is on in this environment", "Exception text or stack trace is returned to the client",
              "A model returns a secret or password field by default"], "Backend developer - security"),
    "bad_5xx": ("product bug",
                "A bad value crashes the server instead of a clear error.",
                "",
                ["Input is not validated (limit/page can be negative or zero)", "Value goes straight into a database query",
                 "Missing guard for out-of-range paging"], "Backend developer"),
    "bad_ok": ("product bug",
               "A bad value was accepted silently.",
               "",
               ["No validation on the paging parameter", "Value is clamped without telling the caller"], "Backend developer (low priority)"),
    "missing_5xx": ("product bug", "Asking for a record that does not exist crashes the server instead of answering “not found”.", "",
                    ["The code uses the record without checking that it was found", "A lookup error is not turned into a clean 404"], "Backend developer"),
    "missing_data": ("product bug", "Asking for a record that does not exist gives data back.", "",
                     ["The id in the address is ignored", "A default or another record is returned instead of a 404"], "Backend developer"),
    "junk_5xx": ("product bug", "Odd extra values in the address crash the server.", "",
                 ["Unknown query values are not ignored", "A null character reaches the database or a parser unchecked"], "Backend developer"),
    "junk_echo": ("product bug", "The page repeats a script from the address without making it harmless.", "",
                  ["Values from the address are written into the page without escaping"], "Backend developer - security"),
    "agent_5xx": ("agent behaviour", "A call made while the agent worked failed on the server.", "",
                  ["Tool/skill the step uses is missing or misconfigured", "Model provider error or timeout", "Step input was missing a required field"], "Agent/platform developer"),
    "agent_empty": ("agent behaviour", "The agent produced no API activity for this prompt.", "",
                    ["The prompt was not accepted (input box or send button not found)", "Request was rejected before any work started", "The page needs another click or login"], "QA first"),
    "agent_slow": ("flaky", "A step of the agent run took very long.", "",
                   ["Model latency", "Retry loop inside the step", "Waiting for a human gate"], "Agent/platform developer (after a repeat)"),
    "agent_no_answer": ("agent behaviour", "The agent was asked something but no answer appeared on the page.", "",
                        ["The reply is generated but the UI fails to render it (frontend bug)", "The model call failed silently and the error was swallowed",
                         "Streaming ended without a final message event"], "Agent/platform developer + frontend"),
    "agent_ui_error": ("agent behaviour", "The page shows an error message after the input was sent.", "",
                       ["The backend returned an error that the UI turned into text (look at the calls of this run)", "The input type or size is not supported",
                        "A required setting (model, key, connector) is missing for this account"], "Agent/platform developer"),
    "agent_timeout": ("flaky", "The run had not finished when Atlas stopped waiting.", "",
                      ["The agent is genuinely slow for this input", "It is waiting for a human approval or a missing input", "A step is stuck in a retry loop"], "Agent/platform developer (after a repeat with a longer wait)"),
    "agent_retry_loop": ("agent behaviour", "The same call was repeated many times in one run.", "",
                         ["A step keeps failing and is retried without a limit", "Polling interval is too aggressive", "A verifier rejects the output and sends it back again and again"], "Agent/platform developer"),
    "agent_input_rejected": ("environment gap", "The product refused the input that Atlas supplied.", "",
                             ["The auto-made sample file or text is not what the agent expects (supply a real file)", "A required field is missing or in the wrong format",
                              "The account has no permission or quota to start this agent"], "QA first (try a real input), then backend if the real input fails too"),
    "agent_token_heavy": ("agent behaviour", "One run used a very large number of tokens.", "",
                          ["The whole document or history is sent every step", "No context trimming or caching", "A loop calls the model repeatedly"], "Agent/platform developer (cost)"),
    "agent_stage_failed": ("agent behaviour", "A stage of the workflow ended in a failed state.", "",
                           ["The agent behind this stage crashed or hit a model error (see the calls of this stage)", "The input of this stage (a file) could not be read",
                            "A required setting, model or connector is missing"], "Agent/platform developer"),
    "agent_mismatch": ("product bug", "The page reports something different from what was given to it.", "",
                       ["The file reader dropped or double-counted rows (parser bug)", "The header or a total row is counted as an item (or the other way round)",
                        "The page shows a count from an older upload (stale data)"], "Backend developer (file parsing)"),
    "agent_bad_input_passed": ("product bug", "The workflow accepted a broken file at the first stage and passed it on to the next stage, without saying it could not be read.", "",
                               ["The first stage does not check that the file has usable content", "A reading error is swallowed and an empty result is passed on",
                                "The next stage does not check what it receives"], "Agent/platform developer (input checks)"),
    "unknown": ("product bug", "The check failed.", "", ["Compare the raw response below with what the screen expects"], "QA to triage"),
}


def symptom(r):
    """Map one failed result to a CAUSES key."""
    k, http = r.get("check"), r.get("http", 0)
    if k == "AUTH":
        return "auth_open"
    if k == "OPEN":
        return "open_0" if http == 0 else "open_5xx" if http >= 500 else "open_4xx"
    if k == "JSON":
        return "json_bad"
    if k == "SHAPE":
        return "shape_missing"
    if k == "FAST":
        return "slow"
    if k == "LEAK":
        return "leak"
    if k == "BAD":
        return "bad_5xx" if http >= 500 else "bad_ok"
    if k == "PAGE":
        return "bad_5xx" if http >= 500 or http == 0 else "slow"
    if k == "NOTFOUND":
        return "missing_5xx" if http >= 500 or http == 0 else "leak" if http >= 400 else "missing_data"
    if k == "BADQ":
        return "junk_5xx" if http >= 500 or http == 0 else "junk_echo"
    return r.get("symptom", "unknown")


def explain(r, atlas_entry=None, base=""):
    """Build the card for a failed result `r` (a test result or an agent-run finding)."""
    key = symptom(r)
    klass, en, hi, causes, owner = CAUSES[key]
    where = {"tab": r.get("tab", ""), "feature": r.get("feature", ""), "endpoint": r.get("endpoint", "")}
    dev = {"http": r.get("http"), "ms": r.get("ms"), "path": r.get("path"), "detail": r.get("detail"),
           "response": redact(r.get("snippet", ""), 600)}
    copy = "\n".join([
        f"[{r.get('priority', 'P2')}] {r.get('title') or r.get('endpoint') or 'Finding'}",
        f"Class: {klass}   Owner: {owner}",
        f"Where: tab '{where['tab']}' > feature '{where['feature']}' > {where['endpoint']}",
        f"What: {en}  ({r.get('detail', '')})",
        f"Request: GET {full_url(base, r.get('path'))}   Status: {dev['http']}   Time: {dev['ms']} ms",
        f"Response (trimmed): {dev['response'][:300]}",
        "Likely causes: " + "; ".join(causes[:3]),
        f"Steps: 1) {'do not sign in (private window)' if key == 'auth_open' else 'sign in as the test user'}  2) send the request above  3) compare with the expected result",
    ])
    out = {"key": key, "class": klass, "tester": en, "causes": causes, "owner": owner,
           "where": where, "developer": dev, "copy": copy}
    if key == "auth_open" and re.fullmatch(r"\s*(\{\s*\"\w+\"\s*:\s*)?(-?[\d.]+|true|false)\s*\}?\s*", r.get("snippet") or ""):          # one bare number: not meant for visitors, but nobody's data
        out["severity"], out["tester"] = "Medium", "Anyone can read this number without signing in."
    return out


# ---- plain words for the tester: what was done, what happened, what should have happened, what it means
HTTP_WORDS = {200: "OK, with data", 201: "created", 204: "OK, no data", 301: "moved", 302: "moved", 400: "bad request", 401: "refused: not signed in", 403: "refused: not allowed",
              404: "not found (the address does not exist)", 405: "method not allowed", 408: "timed out", 409: "conflict", 422: "input refused", 429: "too many requests",
              500: "server crashed", 502: "gateway error", 503: "service unavailable", 504: "gateway timeout"}

PLAIN = {   # key -> (what Atlas did, what should have happened, what it means for you)
    "open_4xx": ("Asked the server for this data while signed in as the test user.", "The server should hand over the data (an OK answer).",
                 "Often this is not a product fault: the test user may not be allowed to see this part, or the address has changed. Check the role of the test account first."),
    "open_5xx": ("Asked the server for this data while signed in.", "The server should answer normally.", "The server itself failed. This is a real problem for the developers."),
    "open_0": ("Tried to reach the server.", "The server should answer.", "Atlas could not connect (site down, network or wrong address). Nothing was tested."),
    "auth_open": ("Asked for this data WITHOUT signing in.", "The server should refuse, because the visitor is nobody.", "Anyone on the internet can read this data. This is a security problem: tell the developers first."),
    "json_bad": ("Asked for this data and read the answer.", "The answer should be clean data the screens can use.", "The answer is broken (for example an error page instead of data), so the screen may show nothing."),
    "shape_missing": ("Asked for this data and compared it with what the screen needs.", "The answer should still contain every field the screen uses.", "A field disappeared. The screen that needs it can break."),
    "slow": ("Asked for this data and timed the answer.", "It should answer in a few seconds.", "It works but is slow. Repeat the run before reporting: a busy test site can cause this."),
    "leak": ("Asked for this data and looked at the answer.", "The answer should never show secrets or internal error details.", "Internal details are visible to users. This is a security problem."),
    "bad_5xx": ("Sent a deliberately wrong value.", "The server should say politely that the value is wrong.", "The wrong value crashes the server instead. The developers should validate the input."),
    "missing_5xx": ("Asked for a record with an id that does not exist.", "The server should answer “not found” (404).", "The server crashes instead. A wrong or old link gives the user an error page, and the crash can hide other problems."),
    "missing_data": ("Asked for a record with an id that does not exist.", "The server should answer “not found” (404).", "It hands over data anyway, so a user can see the wrong record."),
    "junk_5xx": ("Added odd extra values to the address.", "The server should ignore them.", "They crash the server."),
    "junk_echo": ("Added a harmless script to the address.", "The page should never repeat it as it was typed.", "The page repeats it, so a crafted link could run a script in a user's browser. This is a security problem."),
    "bad_ok": ("Sent a deliberately wrong value.", "The server should say that the value is wrong.", "The wrong value was accepted without a word. Low priority."),
}


def plain_lines(card, base=""):
    """The card as a few labelled plain lines. `card` is what explain() returned."""
    did, should, means = PLAIN.get(card["key"], ("Ran this check.", "It should pass.", card["tester"]))
    dev, w = card.get("developer", {}), card.get("where", {})
    path = dev.get("path") or w.get("endpoint") or ""
    http = dev.get("http")
    got = f"The server answered {http}: {HTTP_WORDS.get(http, 'unexpected')}." if http else f"{card['tester']}"
    if card["key"] == "auth_open":
        got = f"The server answered {http or 200} (it gave the data) to a visitor who is not signed in."
    return [f"▸ {('GET ' + path) if path else card['tester']}" + (f"   (area: {w['tab']})" if w.get("tab") else ""),
            f"What I did: {did}", f"What happened: {got}", f"What should happen: {should}", f"What it means: {means}", f"Who looks at it: {card['owner']}"]
