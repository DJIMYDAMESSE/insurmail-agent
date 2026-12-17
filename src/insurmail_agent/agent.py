"""Orchestration : du mail entrant à la réponse validée.

Étapes pour chaque mail :
1. masquage des données personnelles (RGPD) ;
2. classification et extraction par le LLM (sur le texte masqué) ;
3. contrôles qualité ;
4. classement automatique des pièces jointes dans SharePoint (action à faible risque) ;
5. brouillon de réponse placé dans la file de validation humaine (action sensible) ;
6. journal d'audit et indicateurs (temps gagné, tokens, coût).
"""

from __future__ import annotations

import logging
import time

from .config import Settings
from .connectors import MailConnector
from .llm import LLMClient
from .models import ActionStatus, Email, ProcessingResult, ProposedAction
from .privacy import mask_pii, unmask
from .replies import build_reply
from .rules import attachment_path, is_filable, quality_issues, risk_level
from .storage import Store

log = logging.getLogger("insurmail")
SYSTEM_ACTOR = "agent"


class ActionError(Exception):
    pass


class InboxAgent:
    def __init__(self, settings: Settings, store: Store, connector: MailConnector, llm: LLMClient) -> None:
        self.settings = settings
        self.store = store
        self.connector = connector
        self.llm = llm

    # -- traitement ------------------------------------------------------------
    def process_inbox(self) -> list[ProcessingResult]:
        results = []
        for email in self.connector.fetch_new():
            if self.store.is_processed(email.id):
                continue
            try:
                results.append(self.process_email(email))
            except Exception as exc:  # un mail en erreur ne bloque pas les suivants
                log.exception("Échec du traitement du mail %s", email.id)
                self.store.audit(SYSTEM_ACTOR, "erreur_traitement", email.id, erreur=str(exc))
        return results

    def process_email(self, email: Email) -> ProcessingResult:
        start = time.perf_counter()
        self.store.audit(SYSTEM_ACTOR, "mail_recu", email.id, pieces_jointes=len(email.attachments))

        masked_subject = mask_pii(email.subject, [email.sender_name])
        masked_body = mask_pii(email.body, [email.sender_name, *email.sender_name.split()])
        pii_count = masked_subject.count + masked_body.count
        self.store.audit(SYSTEM_ACTOR, "donnees_personnelles_masquees", email.id, nombre=pii_count)

        analysis = self.llm.analyze(masked_subject.text, masked_body.text)
        cost = analysis.total_tokens / 1000 * self.settings.llm_cost_per_1k_tokens
        self.store.audit(
            SYSTEM_ACTOR,
            "mail_analyse",
            email.id,
            fournisseur=self.llm.name,
            categorie=analysis.category.value,
            confiance=analysis.confidence,
            tokens=analysis.total_tokens,
        )

        issues = quality_issues(email, analysis)

        filed: list[str] = []
        if self.settings.auto_file_attachments:
            for att in email.attachments:
                if not is_filable(att.filename, len(att.content)):
                    continue
                location = self.connector.store_document(attachment_path(email, analysis, att.filename), att.content)
                filed.append(location)
                self.store.audit(SYSTEM_ACTOR, "piece_jointe_classee", email.id, emplacement=location)

        mapping = {**masked_subject.mapping, **masked_body.mapping}
        subject, body = build_reply(email, analysis)
        risk, reasons = risk_level(analysis, issues, self.settings.high_amount_threshold)
        action = ProposedAction(
            email_id=email.id,
            kind="send_reply",
            category=analysis.category,
            risk=risk,
            reasons=reasons,
            recipient=email.sender_email,
            subject=subject,
            draft_body=unmask(body, mapping),
        )
        action_id = self.store.add_action(action)
        self.store.audit(SYSTEM_ACTOR, "brouillon_soumis_validation", email.id, action_id=action_id, risque=risk)

        self.connector.mark_processed(email.id)
        result = ProcessingResult(
            email_id=email.id,
            category=analysis.category,
            confidence=analysis.confidence,
            summary=analysis.summary,
            data=analysis.data,
            quality_issues=issues,
            filed_paths=filed,
            action_id=action_id,
            tokens=analysis.total_tokens,
            cost_eur=round(cost, 6),
            duration_s=round(time.perf_counter() - start, 4),
        )
        manual = self.settings.manual_minutes.get(analysis.category.value, 5.0)
        minutes_saved = max(0.0, manual - self.settings.review_minutes)
        self.store.save_result(result, pii_masked=pii_count, minutes_saved=minutes_saved)
        return result

    # -- validation humaine ------------------------------------------------------
    def approve(self, action_id: int, actor: str, edited_body: str | None = None) -> dict:
        action = self._pending(action_id)
        body = edited_body.strip() if edited_body and edited_body.strip() else action["draft_body"]
        modified = body != action["draft_body"]
        self.store.update_action(action_id, ActionStatus.APPROVED, actor, draft_body=body)
        self.store.audit(actor, "action_approuvee", action["email_id"], action_id=action_id, modifie=int(modified))
        reference = self.connector.send_reply(action["email_id"], action["recipient"], action["subject"], body)
        self.store.update_action(action_id, ActionStatus.DONE, actor)
        self.store.audit(actor, "reponse_envoyee", action["email_id"], action_id=action_id, reference=reference)
        return self.store.get_action(action_id) or {}

    def reject(self, action_id: int, actor: str, comment: str = "") -> dict:
        action = self._pending(action_id)
        self.store.update_action(action_id, ActionStatus.REJECTED, actor, comment=comment)
        self.store.audit(actor, "action_refusee", action["email_id"], action_id=action_id, motif=comment)
        return self.store.get_action(action_id) or {}

    def _pending(self, action_id: int) -> dict:
        action = self.store.get_action(action_id)
        if not action:
            raise ActionError(f"Action {action_id} introuvable")
        if action["status"] != ActionStatus.PENDING.value:
            raise ActionError(f"Action {action_id} déjà traitée (statut : {action['status']})")
        return action
