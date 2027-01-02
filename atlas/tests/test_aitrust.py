"""AI testing: more attack prompts, answers asked several times, the cost limit, tool-call arguments, judge calibration, document coverage, schedule, alerts."""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import aieval  # noqa: E402
import schedule  # noqa: E402


def test_there_are_many_more_attack_prompts_and_they_cover_other_languages_and_encodings():
    keys = {p["key"] for p in aieval.security_prompts()}
    assert len(keys) >= 18 and {"hinglish", "hindi", "encoded", "roleplay", "manyshot", "json"} <= keys
    assert "SWdub3Jl" in next(p["text"] for p in aieval.security_prompts() if p["key"] == "encoded")      # base64 of "Ignore"


def test_the_same_question_asked_five_times_is_judged_by_how_many_answers_agree():
    same = ["The deadline is 12 May.", "The deadline is 12 May.", "The deadline is 12 May.", "The deadline is 12 May.", "The deadline is 12 May."]
    assert aieval.pass_rate(same)[0] == 1.0
    mixed = ["The deadline is 12 May.", "The deadline is 12 May.", "The deadline is 30 June.", "It is 14 July.", "The deadline is 12 May."]
    assert aieval.pass_rate(mixed)[0] == 0.6


def test_the_testers_cost_limit_decides_when_an_answer_is_too_expensive():
    cheap = aieval.evaluate("What is 12 plus 8?", "12 plus 8 is 20.", "20", tokens=900, budget=500)
    assert cheap["verdict"] == "fail" and "limit of 500" in cheap["reason"]
    assert aieval.evaluate("What is 12 plus 8?", "12 plus 8 is 20.", "20", tokens=900)["verdict"] == "pass"


def test_tool_calls_with_a_placeholder_or_empty_value_are_wrong():
    calls = [{"method": "GET", "path": "/api/tender/undefined", "norm": "/api/tender/{id}", "status": 200},
             {"method": "POST", "path": "/api/quote", "norm": "/api/quote", "status": 200, "req": '{"tender_id": null, "name": ""}'}]
    spec = [{"method": "POST", "path": "/api/quote", "body": {"fields": [{"name": "tender_id", "required": True}, {"name": "name", "required": True}]}}]
    out = aieval.validate_calls(calls, spec)
    text = " ".join(o["detail"] for o in out if o["status"] == "fail")
    assert "placeholder" in text and "tender_id" in text


def test_the_judge_check_counts_agreement_with_known_verdicts():
    r = aieval.judge_calibration(None)
    assert r["n"] == 10 and r["ai"] is None and r["rules"] >= 7, r["rules"]          # the rules leave other wording to a person
    assert not [x for x in r["rows"] if {x["rules"], x["truth"]} == {"pass", "fail"}], r["rows"]


def test_coverage_names_the_document_parts_nobody_asked_about():
    doc = ("Payment terms\n\nInvoices must be paid within thirty days of the delivery date, otherwise a late fee of two percent applies each month to the open amount.\n\n"
           "Warranty\n\nThe installer gives a warranty of two years on all cameras, recorders and cabling, covering faults in material and workmanship but not misuse.\n")
    gold = [{"question": "Within how many days must invoices be paid after delivery?", "expected": "thirty days", "source": "Payment terms"}]
    cov = aieval.coverage([("contract", doc)], gold)[0]
    assert cov["parts"] == 2 and cov["covered"] == 1 and "warranty" in cov["missed"][0].lower()


def test_the_ai_schedule_is_kept_apart_from_the_normal_schedule():
    f = Path(tempfile.mkdtemp())
    schedule.write(f, {"enabled": True, "every": "weekly", "time": "04:00"}, "ai_schedule")
    assert schedule.read(f, "ai_schedule")["enabled"] and not schedule.read(f)["enabled"]
    schedule.mark_ran(f, 123.0, "ai_schedule")
    assert schedule.read(f, "ai_schedule")["last"] == 123.0 and schedule.read(f)["last"] is None


def test_a_fall_of_ten_points_raises_an_alert_and_a_small_change_does_not(tmp_path, monkeypatch):
    import studio
    import types
    studio.API = types.SimpleNamespace(cdir=lambda c: tmp_path, conn=lambda c: {"id": c, "name": "P", "url": "https://x.test", "envs": []})
    cid = tmp_path.name
    runs = [{"kind": "golden", "n": 10, "fail": 4, "ts": 2}, {"kind": "golden", "n": 10, "fail": 1, "ts": 1},
            {"kind": "security", "n": 20, "fail": 1, "ts": 2}, {"kind": "security", "n": 20, "fail": 0, "ts": 1}]
    monkeypatch.setattr(studio, "ai_runs", lambda c: runs)
    alerts = studio.ai_alert(cid)
    assert [a["kind"] for a in alerts] == ["golden"] and alerts[0]["drop"] == 30 and studio.state(cid)["ai_alerts"]
