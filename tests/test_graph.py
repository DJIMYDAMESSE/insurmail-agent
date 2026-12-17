"""Test du connecteur Microsoft Graph avec un faux serveur (aucun appel réseau)."""

import base64

import httpx
import pytest

from insurmail_agent.connectors.graph import GraphConnector, _html_to_text


def make_connector(settings, handler):
    settings.ms_tenant_id = "tenant"
    settings.ms_client_id = "client"
    settings.ms_client_secret = "secret"
    settings.ms_mailbox = "courrier@cabinet.example"
    settings.ms_sharepoint_site_id = "site-123"
    return GraphConnector(settings, client=httpx.Client(transport=httpx.MockTransport(handler)))


def test_fetch_file_and_reply(settings):
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path))
        path = request.url.path
        if "oauth2" in path:
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 3600})
        assert request.headers["Authorization"] == "Bearer tok"
        if path.endswith("/mailFolders/inbox/messages"):
            return httpx.Response(
                200,
                json={
                    "value": [
                        {
                            "id": "m1",
                            "subject": "Sinistre",
                            "receivedDateTime": "2026-12-16T08:00:00Z",
                            "from": {"emailAddress": {"name": "Léa Simon", "address": "lea@example.com"}},
                            "body": {"content": "<p>Bonjour&nbsp;!</p><p>Contrat AUT-2024-555001</p>"},
                            "hasAttachments": True,
                        }
                    ]
                },
            )
        if path.endswith("/m1/attachments"):
            return httpx.Response(
                200,
                json={
                    "value": [
                        {
                            "@odata.type": "#microsoft.graph.fileAttachment",
                            "name": "constat.pdf",
                            "contentType": "application/pdf",
                            "contentBytes": base64.b64encode(b"%PDF").decode(),
                        }
                    ]
                },
            )
        if request.method == "PUT" and "/drive/root:" in path:
            assert request.content == b"%PDF"
            return httpx.Response(201, json={"webUrl": "https://sharepoint.example/constat.pdf"})
        if path.endswith("/createReply"):
            return httpx.Response(201, json={"id": "draft1"})
        if request.method == "PATCH":
            return httpx.Response(200, json={})
        if path.endswith("/draft1/send"):
            return httpx.Response(202)
        return httpx.Response(404)

    conn = make_connector(settings, handler)
    emails = conn.fetch_new()
    assert len(emails) == 1
    email = emails[0]
    assert email.sender_name == "Léa Simon" and "AUT-2024-555001" in email.body
    assert email.attachments[0].content == b"%PDF"

    assert conn.store_document("sinistre/2026/x/constat.pdf", b"%PDF").startswith("https://")
    assert conn.send_reply("m1", "lea@example.com", "RE: Sinistre", "Bonjour") == "draft1"
    conn.mark_processed("m1")
    # un seul jeton demandé pour toute la session
    assert sum(1 for _, p in calls if "oauth2" in p) == 1


def test_missing_configuration_is_explicit(settings):
    with pytest.raises(ValueError, match="incomplète"):
        GraphConnector(settings)


def test_html_to_text():
    assert _html_to_text("<div>Ligne 1<br>Ligne&nbsp;2</div>") == "Ligne 1\nLigne 2"
