"""Connecteur Microsoft 365 (Outlook + SharePoint) via l'API Microsoft Graph.

Authentification « application » (client credentials) avec une inscription d'application Entra ID.
Permissions d'application minimales à accorder (principe du moindre privilège) :
- Mail.ReadWrite et Mail.Send, limitées à la seule boîte partagée grâce à une
  Application Access Policy Exchange (New-ApplicationAccessPolicy) ;
- Sites.Selected, avec un accès en écriture accordé uniquement au site SharePoint du courrier.
"""

from __future__ import annotations

import base64
import re
import time
from datetime import datetime
from urllib.parse import quote

import httpx

from ..config import Settings
from ..models import Attachment, Email

GRAPH = "https://graph.microsoft.com/v1.0"


class GraphConnector:
    name = "graph"

    def __init__(self, settings: Settings, client: httpx.Client | None = None) -> None:
        missing = [
            k
            for k in (
                "ms_tenant_id",
                "ms_client_id",
                "ms_client_secret",
                "ms_mailbox",
                "ms_sharepoint_site_id",
            )
            if not getattr(settings, k)
        ]
        if missing:
            raise ValueError(f"Configuration Microsoft Graph incomplète : {', '.join(missing)}")
        self.s = settings
        self.http = client or httpx.Client(timeout=30)
        self._token: str | None = None
        self._token_exp = 0.0

    # -- authentification ------------------------------------------------------
    def _headers(self) -> dict[str, str]:
        if not self._token or time.time() > self._token_exp - 60:
            resp = self.http.post(
                f"https://login.microsoftonline.com/{self.s.ms_tenant_id}/oauth2/v2.0/token",
                data={
                    "client_id": self.s.ms_client_id,
                    "client_secret": self.s.ms_client_secret,
                    "scope": "https://graph.microsoft.com/.default",
                    "grant_type": "client_credentials",
                },
            )
            resp.raise_for_status()
            payload = resp.json()
            self._token = payload["access_token"]
            self._token_exp = time.time() + int(payload.get("expires_in", 3600))
        return {"Authorization": f"Bearer {self._token}"}

    def _mailbox(self) -> str:
        return f"{GRAPH}/users/{quote(self.s.ms_mailbox)}"

    # -- lecture -------------------------------------------------------------
    def fetch_new(self) -> list[Email]:
        resp = self.http.get(
            f"{self._mailbox()}/mailFolders/inbox/messages",
            headers=self._headers(),
            params={
                "$filter": "isRead eq false",
                "$top": "25",
                "$select": "id,subject,from,receivedDateTime,body,hasAttachments",
                "$orderby": "receivedDateTime asc",
            },
        )
        resp.raise_for_status()
        emails = []
        for msg in resp.json().get("value", []):
            sender = (msg.get("from") or {}).get("emailAddress", {})
            emails.append(
                Email(
                    id=msg["id"],
                    sender_name=sender.get("name", ""),
                    sender_email=sender.get("address", ""),
                    subject=msg.get("subject") or "",
                    body=_html_to_text((msg.get("body") or {}).get("content", "")),
                    received_at=datetime.fromisoformat(msg["receivedDateTime"].replace("Z", "+00:00")),
                    attachments=self._attachments(msg["id"]) if msg.get("hasAttachments") else [],
                )
            )
        return emails

    def _attachments(self, message_id: str) -> list[Attachment]:
        resp = self.http.get(f"{self._mailbox()}/messages/{message_id}/attachments", headers=self._headers())
        resp.raise_for_status()
        out = []
        for att in resp.json().get("value", []):
            if att.get("@odata.type") == "#microsoft.graph.fileAttachment":
                out.append(
                    Attachment(
                        filename=att["name"],
                        content_type=att.get("contentType", "application/octet-stream"),
                        content=base64.b64decode(att.get("contentBytes", "")),
                    )
                )
        return out

    def mark_processed(self, email_id: str) -> None:
        resp = self.http.patch(f"{self._mailbox()}/messages/{email_id}", headers=self._headers(), json={"isRead": True})
        resp.raise_for_status()

    # -- SharePoint ------------------------------------------------------------
    def store_document(self, path: str, content: bytes) -> str:
        full = f"{self.s.ms_sharepoint_root}/{path}".strip("/")
        resp = self.http.put(
            f"{GRAPH}/sites/{self.s.ms_sharepoint_site_id}/drive/root:/{quote(full)}:/content",
            headers=self._headers(),
            content=content,
        )
        resp.raise_for_status()
        return resp.json().get("webUrl", full)

    # -- envoi -----------------------------------------------------------------
    def send_reply(self, email_id: str, recipient: str, subject: str, body: str) -> str:
        draft = self.http.post(f"{self._mailbox()}/messages/{email_id}/createReply", headers=self._headers())
        draft.raise_for_status()
        draft_id = draft.json()["id"]
        patch = self.http.patch(
            f"{self._mailbox()}/messages/{draft_id}",
            headers=self._headers(),
            json={"subject": subject, "body": {"contentType": "Text", "content": body}},
        )
        patch.raise_for_status()
        sent = self.http.post(f"{self._mailbox()}/messages/{draft_id}/send", headers=self._headers())
        sent.raise_for_status()
        return draft_id


def _html_to_text(html: str) -> str:
    text = re.sub(r"<(br|/p|/div)\s*/?>", "\n", html, flags=re.I)
    text = re.sub(r"<[^>]+>", "", text)
    for entity, char in {
        "&nbsp;": " ",
        "&amp;": "&",
        "&lt;": "<",
        "&gt;": ">",
        "&#39;": "'",
        "&quot;": '"',
    }.items():
        text = text.replace(entity, char)
    return re.sub(r"\n{3,}", "\n\n", text).strip()
