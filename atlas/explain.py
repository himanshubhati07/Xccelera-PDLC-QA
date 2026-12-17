"""Step 6 - EXPLAIN. Every failure becomes one card with two layers:

  tester    one plain sentence (English + Hinglish) - what happened, no jargon
  developer status, endpoint, request, response, the tab/feature where it was seen, ranked possible causes, who should look
  class     environment | flaky | test bug | product bug | agent behaviour
  copy      a ready-to-paste bug report in English (never contains a token or password)

The causes are a catalogue keyed by symptom. Add a row to CAUSES when a new kind of error teaches us something.
"""
from core import redact

# symptom -> (class, tester_en, tester_hi, causes (most likely first), owner)
CAUSES = {
    "open_5xx": ("product bug",
                 "The server crashed while answering this call.",
                 "Server ne is call ka jawab dete waqt crash kiya.",
                 ["Unhandled exception in the endpoint handler (look at the server log for this request time)",
                  "Database or downstream service error that is not caught and turned into a clean 4xx/503",
                  "Missing or corrupt data for the signed-in user/account"], "Backend developer"),
    "open_4xx": ("environment gap",
                 "The server refused a signed-in user.",
                 "Server ne signed-in user ko bhi mana kar diya.",
                 ["The test account lacks the role or permission for this call",
                  "The session expired or the login call changed",
                  "The endpoint was moved or renamed (404) - the UI may use a newer address"], "QA first, then backend"),
    "open_0": ("environment gap",
               "Could not reach the server.",
               "Server tak pahunch nahi paye.",
               ["The site is down or restarting", "Network, VPN or firewall blocks this machine", "Wrong address in the connection"], "DevOps"),
    "auth_open": ("product bug",
                  "Anyone can read this data without signing in.",
                  "Bina login ke bhi koi bhi ye data padh sakta hai.",
                  ["The route is missing the authentication check (middleware/dependency)",
                   "A public allow-list is too broad",
                   "A cache or proxy serves the answer before the login check"], "Backend developer - security, fix first"),
    "json_bad": ("product bug",
                 "The reply is not valid JSON.",
                 "Reply valid JSON nahi hai.",
                 ["The endpoint returns an HTML error page or plain text (often a proxy or framework error page)",
                  "Wrong Content-Type header on a JSON body", "Response truncated by a timeout"], "Backend developer"),
    "shape_missing": ("product bug",
                      "The reply lost a field the screen depends on.",
                      "Reply se ek field gayab hai jo screen ko chahiye.",
                      ["A recent change renamed or removed the field (breaking API change)",
                       "The field is only returned for some data and this account has none",
                       "Serializer or schema change not announced to the frontend"], "Backend developer + frontend"),
    "slow": ("flaky",
             "The call answered, but too slowly.",
             "Call chala par bahut der se.",
             ["Heavy query without an index or pagination", "Cold start of the service or database",
              "Shared test environment is busy - repeat the run before reporting"], "Backend developer (after a repeat)"),
    "leak": ("product bug",
             "The reply shows internal details that should stay hidden.",
             "Reply mein andar ki details dikh rahi hain jo chhupi honi chahiye.",
             ["Debug mode is on in this environment", "Exception text or stack trace is returned to the client",
              "A model returns a secret or password field by default"], "Backend developer - security"),
    "bad_5xx": ("product bug",
                "A bad value crashes the server instead of a clear error.",
                "Galat value par server crash hota hai, saaf error nahi deta.",
                ["Input is not validated (limit/page can be negative or zero)", "Value goes straight into a database query",
                 "Missing guard for out-of-range paging"], "Backend developer"),
    "bad_ok": ("product bug",
               "A bad value was accepted silently.",
               "Galat value chupchaap accept ho gayi.",
               ["No validation on the paging parameter", "Value is clamped without telling the caller"], "Backend developer (low priority)"),
    "agent_5xx": ("agent behaviour", "A call made while the agent worked failed on the server.", "Agent ke kaam ke dauran ek call server par fail hui.",
                  ["Tool/skill the step uses is missing or misconfigured", "Model provider error or timeout", "Step input was missing a required field"], "Agent/platform developer"),
    "agent_empty": ("agent behaviour", "The agent produced no API activity for this prompt.", "Is prompt par agent ne koi API activity hi nahi ki.",
                    ["The prompt was not accepted (input box or send button not found)", "Request was rejected before any work started", "The page needs another click or login"], "QA first"),
    "agent_slow": ("flaky", "A step of the agent run took very long.", "Agent run ka ek step bahut der laga.",
                   ["Model latency", "Retry loop inside the step", "Waiting for a human gate"], "Agent/platform developer (after a repeat)"),
    "agent_no_answer": ("agent behaviour", "The agent was asked something but no answer appeared on the page.", "Agent se kuch pucha par page par koi jawab nahi aaya.",
                        ["The reply is generated but the UI fails to render it (frontend bug)", "The model call failed silently and the error was swallowed",
                         "Streaming ended without a final message event"], "Agent/platform developer + frontend"),
    "agent_ui_error": ("agent behaviour", "The page shows an error message after the input was sent.", "Input bhejne ke baad page par error message dikha.",
                       ["The backend returned an error that the UI turned into text (look at the calls of this run)", "The input type or size is not supported",
                        "A required setting (model, key, connector) is missing for this account"], "Agent/platform developer"),
    "agent_timeout": ("flaky", "The run had not finished when Atlas stopped waiting.", "Atlas ke rukne tak run khatam nahi hua tha.",
                      ["The agent is genuinely slow for this input", "It is waiting for a human approval or a missing input", "A step is stuck in a retry loop"], "Agent/platform developer (after a repeat with a longer wait)"),
    "agent_retry_loop": ("agent behaviour", "The same call was repeated many times in one run.", "Ek hi call ek run mein kai baar dohrayi gayi.",
                         ["A step keeps failing and is retried without a limit", "Polling interval is too aggressive", "A verifier rejects the output and sends it back again and again"], "Agent/platform developer"),
    "agent_input_rejected": ("environment gap", "The product refused the input that Atlas supplied.", "Product ne Atlas ka diya hua input mana kar diya.",
                             ["The auto-made sample file or text is not what the agent expects (supply a real file)", "A required field is missing or in the wrong format",
                              "The account has no permission or quota to start this agent"], "QA first (try a real input), then backend if the real input fails too"),
    "agent_token_heavy": ("agent behaviour", "One run used a very large number of tokens.", "Ek run mein bahut zyada tokens lage.",
                          ["The whole document or history is sent every step", "No context trimming or caching", "A loop calls the model repeatedly"], "Agent/platform developer (cost)"),
    "agent_stage_failed": ("agent behaviour", "A stage of the workflow ended in a failed state.", "Workflow ka ek stage fail state mein khatam hua.",
                           ["The agent behind this stage crashed or hit a model error (see the calls of this stage)", "The input of this stage (a file) could not be read",
                            "A required setting, model or connector is missing"], "Agent/platform developer"),
    "agent_mismatch": ("product bug", "The page reports something different from what was given to it.", "Page ne jo bataya wo diye gaye input se mel nahi khata.",
                       ["The file reader dropped or double-counted rows (parser bug)", "The header or a total row is counted as an item (or the other way round)",
                        "The page shows a count from an older upload (stale data)"], "Backend developer (file parsing)"),
    "unknown": ("product bug", "The check failed.", "Check fail hua.", ["Compare the raw response below with what the screen expects"], "QA to triage"),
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
        f"Request: GET {base}{r.get('path') or ''}   Status: {dev['http']}   Time: {dev['ms']} ms",
        f"Response (trimmed): {dev['response'][:300]}",
        "Likely causes: " + "; ".join(causes[:3]),
        "Steps: 1) sign in as the test admin  2) send the request above  3) compare with the expected result",
    ])
    return {"key": key, "class": klass, "tester": en, "tester_hi": hi, "causes": causes, "owner": owner,
            "where": where, "developer": dev, "copy": copy}
