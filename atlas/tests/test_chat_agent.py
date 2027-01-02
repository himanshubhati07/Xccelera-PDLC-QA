"""The chat never gets stuck: every kind of question, answered every way a person might (the card, typed words, skip, "make it yourself",
something else entirely, stop, after the work died). Real server jobs; the AI is a stand-in that returns the decision a test gives it."""
import json
import os
import sys
import time

import pytest

import activity
import brain
import core
import planner
import studio
import studio_ext
from test_fix_app import app, browser, flow, job_done, project, wait   # noqa: F401  (app and browser are fixtures)


@pytest.fixture
def ai(monkeypatch, app):                                       # noqa: F811
    """The AI stand-in: `ai.reply = {...}` is what it decides; `ai.seen` keeps every prompt it was given."""
    class Box:
        reply, seen = {"reply": "OK."}, []

        def __call__(self, prompt, system):
            self.seen.append(prompt)
            return json.dumps(self.reply)
    box = Box()
    box.seen, box.env = [], {}
    monkeypatch.setattr(core, "write_env", box.env.update)           # logins typed here go into memory, never into the real .env
    monkeypatch.setattr(studio, "core_write_env", box.env.update)
    monkeypatch.setattr(brain, "available", lambda *a: True)
    monkeypatch.setattr(brain, "IMPL", box)
    return box


def say(cid, text):
    studio.handle(cid, {"type": "text", "text": text})


def chat(cid):
    return " | ".join(f"{m.get('title', '')} {m.get('text', '')} {' '.join(m.get('lines') or [])}" for m in studio.state(cid)["msgs"])


def idle(cid):
    return wait(lambda: job_done(cid) and cid not in activity.THINKING)


def asking(cid, fn):
    """A real job that asks a question and remembers the answer."""
    got = []
    studio._start(cid, "studio", lambda p: got.append(fn(p)), "Work that asks")
    assert wait(lambda: cid in studio.WAITING), chat(cid)
    return got


def name_of(tmp_path):
    return tmp_path.name


# ------------------------------------------------------------------ a secret the run waits for
@pytest.mark.parametrize("typed, value", [("Zx9!kk2#q", "Zx9!kk2#q"), ("the password is Zx9!kk2#q", "Zx9!kk2#q"), ("482913", "482913")])
def test_a_secret_typed_in_the_box_answers_the_form_and_is_never_kept_or_sent_to_the_ai(ai, tmp_path, typed, value):
    cid = name_of(tmp_path)
    project(cid)
    got = asking(cid, lambda p: studio.need_secret(cid, "Admin password"))
    assert activity.activity(cid)["state"] == "waiting"
    say(cid, typed)
    assert wait(lambda: job_done(cid))
    assert got == [value]
    assert value not in chat(cid) and not any(value in p for p in ai.seen), "the secret reached the chat or the AI"


@pytest.mark.parametrize("typed", ["skip", "skip it", "skip this one please"])
def test_skip_leaves_a_secret_out_and_the_work_goes_on(ai, tmp_path, typed):
    cid = name_of(tmp_path)
    project(cid)
    got = asking(cid, lambda p: studio.need_secret(cid, "Admin password"))
    say(cid, typed)
    assert wait(lambda: job_done(cid)), chat(cid)
    assert got == [None]


def test_asking_to_generate_a_real_password_is_explained_not_ignored(ai, tmp_path):
    cid = name_of(tmp_path)
    project(cid)
    got = asking(cid, lambda p: studio.need_secret(cid, "Admin password"))
    say(cid, "generate it yourself")
    assert "has to be the real one" in chat(cid)
    say(cid, "skip")
    assert wait(lambda: job_done(cid)) and got == [None]


def test_a_question_asked_while_waiting_is_answered_and_the_wait_stays(ai, tmp_path):
    cid = name_of(tmp_path)
    project(cid)
    got = asking(cid, lambda p: studio.need_secret(cid, "Admin password"))
    ai.reply = {"reply": "It is needed to open the admin page."}
    say(cid, "why do you need this from me?")
    assert wait(lambda: "open the admin page" in chat(cid))
    assert cid in studio.WAITING and '"waiting": true' in ai.seen[-1], "the AI was not told that a question is waiting"
    studio.control(cid, "stop") or studio.stop_work(cid)
    assert wait(lambda: job_done(cid)) and got == [None]


def test_stop_ends_a_waiting_job_and_the_loader_goes_away(ai, tmp_path):
    cid = name_of(tmp_path)
    project(cid)
    asking(cid, lambda p: studio.need_secret(cid, "Admin password"))
    say(cid, "stop")
    assert wait(lambda: job_done(cid)), chat(cid)
    assert activity.activity(cid)["state"] == "idle"


# ------------------------------------------------------------------ option cards, names, files, approvals
@pytest.mark.parametrize("typed, pick", [("2", 1), ("No, I will type another one", 1), ("skip", None)])
def test_a_choice_can_be_typed(ai, tmp_path, typed, pick):
    cid = name_of(tmp_path)
    project(cid)
    got = asking(cid, lambda p: studio.choose(cid, "Use the saved one?", ["Yes, use it", "No, I will type another one", "Skip this test"]))
    say(cid, typed)
    assert wait(lambda: job_done(cid)), chat(cid)
    assert got == [2 if typed == "skip" else pick]


def test_a_choice_said_in_other_words_is_understood_by_the_ai(ai, tmp_path):
    cid = name_of(tmp_path)
    project(cid)
    got = asking(cid, lambda p: studio.choose(cid, "Use the saved one?", ["Yes, use it", "No, type another"]))
    n = studio.ASKING[cid]
    ai.reply = {"reply": "Sure.", "actions": [{"do": "press", "card": n, "button": "opt_1"}]}
    say(cid, "nah I would rather give you a different one")
    assert wait(lambda: job_done(cid)), chat(cid)
    assert got == [1]


def test_the_ai_cannot_give_a_permission_the_tester_did_not_give(ai, tmp_path):
    cid = name_of(tmp_path)
    project(cid)
    got = asking(cid, lambda p: studio.choose(cid, "May I press Approve?", ["Yes, press it", "No"]))
    n = studio.ASKING[cid]
    ai.reply = {"reply": "", "actions": [{"do": "press", "card": n, "button": "opt_0"}]}
    say(cid, "i am still thinking about whether to approve it")
    assert wait(lambda: "your own yes" in chat(cid))
    assert cid in studio.WAITING and not got
    say(cid, "yes go ahead and approve")
    assert wait(lambda: job_done(cid)), chat(cid)
    assert got == [0]


def test_a_missing_file_is_made_when_asked(ai, tmp_path):
    cid = name_of(tmp_path)
    project(cid)
    got = asking(cid, lambda p: studio.ask_file(cid, "Order list", "csv", ".csv"))
    say(cid, "make it yourself")
    assert wait(lambda: job_done(cid)), chat(cid)
    assert got and got[0][0].endswith(".csv")


def test_skip_leaves_a_missing_file_out(ai, tmp_path):
    cid = name_of(tmp_path)
    project(cid)
    got = asking(cid, lambda p: studio.ask_file(cid, "Order list", "csv", ".csv"))
    say(cid, "skip")
    assert wait(lambda: job_done(cid)), chat(cid)
    assert got == [None]


# ------------------------------------------------------------------ the address and login form, filled from the chat box
def test_address_and_login_typed_in_the_box_fill_the_form(ai, tmp_path):
    cid = name_of(tmp_path)
    project(cid)
    studio.ask_access(cid, login_only=False, password_only=True)
    say(cid, "use https://shop.example.com with tester@example.com password: Zx9!kk2#q")
    c = studio.API.conn(cid)
    assert c["url"] == "https://shop.example.com" and c["email"] == "tester@example.com", chat(cid)
    assert "Zx9!kk2#q" not in chat(cid) and not ai.seen


def test_login_given_in_two_messages(ai, tmp_path):
    cid = name_of(tmp_path)
    project(cid)
    studio.ask_access(cid, password_only=True)
    m = [x for x in studio.state(cid)["msgs"] if x.get("name") == "access"][-1]
    next(f for f in m["fields"] if f["name"] == "email")["value"] = ""
    say(cid, "my email is tester@example.com")
    assert "Now type the password" in chat(cid)
    say(cid, "Zx9!kk2#q")
    assert studio.API.conn(cid)["email"] == "tester@example.com", chat(cid)
    assert "Zx9!kk2#q" not in chat(cid) and not ai.seen


# ------------------------------------------------------------------ nothing is silent, nothing spins forever
def test_a_form_or_button_of_work_that_ended_says_so(ai, tmp_path):
    cid = name_of(tmp_path)
    project(cid)
    studio.say(cid, "Type it", "form", name="secret", fields=[{"name": "value", "label": "Code", "type": "password"}])
    n = len(studio.state(cid)["msgs"]) - 1
    studio.handle(cid, {"type": "form", "name": "secret", "values": {"value": "123456"}, "msg": n})
    assert "nothing was waiting for it" in chat(cid) and not studio.state(cid)["msgs"][n].get("fields")
    studio.handle(cid, {"type": "action", "action": "opt_0", "msg": n})
    assert "already ended" in chat(cid)


def test_the_status_answer_and_the_loader_agree_while_a_job_builds(ai, tmp_path):
    cid = name_of(tmp_path)
    project(cid)
    studio._start(cid, "studio", lambda p: [time.sleep(0.05) or p(f"Opening page {i}") for i in range(60)], "Exploring")
    assert wait(lambda: "Opening page" in activity.activity(cid)["detail"])
    assert activity.activity(cid)["state"] == "working"
    say(cid, "what are you doing right now?")
    last = studio.state(cid)["msgs"][-1]["text"]
    assert "Nothing is running" not in last and "Opening page" in last and "This has been going for" in last and not ai.seen, last
    say(cid, "stop")
    assert wait(lambda: job_done(cid))
    assert activity.activity(cid)["state"] == "idle"


def test_a_job_that_died_without_closing_its_banner_does_not_keep_the_loader(ai, tmp_path):
    cid = name_of(tmp_path)
    project(cid)

    studio.API.start_job(cid, "studio", lambda p: studio.op_start(cid, "Half done"))
    assert wait(lambda: job_done(cid))
    assert activity.activity(cid)["state"] == "idle" and studio.state(cid)["op"]["ended"]


def test_a_second_request_waits_its_turn_instead_of_being_refused(ai, tmp_path):
    cid = name_of(tmp_path)
    project(cid)
    order = []
    studio._start(cid, "studio", lambda p: time.sleep(0.4) or order.append("first"), "First job")
    studio._start(cid, "studio", lambda p: order.append("second"), "Second job")
    assert studio.queued(cid) == ["Second job"]
    assert wait(lambda: order == ["first", "second"]), (order, chat(cid))


def test_only_a_whole_message_stops_a_run(ai, tmp_path):
    cid = name_of(tmp_path)
    project(cid)
    studio._start(cid, "studio", lambda p: [time.sleep(0.05) or p(".") for _ in range(40)], "Job")
    say(cid, "test the cancel button on the orders page")
    assert wait(lambda: ai.seen)
    assert not studio.API.job_info(cid).get("stop"), "a request that only contains the word stopped the work"
    studio.stop_work(cid)
    assert wait(lambda: job_done(cid))


def test_a_failing_ai_never_leaves_the_message_unanswered(ai, monkeypatch, tmp_path):
    cid = name_of(tmp_path)
    project(cid)
    monkeypatch.setattr(brain, "ask_json", lambda *a, **k: (_ for _ in ()).throw(brain.BrainError("the AI took too long to answer")))
    say(cid, "which client did the test use?")
    assert wait(lambda: "took too long" in chat(cid)) and idle(cid)
    assert activity.activity(cid)["state"] == "idle"


# ------------------------------------------------------------------ the tick list
def test_the_tester_picks_scenarios_and_only_those_run(ai, monkeypatch, tmp_path):
    cid = name_of(tmp_path)
    project(cid, [flow(1), flow(2), flow(3)])
    ran = []
    monkeypatch.setattr(studio, "run_suite", lambda c, p, only=None, **k: ran.append(only) or {})
    planner.show(cid)
    m = planner.open_plan(cid)
    assert [x["id"] for g in m["groups"] for x in g["items"]] == ["F1", "F2", "F3"]
    studio.handle(cid, {"type": "form", "name": "plan_run", "values": {"picked": {"Abc": ["F2"]}, "extra": ""}, "msg": m["n"]})
    assert wait(lambda: ran == [["F2"]]), (ran, chat(cid))
    assert planner.open_plan(cid) is None


def test_all_typed_takes_the_whole_list(ai, monkeypatch, tmp_path):
    cid = name_of(tmp_path)
    project(cid, [flow(1), flow(2)])
    ran = []
    monkeypatch.setattr(studio, "run_suite", lambda c, p, only=None, **k: ran.append(only) or {})
    planner.show(cid)
    say(cid, "all")
    assert wait(lambda: ran == [["F1", "F2"]]), (ran, chat(cid))


def test_what_was_not_ticked_is_left_out_of_the_suite(tmp_path, monkeypatch, app):   # noqa: F811
    cid = name_of(tmp_path)
    project(cid)
    studio.state(cid)["scope"] = {"areas": ["Orders"], "areas_off": ["Reports"], "kinds": ["look", "negative"], "extra": ""}
    items = [{"id": "PAGE-quality", "type": "pagecheck", "area": "Whole site"}, {"id": "S1", "type": "flow", "area": "Orders", "variant": "negative"},
             {"id": "S2", "type": "flow", "area": "Orders", "variant": "positive"}, {"id": "S3", "type": "flow", "area": "Reports", "variant": "negative"},
             {"id": "API-x", "type": "api", "area": "Orders"}, {"id": "ADD-S1", "type": "flow", "area": "Reports", "variant": "positive"}]
    assert [i["id"] for i in planner.keep_in_scope(cid, items)] == ["PAGE-quality", "S1", "ADD-S1"]


@pytest.mark.parametrize("text, yes", [("yes", True), ("go ahead", True), ("do it", True), ("yes, approve it", True), ("ok create it", True),
                                       ("what happens if you approve it?", False), ("can you approve it?", False), ("approve it if it is safe", False),
                                       ("no, do not approve", False), ("why approve", False), ("is it ok to create data", False)])
def test_what_counts_as_the_testers_own_yes(text, yes):
    import chatagent
    assert chatagent._consented(text) is yes


@pytest.mark.parametrize("typed", ["check the progress bar on the orders page", "test the screenshot upload", "is the status column tested"])
def test_a_request_that_only_contains_a_status_word_reaches_the_ai(ai, tmp_path, typed):
    cid = name_of(tmp_path)
    project(cid)
    studio._start(cid, "studio", lambda p: [time.sleep(0.05) or p(".") for _ in range(40)], "Job")
    say(cid, typed)
    assert wait(lambda: ai.seen), chat(cid)
    studio.stop_work(cid)
    assert wait(lambda: job_done(cid))


def test_a_table_of_logins_typed_at_the_login_form_signs_in_with_the_first_and_keeps_all(ai, tmp_path):
    cid = name_of(tmp_path)
    project(cid)
    studio.ask_access(cid, password_only=True)
    say(cid, "admin: a@shop.com Zx9!kk2#q\nviewer: v@shop.com Pq7$mm1!z")
    assert studio.API.conn(cid)["email"] == "a@shop.com", chat(cid)
    assert "Zx9!kk2#q" not in chat(cid) and "Pq7$mm1!z" not in chat(cid) and not ai.seen
    assert {"Zx9!kk2#q", "Pq7$mm1!z"} <= set(ai.env.values())


# ------------------------------------------------------------------ passwords and codes never travel, ordinary sentences are never one
def sent(ai, cid, value):
    return value in chat(cid) or any(value in p for p in ai.seen)


@pytest.mark.parametrize("typed, value", [("my otp is 482913", "482913"), ("the password is sunshine", "sunshine"), ("password: sunshine please", "sunshine")])
def test_a_secret_said_when_nothing_asks_is_hidden_from_the_chat_and_the_ai(ai, tmp_path, typed, value):
    cid = name_of(tmp_path)
    project(cid)
    say(cid, typed)
    assert wait(lambda: ai.seen) and idle(cid)
    assert not sent(ai, cid, value), chat(cid)


@pytest.mark.parametrize("typed", ["sunshine", "the password is sunshine", "Password1!", "123 456"])
def test_any_single_word_answers_a_waiting_secret(ai, tmp_path, typed):
    cid = name_of(tmp_path)
    project(cid)
    got = asking(cid, lambda p: studio.need_secret(cid, "Admin password"))
    say(cid, typed)
    assert wait(lambda: job_done(cid)), chat(cid)
    assert got == [{"123 456": "123456", "the password is sunshine": "sunshine"}.get(typed, typed)] and not ai.seen


@pytest.mark.parametrize("typed", ["the password is not available, skip it", "my password is wrong", "the password is missing", "why?", "I do not have it"])
def test_a_sentence_about_a_password_is_not_submitted_as_the_password(ai, tmp_path, typed):
    cid = name_of(tmp_path)
    project(cid)
    got = asking(cid, lambda p: studio.need_secret(cid, "Admin password"))
    say(cid, typed)
    assert wait(lambda: ai.seen) and wait(lambda: cid not in activity.THINKING)
    assert cid in studio.WAITING and not got, "a sentence was submitted as the password"
    say(cid, "skip")
    assert wait(lambda: job_done(cid)) and got == [None]


def test_a_code_for_the_second_step_is_typed_in_the_box(ai, tmp_path):
    cid = name_of(tmp_path)
    project(cid)
    got = asking(cid, lambda p: studio.need_code(cid, "6-digit code"))
    say(cid, "the code is 482913")
    assert wait(lambda: job_done(cid)) and got == ["482913"] and not sent(ai, cid, "482913"), chat(cid)


@pytest.mark.parametrize("typed", [["viewer@shop.com", "sunshine"], ["sunshine9", "viewer@shop.com"], ["viewer@shop.com Zx9!kk2#q"]])
def test_the_login_of_a_role_the_run_waits_for_can_come_in_pieces(ai, tmp_path, typed):
    import checks
    cid = name_of(tmp_path)
    project(cid)
    got = asking(cid, lambda p: checks.ask_login(cid, "Viewer"))
    for line in typed:
        say(cid, line)
    assert wait(lambda: job_done(cid)), chat(cid)
    assert got == [True]
    assert not any(sent(ai, cid, w) for w in ("sunshine", "sunshine9", "Zx9!kk2#q"))
    assert {"sunshine", "sunshine9", "Zx9!kk2#q"} & set(ai.env.values())


@pytest.mark.parametrize("typed, out", [("skip", False), ("skip this role", False), ("generate it yourself", None)])
def test_a_role_login_can_be_skipped_and_cannot_be_invented(ai, tmp_path, typed, out):
    import checks
    cid = name_of(tmp_path)
    project(cid)
    got = asking(cid, lambda p: checks.ask_login(cid, "Viewer"))
    say(cid, typed)
    if out is None:
        assert "cannot invent a login" in chat(cid) and cid in studio.WAITING
        say(cid, "skip")
    assert wait(lambda: job_done(cid)) and got == [False], chat(cid)


@pytest.mark.parametrize("typed, answer", [("yes", "write_yes"), ("no", "write_no"), ("No, read-only", "write_no")])
def test_a_permission_card_is_answered_with_the_word(ai, tmp_path, typed, answer):
    cid = name_of(tmp_path)
    project(cid)

    def ask(p):
        studio.say(cid, "May I create test records?", "card", title="Test data", buttons=[studio.btn("Yes, create test records", "write_yes", "pri"), studio.btn("No, read-only", "write_no")])
        return studio._wait(cid).get("cmd")
    got = asking(cid, ask)
    say(cid, typed)
    assert wait(lambda: job_done(cid)) and got == [answer] and not ai.seen, chat(cid)


@pytest.mark.parametrize("typed, answer", [("skip", ""), ("Filters", "Filters")])
def test_the_name_of_a_button_can_be_typed_or_skipped(ai, monkeypatch, tmp_path, typed, answer):
    cid = name_of(tmp_path)
    project(cid)
    if answer:
        monkeypatch.setattr(brain, "available", lambda *a: False)          # with the AI it is the AI that reads the name
    got = asking(cid, lambda p: studio_ext._type(cid, "Name of the button", "What is it called?"))
    say(cid, typed)
    assert wait(lambda: job_done(cid)) and got == [answer or None], chat(cid)


def test_a_password_typed_for_a_question_that_died_with_the_server_goes_nowhere(ai, tmp_path):
    cid = name_of(tmp_path)
    project(cid)
    studio.say(cid, "Type it", "form", name="secret", fields=[{"name": "value", "label": "Password", "type": "password"}])
    say(cid, "Zx9!kk2#q")
    assert "has ended" in chat(cid) and not sent(ai, cid, "Zx9!kk2#q") and not ai.seen


def test_an_update_keeps_the_tests_of_a_page_that_was_not_there_when_the_tester_ticked(tmp_path, app):   # noqa: F811
    cid = name_of(tmp_path)
    project(cid)
    studio.state(cid)["scope"] = {"areas": ["Orders"], "areas_off": ["Reports"], "kinds": ["positive"], "extra": ""}
    items = [{"id": "S9", "type": "flow", "area": "Invoices", "variant": "positive"}]
    assert planner.keep_in_scope(cid, items) == items


# ------------------------------------------------------------------ a default model that cannot be used does not stop everything
def _answers(monkeypatch, usable):
    """The claude program, as a stand-in: it answers only when asked for a model in `usable` ("" = the computer's default)."""
    import subprocess
    asked = []

    def run(cmd, prompt, env, timeout):
        model = cmd[cmd.index("--model") + 1] if "--model" in cmd else ""
        asked.append(model)
        body = {"result": "fine"} if model in usable else {"is_error": True, "result": "Fable 5.2 requires usage credits. Switch to another model to continue."}
        return subprocess.CompletedProcess(cmd, 0, json.dumps(body), "")
    monkeypatch.setattr(brain, "_run_cli", run)
    monkeypatch.setattr(brain, "FALLBACK", {})
    return asked


def test_a_default_model_that_needs_credits_is_replaced_and_said(monkeypatch):
    said = []
    monkeypatch.setattr(brain, "NOTICE", lambda c, t: said.append(t))
    asked = _answers(monkeypatch, {"sonnet"})
    with brain.project("p1"):
        assert brain._cli("login", "", "", "hi", "s", 10)[0] == "fine"
        assert brain._cli("login", "", "", "hi", "s", 10)[0] == "fine"
    assert asked == ["", "sonnet", "sonnet"] and len(said) == 1 and "Sonnet" in said[0]


def test_a_model_the_tester_chose_is_never_swapped(monkeypatch):
    _answers(monkeypatch, {"sonnet"})
    with pytest.raises(brain.BrainError):
        brain._cli("login", "", "opus", "hi", "s", 10)


def test_a_login_typed_for_a_project_without_one_is_used_to_sign_in(ai, tmp_path):
    cid = name_of(tmp_path)
    project(cid)
    say(cid, "use http://127.0.0.1:9 with owner@bank.test password: Zx9!kk2#q")
    c = studio.API.conn(cid)
    assert c["email"] == "owner@bank.test" and studio.API.creds(c)[1] == "Zx9!kk2#q", chat(cid)
    assert "Zx9!kk2#q" not in chat(cid) and not ai.seen


def test_stop_kills_an_ai_call_that_hangs(monkeypatch):
    """The real process path, not the stand-in: a program that never answers is ended within seconds of Stop."""
    started = time.time()
    monkeypatch.setattr(brain, "CANCEL", lambda cid: time.time() - started > 1.5)
    with brain.project("p1"), pytest.raises(core.JobStopped):
        brain._run_cli([sys.executable, "-c", "import time; time.sleep(60)"], "prompt", dict(os.environ), 120)
    assert time.time() - started < 15


def test_an_ai_call_that_hangs_gives_up_at_its_time_limit(monkeypatch):
    import subprocess
    monkeypatch.setattr(brain, "CANCEL", lambda cid: False)
    started = time.time()
    with brain.project("p1"), pytest.raises(subprocess.TimeoutExpired):
        brain._run_cli([sys.executable, "-c", "import time; time.sleep(60)"], "prompt", dict(os.environ), 2)
    assert time.time() - started < 15


# ------------------------------------------------------------------ a bug is noted and the run goes on
def _run_with_a_bug(ai, monkeypatch, cid, **settings):
    from test_fix_app import failed, passed
    project(cid, [flow(1), flow(2)])
    studio.state(cid).update(settings)
    monkeypatch.setitem(studio.EXEC, "flow", lambda c, item, ctx, p: (failed if item["id"] == "F1" else passed)(c, item, ctx, p))
    studio.handle(cid, {"type": "action", "action": "run"})


def test_a_run_does_not_wait_at_a_bug(ai, browser, monkeypatch, tmp_path):   # noqa: F811
    cid = name_of(tmp_path)
    _run_with_a_bug(ai, monkeypatch, cid)
    assert wait(lambda: job_done(cid)), chat(cid)
    run = studio.state(cid)["run"]
    assert run["state"] == "done" and [r["status"] for r in run["results"]] == ["failed", "passed"] and cid not in studio.WAITING
    card = next(m for m in studio.state(cid)["msgs"] if m.get("kind") == "issue")
    assert [b["action"] for b in card["buttons"]] == ["run_items"], card


def test_a_run_waits_at_a_bug_when_the_tester_asked_for_that_and_goes_on_when_they_change_their_mind(ai, browser, monkeypatch, tmp_path):   # noqa: F811
    cid = name_of(tmp_path)
    project(cid)
    say(cid, "stop at each problem")
    _run_with_a_bug(ai, monkeypatch, cid, pause_on_bug=True)
    assert wait(lambda: studio.state(cid)["run"].get("state") == "paused" and cid in studio.WAITING), chat(cid)
    say(cid, "don't stop at bugs")
    assert wait(lambda: job_done(cid)) and studio.state(cid)["run"]["state"] == "done", chat(cid)
    assert studio.state(cid)["pause_on_bug"] is False


def test_a_why_question_moves_nothing_even_when_the_ai_wants_to(ai, tmp_path):
    cid = name_of(tmp_path)
    project(cid)
    got = asking(cid, lambda p: studio.choose(cid, "What now?", ["Carry on", "Stop here"]))
    ai.reply = {"reply": "Because I found a problem.", "actions": [{"do": "press", "card": studio.ASKING[cid], "button": "opt_0"}, {"do": "control", "what": "stop"}]}
    say(cid, "why do you need this from me?")
    assert wait(lambda: "Because I found a problem." in chat(cid)) and wait(lambda: cid not in activity.THINKING)
    assert cid in studio.WAITING and not got and not studio.API.job_info(cid).get("stop")
    studio.stop_work(cid)
    assert wait(lambda: job_done(cid))


# ------------------------------------------------------------------ what was unticked stays out, and stays unasked
def test_load_testing_left_unticked_is_not_asked_about(ai, tmp_path):
    cid = name_of(tmp_path)
    project(cid)
    studio.state(cid)["scope"] = {"areas": [], "areas_off": [], "kinds": ["security", "positive"], "extra": ""}
    assert studio.ask_permission(cid, "allow_load") is False and cid not in studio.WAITING and studio.state(cid).get("allow_load") is None


def test_an_unticked_part_stays_out_under_a_longer_name_or_by_its_address(tmp_path, app):   # noqa: F811
    cid = name_of(tmp_path)
    project(cid)
    studio.state(cid)["scope"] = {"areas": ["Orders"], "areas_off": ["Billing"], "paths_off": ["/billing"], "kinds": ["positive"], "extra": ""}
    items = [{"id": "V1", "type": "flow", "area": "Billing and invoices"}, {"id": "V2", "type": "flow", "area": "Money", "steps": [{"do": "goto", "value": "/billing"}]},
             {"id": "V3", "type": "flow", "area": "Orders", "steps": [{"do": "goto", "value": "/orders"}]}]
    assert [i["id"] for i in planner.keep_in_scope(cid, items)] == ["V3"]


# ------------------------------------------------------------------ negative and edge cases are not thrown away as copies
def test_scenarios_that_differ_in_what_is_typed_are_all_kept():
    import suitebuild

    def sc(i, kind, value, title):
        return {"id": f"S{i}", "kind": kind, "area": "Profile", "title": title,
                "steps": [{"do": "goto", "value": "/profile"}, {"do": "fill", "target": "Full name", "value": value}, {"do": "click", "target": "Save"}, {"do": "expect_text", "value": "x"}]}
    brief = {"scenarios": [sc(1, "positive", "Asha", "Save a name"), sc(2, "negative", "", "An empty name is refused"), sc(3, "negative", "   ", "A blank name is refused"),
                           sc(4, "edge", "a" * 200, "A very long name"), sc(5, "edge", "<b>\"Zoë\"", "Odd characters in a name"), sc(6, "positive", "Ravi", "Save another name")]}
    assert [i["id"] for i in suitebuild._items_from_brief(brief)] == ["S1", "S2", "S3", "S4", "S5"], "only the second ordinary save is a copy"


def test_a_page_reached_two_ways_gives_its_edge_tests_once(tmp_path, monkeypatch, app):   # noqa: F811
    import edgegen
    import suitebuild
    one = {"type": "flow", "title": "Profile: the field “Full name” with odd values", "area": "Profile", "steps": []}
    monkeypatch.setattr(edgegen, "make_items", lambda d: [dict(one), dict(one)])
    monkeypatch.setattr(edgegen, "make_role_items", lambda d: [])
    monkeypatch.setattr(edgegen, "make_negative_items", lambda d: [])
    assert [i["id"] for i in suitebuild.edge_items(name_of(tmp_path), {}, [])] == ["EDGE-1"]


def test_a_question_that_names_the_site_is_not_taken_for_its_address(ai, tmp_path):
    cid = name_of(tmp_path)
    project(cid)
    studio.ask_access(cid, password_only=True)
    say(cid, "why do you need a login for shop.example.com?")
    assert wait(lambda: ai.seen) and wait(lambda: cid not in activity.THINKING)
    assert studio.API.conn(cid)["url"] == "http://127.0.0.1:9" and any(m.get("name") == "access" for m in studio.state(cid)["msgs"] if m.get("kind") == "form")


def test_a_second_server_on_the_same_port_refuses_to_start(tmp_path):
    import socket
    import subprocess
    import urllib.request
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    env = {**os.environ, "ATLAS_PORT": str(port), "ATLAS_DATA": str(tmp_path)}
    cmd = [sys.executable, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "server.py")]

    def up():
        try:
            return urllib.request.urlopen(f"http://127.0.0.1:{port}/api/studio/projects", timeout=2).status == 200
        except OSError:
            return False
    first = subprocess.Popen(cmd, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    second = None
    try:
        assert wait(up, 30), "the first server did not start"
        second = subprocess.Popen(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        out = second.communicate(timeout=30)[0]
        assert second.returncode == 1 and "already running" in out + (tmp_path / "_logs" / "server.log").read_text(encoding="utf-8")
        assert up()
    finally:
        for p in (second, first):
            if p and p.poll() is None:
                p.kill()


def test_an_api_item_left_with_another_pages_checks_gets_its_own_again(ai, tmp_path, monkeypatch):
    import checks
    import testgen
    cid = name_of(tmp_path)
    project(cid)
    studio.API.cdir(cid).joinpath("discovery.json").write_text("{\"endpoints\": [], \"screens\": []}", encoding="utf-8")
    made = [{"id": "TC-DAS-001", "tab": "Dashboard"}, {"id": "TC-DAS-002", "tab": "Dashboard"}, {"id": "TC-DAD-001", "tab": "Dashboard detail"}]
    monkeypatch.setattr(testgen, "make_cases", lambda *a, **k: made)
    monkeypatch.setattr(testgen, "families", lambda eps: {})
    item = lambda i, area, cases: {"id": i, "type": "api", "title": i, "area": area, "cases": list(cases), "n": len(cases)}
    studio.state(cid)["suite"] = [item("API-dashboard", "Dashboard", ["TC-DAS-001", "TC-DAS-002"]), item("API-dashboard-detail", "Dashboard detail", ["TC-DAS-001"])]
    checks.refresh_api_items(cid)
    got = {i["id"]: i["cases"] for i in studio.state(cid)["suite"]}
    assert got == {"API-dashboard": ["TC-DAS-001", "TC-DAS-002"], "API-dashboard-detail": ["TC-DAD-001"]}


def test_one_page_that_does_not_open_is_one_bug_however_many_checks_ran_into_it(ai, tmp_path):
    cid = name_of(tmp_path)
    project(cid)
    card = lambda key, detail: {"key": key, "class": "product bug", "tester": detail, "owner": "Frontend", "causes": ["moved", "typo"], "where": {"tab": "Dashboard", "feature": "site health" if key == "s_link" else "buttons and links", "endpoint": "/dashboard"},
                                "developer": {"detail": detail, "path": "/dashboard"}}
    site, press = {"id": "SITE-health", "type": "sitecheck", "title": "Site"}, {"id": "UI-controls", "type": "controls", "title": "Buttons"}
    flow_item = {"id": "S1", "type": "flow", "title": "Last year's reports open", "area": "Dashboard", "steps": [{"do": "goto", "value": "/dashboard"}, {"do": "click", "target": "Last year's reports"}, {"do": "expect_text", "value": "Sign out"}]}
    failed = {"steps": [{"n": 3, "do": "expect_text", "value": "Sign out", "status": "failed", "detail": "it did not appear"}], "evidence": {"url": "http://127.0.0.1:9/old-reports", "dead": "/old-reports"}}
    studio.record_api_bugs(cid, site, [card("s_link", "the link \"Last year's reports\" (/old-reports) answers 404")], "r1", "http://127.0.0.1:9")
    studio.record_api_bugs(cid, press, [card("k_wrongpage", "“Last year's reports” on /dashboard: it opened /old-reports, but the page answered HTTP 404")], "r1", "http://127.0.0.1:9")
    studio.record_flow_bug(cid, flow_item, failed, "r1")
    bugs = studio.bugs_of(cid)
    assert [(b["id"], sorted(b["affected"])) for b in bugs] == [("BUG-001", ["S1", "SITE-health", "UI-controls"])]
    studio.record_api_bugs(cid, site, [card("s_link", "the link \"Help\" (/old-help) answers 404")], "r1", "http://127.0.0.1:9")
    asks_for_it = {**flow_item, "id": "S2", "title": "A missing page says so", "steps": [{"do": "goto", "value": "/old-reports"}, {"do": "expect_text", "value": "Not found"}]}
    studio.record_flow_bug(cid, asks_for_it, failed, "r1")
    assert len(studio.bugs_of(cid)) == 3, "another page, and a test that asks for a missing page, are their own bugs"


def test_not_seeing_a_data_download_is_a_note_not_a_bug():
    import compliance
    cards, proof, notes = compliance.data_rights(["Settings: change password"])
    assert cards == [] and proof == [] and "not reported as a bug" in notes[0]
    cards, proof, notes = compliance.data_rights(["Download my data", "Delete my account"])
    assert cards == [] and len(proof) == 2 and notes == []


def test_a_screen_test_notes_when_a_click_led_to_a_page_that_does_not_open():
    import threading
    from playwright.sync_api import sync_playwright
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    import flowrun

    class Site(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            ok = self.path == "/"
            body = b"<a href='/old'>Old reports</a>" if ok else b"<h1>404</h1>"
            self.send_response(200 if ok else 404)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Site)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    pw = sync_playwright().start()
    br = pw.chromium.launch()
    try:
        res = flowrun.run_flow(br.new_page(), f"http://127.0.0.1:{srv.server_address[1]}",
                               [{"do": "goto", "value": "/"}, {"do": "click", "target": "Old reports"}, {"do": "expect_text", "value": "Sign out"}])
        assert not res["ok"] and res["evidence"].get("dead") == "/old", res["evidence"]
    finally:
        br.close()
        pw.stop()
        srv.shutdown()


def test_the_live_picture_follows_the_test_even_when_a_second_browser_ran_it(ai, tmp_path, monkeypatch):
    import runner
    shown = []
    h = runner.Helpers.__new__(runner.Helpers)
    h.lock, h.cv, h.claimed, h.threads = __import__("threading").Lock(), __import__("threading").Condition(), {"S2", "S3"}, []
    h.done = {"S2": {"status": "passed", "evidence": {"screenshot": b"end-of-S2"}}}
    h.show, h.watching = type("P", (), {"shot": lambda self, jpeg, label="": shown.append(jpeg)})(), None
    assert h.take("S2")["status"] == "passed" and shown == [b"end-of-S2"]
    quiet = runner._Quiet("x", h, "S3")
    quiet.shot(b"other")                                        # a test the run is not waiting for stays unseen
    h.watching = "S3"
    quiet.shot(b"live-S3")
    assert shown == [b"end-of-S2", b"live-S3"]


def test_stop_does_not_wait_for_a_second_browser(ai, tmp_path, monkeypatch):
    import threading
    import runner
    h = runner.Helpers.__new__(runner.Helpers)
    h.cid, h.lock, h.cv, h.claimed, h.done = "x", threading.Lock(), threading.Condition(), {"S2"}, {}
    busy = threading.Thread(target=time.sleep, args=(8,), daemon=True)
    busy.start()
    h.threads, h.show, h.watching, h.quit = [busy], None, None, False
    monkeypatch.setitem(studio.CTL, "x", {"stop": True})
    t0 = time.time()
    with pytest.raises(core.JobStopped):
        h.take("S2")
    h.stop()
    assert time.time() - t0 < 3


@pytest.mark.parametrize("closed_as, then, status", [("invalid", ("press", "flow", "site"), "invalid"), ("fixed", ("press", "site", "flow"), "reopened")])
def test_a_closed_broken_page_bug_is_not_filed_again_by_another_check(ai, tmp_path, closed_as, then, status):
    cid = name_of(tmp_path)
    project(cid)
    card = lambda key, feature, detail: {"key": key, "class": "product bug", "tester": detail, "owner": "Frontend", "causes": ["a", "b"], "where": {"tab": "Dashboard", "feature": feature, "endpoint": "/dashboard"},
                                         "developer": {"detail": detail, "path": "/dashboard"}}
    flow_item = {"id": "S1", "type": "flow", "title": "Reports open", "area": "Dashboard", "steps": [{"do": "goto", "value": "/dashboard"}, {"do": "click", "target": "Reports"}]}
    failed = {"steps": [{"n": 2, "do": "click", "target": "Reports", "status": "failed", "detail": "404"}], "evidence": {"url": "http://127.0.0.1:9/old", "dead": "/old"}}
    run = {"site": lambda r: studio.record_api_bugs(cid, {"id": "SITE-health", "type": "sitecheck", "title": "Site"}, [card("s_link", "site health", "the link \"Reports\" (/old) answers 404")], r, "http://127.0.0.1:9"),
           "press": lambda r: studio.record_api_bugs(cid, {"id": "UI-controls", "type": "controls", "title": "Buttons"}, [card("k_wrongpage", "buttons and links", "it opened /old, but the page answered HTTP 404")], r, "http://127.0.0.1:9"),
           "flow": lambda r: studio.record_flow_bug(cid, flow_item, failed, r)}
    run["site"]("r1")
    bugs = studio.bugs_of(cid)
    bugs[0]["status"] = closed_as
    studio._save_bugs(cid, bugs)
    for name in then:
        run[name]("r2")
    assert [(b["id"], b["status"]) for b in studio.bugs_of(cid)] == [("BUG-001", status)]


def test_a_second_browser_stops_even_after_the_run_and_its_stop_flag_are_gone(monkeypatch):
    import types
    import runner
    monkeypatch.setattr(studio, "CTL", {})
    quiet = runner._Quiet("x", types.SimpleNamespace(quit=False, show=None, watching=None), "S1")
    quiet("working")
    quiet.helpers.quit = True
    with pytest.raises(core.JobStopped):
        quiet("still working")
