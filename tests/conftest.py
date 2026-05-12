"""Shared pytest fixtures for PRD 版本控制 Agent tests."""

import os
import tempfile
from pathlib import Path

import pytest


@pytest.fixture
def tmp_data_dir(tmp_path: Path) -> Path:
    """Provide a temporary data directory for tests."""
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    return data_dir


@pytest.fixture
def tmp_repos_dir(tmp_data_dir: Path) -> Path:
    """Provide a temporary repos directory for tests."""
    repos_dir = tmp_data_dir / "repos"
    repos_dir.mkdir()
    return repos_dir


@pytest.fixture
def tmp_state_file(tmp_data_dir: Path) -> Path:
    """Provide a temporary state.json file path for tests."""
    return tmp_data_dir / "state.json"


@pytest.fixture(autouse=True)
def _isolate_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Ensure tests do not read the real .env file."""
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.delenv("DINGTALK_WEBHOOK_URL", raising=False)
    monkeypatch.delenv("SMTP_PASSWORD", raising=False)
