"""Email delivery and retrieval.

Two implementations:

* :class:`FileEmailClient` writes ``.eml`` files to an outbox directory and
  reads ``.eml`` files from an inbox directory.  It needs no credentials, so it
  is used for demos and tests.
* :class:`ImapSmtpEmailClient` speaks real SMTP (send) and IMAP (read).

Both expose the same small interface so the rest of the system is agnostic.
"""

from __future__ import annotations

import email
import imaplib
import smtplib
from dataclasses import dataclass, field
from email.header import decode_header, make_header
from email.message import EmailMessage as PyEmailMessage
from email.utils import formataddr, parsedate_to_datetime
from pathlib import Path
from typing import Protocol

from .config import Settings
from .models import EmailMessage


@dataclass
class OutgoingEmail:
    to: str
    subject: str
    body: str
    from_addr: str = ""
    from_name: str = ""
    attachments: list[str] = field(default_factory=list)  # file paths


class EmailClient(Protocol):
    def send(self, message: OutgoingEmail) -> str: ...

    def fetch(self, folder: str = "INBOX", limit: int = 25) -> list[EmailMessage]: ...


def _decode(value: str | None) -> str:
    if not value:
        return ""
    try:
        return str(make_header(decode_header(value)))
    except Exception:
        return value


def _html_to_text(html: str) -> str:
    import re

    text = re.sub(r"(?is)<(script|style).*?>.*?</\1>", " ", html)
    text = re.sub(r"(?i)<br\s*/?>", "\n", text)
    text = re.sub(r"(?i)</p>", "\n\n", text)
    text = re.sub(r"<[^>]+>", "", text)
    text = re.sub(r"&nbsp;", " ", text)
    text = re.sub(r"&amp;", "&", text)
    text = re.sub(r"[ \t]+", " ", text)
    return re.sub(r"\n\s*\n\s*\n+", "\n\n", text).strip()


def _extract_body(msg: email.message.Message) -> str:
    if msg.is_multipart():
        for part in msg.walk():
            ctype = part.get_content_type()
            disp = str(part.get("Content-Disposition") or "")
            if "attachment" in disp:
                continue
            if ctype == "text/plain":
                payload = part.get_payload(decode=True) or b""
                return payload.decode(part.get_content_charset() or "utf-8", errors="replace")
        for part in msg.walk():
            if part.get_content_type() == "text/html":
                payload = part.get_payload(decode=True) or b""
                return _html_to_text(payload.decode(part.get_content_charset() or "utf-8", errors="replace"))
        return ""
    payload = msg.get_payload(decode=True) or b""
    text = payload.decode(msg.get_content_charset() or "utf-8", errors="replace")
    return _html_to_text(text) if msg.get_content_type() == "text/html" else text


def _to_email_message(raw: bytes, uid: str, folder: str) -> EmailMessage:
    msg = email.message_from_bytes(raw)
    date = ""
    if msg.get("Date"):
        try:
            date = parsedate_to_datetime(msg.get("Date")).isoformat()
        except Exception:
            date = str(msg.get("Date"))
    return EmailMessage(
        uid=uid,
        folder=folder,
        from_addr=_decode(msg.get("From")),
        to_addr=_decode(msg.get("To")),
        subject=_decode(msg.get("Subject")),
        date=date,
        body=_extract_body(msg),
        thread_id=str(msg.get("Message-ID") or ""),
    )


class FileEmailClient:
    """Credential-free email backed by directories of ``.eml`` files."""

    def __init__(self, settings: Settings):
        self.settings = settings
        settings.outbox_dir.mkdir(parents=True, exist_ok=True)
        settings.inbox_dir.mkdir(parents=True, exist_ok=True)

    def send(self, message: OutgoingEmail) -> str:
        msg = PyEmailMessage()
        msg["From"] = formataddr((message.from_name or self.settings.email_sender_name or "Freelance Agent",
                                  message.from_addr or self.settings.email_address or "agent@localhost"))
        msg["To"] = message.to
        msg["Subject"] = message.subject
        msg.set_content(message.body)
        for path in message.attachments:
            p = Path(path)
            if not p.exists():
                continue
            data = p.read_bytes()
            maintype = "application"
            subtype = "octet-stream"
            if p.suffix.lower() == ".pdf":
                maintype, subtype = "application", "pdf"
            elif p.suffix.lower() in {".txt", ".md"}:
                maintype, subtype = "text", "plain"
            msg.add_attachment(data, maintype=maintype, subtype=subtype, filename=p.name)
        from .models import slugify
        from .models import utcnow

        stamp = utcnow().replace(":", "").replace("-", "")
        path = self.settings.outbox_dir / f"{stamp}-{slugify(message.to)}-{slugify(message.subject)}.eml"
        path.write_bytes(bytes(msg))
        return str(path)

    def fetch(self, folder: str = "INBOX", limit: int = 25) -> list[EmailMessage]:
        out: list[EmailMessage] = []
        files = sorted(self.settings.inbox_dir.glob("*.eml"), key=lambda p: p.stat().st_mtime, reverse=True)
        for path in files[:limit]:
            raw = path.read_bytes()
            out.append(_to_email_message(raw, uid=path.name, folder=folder))
        return out


class ImapSmtpEmailClient:
    def __init__(self, settings: Settings):
        self.settings = settings

    def send(self, message: OutgoingEmail) -> str:
        s = self.settings
        if not (s.smtp_host and s.smtp_user and s.smtp_password):
            raise RuntimeError("SMTP is not configured (SMTP_HOST/SMTP_USER/SMTP_PASSWORD).")
        msg = PyEmailMessage()
        msg["From"] = formataddr((message.from_name or s.email_sender_name or s.email_address,
                                  message.from_addr or s.email_address))
        msg["To"] = message.to
        msg["Subject"] = message.subject
        msg.set_content(message.body)
        for path in message.attachments:
            p = Path(path)
            if not p.exists():
                continue
            data = p.read_bytes()
            subtype = "pdf" if p.suffix.lower() == ".pdf" else "octet-stream"
            msg.add_attachment(data, maintype="application", subtype=subtype, filename=p.name)

        if s.smtp_port == 465:
            server = smtplib.SMTP_SSL(s.smtp_host, s.smtp_port, timeout=30)
        else:
            server = smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=30)
            if s.smtp_tls:
                server.starttls()
        with server:
            server.login(s.smtp_user, s.smtp_password)
            server.send_message(msg)
        return f"smtp:{message.to}"

    def fetch(self, folder: str = "INBOX", limit: int = 25) -> list[EmailMessage]:
        s = self.settings
        if not (s.imap_host and s.imap_user and s.imap_password):
            raise RuntimeError("IMAP is not configured (IMAP_HOST/IMAP_USER/IMAP_PASSWORD).")
        out: list[EmailMessage] = []
        conn = imaplib.IMAP4_SSL(s.imap_host, s.imap_port, timeout=30)
        try:
            conn.login(s.imap_user, s.imap_password)
            conn.select(folder or s.imap_folder)
            typ, data = conn.search(None, "UNSEEN")
            if typ != "OK":
                return []
            uids = data[0].split()[-limit:]
            for uid in reversed(uids):
                typ, msg_data = conn.fetch(uid, "(RFC822)")
                if typ != "OK" or not msg_data or not isinstance(msg_data[0], tuple):
                    continue
                raw = msg_data[0][1]
                out.append(_to_email_message(raw, uid=uid.decode(), folder=folder or s.imap_folder))
        finally:
            try:
                conn.logout()
            except Exception:
                pass
        return out


def build_email_client(settings: Settings) -> EmailClient:
    if (settings.email_delivery or "file").lower() == "smtp" and settings.smtp_host:
        return ImapSmtpEmailClient(settings)
    return FileEmailClient(settings)
