import pytest

from insurmail_agent.agent import ActionError


def test_process_inbox_end_to_end(agent, settings):
    results = agent.process_inbox()
    assert len(results) == 12
    by_id = {r.email_id: r for r in results}

    # Pièces jointes classées selon la règle de nommage ; le .exe est refusé
    assert len(by_id["MSG-0001"].filed_paths) == 2
    assert all("HAB-2025-004512" in p for p in by_id["MSG-0001"].filed_paths)
    assert len(by_id["MSG-0010"].filed_paths) == 1
    assert any("script_outil.exe" in i for i in by_id["MSG-0010"].quality_issues)

    # Chaque mail produit un brouillon en attente : rien n'est envoyé sans validation
    assert len(agent.store.list_actions("en_attente")) == 12
    assert not settings.local_outbox_dir.exists()

    # Un second passage ne retraite rien (idempotence)
    assert agent.process_inbox() == []


def test_body_is_not_stored_only_summary_and_data(agent):
    agent.process_inbox()
    rows = agent.store.conn.execute("SELECT * FROM processed_emails").fetchall()
    dump = " ".join(str(tuple(r)) for r in rows)
    assert "06 12 34 56 78" not in dump
    assert "FR76 3000" not in dump


def test_approval_sends_reply_and_is_audited(agent, settings):
    agent.process_inbox()
    action = agent.store.list_actions("en_attente")[0]
    done = agent.approve(action["id"], "alice", edited_body="Bonjour,\nRéponse relue.\nCordialement")
    assert done["status"] == "executee"
    assert done["decided_by"] == "alice"
    sent = list(settings.local_outbox_dir.glob("*.txt"))
    assert len(sent) == 1 and "Réponse relue." in sent[0].read_text(encoding="utf-8")

    events = [e["event"] for e in agent.store.list_audit()]
    assert "action_approuvee" in events and "reponse_envoyee" in events
    assert agent.store.metrics()["brouillons_modifies_avant_envoi"] == 1

    with pytest.raises(ActionError):
        agent.approve(action["id"], "alice")


def test_reject_does_not_send(agent, settings):
    agent.process_inbox()
    action = agent.store.list_actions("en_attente")[0]
    agent.reject(action["id"], "alice", "hors périmètre")
    assert agent.store.get_action(action["id"])["status"] == "refusee"
    assert not settings.local_outbox_dir.exists()


def test_audit_chain_detects_tampering(agent):
    agent.process_inbox()
    assert agent.store.verify_audit_chain()
    agent.store.conn.execute("UPDATE audit_log SET actor = 'pirate' WHERE id = 3")
    assert not agent.store.verify_audit_chain()


def test_metrics(agent):
    agent.process_inbox()
    m = agent.store.metrics()
    assert m["mails_traites"] == 12
    assert m["temps_gagne_min"] > 0
    assert m["tokens_total"] > 0 and m["cout_total_eur"] > 0
    assert m["donnees_personnelles_masquees"] > 0
    assert m["journal_audit_integre"] is True
