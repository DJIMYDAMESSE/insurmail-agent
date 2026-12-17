import base64

from fastapi.testclient import TestClient

from insurmail_agent.api import create_app


def client(agent) -> TestClient:
    return TestClient(create_app(agent))


def test_endpoints_require_a_valid_key(agent):
    c = client(agent)
    assert c.get("/actions").status_code == 401
    assert c.get("/actions", headers={"X-API-Key": "mauvaise"}).status_code == 401
    # la clé de service (n8n) ne permet pas de valider des réponses
    assert c.get("/actions", headers={"X-API-Key": "cle-service"}).status_code == 401
    assert c.get("/health").status_code == 200


def test_n8n_submission_then_manager_approval(agent, settings):
    c = client(agent)
    payload = {
        "id": "OUTLOOK-42",
        "from_name": "Léa Simon",
        "from_email": "lea.simon@example.com",
        "subject": "Bris de glace sur ma voiture",
        "body": "Bonjour, mon pare-brise a été endommagé le 10/12/2026. Contrat AUT-2024-555001. Léa Simon",
        "received_at": "2026-12-16T09:00:00",
        "attachments": [{"filename": "photo.jpg", "content_base64": base64.b64encode(b"img").decode()}],
    }
    r = c.post("/process", json=payload, headers={"X-API-Key": "cle-service"})
    assert r.status_code == 200
    body = r.json()
    assert body["category"] == "sinistre" and len(body["filed_paths"]) == 1
    assert body["risque"] in {"faible", "moyen", "eleve"}

    again = c.post("/process", json=payload, headers={"X-API-Key": "cle-service"})
    assert again.json()["statut"] == "deja_traite"

    headers = {"X-API-Key": "cle-test"}
    pending = c.get("/actions?status=en_attente", headers=headers).json()
    assert len(pending) == 1
    done = c.post(f"/actions/{pending[0]['id']}/approve", json={}, headers=headers).json()
    assert done["status"] == "executee" and done["decided_by"] == "alice"
    assert c.post(f"/actions/{pending[0]['id']}/approve", json={}, headers=headers).status_code == 409

    metrics = c.get("/metrics", headers=headers).json()
    assert metrics["mails_traites"] == 1 and metrics["taux_acceptation_brouillons"] == 1.0
    assert c.get("/audit", headers=headers).json()["integre"] is True


def test_dashboard_is_served(agent):
    r = client(agent).get("/")
    assert r.status_code == 200 and "InsurMail" in r.text
