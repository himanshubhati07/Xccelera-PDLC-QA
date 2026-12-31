"""Turn the technical wording of a test case (data addresses, status codes, JSON, field lists) into everyday English for the test sheet.
No AI: fixed rules, so a sheet of a thousand rows is made in a moment and says the same thing every time. The full technical text stays in "All details"."""
import re

ID_PART = re.compile(r"^(\d+|[0-9a-f]{8,}|[0-9a-f-]{20,}|\{[^}]*\}|:\w+)$", re.I)
CALL = re.compile(r"\b(GET|POST|PUT|PATCH|DELETE)\s+(/[^\s,;)“”\"']*)")
ACT = {"POST": "saving a new", "PUT": "changing", "PATCH": "changing", "DELETE": "deleting"}


def thing(path):
    """'/api/v1/skills/cp-conflict-detect?x=1' -> 'skills › cp conflict detect' (no 'api', version or record numbers)."""
    parts = [p for p in path.split("?")[0].strip("/").split("/") if p]
    words = [re.sub(r"[-_]+", " ", p) for p in parts if p.lower() not in ("api", "rest", "graphql") and not re.fullmatch(r"v\d+", p, re.I) and not ID_PART.match(p)]
    return " › ".join(words[-3:]) or "home"


def _call(m, ask=False):
    verb, what = m.group(1).upper(), thing(m.group(2))
    if verb == "GET":
        return f"ask the site for the “{what}” data" if ask else f"the “{what}” data"
    return f"send a request for {ACT[verb]} “{what}”" if ask else f"{ACT[verb]} “{what}”"


def _seconds(ms):
    s = int(ms) / 1000
    return f"{s:.2f}".rstrip("0").rstrip(".") + " seconds" if s < 10 else f"{s:.0f} seconds"


def _code(m):
    n = int(m.group(1))
    word = ("answered normally" if 200 <= n < 300 else "refused it" if n in (401, 403) else "said it was not found" if n == 404 else
            "said the input was wrong" if n in (400, 422) else "said too many requests" if n == 429 else "had a server error" if n >= 500 else "answered")
    return word + (f" in {_seconds(m.group(2))}" if m.group(2) else "") + (f" (code {n})" if not 200 <= n < 300 else "")


RULES = [
    (re.compile(r"^\s*401 or 403\s*$"), "The site refuses it (no access without signing in)"),
    (re.compile(r"\b(?:a )?clear 4xx error\b", re.I), "a clear error message"),
    (re.compile(r"\b4xx\b"), "error message"),
    (re.compile(r"\s*\(\{.*?\)(?=[.;]|\s*Give|$)"), ""),
    (re.compile(r"\s*\(a list whose rows have the fields [^)]*\)", re.I), " (a list)"),
    (re.compile(r"\s*\((401|403)/(401|403)\)"), ""),
    (re.compile(r"needs required query values nobody has seen", re.I), "needs values in the address that Atlas has not seen yet"),
    (re.compile(r"\bnot testable:\s*", re.I), ""),
    (re.compile(r"\s*\(a sample for (\d+) addresses that give the same reply: [^)]*\)", re.I), r" (one sample for \1 similar addresses)"),
    (re.compile(r"not testable: the browser never saw an example id for this call", re.I), "not checked: Atlas never saw an example record for this address"),
    (re.compile(r"\bStill has the fields it had before\b", re.I), "Still sends the same information as before"),
    (re.compile(r"\bfields unchanged\b", re.I), "the same information as before"),
    (re.compile(r"(seconds): clean\b"), r"\1: nothing secret shown"),
    (re.compile(r"\bSQL\b"), "database"),
    (re.compile(r"\bSend\s+(GET|POST|PUT|PATCH|DELETE)\s+(/\S*?)(?=[\s.,;]|$)"), lambda m: _call(m, ask=True).capitalize()),
    (CALL, _call),
    (re.compile(r"Look at the status codes? and how long the slowest calls took\.?", re.I), "Check that every request is answered and how long the slowest one took."),
    (re.compile(r"Look at the status code, the time and the reply\.?", re.I), "Check that it answers, how fast it answers and what it sends back."),
    (re.compile(r"Look at the status code and (whether )?the reply[^.]*\.?", re.I), "Check how it answers and what it sends back."),
    (re.compile(r"\bHTTP (\d{3})(?: in (\d+) ?ms)?"), _code),
    (re.compile(r"(\d+) ?ms\b"), lambda m: _seconds(m.group(1))),
    (re.compile(r";?\s*reply fields: [^;.\n]*", re.I), ""),
    (re.compile(r"\s*\(the fields [^)]*\)", re.I), ""),
    (re.compile(r"\s*\bwith the fields [\w, .]+?(?= and the| within|[.;\n]|$)", re.I), ""),
    (re.compile(r"\bthe fields [\w, ]+?(?=\.|;|$)", re.I), "the same information"),
    (re.compile(r"\banswers 200-299\b", re.I), "answers normally"),
    (re.compile(r"\b(is )?refused with 401 or 403\b", re.I), "is refused"),
    (re.compile(r"\bno crash \(5xx\)", re.I), "no server error"),
    (re.compile(r"\b(no )?5xx\b", re.I), lambda m: (m.group(1) or "") + "server error"),
    (re.compile(r"\banswers real JSON with a JSON content type\b", re.I), "sends data in the expected format"),
    (re.compile(r"\breal JSON with a JSON content type\b", re.I), "data in the expected format"),
    (re.compile(r"\bvalid JSON\b", re.I), "data in the right format"),
    (re.compile(r"\bJSON\b"), "data"),
    (re.compile(r"\bstack trace, database error, password or token\b", re.I), "technical error details, passwords or secret keys"),
    (re.compile(r"\bstack trace\b", re.I), "technical error details"),
    (re.compile(r"\ba script tag and a null character\b", re.I), "odd characters and a piece of hidden page code"),
    (re.compile(r"\ba script tag\b", re.I), "a piece of hidden page code"),
    (re.compile(r"\brepeats the script\b", re.I), "repeats that code back"),
    (re.compile(r"\s*\((h1|meta description)\)", re.I), ""),
    (re.compile(r"\bno h1 on the page\b", re.I), ""),
    (re.compile(r"\bstatus codes?\b", re.I), "answer"),
    (re.compile(r"\bendpoint\b", re.I), "data address"),
    (re.compile(r"[ \t]{2,}"), " "),
    (re.compile(r"\s+([.,;])"), r"\1"),
    (re.compile(r"([.;:])\1+"), r"\1"),
]


def plain(text):
    """The same sentence without code words. Empty stays empty."""
    t = str(text or "")
    for rx, to in RULES:
        t = rx.sub(to, t)
    t = re.sub(r"(\(code 40[13]\)): refused\s*$", r"\1", t.strip())           # "refused it (code 401): refused" says it once
    t = re.sub(r":\s*$|;\s*$", "", t)
    return t[:1].upper() + t[1:] if t else t
