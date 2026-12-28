"""Nothing Atlas says or makes may assume one kind of product: the words come from the site, the sample files from the field they are for."""
import io
import re
import sys
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import agents            # noqa: E402
import studio            # noqa: E402


def test_sample_files_follow_the_field():
    head = lambda label: agents.sample_file("csv", label)[1].decode().splitlines()                    # noqa: E731
    assert head("Import contacts")[0] == "Name,Email,Phone" and head("Product list")[0] == "SKU,Name,Price,Quantity" and head("Bill of quantities (BOQ)")[0] == "Item,Description,Qty,Unit"
    assert head("Your file")[0] == "Name,Description,Quantity,Date"
    assert {len(head(x)) for x in ("Import contacts", "Products", "BOQ", "Bank statement", "Anything")} == {agents.SAMPLE_ROWS + 1}, "the row check relies on this"
    name, data, mime = agents.sample_file("jpg", "Profile photo")
    from PIL import Image
    assert name.endswith(".jpg") and mime == "image/jpeg" and Image.open(io.BytesIO(data)).format == "JPEG", "a field that takes only .jpg must get a real one"
    assert [agents.pick_format("", x) for x in ("Profile photo", "Import CSV", "Import contacts", "Contract")] == ["png", "csv", "xlsx", "pdf"]
    for label in ("Contract", "Import contacts"):
        for fmt in ("txt", "json", "csv"):
            assert not re.search(r"tender|boq|quantities|camera", agents.sample_file(fmt, label)[1].decode(), re.I)


def test_messages_use_the_words_of_the_site(tmp_path, monkeypatch):
    said, cid = [], "gen1"
    monkeypatch.setattr(studio, "say", lambda c, text, kind="text", **k: said.append(" ".join([text, k.get("title", ""), *map(str, k.get("lines") or []), *[b["label"] for b in k.get("buttons") or []]])))
    monkeypatch.setattr(studio, "op_detail", lambda c, t: said.append(t))
    monkeypatch.setattr(studio, "API", types.SimpleNamespace(cdir=lambda c: tmp_path, conn=lambda c: {"id": c, "name": "Shop", "url": "https://x.test"}))
    entry = {"id": "E1", "kind": "workflow", "tab": "Orders › detail", "path": "/orders/1", "files": [], "stages": [], "trigger": {"text": ""}}
    monkeypatch.setattr(studio, "_entry", lambda c, e: (entry, {"screens": []}))
    monkeypatch.setattr(studio, "find_workflow_pages", lambda *a, **k: [])
    monkeypatch.setattr(studio, "create_test_record", lambda *a, **k: "")
    ctx = {"c": {"url": "https://x.test"}, "email": "a", "pw": "b", "d": {"screens": []}}
    studio._exec_workflow(cid, {"id": "W", "entry": "E1"}, ctx, None)
    studio.state(cid)["wf_resume"] = True
    out = studio._exec_workflow(cid, {"id": "W", "entry": "E1"}, ctx, None)
    text = " ".join(said + [out["summary"]])
    assert "test order" in text and "no order made by Atlas" in text and "tender" not in text.lower(), text


def test_no_product_name_is_left_in_what_the_tester_or_the_ai_reads():
    root = Path(studio.__file__).parent
    for f in ("studio.py", "agents.py", "agentrun.py", "studio_ext.py", "explorer.py", "explorer_ext.py", "ui/index.html", "ui/chat.js", "ui/manual.js"):
        for n, line in enumerate((root / f).read_text(encoding="utf-8").splitlines(), 1):
            code = re.sub(r"(^|\s)#.*|(^|\s)//.*", "", line)
            if re.search(r"\btenders?\b|\bELV\b|xccelera", code, re.I) and "(?:Tender|Tender page" not in code:
                assert '"""' in code or re.match(r"\s*(verify|\"\"\"|A button|something|The page)", code), f"{f}:{n}: {line.strip()[:160]}"


def test_another_owners_api_is_tested_only_after_a_yes(tmp_path, monkeypatch):
    said, saved = [], {"id": "o1", "name": "Shop", "url": "https://shop.com"}
    monkeypatch.setattr(studio, "say", lambda c, text, kind="text", **k: said.append((text, k.get("buttons") or [])))
    monkeypatch.setattr(studio, "audit", lambda *a: None)
    monkeypatch.setattr(studio, "API", types.SimpleNamespace(cdir=lambda c: tmp_path, conn=lambda c: saved, save_conn=lambda c, *a: saved.update(c)))
    d = {"other_hosts": {"api.elsewhere.io": {"calls": 3, "example": "GET /v1/items"}}}
    studio.save_json(tmp_path / "discovery.json", d)
    studio.ask_other_hosts("o1", d)
    assert [b["host"] for b in said[0][1]] == ["api.elsewhere.io"] * 2 and "api_hosts" not in saved, "asked, not assumed"
    assert not studio.answer_other_host("o1", "evil.example", True) and "api_hosts" not in saved, "only a host the site really used"
    studio.answer_other_host("o1", "api.elsewhere.io", True)
    assert saved["api_hosts"] == ["api.elsewhere.io"]
    said.clear()
    studio.ask_other_hosts("o1", d)
    assert not said, "never asked twice"
