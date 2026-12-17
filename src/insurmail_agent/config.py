"""Configuration chargée depuis les variables d'environnement (fichier .env)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()


def _env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


def _parse_keys(raw: str) -> dict[str, str]:
    """Format : "cle1:alice,cle2:bob" -> {"cle1": "alice", "cle2": "bob"}."""
    keys: dict[str, str] = {}
    for item in filter(None, (part.strip() for part in raw.split(","))):
        key, _, user = item.partition(":")
        if key:
            keys[key] = user or "gestionnaire"
    return keys


# Temps de traitement manuel estimé par type de mail (minutes), pour calculer le temps gagné.
DEFAULT_MANUAL_MINUTES = {
    "sinistre": 12.0,
    "devis": 8.0,
    "reclamation": 15.0,
    "resiliation": 10.0,
    "attestation": 5.0,
    "autre": 4.0,
}


@dataclass
class Settings:
    # Modes : "local" (démo sur des fichiers) ou "graph" (Outlook + SharePoint via Microsoft Graph)
    connector: str = field(default_factory=lambda: _env("CONNECTOR", "local"))
    # LLM : "mock" (règles locales, sans clé), "openai" ou "anthropic"
    llm_provider: str = field(default_factory=lambda: _env("LLM_PROVIDER", "mock"))
    llm_model: str = field(default_factory=lambda: _env("LLM_MODEL", ""))
    # Coût en euros pour 1 000 tokens (entrée + sortie), pour le suivi des coûts d'usage
    llm_cost_per_1k_tokens: float = field(default_factory=lambda: float(_env("LLM_COST_PER_1K_TOKENS", "0.002")))

    # Mode local
    local_inbox_dir: Path = field(default_factory=lambda: Path(_env("LOCAL_INBOX_DIR", "data/sample_emails")))
    local_attachments_dir: Path = field(default_factory=lambda: Path(_env("LOCAL_ATTACHMENTS_DIR", "data/attachments")))
    local_sharepoint_dir: Path = field(default_factory=lambda: Path(_env("LOCAL_SHAREPOINT_DIR", "output/sharepoint")))
    local_outbox_dir: Path = field(default_factory=lambda: Path(_env("LOCAL_OUTBOX_DIR", "output/outbox")))

    # Microsoft Graph (mode "graph")
    ms_tenant_id: str = field(default_factory=lambda: _env("MS_TENANT_ID"))
    ms_client_id: str = field(default_factory=lambda: _env("MS_CLIENT_ID"))
    ms_client_secret: str = field(default_factory=lambda: _env("MS_CLIENT_SECRET"))
    ms_mailbox: str = field(default_factory=lambda: _env("MS_MAILBOX"))
    ms_sharepoint_site_id: str = field(default_factory=lambda: _env("MS_SHAREPOINT_SITE_ID"))
    ms_sharepoint_root: str = field(default_factory=lambda: _env("MS_SHAREPOINT_ROOT", "Courrier entrant"))

    # Stockage, sécurité et règles métier
    db_path: Path = field(default_factory=lambda: Path(_env("DB_PATH", "output/insurmail.db")))
    approver_keys: dict[str, str] = field(
        default_factory=lambda: _parse_keys(_env("APPROVER_KEYS", "demo-key:gestionnaire.demo"))
    )
    service_key: str = field(default_factory=lambda: _env("SERVICE_KEY", "service-demo-key"))
    high_amount_threshold: float = field(default_factory=lambda: float(_env("HIGH_AMOUNT_THRESHOLD", "5000")))
    auto_file_attachments: bool = field(default_factory=lambda: _env("AUTO_FILE_ATTACHMENTS", "true").lower() == "true")
    manual_minutes: dict[str, float] = field(default_factory=lambda: dict(DEFAULT_MANUAL_MINUTES))
    # Temps de relecture humaine d'un brouillon (minutes), déduit du temps gagné
    review_minutes: float = field(default_factory=lambda: float(_env("REVIEW_MINUTES", "1.5")))


def get_settings() -> Settings:
    return Settings()
