"""Brouillons de réponse.

Les réponses sont construites à partir de modèles validés par le métier : l'agent ne rédige
jamais d'engagement contractuel libre. Le brouillon est ensuite relu et validé par un gestionnaire.
"""

from __future__ import annotations

from .models import Analysis, Category, Email
from .rules import FIELD_LABELS, missing_fields

ASSET_LABELS = {
    "auto": "assurance auto",
    "habitation": "assurance habitation",
    "sante": "complémentaire santé",
}

TEMPLATES: dict[Category, str] = {
    Category.SINISTRE: (
        "Nous avons bien reçu votre déclaration de sinistre{contrat_txt}{date_txt}. "
        "Votre dossier a été enregistré et un gestionnaire sinistres va l'étudier."
    ),
    Category.DEVIS: (
        "Nous vous remercions pour votre demande de devis{bien_txt}. "
        "Un conseiller va préparer une proposition adaptée à votre situation."
    ),
    Category.RECLAMATION: (
        "Nous avons bien reçu votre réclamation{contrat_txt} et nous vous prions de nous excuser "
        "pour la gêne occasionnée. Elle est transmise à notre service réclamations, qui vous répondra "
        "dans un délai maximum de deux mois."
    ),
    Category.RESILIATION: (
        "Nous accusons réception de votre demande de résiliation{contrat_txt}. "
        "Un gestionnaire va vérifier les conditions applicables à votre contrat et vous confirmera "
        "la date d'effet par écrit."
    ),
    Category.ATTESTATION: (
        "Nous avons bien reçu votre demande d'attestation{contrat_txt}. "
        "Le document vous sera adressé après vérification de votre dossier."
    ),
    Category.AUTRE: ("Nous avons bien reçu votre message et nous le transmettons au service concerné."),
}


def build_reply(email: Email, analysis: Analysis) -> tuple[str, str]:
    data = analysis.data
    values = {
        "contrat_txt": f" concernant le contrat {data.numero_contrat}" if data.numero_contrat else "",
        "date_txt": f", pour un événement survenu le {_fr_date(data.date_evenement)}" if data.date_evenement else "",
        "bien_txt": f" ({ASSET_LABELS.get(data.type_bien, data.type_bien)})" if data.type_bien else "",
    }
    first_name = email.sender_name.split()[0] if email.sender_name else ""
    greeting = f"Bonjour {first_name}," if first_name else "Bonjour,"
    lines = [greeting, "", TEMPLATES[analysis.category].format(**values)]

    missing = missing_fields(analysis)
    if missing:
        asked = ", ".join(FIELD_LABELS[f] for f in missing)
        lines += ["", f"Afin de traiter votre demande, merci de nous préciser {asked}."]
    if data.urgence and analysis.category == Category.SINISTRE:
        lines += ["", "Votre demande a été identifiée comme prioritaire."]

    lines += ["", "Bien cordialement,", "Le service clients"]
    subject = email.subject if email.subject.lower().startswith("re:") else f"RE: {email.subject}"
    return subject, "\n".join(lines)


def _fr_date(iso: str | None) -> str:
    if not iso:
        return ""
    year, month, day = iso.split("-")
    return f"{day}/{month}/{year}"
