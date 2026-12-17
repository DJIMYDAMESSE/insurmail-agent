"""Protection des données personnelles (RGPD).

Avant tout envoi à un LLM externe, les données personnelles directement identifiantes
sont remplacées par des jetons ([EMAIL_1], [TEL_1]...). La table de correspondance reste
en local : elle sert uniquement à réinsérer les valeurs dans le brouillon de réponse.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# L'ordre compte : les motifs les plus spécifiques passent en premier.
PII_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("IBAN", re.compile(r"\bFR\d{2}(?:\s?[0-9A-Z]{4}){5}\s?[0-9A-Z]{3}\b")),
    ("NIR", re.compile(r"\b[12]\s?\d{2}\s?(?:0[1-9]|1[0-2])\s?\d{2}\s?\d{3}\s?\d{3}\s?\d{2}\b")),
    ("EMAIL", re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b")),
    ("TEL", re.compile(r"(?:\+33\s?|0)[1-9](?:[\s.-]?\d{2}){4}\b")),
    ("PLAQUE", re.compile(r"\b[A-Z]{2}-\d{3}-[A-Z]{2}\b")),
]


@dataclass
class MaskResult:
    text: str
    mapping: dict[str, str] = field(default_factory=dict)

    @property
    def count(self) -> int:
        return len(self.mapping)


def mask_pii(text: str, extra_values: list[str] | None = None) -> MaskResult:
    """Remplace les données personnelles par des jetons et renvoie la correspondance."""
    mapping: dict[str, str] = {}
    reverse: dict[str, str] = {}
    counters: dict[str, int] = {}

    def token_for(kind: str, value: str) -> str:
        if value in reverse:
            return reverse[value]
        counters[kind] = counters.get(kind, 0) + 1
        token = f"[{kind}_{counters[kind]}]"
        mapping[token] = value
        reverse[value] = token
        return token

    # Valeurs connues (ex. nom de l'expéditeur), masquées avant les motifs génériques
    for value in sorted({v for v in (extra_values or []) if v and len(v) > 2}, key=len, reverse=True):
        if value in text:
            text = text.replace(value, token_for("NOM", value))

    for kind, pattern in PII_PATTERNS:
        text = pattern.sub(lambda m, k=kind: token_for(k, m.group(0)), text)

    return MaskResult(text=text, mapping=mapping)


def unmask(text: str, mapping: dict[str, str]) -> str:
    for token, value in mapping.items():
        text = text.replace(token, value)
    return text
