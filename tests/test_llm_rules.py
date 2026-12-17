from datetime import datetime

from insurmail_agent.llm import MockLLM, _parse_llm_json, extract_with_rules
from insurmail_agent.models import Analysis, Category, Email, ExtractedData
from insurmail_agent.rules import attachment_path, quality_issues, risk_level


def test_extraction_of_contract_date_amount_and_asset():
    data = extract_with_rules("Dégât des eaux le 12/12/2026, contrat HAB-2025-004512, devis de 2 350,50 €.")
    assert data.numero_contrat == "HAB-2025-004512"
    assert data.date_evenement == "2026-12-12"
    assert data.montant == 2350.50
    assert data.type_bien == "habitation"


def test_textual_date_and_urgency():
    data = extract_with_rules("Accident le 3 mars 2026, c'est urgent, ma voiture est immobilisée.")
    assert data.date_evenement == "2026-03-03"
    assert data.urgence is True
    assert data.type_bien == "auto"


def test_mock_classifies_each_category():
    llm = MockLLM()
    cases = {
        "Je souhaite résilier mon contrat": Category.RESILIATION,
        "Demande de devis pour assurer ma maison": Category.DEVIS,
        "Pouvez-vous m'envoyer une attestation ?": Category.ATTESTATION,
        "Je conteste cette décision, c'est inacceptable": Category.RECLAMATION,
        "Ma voiture a été endommagée dans un accident": Category.SINISTRE,
        "Bonjour, une simple question": Category.AUTRE,
    }
    for text, expected in cases.items():
        assert llm.analyze("Message", text).category == expected, text


def test_parse_llm_json_tolerates_text_around_json_and_unknown_category():
    raw = 'Voici : {"category": "inconnue", "confidence": 0.7, "summary": "x", "data": {"montant": 10, "foo": 1}}'
    analysis = _parse_llm_json(raw, 100, 20)
    assert analysis.category == Category.AUTRE
    assert analysis.data.montant == 10
    assert analysis.total_tokens == 120


def _analysis(category: Category, **data) -> Analysis:
    return Analysis(category=category, confidence=0.9, summary="", data=ExtractedData(**data))


def _email(**kw) -> Email:
    base = dict(id="X", sender_email="a@example.com", subject="s", body="b", received_at=datetime(2026, 12, 14))
    return Email(**{**base, **kw})


def test_quality_rules_flag_missing_fields_and_future_claim_date():
    issues = quality_issues(_email(), _analysis(Category.SINISTRE, date_evenement="2027-01-01", type_bien="auto"))
    assert "champ manquant : numero_contrat" in issues
    assert any("postérieure" in i for i in issues)


def test_future_date_is_normal_for_termination():
    issues = quality_issues(
        _email(),
        _analysis(Category.RESILIATION, numero_contrat="HAB-2023-077201", date_evenement="2027-01-31"),
    )
    assert issues == []


def test_filing_rule_builds_structured_path():
    path = attachment_path(
        _email(), _analysis(Category.SINISTRE, numero_contrat="AUT-2025-220415"), "Constat amiable (1).pdf"
    )
    assert path == "sinistre/2026/AUT-2025-220415/2026-12-14_sinistre_AUT-2025-220415_Constat_amiable_1_.pdf"


def test_risk_levels():
    assert risk_level(_analysis(Category.RESILIATION), [], 5000)[0] == "eleve"
    assert risk_level(_analysis(Category.SINISTRE, montant=8000), [], 5000)[0] == "eleve"
    assert risk_level(_analysis(Category.SINISTRE, urgence=True), [], 5000)[0] == "moyen"
    assert risk_level(_analysis(Category.DEVIS), [], 5000)[0] == "faible"
