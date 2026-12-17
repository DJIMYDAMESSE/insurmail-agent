"""Connecteur local : simule Outlook et SharePoint avec des dossiers.

- Boîte de réception : fichiers JSON dans data/sample_emails/
- SharePoint : dossier output/sharepoint/
- Envois : fichiers texte dans output/outbox/
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from ..config import Settings
from ..models import Attachment, Email


class LocalConnector:
    name = "local"

    def __init__(self, settings: Settings) -> None:
        self.inbox = settings.local_inbox_dir
        self.attachments = settings.local_attachments_dir
        self.sharepoint = settings.local_sharepoint_dir
        self.outbox = settings.local_outbox_dir
        self._done: set[str] = set()

    def fetch_new(self) -> list[Email]:
        emails = []
        for file in sorted(self.inbox.glob("*.json")):
            email = load_email_file(file, self.attachments)
            if email.id not in self._done:
                emails.append(email)
        return emails

    def mark_processed(self, email_id: str) -> None:
        self._done.add(email_id)

    def store_document(self, path: str, content: bytes) -> str:
        target = self.sharepoint / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
        return str(target.as_posix())

    def send_reply(self, email_id: str, recipient: str, subject: str, body: str) -> str:
        self.outbox.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        target = self.outbox / f"{stamp}_{email_id}.txt"
        target.write_text(f"À : {recipient}\nObjet : {subject}\n\n{body}\n", encoding="utf-8")
        return str(target.as_posix())


def load_email_file(file: Path, attachments_dir: Path) -> Email:
    raw = json.loads(file.read_text(encoding="utf-8"))
    attachments = []
    for name in raw.get("attachments", []):
        path = attachments_dir / name
        content = path.read_bytes() if path.exists() else b""
        attachments.append(Attachment(filename=name, content=content))
    return Email(
        id=raw["id"],
        sender_name=raw.get("from_name", ""),
        sender_email=raw["from_email"],
        subject=raw["subject"],
        body=raw["body"],
        received_at=datetime.fromisoformat(raw["received_at"]),
        attachments=attachments,
    )
