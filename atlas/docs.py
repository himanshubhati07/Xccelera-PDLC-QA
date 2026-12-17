"""Read the text out of the documents a tester uploads (pdf, docx, md, txt, csv, json, html)."""
import re
import zipfile
from pathlib import Path

LIMIT = 400_000


def read_doc(path):
    p = Path(path)
    ext = p.suffix.lower()
    if ext == ".pdf":
        from pypdf import PdfReader
        return "\n".join((pg.extract_text() or "") for pg in PdfReader(str(p)).pages)[:LIMIT]
    if ext == ".docx":
        with zipfile.ZipFile(p) as z:
            xml = z.read("word/document.xml").decode("utf8", "ignore")
        xml = re.sub(r"</w:p>", "\n", xml)
        return re.sub(r"<[^>]+>", "", xml)[:LIMIT]
    raw = p.read_bytes().decode("utf8", "ignore")
    if ext in (".html", ".htm"):
        raw = re.sub(r"<(script|style)[\s\S]*?</\1>", " ", raw)
        raw = re.sub(r"<[^>]+>", " ", raw)
    return raw[:LIMIT]


def pack(docs, cap=60_000):
    """Join documents for one AI call, every document getting a fair share of the space."""
    if not docs:
        return ""
    share = max(4000, cap // len(docs))
    return "\n\n".join(f"=== DOCUMENT: {d['name']} ===\n{d['text'][:share]}" for d in docs)
