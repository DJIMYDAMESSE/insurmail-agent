from insurmail_agent.privacy import mask_pii, unmask


def test_masks_all_personal_data_types():
    text = (
        "Je suis Jean Dupont, joignable au 06 12 34 56 78 ou à jean.dupont@example.com. "
        "IBAN FR76 3000 6000 0112 3456 7890 189, plaque AB-123-CD, NIR 1 85 05 75 123 456 78."
    )
    result = mask_pii(text, ["Jean Dupont"])
    for value in [
        "Jean Dupont",
        "06 12 34 56 78",
        "jean.dupont@example.com",
        "FR76 3000",
        "AB-123-CD",
        "1 85 05 75 123 456 78",
    ]:
        assert value not in result.text
    assert {"[NOM_1]", "[TEL_1]", "[EMAIL_1]", "[IBAN_1]", "[PLAQUE_1]", "[NIR_1]"} <= set(result.mapping)


def test_same_value_gets_same_token_and_unmask_restores_text():
    text = "Appelez le 0612345678. Je répète : 0612345678."
    result = mask_pii(text)
    assert result.text.count("[TEL_1]") == 2
    assert unmask(result.text, result.mapping) == text


def test_contract_numbers_are_kept():
    result = mask_pii("Contrat HAB-2025-004512")
    assert "HAB-2025-004512" in result.text
    assert result.count == 0
