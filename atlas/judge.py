"""AI judge for one Run Record of the product's agent: advice on answer quality. COSTS MONEY (one model call) and only runs
when the caller sends confirm=true. It uses the provider and model chosen for “Judging the product's AI answers” in Model
configuration (it used to look only for ANTHROPIC_API_KEY, so it said “not available” while a key was saved there).
The verdict is advice; the rule checks in recorder.py stay the judge of record. Only the prompt, the answer tail and a
short list of calls are sent. Secrets are redacted first.
"""
import brain
from core import redact

RUBRIC = ("You are a strict QA reviewer. Given a user prompt and what the product answered, decide if the answer is complete, "
          "on topic and free of made-up facts. Reply with JSON only: {\"verdict\":\"pass|fail|unsure\",\"reason\":\"one or two plain sentences\","
          "\"quote\":\"short quote from the answer that supports the reason\"}.")


def available():
    return brain.available("judge")


def judge(rec, model=""):
    if not available():
        raise RuntimeError("No AI provider is ready for judging. Add a key in Model configuration.")
    calls = "\n".join(f"{c['t']}s {c['method']} {c['norm']} -> {c['status']}" for c in rec["calls"][:40])
    user = (f"PROMPT:\n{redact(rec.get('prompt') or '(no text prompt: a file or form was the input)', 1500)}\n"
            f"WHAT A GOOD ANSWER LOOKS LIKE:\n{rec.get('expect') or 'complete, on topic, no made-up facts'}\n\nCALLS:\n{calls}\n\nANSWER:\n{redact(rec['answer'], 1800)}")
    try:
        verdict = brain.ask_json(user, RUBRIC, timeout=120)
    except (brain.BrainError, ValueError) as e:
        raise RuntimeError(f"judge call failed: {e}")
    if not isinstance(verdict, dict) or verdict.get("verdict") not in ("pass", "fail", "unsure"):
        verdict = {"verdict": "unsure", "reason": str(verdict)[:200], "quote": ""}
    return verdict
