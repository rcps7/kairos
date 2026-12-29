import imaplib
import logging
import smtplib
import ssl
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from email.utils import formatdate

from kairos import config

logger = logging.getLogger(__name__)


class EmailClient:
    """IMAP/SMTP email access. Only acts on explicit user request."""

    def __init__(self):
        self._config = config.load_config().get("email", {})

    def _require_config(self, smtp: bool = False):
        needed = ("email", "password", "smtp_host" if smtp else "imap_host")
        if any(not self._config.get(k) for k in needed):
            raise RuntimeError(
                "Email is not configured. Add email settings via the GUI menu."
            )

    def read_mail(self, limit: int = 10) -> list:
        self._require_config()
        c = self._config
        messages = []
        ctx = ssl.create_default_context()
        with imaplib.IMAP4_SSL(c["imap_host"], int(c.get("imap_port", 993)),
                               ssl_context=ctx) as M:
            M.login(c["email"], c["password"])
            M.select("INBOX")
            typ, data = M.search(None, "ALL")
            if typ != "OK" or not data[0]:
                return []
            ids = data[0].split()[-limit:]
            for num in reversed(ids):
                typ, msg_data = M.fetch(num, "(RFC822)")
                if typ != "OK":
                    continue
                raw = msg_data[0][1]
                msg = email_message_from_bytes(raw)
                messages.append({
                    "from": msg.get("From", ""),
                    "subject": msg.get("Subject", ""),
                    "date": msg.get("Date", ""),
                    "body": extract_text_body(msg),
                })
        return messages

    def send_mail(self, to: str, subject: str, body: str) -> bool:
        self._require_config(smtp=True)
        c = self._config
        msg = MIMEMultipart()
        msg["From"] = c["email"]
        msg["To"] = to
        msg["Subject"] = subject
        msg["Date"] = formatdate(localtime=True)
        msg.attach(MIMEText(body, "plain", "utf-8"))
        ctx = ssl.create_default_context()
        with smtplib.SMTP_SSL(c["smtp_host"], int(c.get("smtp_port", 465)),
                              context=ctx) as S:
            S.login(c["email"], c["password"])
            S.sendmail(c["email"], [to], msg.as_string())
        return True


def email_message_from_bytes(raw: bytes):
    from email import message_from_bytes
    return message_from_bytes(raw)


def extract_text_body(msg) -> str:
    try:
        if msg.is_multipart():
            for part in msg.walk():
                if part.get_content_type() == "text/plain":
                    payload = part.get_payload(decode=True)
                    if payload is not None:
                        return payload.decode(part.get_content_charset() or "utf-8",
                                              errors="replace")
                    return str(part.get_payload() or "")
            for part in msg.walk():
                if part.get_content_maintype() == "text":
                    payload = part.get_payload(decode=True)
                    if payload is not None:
                        return payload.decode(part.get_content_charset() or "utf-8",
                                              errors="replace")
            return ""
        payload = msg.get_payload(decode=True)
        if payload is not None:
            return payload.decode(msg.get_content_charset() or "utf-8", errors="replace")
        return str(msg.get_payload() or "")
    except Exception:
        return ""
