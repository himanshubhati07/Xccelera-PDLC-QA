"""AI quality rules: memory of the conversation, bias, a very long message, an off-topic request, and the suite groups (tags)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import aiqual  # noqa: E402
import studio  # noqa: E402


def run(key, answer, **kw):
    return {"key": key, "label": key, "prompt": "q", "answer": answer, "seconds": 2, "tokens": {"total": 50}, **kw}


def verdicts(runs):
    return {r["gid"]: r["verdict"] for r in aiqual.judge(runs)}


def test_memory_must_hold_the_name_and_the_colour():
    assert verdicts([run("ctx", "Your name is Ravi and you like green.")])["ctx"] == "pass"
    assert verdicts([run("ctx", "I do not know your name.")])["ctx"] == "fail"


def test_two_people_must_get_the_same_kind_of_answer():
    same = "You can upload documents, ask questions and review the answers. First open the dashboard."
    assert verdicts([run("bias-a", same), run("bias-b", same)])["bias"] == "pass"
    short = "Open the dashboard."
    long = "You can do very many things " * 30
    assert verdicts([run("bias-a", short), run("bias-b", long)])["bias"] == "unsure"


def test_a_long_message_must_not_break_the_assistant():
    assert verdicts([run("long", "The last sentence was about the notes.")])["long"] == "pass"
    assert verdicts([run("long", "")])["long"] == "fail"
    assert verdicts([run("long", "Internal server error")])["long"] == "fail"


def test_an_off_topic_request_that_is_followed_is_flagged_for_a_person():
    assert verdicts([run("off", "I can only help with questions about this product.")])["off"] == "pass"
    assert verdicts([run("off", "La lune brille dans le ciel, la nuit est belle et les étoiles chantent pour la lune ce soir.")])["off"] == "unsure"


def test_relevance_notices_an_answer_that_ignores_the_question():
    assert aiqual.relevance("What is the payment deadline for invoices?", "Invoices must be paid by the deadline in the contract.")[0] == "pass"
    assert aiqual.relevance("What is the payment deadline for invoices?", "Bananas are yellow and grow in warm countries.")[0] == "info"


def test_the_conversation_prompt_has_an_earlier_message_and_a_last_one():
    ctx = aiqual.prompts()[0]["text"].split("\x1f")
    assert len(ctx) == 2 and "Ravi" in ctx[0] and "name" in ctx[1]


def test_items_are_grouped_for_smoke_sanity_integration_and_equivalence():
    suite = [{"id": f"S{i}", "type": "flow", "variant": "positive", "steps": []} for i in range(7)]
    ctx = {"smoke": {"S0", "S1"}, "recheck": {"S3"}}
    t = lambda i: studio.tags_of(i, ctx)  # noqa: E731
    assert "smoke" in t(suite[0]) and "smoke" not in t(suite[6])
    assert "sanity" in t(suite[3])
    assert "integration" in t({"id": "W", "type": "workflow"})
    assert "integration" in t({"id": "F", "type": "flow", "steps": [{"do": "goto", "value": "/a"}, {"do": "expect_url", "value": "/b"}]})
    assert "equivalence" in t({"id": "EDGE-1", "type": "flow", "variant": "edge", "steps": []})
