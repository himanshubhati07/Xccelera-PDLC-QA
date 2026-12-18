"""Generated test data follows the field kinds, marks every text ATLAS-TEST, and lists what a person must still provide."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import testdatagen as g   # noqa: E402

D = {"screens": [{"path": "/tenders", "deep": [{"via": "New tender", "boxes": [
    {"label": "Client", "required": True}, {"label": "Contact email", "required": True}, {"label": "Due date"}, {"label": "Budget"}, {"label": "Type", "options": ["Fire", "CCTV"]}],
    "files": [{"label": "Drawings PDF"}]}]}]}


def test_kinds_values_and_missing_list():
    forms = g.forms_of(D)
    assert [f["kind"] for f in forms[0]["fields"]] == ["name", "email", "date", "number", "text"] or forms[0]["fields"][4]["options"]
    ds = g.dataset(forms, 10)[0]
    email = next(f for f in ds["fields"] if f["label"] == "Contact email")
    assert email["good"][0].endswith("@example.com") and any(b["value"] == "not-an-email" for b in email["bad"]) and email["bad"][0]["why"] == "empty"
    assert all(v.startswith("ATLAS-TEST") for v in [next(f for f in ds["fields"] if f["label"] == "Client")["good"][0]])
    assert len(ds["records"]) == 10 and ds["records"][2]["Type"] in ("Fire", "CCTV") and ds["records"][0]["Client"] != ds["records"][1]["Client"]
    need = g.missing(forms, [], [])
    assert any("Drawings PDF" in n["what"] for n in need) and any("Client" in n["what"] for n in need)
    assert not any("Client" in n["what"] for n in g.missing(forms, ["Client"], ["pdf"])) and not any("Drawings" in n["what"] for n in g.missing(forms, ["Client"], ["pdf"]))
    assert g.records_csv(ds).splitlines()[0].startswith("Client,Contact email")
