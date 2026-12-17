"""Connecteurs vers la messagerie et l'espace documentaire."""

from __future__ import annotations

from typing import Protocol

from ..config import Settings
from ..models import Email


class MailConnector(Protocol):
    name: str

    def fetch_new(self) -> list[Email]:
        """Renvoie les mails non traités."""

    def mark_processed(self, email_id: str) -> None:
        """Marque le mail comme traité (lu) dans la messagerie."""

    def store_document(self, path: str, content: bytes) -> str:
        """Dépose un document dans l'espace documentaire et renvoie son emplacement."""

    def send_reply(self, email_id: str, recipient: str, subject: str, body: str) -> str:
        """Envoie une réponse validée et renvoie un identifiant de suivi."""


def build_connector(settings: Settings) -> MailConnector:
    if settings.connector == "graph":
        from .graph import GraphConnector

        return GraphConnector(settings)
    from .local import LocalConnector

    return LocalConnector(settings)
