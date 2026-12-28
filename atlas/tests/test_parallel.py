"""Read-only tests run in helper browsers that share the main browser's sign-in; results still arrive in order, failures are re-run by the main browser."""
import sys
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import fake_public  # noqa: E402
import studio  # noqa: E402


def _flow(i, path, text):
    return {"id": f"S{i}", "type": "flow", "title": f"Scenario {i}", "area": "Shop", "steps": [{"do": "goto", "value": path}, {"do": "expect_text", "value": text}]}


def _job():
    return type("P", (), {"__call__": lambda s, m: None, "emit": lambda s, e: None, "shot": lambda s, *a: None})()


def test_helpers_share_the_sign_in_keep_the_order_and_never_report_alone(tmp_path, monkeypatch):
    srv, base = fake_public.start(login=True)
    cid = tmp_path.name
    saved = {"id": cid, "name": "Shop", "url": base, "email": "tester", "cred_prefix": ""}
    studio.API = types.SimpleNamespace(cdir=lambda c: tmp_path, conn=lambda c: dict(saved), save_conn=lambda c, pw="": saved.update(c), creds=lambda c: ("tester", "pw-1"))
    studio.ST.pop(cid, None)
    suite = [_flow(1, "/products", "Lamps and chairs"), _flow(2, "/contact", "Contact"), _flow(3, "/products", "Products"),
             _flow(4, "/", "Home"), _flow(5, "/contact", "This text is not on the page"), _flow(6, "/products", "Lamps and chairs")]
    s = studio.state(cid)
    s["suite"], s["allow_write"], s["parallel"] = suite, False, 2
    ran_by_main = []
    real = studio._run_item
    monkeypatch.setattr(studio, "_run_item", lambda c, item, ctx, p: ran_by_main.append(item["id"]) or real(c, item, ctx, p))
    monkeypatch.setattr(studio, "_diagnose", lambda *a, **k: {"verdict": "product_bug", "plain": "text missing"})
    monkeypatch.setattr(studio, "_wait", lambda c: {"cmd": "continue"})                 # the tester presses Continue at the problem
    try:
        studio.run_suite(cid, _job())
    finally:
        srv.shutdown()
    res = studio.state(cid)["run"]["results"]
    assert [r["item"] for r in res] == ["S1", "S2", "S3", "S4", "S5", "S6"]                # in suite order, as always
    assert {r["item"]: r["status"] for r in res} == {"S1": "passed", "S2": "passed", "S3": "passed", "S4": "passed", "S5": "failed", "S6": "passed"}
    assert "S5" in ran_by_main                                                        # a failure is always run (again) by the main browser
    assert len(ran_by_main) < 6                                                       # the helpers did real work (signed in with the shared session)
    assert any("extra browsers" in (m.get("text") or "") for m in studio.state(cid)["msgs"])


def test_parallel_zero_means_one_at_a_time(tmp_path):
    cid = tmp_path.name
    studio.API = types.SimpleNamespace(cdir=lambda c: tmp_path, conn=lambda c: {"id": cid}, creds=lambda c: ("a", "b"))
    studio.ST.pop(cid, None)
    studio.state(cid)["parallel"] = 0
    assert studio.parallel_workers(cid) == 0
    studio.state(cid)["parallel"] = 99
    assert studio.parallel_workers(cid) == studio.PARALLEL_MAX
