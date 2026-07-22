"""Gmail service — send + read as GMAIL_SENDER via a Google service account
with domain-wide delegation (see fleetvault_agents/README.md §setup).

Inert without configuration: is_configured() is False until GOOGLE_SA_JSON +
GMAIL_SENDER exist, deliver() raises GmailUnavailable, and list_replies()
returns []. The Google client libraries are imported lazily so the package
works (and tests run) without them installed.
"""

from __future__ import annotations

import base64
import json
from email.mime.text import MIMEText
from typing import List, Optional

from .. import config

SCOPES_SEND = ["https://www.googleapis.com/auth/gmail.send"]
SCOPES_READ = ["https://www.googleapis.com/auth/gmail.readonly"]


class GmailUnavailable(RuntimeError):
    pass


def is_configured() -> bool:
    return bool(config.google_sa_json_b64() and config.gmail_sender())


def build_mime(to: str, subject: str, body: str,
               sender: Optional[str] = None, reply_to: Optional[str] = None) -> str:
    """Plain-text RFC 2822 message, base64url-encoded for the Gmail API."""
    msg = MIMEText(body, "plain", "utf-8")
    msg["To"] = to
    msg["From"] = sender or config.gmail_sender()
    msg["Subject"] = subject
    if reply_to:
        msg["Reply-To"] = reply_to
    return base64.urlsafe_b64encode(msg.as_bytes()).decode("ascii")


def _service(scopes: List[str]):
    if not is_configured():
        raise GmailUnavailable("set GOOGLE_SA_JSON and GMAIL_SENDER to enable Gmail")
    try:
        from google.oauth2 import service_account
        from googleapiclient.discovery import build
    except ImportError as exc:
        raise GmailUnavailable(
            "Google client libraries not installed (pip install "
            "google-api-python-client google-auth)") from exc
    info = json.loads(base64.b64decode(config.google_sa_json_b64()))
    creds = (service_account.Credentials
             .from_service_account_info(info, scopes=scopes)
             .with_subject(config.gmail_sender()))
    return build("gmail", "v1", credentials=creds, cache_discovery=False)


def deliver(to: str, subject: str, body: str) -> str:
    """Raw transport: send one message, return the Gmail message id.

    This function performs NO approval-gating of its own — it must only ever
    be reached through an approved, registered irreversible tool.
    """
    service = _service(SCOPES_SEND)
    raw = build_mime(to, subject, body)
    result = (service.users().messages()
              .send(userId="me", body={"raw": raw}).execute())
    return result.get("id", "")


def list_replies(since_epoch_s: Optional[int] = None, max_results: int = 50) -> List[dict]:
    """Inbound replies to the sending mailbox: [{gmail_id, from_email, subject,
    body}]. Empty list when Gmail isn't configured (perception degrades, the
    agent still runs)."""
    if not is_configured():
        return []
    service = _service(SCOPES_READ)
    query = "in:inbox -category:promotions"
    if since_epoch_s:
        query += " after:%d" % int(since_epoch_s)
    listing = (service.users().messages()
               .list(userId="me", q=query, maxResults=max_results).execute())
    replies = []
    for stub in listing.get("messages", []):
        msg = (service.users().messages()
               .get(userId="me", id=stub["id"], format="full").execute())
        headers = {h["name"].lower(): h["value"]
                   for h in msg.get("payload", {}).get("headers", [])}
        replies.append({
            "gmail_id": stub["id"],
            "from_email": _address_only(headers.get("from", "")),
            "subject": headers.get("subject", ""),
            "body": _plain_body(msg.get("payload", {})),
        })
    return replies


def _address_only(from_header: str) -> str:
    if "<" in from_header and ">" in from_header:
        return from_header.split("<", 1)[1].split(">", 1)[0].strip().lower()
    return from_header.strip().lower()


def _plain_body(payload: dict) -> str:
    if payload.get("mimeType") == "text/plain":
        data = payload.get("body", {}).get("data", "")
        if data:
            return base64.urlsafe_b64decode(data + "===").decode("utf-8", "replace")
    for part in payload.get("parts", []) or []:
        text = _plain_body(part)
        if text:
            return text
    return ""
