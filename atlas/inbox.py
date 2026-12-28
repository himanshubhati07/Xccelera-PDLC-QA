"""A test mailbox that Atlas can READ, for the parts of a site that send e-mail: a sign-in code sent by e-mail, the
"verify your e-mail" message after a sign-up, a password-reset message.

The tester saves it in the Credentials tab as kind “test inbox”: the address as the user name and an app password as the
secret (Gmail / Outlook / Yahoo / Zoho: an “app password”; a company mail server: its normal password). Atlas only reads
(IMAP, the mailbox opened read-only): it never sends, deletes or marks anything.

Plus-addressing (name+tag@domain) gives every sign-up test a new address that still arrives in the same mailbox.
"""
import email
import email.utils
import html
import imaplib
import re
import time
from email.header import decode_header, make_header

HOSTS = {"gmail.com": "imap.gmail.com", "googlemail.com": "imap.gmail.com", "outlook.com": "outlook.office365.com", "hotmail.com": "outlook.office365.com",
         "live.com": "outlook.office365.com", "office365.com": "outlook.office365.com", "yahoo.com": "imap.mail.yahoo.com", "zoho.com": "imap.zoho.com",
         "zohomail.in": "imap.zoho.in", "icloud.com": "imap.mail.me.com", "me.com": "imap.mail.me.com"}

CODE_NEAR = re.compile(r"(?:code|otp|pin|passcode|verification|one.?time|security)[^0-9]{0,60}?(?<!\d)(\d{4,8})(?!\d)", re.I | re.S)
CODE_ANY = re.compile(r"(?<![\d#])(\d{6})(?![\d])")
LINK = re.compile(r"https?://[^\s\"'<>)\]]+", re.I)
LINK_WORDS = re.compile(r"verif|confirm|activat|token|magic|validate|reset|login|sign.?in|auth", re.I)


def split_address(entry_username):
    """“qa@corp.com” or “qa@corp.com via imap.corp.com” -> (address, imap host)."""
    m = re.match(r"\s*([^\s]+@[^\s]+?)(?:\s+via\s+([\w.-]+(?::\d+)?))?\s*$", entry_username or "")
    if not m:
        raise ValueError("The test inbox needs an e-mail address as its user name (for example qa.atlas@gmail.com).")
    addr, host = m.group(1), m.group(2)
    dom = addr.rsplit("@", 1)[1].lower()
    return addr, host or HOSTS.get(dom) or f"imap.{dom}"


def plus(address, tag):
    """name+tag@domain: a fresh address that still lands in this mailbox."""
    name, dom = address.split("@", 1)
    return f"{name.split('+', 1)[0]}+{re.sub(r'[^A-Za-z0-9]', '', tag)[:20]}@{dom}"


def _text(msg):
    """The readable text of a message (plain text, else the HTML without tags), plus the links found in it."""
    plain, rich = [], []
    for part in msg.walk() if msg.is_multipart() else [msg]:
        ctype = part.get_content_type()
        if part.get_filename() or ctype not in ("text/plain", "text/html"):
            continue
        try:
            body = part.get_payload(decode=True).decode(part.get_content_charset() or "utf-8", "replace")
        except Exception:                                                  # noqa: BLE001
            continue
        (plain if ctype == "text/plain" else rich).append(body)
    raw_html = "\n".join(rich)
    links = [html.unescape(x) for x in re.findall(r'href=["\']([^"\']+)["\']', raw_html, re.I)]
    text = "\n".join(plain) or html.unescape(re.sub(r"<[^>]+>", " ", re.sub(r"(?is)<(script|style).*?</\1>", " ", raw_html)))
    links += LINK.findall(text)
    return re.sub(r"[ \t\r\f\v]+", " ", text), links


def read_message(raw):
    """{"subject", "to", "at", "text", "code", "link"} of one raw e-mail."""
    msg = email.message_from_bytes(raw)
    subject = str(make_header(decode_header(msg.get("Subject", ""))))
    text, links = _text(msg)
    try:
        at = email.utils.parsedate_to_datetime(msg.get("Date")).timestamp()
    except Exception:                                                      # noqa: BLE001
        at = 0
    m = CODE_NEAR.search(subject + "\n" + text) or CODE_ANY.search(subject + "\n" + text)
    link = next((u for u in links if LINK_WORDS.search(u) and not re.search(r"unsubscribe|privacy|terms|facebook|twitter|linkedin|instagram", u, re.I)), "")
    return {"subject": subject, "to": msg.get("To", "") + " " + msg.get("Delivered-To", ""), "at": at, "text": text[:4000], "code": m.group(1) if m else "", "link": link}


def _connect(host, address, password, timeout=30):
    port = 993
    if ":" in host:
        host, port = host.rsplit(":", 1)
        port = int(port)
    box = imaplib.IMAP4_SSL(host, port, timeout=timeout)
    box.login(address, password)
    box.select("INBOX", readonly=True)                                     # read-only: nothing is marked as read or deleted
    return box


def latest(address, password, since, to=None, host=None, limit=15):
    """The newest messages that arrived after `since` (a time.time()), optionally only those sent to `to`. Newest first."""
    host = host or split_address(address)[1]
    box = _connect(host, address, password)
    try:
        day = time.strftime("%d-%b-%Y", time.gmtime(since - 86400))
        typ, data = box.search(None, "SINCE", day)
        ids = (data[0].split() if typ == "OK" and data and data[0] else [])[-limit:]
        out = []
        for i in reversed(ids):
            typ, got = box.fetch(i, "(BODY.PEEK[])")                       # PEEK: the message stays unread
            if typ != "OK" or not got or not isinstance(got[0], tuple):
                continue
            m = read_message(got[0][1])
            if m["at"] and m["at"] < since - 60:
                continue
            if to and to.lower() not in m["to"].lower():
                continue
            out.append(m)
        return out
    finally:
        try:
            box.logout()
        except Exception:                                                  # noqa: BLE001
            pass


def wait_for(address, password, since, want="code", to=None, host=None, timeout=90, every=5, reader=None):
    """Wait until a message with a code (want="code") or a link (want="link") arrives after `since`. Returns the message or None.
    `reader` replaces the mailbox in tests: fn(since, to) -> [messages]."""
    end = time.time() + timeout
    while True:
        try:
            msgs = reader(since, to) if reader else latest(address, password, since, to, host)
        except (imaplib.IMAP4.error, OSError) as exc:
            raise RuntimeError(f"the test inbox could not be read: {str(exc)[:160]}")
        hit = next((m for m in msgs if m.get(want)), None)
        if hit or time.time() >= end:
            return hit
        time.sleep(every)
