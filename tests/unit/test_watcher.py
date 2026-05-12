"""Unit tests for Watcher orchestrator."""

from __future__ import annotations

from datetime import datetime
from unittest.mock import MagicMock, patch

import pytest

from src.exceptions import (
    CommitError,
    ConvertError,
    FetchError,
    FetchTimeoutError,
    InvalidUrlError,
    UnsupportedDocTypeError,
)
from src.models import CommitOutcome, CommitRecord, FetchResult, NotifyResult, TrackingTask
from src.watcher import Watcher


@pytest.fixture
def fixed_clock():
    """Return a clock that always returns the same datetime."""
    return lambda: datetime(2024, 1, 15, 12, 0, 0)


@pytest.fixture
def sample_task():
    """Return a sample TrackingTask."""
    return TrackingTask(
        id="task-001",
        yuque_url="https://hellobike.yuque.com/group/book/doc1",
        document_title="测试文档",
        ai_summary_enabled=True,
        notification_enabled=True,
        notification_channels=["dingtalk"],
        created_at="2024-01-01T00:00:00",
    )


@pytest.fixture
def sample_fetch_result():
    """Return a sample FetchResult."""
    return FetchResult(
        doc_type="markdown",
        title="新标题",
        body="# Hello\n\nWorld\n",
        yuque_updated_at="2024-01-15T10:30:00+08:00",
        resource_urls=[],
        raw={},
    )


@pytest.fixture
def sample_commit_outcome():
    """Return a sample CommitOutcome with commit_ok status."""
    return CommitOutcome(
        status="commit_ok",
        commit_hash="abc1234567890",
        committed_at="2024-01-15T12:00:00",
        short_hash="abc1234",
    )


@pytest.fixture
def watcher_deps(fixed_clock, sample_task):
    """Create all mock dependencies for Watcher."""
    mcp = MagicMock()
    converter = MagicMock()
    repo = MagicMock()
    state = MagicMock()
    summarizer = MagicMock()
    notifier = MagicMock()
    config = MagicMock()
    config.ui_base_url = "http://localhost:8501"

    # Default: state.get_task returns sample_task
    state.get_task.return_value = sample_task

    return {
        "mcp": mcp,
        "converter": converter,
        "repo": repo,
        "state": state,
        "summarizer": summarizer,
        "notifier": notifier,
        "config": config,
        "clock": fixed_clock,
    }


@pytest.fixture
def watcher(watcher_deps):
    """Create a Watcher instance with all mocked dependencies."""
    return Watcher(**watcher_deps)


class TestWatcherHappyPath:
    """Test the full happy path: fetch → convert → commit → summarize → notify."""

    def test_happy_path_returns_commit_ok(
        self, watcher, watcher_deps, sample_fetch_result, sample_commit_outcome, sample_task
    ):
        mcp = watcher_deps["mcp"]
        converter = watcher_deps["converter"]
        repo = watcher_deps["repo"]
        state = watcher_deps["state"]
        summarizer = watcher_deps["summarizer"]
        notifier = watcher_deps["notifier"]

        # Setup mocks
        mcp.fetch.return_value = sample_fetch_result
        converter.convert.return_value = "# Hello\n\nWorld\n"
        repo.write_and_commit.return_value = sample_commit_outcome
        repo.diff_against_parent.return_value = ("", "# Hello\n\nWorld\n")
        summarizer.summarize.return_value = ("变更摘要", "qwen", "qwen-plus", "2024-01-15T12:00:00")
        notifier.send_all.return_value = {
            "dingtalk": NotifyResult(ok=True, error=None, sent_at="2024-01-15T12:00:01")
        }
        state.get_commit.return_value = CommitRecord(
            task_id="task-001",
            commit_hash="abc1234567890",
            committed_at="2024-01-15T12:00:00",
            summary_text="变更摘要",
        )

        result = watcher.run_once("task-001")

        assert result == "commit_ok"
        mcp.fetch.assert_called_once_with(sample_task.yuque_url)
        converter.convert.assert_called_once_with(sample_fetch_result)
        repo.write_and_commit.assert_called_once()
        state.append_commit.assert_called_once()
        summarizer.summarize.assert_called_once()
        notifier.send_all.assert_called_once()


class TestWatcherNoChange:
    """Test no_change scenario."""

    def test_no_change_returns_no_change(
        self, watcher, watcher_deps, sample_fetch_result
    ):
        mcp = watcher_deps["mcp"]
        converter = watcher_deps["converter"]
        repo = watcher_deps["repo"]
        state = watcher_deps["state"]
        summarizer = watcher_deps["summarizer"]

        mcp.fetch.return_value = sample_fetch_result
        converter.convert.return_value = "# Hello\n\nWorld\n"
        repo.write_and_commit.return_value = CommitOutcome(status="no_change")

        result = watcher.run_once("task-001")

        assert result == "no_change"
        state.update_task.assert_any_call("task-001", last_status="no_change", last_error_message=None)
        summarizer.summarize.assert_not_called()


class TestWatcherFetchErrors:
    """Test various fetch error scenarios."""

    def test_fetch_timeout_returns_fetch_timeout(self, watcher, watcher_deps):
        mcp = watcher_deps["mcp"]
        state = watcher_deps["state"]

        mcp.fetch.side_effect = FetchTimeoutError("timeout")

        result = watcher.run_once("task-001")

        assert result == "fetch_timeout"
        state.update_task.assert_called_with("task-001", last_status="fetch_timeout", last_error_message="timeout")

    def test_fetch_error_returns_fetch_error(self, watcher, watcher_deps):
        mcp = watcher_deps["mcp"]
        state = watcher_deps["state"]

        mcp.fetch.side_effect = FetchError("server error")

        result = watcher.run_once("task-001")

        assert result == "fetch_error"
        state.update_task.assert_called_with("task-001", last_status="fetch_error", last_error_message="server error")

    def test_invalid_url_returns_invalid_url(self, watcher, watcher_deps):
        mcp = watcher_deps["mcp"]
        state = watcher_deps["state"]

        mcp.fetch.side_effect = InvalidUrlError("bad url")

        result = watcher.run_once("task-001")

        assert result == "invalid_url"
        state.update_task.assert_called_with("task-001", last_status="invalid_url", last_error_message="bad url")

    def test_unsupported_doc_type_returns_unsupported(self, watcher, watcher_deps):
        mcp = watcher_deps["mcp"]
        state = watcher_deps["state"]

        mcp.fetch.side_effect = UnsupportedDocTypeError("lakeboard empty")

        result = watcher.run_once("task-001")

        assert result == "unsupported_doc_type"
        state.update_task.assert_called_with("task-001", last_status="unsupported_doc_type", last_error_message="lakeboard empty")


class TestWatcherConvertError:
    """Test convert error scenario."""

    def test_convert_error_returns_fetch_error(self, watcher, watcher_deps, sample_fetch_result):
        mcp = watcher_deps["mcp"]
        converter = watcher_deps["converter"]
        state = watcher_deps["state"]

        mcp.fetch.return_value = sample_fetch_result
        converter.convert.side_effect = ConvertError("conversion failed")

        result = watcher.run_once("task-001")

        assert result == "fetch_error"
        state.update_task.assert_any_call("task-001", last_status="fetch_error", last_error_message="conversion failed")


class TestWatcherCommitError:
    """Test commit error scenario."""

    def test_commit_error_returns_commit_error(
        self, watcher, watcher_deps, sample_fetch_result
    ):
        mcp = watcher_deps["mcp"]
        converter = watcher_deps["converter"]
        repo = watcher_deps["repo"]
        state = watcher_deps["state"]

        mcp.fetch.return_value = sample_fetch_result
        converter.convert.return_value = "# Hello\n"
        repo.write_and_commit.side_effect = CommitError("git failed")

        result = watcher.run_once("task-001")

        assert result == "commit_error"
        state.update_task.assert_any_call("task-001", last_status="commit_error", last_error_message="git failed")


class TestWatcherAISummary:
    """Test AI summary scenarios."""

    def test_ai_summary_disabled_stores_fixed_text(
        self, watcher_deps, sample_fetch_result, sample_commit_outcome, fixed_clock
    ):
        state = watcher_deps["state"]
        mcp = watcher_deps["mcp"]
        converter = watcher_deps["converter"]
        repo = watcher_deps["repo"]
        summarizer = watcher_deps["summarizer"]

        # Task with ai_summary_enabled=False
        task_no_ai = TrackingTask(
            id="task-002",
            yuque_url="https://hellobike.yuque.com/group/book/doc2",
            document_title="文档2",
            ai_summary_enabled=False,
            notification_enabled=False,
            notification_channels=[],
            created_at="2024-01-01T00:00:00",
        )
        state.get_task.return_value = task_no_ai

        mcp.fetch.return_value = sample_fetch_result
        converter.convert.return_value = "# Hello\n"
        repo.write_and_commit.return_value = sample_commit_outcome

        w = Watcher(**watcher_deps)
        result = w.run_once("task-002")

        assert result == "commit_ok"
        summarizer.summarize.assert_not_called()
        # Check that update_commit was called with the fixed text
        state.update_commit.assert_any_call(
            "task-002",
            "abc1234567890",
            summary_text="用户未启用 AI 摘要",
        )

    def test_ai_summary_failure_keeps_commit_ok(
        self, watcher, watcher_deps, sample_fetch_result, sample_commit_outcome
    ):
        mcp = watcher_deps["mcp"]
        converter = watcher_deps["converter"]
        repo = watcher_deps["repo"]
        state = watcher_deps["state"]
        summarizer = watcher_deps["summarizer"]

        mcp.fetch.return_value = sample_fetch_result
        converter.convert.return_value = "# Hello\n"
        repo.write_and_commit.return_value = sample_commit_outcome
        repo.diff_against_parent.side_effect = Exception("diff failed")

        result = watcher.run_once("task-001")

        # Status should still be commit_ok despite summarize failure
        assert result == "commit_ok"
        # Degraded text should be stored
        state.update_commit.assert_any_call(
            "task-001",
            "abc1234567890",
            summary_text="摘要生成失败：diff failed",
        )


class TestWatcherNotification:
    """Test notification scenarios."""

    def test_notification_failure_keeps_commit_ok(
        self, watcher, watcher_deps, sample_fetch_result, sample_commit_outcome
    ):
        mcp = watcher_deps["mcp"]
        converter = watcher_deps["converter"]
        repo = watcher_deps["repo"]
        state = watcher_deps["state"]
        summarizer = watcher_deps["summarizer"]
        notifier = watcher_deps["notifier"]

        mcp.fetch.return_value = sample_fetch_result
        converter.convert.return_value = "# Hello\n"
        repo.write_and_commit.return_value = sample_commit_outcome
        repo.diff_against_parent.return_value = ("", "# Hello\n")
        summarizer.summarize.return_value = ("摘要", "qwen", "qwen-plus", "2024-01-15T12:00:00")
        state.get_commit.return_value = CommitRecord(
            task_id="task-001",
            commit_hash="abc1234567890",
            committed_at="2024-01-15T12:00:00",
            summary_text="摘要",
        )
        # Notifier raises an exception
        notifier.send_all.side_effect = Exception("network error")

        result = watcher.run_once("task-001")

        # Status should still be commit_ok despite notification failure
        assert result == "commit_ok"


class TestWatcherDocumentTitle:
    """Test document_title update from fetch_result."""

    def test_document_title_updated_from_fetch_result(
        self, watcher, watcher_deps, sample_fetch_result, sample_commit_outcome, fixed_clock
    ):
        mcp = watcher_deps["mcp"]
        converter = watcher_deps["converter"]
        repo = watcher_deps["repo"]
        state = watcher_deps["state"]
        summarizer = watcher_deps["summarizer"]
        notifier = watcher_deps["notifier"]

        mcp.fetch.return_value = sample_fetch_result
        converter.convert.return_value = "# Hello\n"
        repo.write_and_commit.return_value = sample_commit_outcome
        repo.diff_against_parent.return_value = ("", "# Hello\n")
        summarizer.summarize.return_value = ("摘要", "qwen", "qwen-plus", "2024-01-15T12:00:00")
        notifier.send_all.return_value = {
            "dingtalk": NotifyResult(ok=True, error=None, sent_at="2024-01-15T12:00:01")
        }
        state.get_commit.return_value = CommitRecord(
            task_id="task-001",
            commit_hash="abc1234567890",
            committed_at="2024-01-15T12:00:00",
            summary_text="摘要",
        )

        watcher.run_once("task-001")

        # Verify document_title was updated from fetch_result.title
        state.update_task.assert_any_call(
            "task-001",
            document_title="新标题",
            last_fetched_at="2024-01-15T12:00:00",
        )


class TestWatcherTaskNotFound:
    """Test task not found scenario."""

    def test_task_not_found_returns_early(self, watcher_deps, fixed_clock):
        state = watcher_deps["state"]
        state.get_task.return_value = None

        w = Watcher(**watcher_deps)
        result = w.run_once("nonexistent-task")

        assert result == "fetch_error"
        watcher_deps["mcp"].fetch.assert_not_called()
