"""Stockage SQLite : mails traités, actions en attente de validation, journal d'audit.

Minimisation des données (RGPD) : le corps des mails n'est jamais stocké. Seuls le résumé,
les données métier extraites et les métadonnées de traitement sont conservés.
Le journal d'audit est chaîné par empreintes SHA-256 : toute modification a posteriori est détectable.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any

from .models import ActionStatus, ProcessingResult, ProposedAction

SCHEMA = """
CREATE TABLE IF NOT EXISTS processed_emails (
    email_id TEXT PRIMARY KEY,
    processed_at TEXT NOT NULL,
    category TEXT NOT NULL,
    confidence REAL NOT NULL,
    summary TEXT NOT NULL,
    data_json TEXT NOT NULL,
    quality_issues_json TEXT NOT NULL,
    filed_paths_json TEXT NOT NULL,
    pii_masked INTEGER NOT NULL,
    tokens INTEGER NOT NULL,
    cost_eur REAL NOT NULL,
    duration_s REAL NOT NULL,
    minutes_saved REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS actions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    email_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    category TEXT NOT NULL,
    risk TEXT NOT NULL,
    reasons_json TEXT NOT NULL,
    recipient TEXT NOT NULL,
    subject TEXT NOT NULL,
    draft_body TEXT NOT NULL,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    decided_at TEXT,
    decided_by TEXT,
    comment TEXT
);
CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    actor TEXT NOT NULL,
    event TEXT NOT NULL,
    email_id TEXT,
    details_json TEXT NOT NULL,
    prev_hash TEXT NOT NULL,
    hash TEXT NOT NULL
);
"""


class Store:
    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        if str(path) != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(path), check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)

    # -- mails -------------------------------------------------------------
    def is_processed(self, email_id: str) -> bool:
        row = self.conn.execute("SELECT 1 FROM processed_emails WHERE email_id = ?", (email_id,)).fetchone()
        return row is not None

    def save_result(self, result: ProcessingResult, pii_masked: int, minutes_saved: float) -> None:
        self.conn.execute(
            "INSERT OR REPLACE INTO processed_emails VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                result.email_id,
                datetime.now().isoformat(timespec="seconds"),
                result.category.value,
                result.confidence,
                result.summary,
                result.data.model_dump_json(),
                json.dumps(result.quality_issues, ensure_ascii=False),
                json.dumps(result.filed_paths, ensure_ascii=False),
                pii_masked,
                result.tokens,
                result.cost_eur,
                result.duration_s,
                minutes_saved,
            ),
        )
        self.conn.commit()

    def list_processed(self) -> list[dict[str, Any]]:
        rows = self.conn.execute("SELECT * FROM processed_emails ORDER BY processed_at DESC").fetchall()
        out = []
        for row in rows:
            item = dict(row)
            item["data"] = json.loads(item.pop("data_json"))
            item["quality_issues"] = json.loads(item.pop("quality_issues_json"))
            item["filed_paths"] = json.loads(item.pop("filed_paths_json"))
            out.append(item)
        return out

    # -- actions -------------------------------------------------------------
    def add_action(self, action: ProposedAction) -> int:
        cur = self.conn.execute(
            "INSERT INTO actions (email_id, kind, category, risk, reasons_json, recipient, subject, draft_body,"
            " status, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (
                action.email_id,
                action.kind,
                action.category.value,
                action.risk,
                json.dumps(action.reasons, ensure_ascii=False),
                action.recipient,
                action.subject,
                action.draft_body,
                action.status.value,
                action.created_at.isoformat(timespec="seconds"),
            ),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def get_action(self, action_id: int) -> dict[str, Any] | None:
        row = self.conn.execute("SELECT * FROM actions WHERE id = ?", (action_id,)).fetchone()
        return self._action_row(row) if row else None

    def list_actions(self, status: str | None = None) -> list[dict[str, Any]]:
        order = "CASE risk WHEN 'eleve' THEN 0 WHEN 'moyen' THEN 1 ELSE 2 END, created_at"
        if status:
            rows = self.conn.execute(f"SELECT * FROM actions WHERE status = ? ORDER BY {order}", (status,))
        else:
            rows = self.conn.execute(f"SELECT * FROM actions ORDER BY {order}")
        return [self._action_row(r) for r in rows.fetchall()]

    def update_action(
        self,
        action_id: int,
        status: ActionStatus,
        actor: str,
        comment: str = "",
        draft_body: str | None = None,
    ) -> None:
        fields = "status = ?, decided_at = ?, decided_by = ?, comment = ?"
        params: list[Any] = [status.value, datetime.now().isoformat(timespec="seconds"), actor, comment]
        if draft_body is not None:
            fields += ", draft_body = ?"
            params.append(draft_body)
        params.append(action_id)
        self.conn.execute(f"UPDATE actions SET {fields} WHERE id = ?", params)
        self.conn.commit()

    @staticmethod
    def _action_row(row: sqlite3.Row) -> dict[str, Any]:
        item = dict(row)
        item["reasons"] = json.loads(item.pop("reasons_json"))
        return item

    # -- audit ---------------------------------------------------------------
    def audit(self, actor: str, event: str, email_id: str | None = None, **details: Any) -> None:
        last = self.conn.execute("SELECT hash FROM audit_log ORDER BY id DESC LIMIT 1").fetchone()
        prev_hash = last["hash"] if last else "0" * 64
        ts = datetime.now().isoformat(timespec="seconds")
        details_json = json.dumps(details, ensure_ascii=False, sort_keys=True, default=str)
        digest = hashlib.sha256(f"{prev_hash}|{ts}|{actor}|{event}|{email_id}|{details_json}".encode()).hexdigest()
        self.conn.execute(
            "INSERT INTO audit_log (ts, actor, event, email_id, details_json, prev_hash, hash) VALUES (?,?,?,?,?,?,?)",
            (ts, actor, event, email_id, details_json, prev_hash, digest),
        )
        self.conn.commit()

    def list_audit(self, limit: int = 200) -> list[dict[str, Any]]:
        rows = self.conn.execute("SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        out = []
        for row in rows:
            item = dict(row)
            item["details"] = json.loads(item.pop("details_json"))
            out.append(item)
        return out

    def verify_audit_chain(self) -> bool:
        prev = "0" * 64
        for row in self.conn.execute("SELECT * FROM audit_log ORDER BY id").fetchall():
            expected = hashlib.sha256(
                f"{prev}|{row['ts']}|{row['actor']}|{row['event']}|{row['email_id']}|{row['details_json']}".encode()
            ).hexdigest()
            if row["prev_hash"] != prev or row["hash"] != expected:
                return False
            prev = row["hash"]
        return True

    # -- indicateurs -----------------------------------------------------------
    def metrics(self) -> dict[str, Any]:
        agg = self.conn.execute(
            "SELECT COUNT(*) n, COALESCE(SUM(tokens),0) tokens, COALESCE(SUM(cost_eur),0) cost,"
            " COALESCE(SUM(minutes_saved),0) minutes, COALESCE(AVG(duration_s),0) avg_s,"
            " COALESCE(SUM(pii_masked),0) pii, COALESCE(AVG(confidence),0) conf,"
            " COALESCE(SUM(CASE WHEN quality_issues_json != '[]' THEN 1 ELSE 0 END),0) issues"
            " FROM processed_emails"
        ).fetchone()
        by_cat = {
            r["category"]: r["n"]
            for r in self.conn.execute(
                "SELECT category, COUNT(*) n FROM processed_emails GROUP BY category ORDER BY n DESC"
            )
        }
        status = {
            r["status"]: r["n"] for r in self.conn.execute("SELECT status, COUNT(*) n FROM actions GROUP BY status")
        }
        decided = status.get(ActionStatus.DONE.value, 0) + status.get(ActionStatus.REJECTED.value, 0)
        modified = self.conn.execute(
            "SELECT COUNT(*) FROM audit_log WHERE event = 'action_approuvee'"
            " AND json_extract(details_json, '$.modifie') = 1"
        ).fetchone()[0]
        n = agg["n"]
        return {
            "mails_traites": n,
            "par_categorie": by_cat,
            "actions_par_statut": status,
            "temps_gagne_min": round(agg["minutes"], 1),
            "temps_gagne_h": round(agg["minutes"] / 60, 2),
            "tokens_total": agg["tokens"],
            "cout_total_eur": round(agg["cost"], 4),
            "cout_moyen_par_mail_eur": round(agg["cost"] / n, 5) if n else 0.0,
            "duree_moyenne_s": round(agg["avg_s"], 3),
            "confiance_moyenne": round(agg["conf"], 2),
            "mails_avec_anomalie": agg["issues"],
            "donnees_personnelles_masquees": agg["pii"],
            "taux_acceptation_brouillons": round(status.get(ActionStatus.DONE.value, 0) / decided, 2)
            if decided
            else None,
            "brouillons_modifies_avant_envoi": modified,
            "journal_audit_integre": self.verify_audit_chain(),
        }
