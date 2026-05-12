"""End-to-end integration tests for the PRD 版本控制 Agent pipeline.

Uses:
- MockMCPClient (from src.mcp_client) for document fetching
- Real GitPython (via RepoManager) for version control
- Real JsonStateStore for persistence
- Mock LLMProvider (mocked at provider level)
- Mock Notifier (mocked send_all)
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from config import AppConfig
from src.exceptions import FetchError
from src.llm_summarizer import LLMSummarizer
from src.markdown_converter import MarkdownConverter
from src.mcp_client import MockMCPClient
from src.models import NotifyResult, TrackingTask
from src.notifier import Notifier
from src.repo_manager import RepoManager
from src.state_store import JsonStateStore
from src.watcher import Watcher


@pytest.fixture
def repos_dir(tmp_path: Path) -> Path:
    """Temporary directory for Git repositories."""
    d = tmp_path / "repos"
    d.mkdir()
    return d


@pytest.fixture
def state_file(tmp_path: Path) -> Path:
    """Temporary path for state JSON file."""
    return tmp_path / "state.json"


@pytest.fixture
def config(repos_dir: Path) -> AppConfig:
    """Minimal AppConfig for testing."""
    return AppConfig(
        data_dir=repos_dir.parent,
        repos_dir=repos_dir,
        llm_api_key="test-key-fake",
        llm_provider="qwen",
        ui_base_url="http://localhost:8501",
    )


@pytest.fixture
def mock_provider() -> MagicMock:
    """Mock LLMProvider that returns a fixed summary."""
    provider = MagicMock()
    provider.name = "mock-provider"
    provider.summarize.return_value = "变更摘要：新增了一些内容"
    return provider


@pytest.fixture
def mock_notifier() -> MagicMock:
    """Mock Notifier with send_all returning success."""
    notifier = MagicMock(spec=Notifier)
    notifier.send_all.return_value = {
        "dingtalk": NotifyResult(ok=True, sent_at="2024-01-15T12:00:00")
    }
    return notifier


def _create_task(state: JsonStateStore, task_id: str = "task-001", **overrides) -> TrackingTask:
    """Helper to create and persist a tracking task."""
    defaults = dict(
        id=task_id,
        yuque_url="https://hellobike.yuque.com/team/book/doc001",
        document_title="测试文档",
        ai_summary_enabled=True,
        notification_enabled=False,
        notification_channels=[],
        created_at="2024-01-01T00:00:00",
    )
    defaults.update(overrides)
    task = TrackingTask(**defaults)
    state.create_task(task)
    return task


class TestFullHappyPath:
    """Full happy path: create task → run_once → commit → query history."""

    def test_happy_path_produces_commit_and_record(
        self, repos_dir, state_file, config, mock_provider, mock_notifier
    ):
        # Setup
        mcp = MockMCPClient(doc_type="doc", body="<h1>Hello</h1><p>World</p>")
        converter = MarkdownConverter()
        repo = RepoManager(repos_dir)
        state = JsonStateStore(state_file)
        summarizer = LLMSummarizer(
            provider=mock_provider, model="test-model", max_diff_chars=5000
        )

        _create_task(state, "task-001")

        watcher = Watcher(
            mcp=mcp,
            converter=converter,
            repo=repo,
            state=state,
            summarizer=summarizer,
            notifier=mock_notifier,
            config=config,
        )

        # Act
        status = watcher.run_once("task-001")

        # Assert
        assert status == "commit_ok"

        # Verify commit record exists in state
        commits = state.list_commits("task-001")
        assert len(commits) == 1
        assert commits[0].task_id == "task-001"
        assert commits[0].commit_hash is not None
        assert len(commits[0].commit_hash) == 40  # full SHA

        # Verify task status updated
        task = state.get_task("task-001")
        assert task.last_status == "commit_ok"
        assert task.last_committed_at is not None

        # Verify summary was generated (ai_summary_enabled=True)
        commit = state.get_commit("task-001", commits[0].commit_hash)
        assert commit.summary_text is not None
        assert "摘要" in commit.summary_text or "变更" in commit.summary_text


class TestNoChange:
    """No change scenario: same content twice → second run produces no_change."""

    def test_second_run_no_change(
        self, repos_dir, state_file, config, mock_provider, mock_notifier
    ):
        # Setup
        mcp = MockMCPClient(doc_type="markdown", body="# 标题\n\n内容不变\n")
        converter = MarkdownConverter()
        repo = RepoManager(repos_dir)
        state = JsonStateStore(state_file)
        summarizer = LLMSummarizer(
            provider=mock_provider, model="test-model", max_diff_chars=5000
        )

        _create_task(state, "task-002")

        watcher = Watcher(
            mcp=mcp,
            converter=converter,
            repo=repo,
            state=state,
            summarizer=summarizer,
            notifier=mock_notifier,
            config=config,
        )

        # First run: should produce a commit
        status1 = watcher.run_once("task-002")
        assert status1 == "commit_ok"

        # Second run: same content → no_change
        status2 = watcher.run_once("task-002")
        assert status2 == "no_change"

        # Only 1 commit in history
        commits = state.list_commits("task-002")
        assert len(commits) == 1


class TestFetchFailure:
    """Fetch failure: MockMCPClient raises FetchError → status recorded as fetch_error."""

    def test_fetch_error_recorded(
        self, repos_dir, state_file, config, mock_provider, mock_notifier
    ):
        # Setup: use a MagicMock that raises FetchError
        mcp = MagicMock()
        mcp.fetch.side_effect = FetchError("MCP server unavailable")

        converter = MarkdownConverter()
        repo = RepoManager(repos_dir)
        state = JsonStateStore(state_file)
        summarizer = LLMSummarizer(
            provider=mock_provider, model="test-model", max_diff_chars=5000
        )

        _create_task(state, "task-003")

        watcher = Watcher(
            mcp=mcp,
            converter=converter,
            repo=repo,
            state=state,
            summarizer=summarizer,
            notifier=mock_notifier,
            config=config,
        )

        # Act
        status = watcher.run_once("task-003")

        # Assert
        assert status == "fetch_error"

        # Verify task status updated
        task = state.get_task("task-003")
        assert task.last_status == "fetch_error"

        # No commits should exist
        commits = state.list_commits("task-003")
        assert len(commits) == 0


class TestAISummaryDisabled:
    """AI summary disabled: LLM not called, summary_text set to fixed message."""

    def test_ai_summary_disabled_skips_llm(
        self, repos_dir, state_file, config, mock_provider, mock_notifier
    ):
        # Setup
        mcp = MockMCPClient(doc_type="doc", body="<h1>New Content</h1>")
        converter = MarkdownConverter()
        repo = RepoManager(repos_dir)
        state = JsonStateStore(state_file)
        summarizer = LLMSummarizer(
            provider=mock_provider, model="test-model", max_diff_chars=5000
        )

        _create_task(state, "task-004", ai_summary_enabled=False)

        watcher = Watcher(
            mcp=mcp,
            converter=converter,
            repo=repo,
            state=state,
            summarizer=summarizer,
            notifier=mock_notifier,
            config=config,
        )

        # Act
        status = watcher.run_once("task-004")

        # Assert
        assert status == "commit_ok"

        # LLM provider should NOT have been called
        mock_provider.summarize.assert_not_called()

        # Summary text should be the fixed message
        commits = state.list_commits("task-004")
        assert len(commits) == 1
        commit = state.get_commit("task-004", commits[0].commit_hash)
        assert commit.summary_text == "用户未启用 AI 摘要"


class TestNotificationFailure:
    """Notification failure: Notifier.send_all raises → commit still recorded."""

    def test_notification_failure_does_not_affect_commit(
        self, repos_dir, state_file, config, mock_provider
    ):
        # Setup: notifier that raises on send_all
        mock_notifier = MagicMock(spec=Notifier)
        mock_notifier.send_all.side_effect = RuntimeError("Notification service down")

        mcp = MockMCPClient(doc_type="doc", body="<h1>Content</h1><p>Updated</p>")
        converter = MarkdownConverter()
        repo = RepoManager(repos_dir)
        state = JsonStateStore(state_file)
        summarizer = LLMSummarizer(
            provider=mock_provider, model="test-model", max_diff_chars=5000
        )

        _create_task(
            state,
            "task-005",
            notification_enabled=True,
            notification_channels=["dingtalk"],
        )

        watcher = Watcher(
            mcp=mcp,
            converter=converter,
            repo=repo,
            state=state,
            summarizer=summarizer,
            notifier=mock_notifier,
            config=config,
        )

        # Act
        status = watcher.run_once("task-005")

        # Assert: commit still recorded successfully
        assert status == "commit_ok"

        commits = state.list_commits("task-005")
        assert len(commits) == 1
        assert commits[0].commit_hash is not None

        # Task status should still be commit_ok
        task = state.get_task("task-005")
        assert task.last_status == "commit_ok"
