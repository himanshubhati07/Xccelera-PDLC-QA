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


HEADING = re.compile(r"^(?:\d+(?:\.\d+)*[.)]?\s+)?[A-Z][A-Za-z0-9 &/,\-()]{2,68}$")


def describe(path, text):
    """What a tester wants to know right after an upload: how much was read, what it covers, and whether the text can be trusted."""
    p = Path(path)
    pages = None
    if p.suffix.lower() == ".pdf":
        try:
            from pypdf import PdfReader
            pages = len(PdfReader(str(p)).pages)
        except Exception:
            pages = None
    heads = []
    for line in (x.strip() for x in text.splitlines()):
        if HEADING.match(line) and not line.endswith(".") and len(line.split()) <= 9 and line not in heads and not line.isdigit():
            heads.append(line)
    chars = len(text.strip())
    warn = ""
    if chars < 300:
        warn = "Almost no text could be read. If this file is a scan or pictures, Atlas can not read it: upload a text version (Word, or a PDF you can select text in)."
    elif pages and chars / pages < 400:
        warn = f"Only about {chars // pages} characters per page could be read. Parts of this file may be images (drawings, scans) that Atlas can not read."
    return {"pages": pages, "chars": chars, "headings": heads[:8], "warn": warn}
