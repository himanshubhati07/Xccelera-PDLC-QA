"""Optional AI judge: advice on answer quality for one Run Record. COSTS MONEY (one small model call) and only runs when
the caller sends confirm=true AND ANTHROPIC_API_KEY is set. The verdict is advice; the rule checks in recorder.py stay the judge of record.
Only the prompt, the answer tail and a short list of calls are sent. Secrets are redacted first.
"""
import json
import os
import urllib.error
import urllib.request

from core import read_env_file, redact

RUBRIC = ("You are a strict QA reviewer. Given a user prompt and what the product answered, decide if the answer is complete, "
          "on topic and free of made-up facts. Reply with JSON only: {\"verdict\":\"pass|fail|unsure\",\"reason\":\"one or two plain sentences\","
          "\"quote\":\"short quote from the answer that supports the reason\"}.")


def available():
    return bool({**read_env_file(), **os.environ}.get("ANTHROPIC_API_KEY"))


def judge(rec, model="claude-haiku-5-5"):
    key = {**read_env_file(), **os.environ}.get("ANTHROPIC_API_KEY")
    if not key:
        raise RuntimeError("ANTHROPIC_API_KEY is not set")
    calls = "\n".join(f"{c['t']}s {c['method']} {c['norm']} -> {c['status']}" for c in rec["calls"][:40])
    user = (f"PROMPT:\n{redact(rec.get('prompt') or '(no text prompt: a file or form was the input)', 1500)}\n"
            f"WHAT A GOOD ANSWER LOOKS LIKE:\n{rec.get('expect') or 'complete, on topic, no made-up facts'}\n\nCALLS:\n{calls}\n\nANSWER:\n{redact(rec['answer'], 1800)}")
    body = json.dumps({"model": model, "max_tokens": 300, "system": RUBRIC, "messages": [{"role": "user", "content": user}]}).encode()
    req = urllib.request.Request("https://api.anthropic.com/v1/messages", data=body, method="POST",
                                 headers={"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            out = json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"judge call failed: HTTP {e.code}")
    text = "".join(b.get("text", "") for b in out.get("content", []))
    try:
        verdict = json.loads(text[text.index("{"):text.rindex("}") + 1])
    except ValueError:
        verdict = {"verdict": "unsure", "reason": text[:200], "quote": ""}
    return {**verdict, "model": model, "usage": out.get("usage", {})}
