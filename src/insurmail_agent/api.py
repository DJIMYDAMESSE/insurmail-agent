"""API REST et tableau de bord de validation.

Droits d'accès :
- clé « service » (en-tête X-API-Key) : utilisée par n8n pour soumettre des mails ;
- clés « gestionnaire » : consulter la file, valider ou refuser les réponses, voir l'audit.
Chaque décision est enregistrée au nom du gestionnaire authentifié.
"""

from __future__ import annotations

import base64
from datetime import datetime
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from .agent import ActionError, InboxAgent
from .models import Attachment, Email

DASHBOARD = Path(__file__).with_name("dashboard.html")


class IncomingAttachment(BaseModel):
    filename: str
    content_base64: str = ""


class IncomingEmail(BaseModel):
    id: str
    from_name: str = ""
    from_email: str
    subject: str
    body: str
    received_at: datetime | None = None
    attachments: list[IncomingAttachment] = []


class Decision(BaseModel):
    body: str | None = None
    comment: str = ""


def create_app(agent: InboxAgent) -> FastAPI:
    app = FastAPI(
        title="InsurMail Agent",
        version="1.0.0",
        description="Agent IA de traitement des e-mails d'assurance avec validation humaine.",
    )
    settings = agent.settings

    def approver(x_api_key: str = Header(default="")) -> str:
        user = settings.approver_keys.get(x_api_key)
        if not user:
            raise HTTPException(status_code=401, detail="Clé gestionnaire invalide")
        return user

    def service(x_api_key: str = Header(default="")) -> str:
        if x_api_key == settings.service_key:
            return "n8n"
        if x_api_key in settings.approver_keys:
            return settings.approver_keys[x_api_key]
        raise HTTPException(status_code=401, detail="Clé de service invalide")

    @app.get("/", response_class=HTMLResponse, include_in_schema=False)
    def dashboard() -> str:
        return DASHBOARD.read_text(encoding="utf-8")

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok", "connecteur": agent.connector.name, "llm": agent.llm.name}

    @app.post("/process")
    def process(email: IncomingEmail, actor: str = Depends(service)) -> dict:
        if agent.store.is_processed(email.id):
            return {"statut": "deja_traite", "email_id": email.id}
        result = agent.process_email(
            Email(
                id=email.id,
                sender_name=email.from_name,
                sender_email=email.from_email,
                subject=email.subject,
                body=email.body,
                received_at=email.received_at or datetime.now(),
                attachments=[
                    Attachment(filename=a.filename, content=base64.b64decode(a.content_base64 or ""))
                    for a in email.attachments
                ],
            )
        )
        action = agent.store.get_action(result.action_id) if result.action_id else None
        return {
            "statut": "traite",
            "soumis_par": actor,
            "risque": action["risk"] if action else None,
            **result.model_dump(mode="json"),
        }

    @app.post("/process-inbox")
    def process_inbox(actor: str = Depends(service)) -> dict:
        results = agent.process_inbox()
        return {"traites": len(results), "resultats": [r.model_dump(mode="json") for r in results]}

    @app.get("/actions")
    def actions(status: str | None = None, user: str = Depends(approver)) -> list[dict]:
        return agent.store.list_actions(status)

    @app.post("/actions/{action_id}/approve")
    def approve(action_id: int, decision: Decision, user: str = Depends(approver)) -> dict:
        try:
            return agent.approve(action_id, user, decision.body)
        except ActionError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.post("/actions/{action_id}/reject")
    def reject(action_id: int, decision: Decision, user: str = Depends(approver)) -> dict:
        try:
            return agent.reject(action_id, user, decision.comment)
        except ActionError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.get("/emails")
    def emails(user: str = Depends(approver)) -> list[dict]:
        return agent.store.list_processed()

    @app.get("/metrics")
    def metrics(user: str = Depends(approver)) -> dict:
        return agent.store.metrics()

    @app.get("/audit")
    def audit(limit: int = 100, user: str = Depends(approver)) -> dict:
        return {"integre": agent.store.verify_audit_chain(), "evenements": agent.store.list_audit(limit)}

    return app
