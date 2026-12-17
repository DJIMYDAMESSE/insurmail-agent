"""Règles métier : qualité des données, classement des pièces jointes, niveau de risque."""

from __future__ import annotations

import re
import unicodedata
from datetime import datetime

from .models import Analysis, Category, Email

# Champs obligatoires par type de demande (règles de qualité)
REQUIRED_FIELDS: dict[Category, list[str]] = {
    Category.SINISTRE: ["numero_contrat", "date_evenement", "type_bien"],
    Category.RECLAMATION: ["numero_contrat"],
    Category.RESILIATION: ["numero_contrat"],
    Category.ATTESTATION: ["numero_contrat"],
    Category.DEVIS: ["type_bien"],
    Category.AUTRE: [],
}

FIELD_LABELS = {
    "numero_contrat": "le numéro de contrat",
    "date_evenement": "la date de l'événement",
    "type_bien": "le type de bien concerné (véhicule, habitation...)",
    "montant": "le montant",
}

ALLOWED_EXTENSIONS = {".pdf", ".jpg", ".jpeg", ".png", ".docx", ".xlsx", ".txt", ".eml"}
MAX_ATTACHMENT_MB = 15


def missing_fields(analysis: Analysis) -> list[str]:
    return [f for f in REQUIRED_FIELDS[analysis.category] if getattr(analysis.data, f) in (None, "")]


def quality_issues(email: Email, analysis: Analysis) -> list[str]:
    issues = [f"champ manquant : {f}" for f in missing_fields(analysis)]
    # Une date future est normale pour une résiliation (date d'effet), pas pour un sinistre.
    if analysis.data.date_evenement and analysis.category == Category.SINISTRE:
        try:
            event = datetime.strptime(analysis.data.date_evenement, "%Y-%m-%d")
            if event.date() > email.received_at.date():
                issues.append("date de l'événement postérieure à la réception du mail")
        except ValueError:
            issues.append("date de l'événement illisible")
    if analysis.confidence < 0.6:
        issues.append("classification peu sûre : à vérifier")
    for att in email.attachments:
        ext = "." + att.filename.rsplit(".", 1)[-1].lower() if "." in att.filename else ""
        if ext not in ALLOWED_EXTENSIONS:
            issues.append(f"pièce jointe refusée (format) : {att.filename}")
        elif len(att.content) > MAX_ATTACHMENT_MB * 1024 * 1024:
            issues.append(f"pièce jointe trop volumineuse : {att.filename}")
    return issues


def slugify(value: str) -> str:
    value = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
    value = re.sub(r"[^\w.-]+", "_", value).strip("_")
    return value[:80] or "fichier"


def attachment_path(email: Email, analysis: Analysis, filename: str) -> str:
    """Règle de classement : <type>/<année>/<contrat>/<date>_<type>_<contrat>_<fichier>."""
    contract = analysis.data.numero_contrat or "SANS-CONTRAT"
    day = email.received_at.strftime("%Y-%m-%d")
    name = f"{day}_{analysis.category.value}_{contract}_{slugify(filename)}"
    return f"{analysis.category.value}/{email.received_at.year}/{contract}/{name}"


def is_filable(filename: str, size: int) -> bool:
    ext = "." + filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    return ext in ALLOWED_EXTENSIONS and size <= MAX_ATTACHMENT_MB * 1024 * 1024


def risk_level(analysis: Analysis, issues: list[str], high_amount: float) -> tuple[str, list[str]]:
    """Évalue le risque d'une réponse. Toute réponse attend une validation humaine ;
    le niveau de risque sert à prioriser la file de validation."""
    reasons: list[str] = []
    if analysis.category in (Category.RESILIATION, Category.RECLAMATION):
        label = "résiliation" if analysis.category == Category.RESILIATION else "réclamation"
        reasons.append(f"{label} : engagement juridique ou relation client sensible")
    if analysis.data.montant and analysis.data.montant >= high_amount:
        reasons.append(f"montant élevé ({analysis.data.montant:,.0f} €)".replace(",", " "))
    if analysis.data.urgence:
        reasons.append("demande urgente")
    if issues:
        reasons.append("contrôles qualité non satisfaits")
    if any(r.startswith(("résiliation", "réclamation", "montant")) for r in reasons):
        return "eleve", reasons
    if reasons:
        return "moyen", reasons
    return "faible", ["réponse standard"]
