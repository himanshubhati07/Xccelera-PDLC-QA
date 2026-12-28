"""Playbooks, roles and bug confirmation against the fake agent platform. Every planted bug must be found, and a clean product must get no bug at all."""
import contextlib
import json
import sys
import types
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import discover, fake_playbooks as fp, playbooks as pb, rbac, studio, studio_ext as ext, vault   # noqa: E402,E401
from core import Http   # noqa: E402

SPEC = {"path": "/api/auth/login", "method": "POST", "email_key": "email", "password_key": "password", "extra": {}}
EPS = discover.from_openapi(fp.spec())
M = pb.api_map(EPS)
REQUEST = "ATLAS-TEST Quote for 3 cameras at 100 EUR each, with the total price of all items"
PATH = "/api/projects/p2/runs"


@contextlib.contextmanager
def product(*bugs):
    p, srv, base = fp.start(bugs)
    try:
        yield p, base
    finally:
        srv.shutdown()


def signed(base, who=fp.ADMIN):
    h = Http(base)
    assert h.login(SPEC, *who)[0]
    return h


def go(p, base, decide=lambda g: "approve", ask=lambda q: "EUR", budget=10, stopped=lambda: False, max_s=20):
    http = signed(base)
    quote = next(x for x in pb.catalogue(http, M)[0] if x["key"] == "quote")
    body, missing = pb.start_body(M["start"], quote, REQUEST, {})
    assert not missing
    return quote, pb.execute(http, M, quote, PATH, body, {"ask": ask, "decide": decide, "stopped": stopped, "relogin": lambda: http.login(SPEC, *fp.ADMIN)[0]}, budget=budget, poll=0.01, max_s=max_s, stall_s=5)


def keys(cards):
    return sorted({c["key"] for c in cards})


class Judge:
    """A stand-in for the AI judge: says 500 is wrong, or fails work with invented evidence."""
    def __init__(self, invent=False, second="fail"):
        self.invent, self.second, self.n = invent, second, 0

    def available(self):
        return True

    def ask_json(self, prompt, system="", timeout=0):
        self.n += 1
        out = prompt.split("<<<")[1].split(">>>")[0]
        if "Another reviewer" in prompt and self.second != "fail":
            return {"verdict": self.second, "reason": "it is fine"}
        if self.invent:
            return {"verdict": "fail", "reason": "wrong", "wrong_quote": "words that are not in the output"}
        return {"verdict": "fail", "reason": "3 x 100 is 300", "wrong_quote": "Total price: 500 EUR", "score": 1} if "500" in out else {"verdict": "pass", "reason": "right", "score": 5}


# ------------------------------------------------------------------ detection
def test_the_right_calls_are_recognised():
    assert {k: f"{v['method']} {v['path']}" for k, v in M.items()} == {
        "list": "GET /api/playbooks", "detail": "GET /api/playbooks/{id}", "start": "POST /api/projects/{id}/runs", "run": "GET /api/runs/{id}", "cancel": "POST /api/runs/{id}/cancel", "questions": "GET /api/runs/{id}/questions",
        "artifact": "GET /api/runs/{id}/artifacts/{id}", "answer": "POST /api/questions/{id}/answer", "approvals": "GET /api/approvals", "decision": "POST /api/approvals/{id}/decision"}
    other = pb.api_map([{"method": "GET", "path": "/v2/workflows"}, {"method": "POST", "path": "/v2/workflows/{id}/execute", "body": None}, {"method": "GET", "path": "/v2/executions/{id}"}, {"method": "POST", "path": "/v2/workflows/{id}/publish"}])
    assert other["start"]["path"] == "/v2/workflows/{id}/execute" and other["run"]["path"] == "/v2/executions/{id}"
    assert pb.api_map([{"method": "GET", "path": "/api/tenders"}]) == {}


def test_every_playbook_is_read_with_its_steps_and_only_real_definition_faults_are_reported():
    with product() as (p, base):
        pbs, bad = pb.catalogue(signed(base), M)
        assert [x["key"] for x in pbs] == ["quote", "old"] and not bad and not pbs[1]["usable"]
        assert [(s["type"], s["human"]) for s in pbs[0]["steps"]] == [("step", False), ("gate", True), ("step", False)] and pbs[0]["when"] == "a customer asks for a price"
        assert [x for q in pbs for x in pb.definition_checks(q)] == []           # the archived one has a gate without an approver: nobody can run it, so it is no bug
    with product("definition") as (p, base):
        assert keys(pb.definition_checks(pb.catalogue(signed(base), M)[0][0])) == ["pb_edge", "pb_gate_role"]


def test_inputs_are_read_from_a_schema_or_a_list():
    a = pb.parse({"key": "a"}, {"input_schema": {"type": "object", "required": ["city"], "properties": {"city": {"type": "string"}, "size": {"enum": ["S", "L"]}}}, "steps": [{"id": "x", "inputs": ["not this"]}]})
    assert [(i["name"], i["required"], i["enum"]) for i in a["inputs"]] == [("city", True, []), ("size", False, ["S", "L"])]
    assert pb.parse({"key": "b"}, {"inputs": [{"name": "api_token", "required": True}]})["inputs"][0]["required"]


# ------------------------------------------------------------------ one run
def test_a_clean_run_is_followed_to_the_end_and_gives_no_bug():
    with product() as (p, base):
        quote, rec = go(p, base)
        assert (rec["status"], rec["end"], len(rec["answers"]), [d["decision"] for d in rec["decisions"]]) == ("succeeded", "finished", 1, ["approve"])
        assert pb.judge_steps(Judge(), quote, rec, REQUEST) == 2
        assert pb.rule_findings(quote, rec) == ([], []) and pb.judge_findings(quote, rec) == ([], [])
        assert pb.total(rec["steps"], "cost") == pytest.approx(0.07) and pb.total(rec["steps"], "in") == 4000
        write = next(s for s in rec["steps"] if s["id"] == "write")
        assert "Total price: 300" in write["output"] and write["usage"]["model"] == "fake-1" and write["agent"] == "writer"
        assert p.foreign["status"] == "pending" and p.runs["run-1"]["ap"]["as"] == "manager"            # a colleague's gate is never touched
        page = pb.report_html("Price quote", rec)
        assert "Total price: 300" in page and "$0.07" in page


@pytest.mark.parametrize("bug,want", [("crash", ["pb_run_failed"]), ("false_done", ["pb_false_success"])])
def test_a_failing_run_is_a_bug_with_steps_to_repeat_it(bug, want):
    with product(bug) as (p, base):
        quote, rec = go(p, base)
        bugs, _ = pb.rule_findings(quote, rec)
        assert keys(bugs) == want
        text = " ".join(bugs[0]["steps"])
        assert "POST " + PATH in text and "Which currency?" in text and "gate" in text and "run-1" in text and bugs[0]["expected"] and bugs[0]["actual"]


def test_a_rejected_gate_sends_the_work_back_and_ignoring_the_reject_is_a_bug():
    first = lambda g: "approve" if g["times"] else "reject"                        # noqa: E731
    with product() as (p, base):
        quote, rec = go(p, base, first)
        assert [d["decision"] for d in rec["decisions"]] == ["reject", "approve"] and rec["status"] == "succeeded" and pb.rule_findings(quote, rec)[0] == []
    with product("ignore_reject") as (p, base):
        quote, rec = go(p, base, first)
        assert keys(pb.rule_findings(quote, rec)[0]) == ["pb_reject_ignored"]


def test_a_wrong_output_needs_real_evidence_and_two_readings():
    with product("wrong_total") as (p, base):
        quote, rec = go(p, base)
        pb.judge_steps(Judge(), quote, rec, REQUEST)
        bugs, _ = pb.judge_findings(quote, rec)
        assert keys(bugs) == ["pb_wrong_output"] and "500" in bugs[0]["actual"]
        pb.judge_steps(Judge(second="pass"), quote, rec, REQUEST)                   # the second reader disagrees
        bugs, review = pb.judge_findings(quote, rec)
        assert bugs == [] and len(review) == 1
    with product() as (p, base):
        quote, rec = go(p, base)
        pb.judge_steps(Judge(invent=True), quote, rec, REQUEST)                     # the AI invents its proof
        bugs, review = pb.judge_findings(quote, rec)
        assert bugs == [] and len(review) == 2


def test_missing_content_counts_only_when_it_was_asked_for_and_is_really_missing():
    ask = "The quote must state the delivery date."
    assert pb.proven({"asked_quote": "must state the delivery date", "missing_terms": ["delivery"]}, "Total 300", ask)
    assert not pb.proven({"asked_quote": "must state the delivery date", "missing_terms": ["delivery"]}, "**Delivery** on Monday", ask)
    assert not pb.proven({"asked_quote": "must state the warranty", "missing_terms": ["warranty"]}, "Total 300", ask)
    assert not pb.proven({}, "x", ask)


def test_nobody_answers_budget_and_stop_end_the_run_without_a_bug():
    with product() as (p, base):
        quote, rec = go(p, base, decide=lambda g: None)
        assert rec["end"] == "stopped by you" and p.runs[rec["run_id"]]["status"] == "cancelled" and pb.rule_findings(quote, rec)[0] == []
        gates = []
        quote, rec = go(p, base, ask=lambda q: None, decide=lambda g: gates.append(g) or "approve")
        assert rec["end"] == "stopped by you" and p.runs[rec["run_id"]]["status"] == "cancelled" and not gates      # after a stop nothing is approved
        quote, rec = go(p, base, max_s=0)
        assert rec["end"] == "timed out" and p.runs[rec["run_id"]]["status"] == "cancelled" and "cancelled" in rec["notes"][-1]
        quote, rec = go(p, base, budget=0.01)
        assert rec["end"] == "over budget" and p.runs[rec["run_id"]]["status"] == "cancelled" and pb.rule_findings(quote, rec)[0] == []
        quote, rec = go(p, base, stopped=lambda: True)
        assert rec["end"] == "stopped by you" and p.runs[rec["run_id"]]["status"] == "cancelled"


def test_things_that_look_wrong_but_have_a_reason_are_never_bugs():
    with product("secret_q", "crash") as (p, base):                                # the tester withheld a password, then the run failed
        quote, rec = go(p, base, ask=lambda q: ext.SECRET_NO if q["secret"] else "EUR")
        bugs, review = pb.rule_findings(quote, rec)
        assert rec["status"] == "failed" and bugs == [] and review
        quote, rec = go(p, base, ask=lambda q: "s3cret-value")                      # given: now the failure is the product's, and the secret is not kept
        assert keys(pb.rule_findings(quote, rec)[0]) == ["pb_run_failed"] and "s3cret-value" not in json.dumps(rec)
    with product("secret_q") as (p, base):                                          # the product repeats the secret: hidden in the report, and pointed out
        quote, rec = go(p, base, ask=lambda q: "s3cret-value")
        assert rec["status"] == "succeeded" and "s3cret-value" not in json.dumps(rec) and any("repeats a secret" in x for x in pb.rule_findings(quote, rec)[1])
    with product("branch") as (p, base):
        quote, rec = go(p, base)
        bugs, review = pb.rule_findings(quote, rec)
        assert bugs == [] and "translate" in review[0]
    with product("loose") as (p, base):                                            # an output nobody can place: not a bug, and not a pass
        quote, rec = go(p, base)
        bugs, review = pb.rule_findings(quote, rec)
        assert bugs == [] and rec["loose"] == ["quote.md"] and any("Write the quote" in x for x in review)


def test_only_steps_behind_the_gate_count_after_a_reject():
    step = lambda i: {"id": i}                                                      # noqa: E731
    flow = {"steps": [step(x) for x in ("a", "gate", "next", "side", "fix")], "edges": [("a", "gate"), ("gate", "next"), ("a", "side"), ("fix", "gate"), ("gate", "fix")]}
    assert pb.guarded(flow, "gate", "fix") == {"next"}                              # not the parallel branch, not the reject path
    assert pb.guarded({"steps": flow["steps"], "edges": []}, "gate") is None


def test_a_login_that_ends_all_the_time_and_a_slow_tester_do_not_lose_the_run():
    import time
    with product("expire") as (p, base):
        quote, rec = go(p, base)
        assert rec["status"] == "succeeded" and sum(c[:2] == ("POST", "/api/auth/login") for c in p.calls) >= 3
    with product() as (p, base):
        quote, rec = go(p, base, ask=lambda q: time.sleep(3) or "EUR", max_s=2)
        assert rec["status"] == "succeeded" and rec["waited"] >= 3


def test_the_login_may_end_any_number_of_times():
    class Ends:                                                                     # every second call finds the login gone
        n = 0

        def call(self, *a):
            self.n += 1
            return {"status": 401 if self.n % 2 else 200, "json": {}, "text": ""}
    tries = []
    c = pb._Lasting(Ends(), lambda: tries.append(1) or True)
    assert all(c.call("GET", "/run")["status"] == 200 for _ in range(30)) and len(tries) == 30


def test_a_call_that_is_really_refused_does_not_sign_in_for_ever():
    class No:
        n = 0

        def call(self, *a):
            return {"status": 401, "json": None, "text": ""}
    tries = []
    c = pb._Lasting(No(), lambda: tries.append(1) or True)
    assert c.call("GET", "/x")["status"] == 401 and c.call("GET", "/x")["status"] == 401 and len(tries) == 3


def test_only_the_last_try_of_an_output_is_judged():
    run = {"steps": [{"node_id": "w", "status": "done"}], "artifacts": [{"id": 1, "node_id": "w", "attempt": 1, "name": "q", "content": "old"}, {"id": 2, "node_id": "w", "attempt": 2, "name": "q", "content": "new"}]}
    steps, loose = pb._collect(None, {}, "r", {"steps": []}, run, {})
    assert "new" in steps[0]["output"] and "old" not in steps[0]["output"] and loose == []


def test_numbers_the_product_does_not_report_are_never_guessed():
    u = pb.usage_of({"status": "done", "usage": {}})
    assert u == {"in": None, "out": None, "cost": None, "model": None} and pb.money(None) == "cost not reported" and pb.tokens(u) == "tokens not reported"
    assert pb.usage_of({"usage": {"prompt_tokens": 5, "completion_tokens": 0, "cost_usd": "0.5"}}) == {"in": 5, "out": 0, "cost": 0.5, "model": None}


def test_wrong_starts_are_refused_and_an_accepted_one_is_a_bug_and_cancelled():
    for bugs, want in (((), []), (("start_open",), ["POST /api/projects/p2/runs without signing in"]), (("start_any",), ["POST /api/projects/p2/runs for a playbook that does not exist"])):
        with product(*bugs) as (p, base):
            body = {"title": "t", "request": "r", "playbook_key": "quote"}
            rows, found = pb.run_negatives(signed(base), Http(base), M, {}, body, PATH)
            assert [c["where"]["endpoint"] for c in found] == want and len(rows) == 5
            assert all(r["status"] == "cancelled" for r in p.runs.values()) and len(p.runs) == len(want)


# ------------------------------------------------------------------ roles
def test_roles_are_compared_and_a_difference_is_a_bug_only_against_confirmed_rules():
    tg = rbac.targets(EPS)
    with product("audit_open") as (p, base):
        main, h = rbac.probe(signed(base), tg), signed(base, fp.VIEWER)
        mine = rbac.probe(h, tg)
        assert mine["GET /api/users"]["is"] == "deny" and mine["GET /api/audit"]["is"] == "allow"
        assert rbac.sure_findings("Viewer", fp.VIEWER[0], main, mine, rbac.identity(h, tg)) == [] and rbac.against_rules("Viewer", None, mine) == []
        deny, lost = rbac.parse_denied("viewer: /audit, /nonsense", {"Viewer": mine})
        assert deny == {"Viewer": {"GET /api/audit": "deny"}} and lost == ["viewer: nonsense"] or lost == ["viewer: /nonsense"]
        found = rbac.against_rules("Viewer", {**{k: v["is"] for k, v in mine.items()}, **deny["Viewer"]}, mine)
        assert keys(found) == ["rbac_too_much"] and found[0]["severity"] == "Critical"
        assert rbac.wrong_password(Http(base), SPEC, fp.VIEWER[0], tg) is None
        gone = {k: {**v, "is": "deny", "http": 404} for k, v in mine.items()}
        assert rbac.against_rules("Viewer", {"GET /api/roles": "allow"}, gone, gone) == [] and keys(rbac.against_rules("Viewer", {"GET /api/roles": "allow"}, gone, main)) == ["rbac_too_little"]
    with product("whoami") as (p, base):
        h = signed(base, fp.VIEWER)
        assert keys(rbac.sure_findings("Viewer", fp.VIEWER[0], {}, {}, rbac.identity(h, tg))) == ["rbac_identity"]


@pytest.mark.parametrize("bug,want", [(None, []), ("role_all", ["rbac_escalation", "rbac_role_saved"]), ("escalation", ["rbac_escalation"])])
def test_a_new_role_gets_exactly_its_permissions_and_its_user_cannot_go_beyond(bug, want):
    with product(*([bug] if bug else [])) as (p, base):
        before, made = json.dumps(p.roles["viewer"]), []
        rows, bugs, review, matrix = rbac.custom_role(signed(base), lambda: Http(base), SPEC, rbac.role_calls(EPS), rbac.targets(EPS), lambda *a: made.append(a[:2]))
        assert keys(bugs) == want and review == [] and json.dumps(p.roles["viewer"]) == before
        assert all(n.startswith("atlas-test-") for _, n in made) and [k for k, _ in made][:2] == ["role", "user"]
        assert matrix["GET /api/users"]["is"] == ("allow" if bug == "role_all" else "deny")


def test_a_second_user_never_gets_the_first_users_login_code(tmp_path, monkeypatch):
    saved = {}
    monkeypatch.setattr(vault.core, "write_env", lambda pairs: saved.update(pairs))
    monkeypatch.setattr(vault.core, "read_env_file", lambda: dict(saved))
    vault.save("p", tmp_path, {"label": "admin key", "kind": "authenticator key", "username": "admin@example.com", "secret": "AAAA"})
    assert vault.find_kind("p", tmp_path, "authenticator key", "viewer@example.com") is None
    assert vault.find_kind("p", tmp_path, "authenticator key", "ADMIN@example.com")["label"] == "admin key" and vault.find_kind("p", tmp_path, "authenticator key")


# ------------------------------------------------------------------ a failure must happen twice
def test_a_failure_that_does_not_repeat_is_not_a_bug(monkeypatch):
    monkeypatch.setattr(studio, "op_detail", lambda *a: None)
    monkeypatch.setattr(studio, "audit", lambda *a, **k: None)
    c = lambda k: {"key": k, "where": {"endpoint": "GET /x"}}                       # noqa: E731
    item, first = {"id": "A", "type": "api", "title": "t"}, lambda *k: {"status": "failed", "summary": "s", "cards": [c(x) for x in k]}      # noqa: E731
    again = []
    monkeypatch.setattr(studio, "_run_item_once", lambda *a: again.pop(0))
    again.append({"status": "passed", "summary": "", "cards": []})
    assert ext.confirm("p", item, {}, None, first("a"))["status"] == "unstable"
    again.append(first("b", "c"))
    res = ext.confirm("p", item, {}, None, first("a", "b"))
    assert res["status"] == "failed" and [x["key"] for x in res["cards"]] == ["b"] and res["cards"][0]["seen"] == "reproduced 2 of 2 times"
    paid = ext.confirm("p", {"id": "P", "type": "playbook", "title": "t", "writes": True}, {}, None, first("a"))       # a paid run is never repeated by itself
    assert paid["status"] == "failed" and "seen once" in paid["cards"][0]["seen"] and not again


# ------------------------------------------------------------------ the whole thing through the chat
def project(monkeypatch, tmp_path, base, answers, judge):
    """A project on the fake platform with its real runner; `answers` = {words of the question's title: option number}."""
    cid, conn = "pb-" + tmp_path.name[-20:], {"id": "x", "name": "Fake", "url": base, "email": fp.ADMIN[0], "safe_hosts": []}
    asked = []

    def choose(c, question, options, lines=None, title="", wait_text=""):
        asked.append(title)
        return next((v for k, v in answers.items() if k in title), None)
    monkeypatch.setattr(studio, "API", types.SimpleNamespace(cdir=lambda c: tmp_path, conn=lambda c: conn, creds=lambda c: fp.ADMIN, save_conn=lambda *a: None, job_state=lambda c: "running"))
    monkeypatch.setattr(studio, "choose", choose)
    monkeypatch.setattr(studio, "_wait", lambda *a, **k: {"cmd": "continue"})
    monkeypatch.setattr(ext, "POLL_S", 0.01)
    monkeypatch.setattr(ext, "brain", judge)
    monkeypatch.setattr(ext, "_request_for", lambda c, p: {"request": REQUEST, "inputs": {}})
    judge.ask = lambda *a, **k: "EUR"
    (tmp_path / "discovery.json").write_text(json.dumps({"endpoints": EPS, "screens": [], "login": SPEC}), encoding="utf-8")
    s = studio.state(cid)
    s["allow_write"] = True
    return cid, s, asked


def progress():
    f = lambda *a: None                                                             # noqa: E731
    f.shot, f.emit = (lambda *a, **k: None), (lambda *a, **k: None)
    return f


@pytest.mark.parametrize("bugs,want", [((), []), (("wrong_total", "definition", "role_all"), ["pb_edge", "pb_gate_role", "pb_wrong_output", "rbac_escalation", "rbac_role_saved"])])
def test_from_detection_to_bug_list(monkeypatch, tmp_path, bugs, want):
    with product(*bugs) as (p, base):
        cid, s, asked = project(monkeypatch, tmp_path, base, {"spend money": 2, "Input for": 1, "Where may": 1, "agent asks": 1, "Needs a decision": 0, "test role": 0}, Judge())
        items = ext.refresh(cid, progress())
        assert [i["id"] for i in items] == ["PB-definitions", "PB-start-negative", "PB-quote", "PB-quote-reject", "RBAC-logins", "RBAC-custom-role"]
        assert not p.runs                                                           # looking for playbooks starts nothing
        studio.run_suite(cid, progress())
        got = {r["item"]: r["status"] for r in s["run"]["results"]}
        assert got["RBAC-logins"] == "skipped" and (set(got.values()) == {"passed", "skipped"}) == (not bugs)
        found = studio.bugs_of(cid)
        assert sorted({b["key"].split(":")[1] for b in found}) == want and all(b["steps"] and b["expected"] and b["actual"] for b in found)
        assert asked.count("Playbook runs: may I spend money?") == 1 and p.foreign["status"] == "pending"
        assert all("/p1/" not in path for m, path, _ in p.calls if m == "POST")      # only the project the tester chose
        assert "Total price" in ext.run_page(cid, "run-1") and len(studio.structured(cid)) == 6


def test_without_consent_nothing_is_started_and_unattended_runs_never_spend(monkeypatch, tmp_path):
    with product() as (p, base):
        cid, s, asked = project(monkeypatch, tmp_path, base, {"spend money": 0}, Judge())
        ext.refresh(cid, progress())
        studio.run_suite(cid, progress(), only=["PB-quote", "PB-start-negative"])
        assert {r["status"] for r in s["run"]["results"]} == {"skipped"} and not p.runs
        monkeypatch.setattr(studio, "unattended", lambda c: True)
        studio.run_suite(cid, progress(), only=["PB-quote"])
        assert not p.runs and len(asked) == 1


def test_two_logins_through_the_chat(monkeypatch, tmp_path):
    saved = {}
    monkeypatch.setattr(vault.core, "write_env", lambda pairs: saved.update(pairs))
    monkeypatch.setattr(vault.core, "read_env_file", lambda: dict(saved))
    with product("audit_open") as (p, base):
        cid, s, asked = project(monkeypatch, tmp_path, base, {"Who may read": 1}, Judge())
        ext.refresh(cid, progress())
        ext.role_login(cid, {"role": "Viewer", "email": fp.VIEWER[0], "password": fp.VIEWER[1]})
        assert fp.VIEWER[1] not in json.dumps(s["msgs"])
        monkeypatch.setattr(ext, "_type", lambda *a: "Viewer: /audit")
        studio.run_suite(cid, progress(), only=["RBAC-logins"])
        found = studio.bugs_of(cid)
        assert [b["key"] for b in found] == ["api:rbac_too_much:GET /api/audit as Viewer"] and "2 of 2" in found[0]["actual"] and asked == ["Who may read what?"]
        p.bugs.clear()                                                              # the product is fixed: the same rules pass without asking again
        studio.run_suite(cid, progress(), only=["RBAC-logins"])
        assert s["run"]["results"][0]["status"] == "passed" and len(asked) == 1 and studio.bugs_of(cid)[0]["status"] == "verified"
