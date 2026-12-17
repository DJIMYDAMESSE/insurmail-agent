from pathlib import Path

import pytest

from insurmail_agent.agent import InboxAgent
from insurmail_agent.config import Settings
from insurmail_agent.connectors.local import LocalConnector
from insurmail_agent.llm import MockLLM
from insurmail_agent.storage import Store

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    s = Settings()
    s.connector = "local"
    s.llm_provider = "mock"
    s.local_inbox_dir = ROOT / "data" / "sample_emails"
    s.local_attachments_dir = ROOT / "data" / "attachments"
    s.local_sharepoint_dir = tmp_path / "sharepoint"
    s.local_outbox_dir = tmp_path / "outbox"
    s.db_path = tmp_path / "test.db"
    s.approver_keys = {"cle-test": "alice"}
    s.service_key = "cle-service"
    return s


@pytest.fixture
def agent(settings: Settings) -> InboxAgent:
    return InboxAgent(settings, Store(settings.db_path), LocalConnector(settings), MockLLM())
