"""Analyse des e-mails par un grand modèle de langage.

Trois fournisseurs sont disponibles :
- "mock" : règles locales (mots-clés + expressions régulières). Aucune clé API, idéal pour la démo et les tests.
- "openai" : API OpenAI (sortie JSON).
- "anthropic" : API Anthropic Claude (sortie JSON).

Le LLM ne reçoit que le texte masqué (voir privacy.py).
"""

from __future__ import annotations

import json
import re
import unicodedata
from typing import Protocol

from .models import Analysis, Category, ExtractedData

SYSTEM_PROMPT = """Tu es un assistant de gestion du courrier d'un cabinet d'assurance.
On te donne l'objet et le corps d'un e-mail client. Les données personnelles ont été remplacées
par des jetons comme [NOM_1] ou [TEL_1] : conserve ces jetons tels quels, n'invente aucune valeur.

Réponds UNIQUEMENT avec un objet JSON de la forme :
{
  "category": "sinistre" | "devis" | "reclamation" | "resiliation" | "attestation" | "autre",
  "confidence": nombre entre 0 et 1,
  "summary": "résumé factuel en une phrase",
  "data": {
    "numero_contrat": "texte ou null",
    "date_evenement": "AAAA-MM-JJ ou null",
    "montant": nombre ou null,
    "type_bien": "auto" | "habitation" | "sante" | "autre" | null,
    "urgence": true | false
  }
}
Règles : "sinistre" = déclaration d'un dommage, accident, vol ou dégât ; "devis" = demande de tarif ou de
nouvelle assurance ; "reclamation" = mécontentement, contestation ou litige ; "resiliation" = demande
d'arrêt d'un contrat ; "attestation" = demande d'un justificatif ou d'une attestation. Si une information
est absente, mets null."""


class LLMClient(Protocol):
    name: str

    def analyze(self, subject: str, body: str) -> Analysis: ...


def _estimate_tokens(text: str) -> int:
    return max(1, len(text) // 4)


def _norm(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.lower())
    return "".join(c for c in text if not unicodedata.combining(c))


# ---------------------------------------------------------------------------
# Fournisseur "mock" : règles locales
# ---------------------------------------------------------------------------

KEYWORDS: dict[Category, list[str]] = {
    Category.SINISTRE: [
        "sinistre",
        "accident",
        "degat",
        "degats",
        "vol ",
        "cambriol",
        "inond",
        "incendie",
        "fuite",
        "bris de glace",
        "collision",
        "constat",
        "endommag",
        "choc",
        "grele",
    ],
    Category.DEVIS: [
        "devis",
        "tarif",
        "souscrire",
        "souscription",
        "proposition",
        "assurer mon",
        "assurer ma",
        "cotisation pour",
        "combien couterait",
        "nouveau contrat",
    ],
    Category.RECLAMATION: [
        "reclamation",
        "mecontent",
        "inadmissible",
        "conteste",
        "contestation",
        "litige",
        "toujours pas",
        "aucune reponse",
        "relance",
        "inacceptable",
        "mediateur",
        "plainte",
    ],
    Category.RESILIATION: [
        "resilier",
        "resiliation",
        "mettre fin",
        "loi hamon",
        "ne plus etre assure",
        "arret de mon contrat",
        "fin de mon contrat",
        "chatel",
    ],
    Category.ATTESTATION: [
        "attestation",
        "justificatif",
        "certificat d'assurance",
        "carte verte",
        "memo vehicule",
        "releve d'information",
    ],
}

MONTHS = {
    "janvier": 1,
    "fevrier": 2,
    "mars": 3,
    "avril": 4,
    "mai": 5,
    "juin": 6,
    "juillet": 7,
    "aout": 8,
    "septembre": 9,
    "octobre": 10,
    "novembre": 11,
    "decembre": 12,
}

CONTRACT_RE = re.compile(r"\b([A-Z]{3}-\d{4}-\d{6})\b")
DATE_NUM_RE = re.compile(r"\b(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})\b")
DATE_TXT_RE = re.compile(r"\b(\d{1,2})(?:er)?\s+(" + "|".join(MONTHS) + r")\s+(\d{4})\b")
AMOUNT_RE = re.compile(r"(\d{1,3}(?:[  .]\d{3})*(?:,\d{1,2})?|\d+(?:,\d{1,2})?)\s?(?:€|euros?\b|eur\b)")
URGENT_WORDS = [
    "urgent",
    "urgence",
    "au plus vite",
    "immediatement",
    "rapidement",
    "des que possible",
    "inonde",
    "plus d'eau",
    "sans vehicule",
]
ASSET_WORDS = {
    "auto": ["voiture", "vehicule", "auto ", "automobile", "moto", "scooter", "pare-brise", "bris de glace"],
    "habitation": [
        "habitation",
        "logement",
        "appartement",
        "maison",
        "degat des eaux",
        "degats des eaux",
        "cambriol",
        "multirisque",
    ],
    "sante": ["sante", "mutuelle", "hospitalisation", "remboursement de soins", "complementaire"],
}


def _parse_amount(raw: str) -> float:
    cleaned = raw.replace(" ", "").replace(" ", "")
    if "," in cleaned:
        cleaned = cleaned.replace(".", "").replace(",", ".")
    else:
        cleaned = cleaned.replace(".", "")
    return float(cleaned)


def extract_with_rules(text: str) -> ExtractedData:
    norm = _norm(text)
    data = ExtractedData()
    if m := CONTRACT_RE.search(text):
        data.numero_contrat = m.group(1)
    if m := DATE_NUM_RE.search(text):
        day, month, year = (int(x) for x in m.groups())
        if 1 <= day <= 31 and 1 <= month <= 12:
            data.date_evenement = f"{year:04d}-{month:02d}-{day:02d}"
    elif m := DATE_TXT_RE.search(norm):
        day, month_name, year = m.groups()
        data.date_evenement = f"{int(year):04d}-{MONTHS[month_name]:02d}-{int(day):02d}"
    amounts = [_parse_amount(a) for a in AMOUNT_RE.findall(text)]
    if amounts:
        data.montant = max(amounts)
    for asset, words in ASSET_WORDS.items():
        if any(w in norm for w in words):
            data.type_bien = asset
            break
    data.urgence = any(w in norm for w in URGENT_WORDS)
    return data


class MockLLM:
    """Classifieur par règles : sert de référence et permet de tout tester sans clé API."""

    name = "mock"

    def analyze(self, subject: str, body: str) -> Analysis:
        text = f"{subject}\n{body}"
        norm = _norm(text)
        subject_norm = _norm(subject)
        scores: dict[Category, float] = {}
        for category, words in KEYWORDS.items():
            score = sum(1.0 for w in words if w in norm)
            score += sum(1.5 for w in words if w in subject_norm)  # l'objet pèse plus lourd
            scores[category] = score
        best = max(scores, key=lambda c: scores[c])
        total = sum(scores.values())
        if scores[best] == 0:
            category, confidence = Category.AUTRE, 0.4
        else:
            category, confidence = best, round(min(0.97, 0.5 + 0.5 * scores[best] / total), 2)
        summary = f"Demande de type « {category.value} » : {subject.strip()}"
        output = json.dumps({"category": category.value, "summary": summary})
        return Analysis(
            category=category,
            confidence=confidence,
            summary=summary,
            data=extract_with_rules(text),
            prompt_tokens=_estimate_tokens(SYSTEM_PROMPT + text),
            completion_tokens=_estimate_tokens(output),
        )


# ---------------------------------------------------------------------------
# Fournisseurs externes
# ---------------------------------------------------------------------------


def _parse_llm_json(raw: str, prompt_tokens: int, completion_tokens: int) -> Analysis:
    match = re.search(r"\{.*\}", raw, re.S)
    if not match:
        raise ValueError(f"Réponse LLM sans JSON : {raw[:200]}")
    payload = json.loads(match.group(0))
    try:
        category = Category(payload.get("category", "autre"))
    except ValueError:
        category = Category.AUTRE
    data = ExtractedData(**{k: v for k, v in (payload.get("data") or {}).items() if k in ExtractedData.model_fields})
    return Analysis(
        category=category,
        confidence=float(payload.get("confidence", 0.5)),
        summary=str(payload.get("summary", "")),
        data=data,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
    )


class OpenAILLM:
    name = "openai"

    def __init__(self, model: str = "") -> None:
        from openai import OpenAI  # import optionnel

        self.client = OpenAI()
        self.model = model or "gpt-4o-mini"

    def analyze(self, subject: str, body: str) -> Analysis:
        response = self.client.chat.completions.create(
            model=self.model,
            temperature=0,
            response_format={"type": "json_object"},
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": f"Objet : {subject}\n\n{body}"},
            ],
        )
        usage = response.usage
        return _parse_llm_json(
            response.choices[0].message.content or "",
            usage.prompt_tokens if usage else 0,
            usage.completion_tokens if usage else 0,
        )


class AnthropicLLM:
    name = "anthropic"

    def __init__(self, model: str = "") -> None:
        import anthropic  # import optionnel

        self.client = anthropic.Anthropic()
        self.model = model or "claude-haiku-4-5"

    def analyze(self, subject: str, body: str) -> Analysis:
        response = self.client.messages.create(
            model=self.model,
            max_tokens=600,
            temperature=0,
            system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": f"Objet : {subject}\n\n{body}"}],
        )
        raw = "".join(block.text for block in response.content if getattr(block, "type", "") == "text")
        return _parse_llm_json(raw, response.usage.input_tokens, response.usage.output_tokens)


def build_llm(provider: str, model: str = "") -> LLMClient:
    provider = (provider or "mock").lower()
    if provider == "openai":
        return OpenAILLM(model)
    if provider == "anthropic":
        return AnthropicLLM(model)
    return MockLLM()
