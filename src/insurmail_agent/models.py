"""Modèles de données de l'agent."""

from __future__ import annotations

from datetime import datetime
from enum import Enum

from pydantic import BaseModel, Field


class Category(str, Enum):
    SINISTRE = "sinistre"
    DEVIS = "devis"
    RECLAMATION = "reclamation"
    RESILIATION = "resiliation"
    ATTESTATION = "attestation"
    AUTRE = "autre"


class Attachment(BaseModel):
    filename: str
    content_type: str = "application/octet-stream"
    content: bytes = b""


class Email(BaseModel):
    id: str
    sender_name: str = ""
    sender_email: str
    subject: str
    body: str
    received_at: datetime
    attachments: list[Attachment] = Field(default_factory=list)


class ExtractedData(BaseModel):
    numero_contrat: str | None = None
    date_evenement: str | None = None  # format AAAA-MM-JJ
    montant: float | None = None
    type_bien: str | None = None  # habitation, auto, santé...
    urgence: bool = False


class Analysis(BaseModel):
    category: Category
    confidence: float = Field(ge=0.0, le=1.0)
    summary: str
    data: ExtractedData
    prompt_tokens: int = 0
    completion_tokens: int = 0

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens


class ActionStatus(str, Enum):
    PENDING = "en_attente"
    APPROVED = "validee"
    REJECTED = "refusee"
    DONE = "executee"


class ProposedAction(BaseModel):
    """Action proposée par l'agent. Les actions sensibles attendent une validation humaine."""

    id: int | None = None
    email_id: str
    kind: str  # "send_reply"
    category: Category
    risk: str  # "faible", "moyen", "eleve"
    reasons: list[str] = Field(default_factory=list)
    recipient: str
    subject: str
    draft_body: str
    status: ActionStatus = ActionStatus.PENDING
    created_at: datetime = Field(default_factory=datetime.now)


class ProcessingResult(BaseModel):
    email_id: str
    category: Category
    confidence: float
    summary: str
    data: ExtractedData
    quality_issues: list[str]
    filed_paths: list[str]
    action_id: int | None
    tokens: int
    cost_eur: float
    duration_s: float
