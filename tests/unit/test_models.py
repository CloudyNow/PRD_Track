"""Unit tests for src/models.py data models."""

from dataclasses import FrozenInstanceError, asdict

import pytest

from src.models import (
    CommitOutcome,
    CommitRecord,
    FetchResult,
    NotifyResult,
    TaskStatus,
    TrackingTask,
)


class TestTrackingTask:
    """Tests for TrackingTask dataclass."""

    def test_create_with_required_fields(self):
        task = TrackingTask(id="task-1", yuque_url="https://hellobike.yuque.com/g/b/d")
        assert task.id == "task-1"
        assert task.yuque_url == "https://hellobike.yuque.com/g/b/d"

    def test_default_values(self):
        task = TrackingTask(id="t1", yuque_url="https://example.com/a/b/c")
        assert task.document_title is None
        assert task.doc_type is None
        assert task.polling_interval_minutes == 30
        assert task.ai_summary_enabled is True
        assert task.notification_enabled is False
        assert task.notification_channels == []
        assert task.created_at == ""
        assert task.last_fetched_at is None
        assert task.last_committed_at is None
        assert task.last_status is None

    def test_mutable_fields(self):
        """TrackingTask is mutable — fields can be updated after creation."""
        task = TrackingTask(id="t1", yuque_url="https://example.com/a/b/c")
        task.document_title = "新标题"
        task.last_status = "commit_ok"
        task.last_fetched_at = "2024-01-01T00:00:00Z"
        assert task.document_title == "新标题"
        assert task.last_status == "commit_ok"
        assert task.last_fetched_at == "2024-01-01T00:00:00Z"

    def test_notification_channels_list_independence(self):
        """Each instance gets its own notification_channels list."""
        task1 = TrackingTask(id="t1", yuque_url="u1")
        task2 = TrackingTask(id="t2", yuque_url="u2")
        task1.notification_channels.append("dingtalk")
        assert task2.notification_channels == []

    def test_full_construction(self):
        task = TrackingTask(
            id="abc-123",
            yuque_url="https://hellobike.yuque.com/team/book/doc",
            document_title="PRD v2",
            doc_type="doc",
            polling_interval_minutes=5,
            ai_summary_enabled=False,
            notification_enabled=True,
            notification_channels=["dingtalk", "email"],
            created_at="2024-06-01T10:00:00Z",
            last_fetched_at="2024-06-01T10:05:00Z",
            last_committed_at="2024-06-01T10:05:01Z",
            last_status="commit_ok",
        )
        assert task.doc_type == "doc"
        assert task.polling_interval_minutes == 5
        assert task.notification_channels == ["dingtalk", "email"]


class TestCommitRecord:
    """Tests for CommitRecord dataclass."""

    def test_create_with_required_fields(self):
        record = CommitRecord(
            task_id="t1",
            commit_hash="abc1234567890",
            committed_at="2024-01-01T00:00:00Z",
        )
        assert record.task_id == "t1"
        assert record.commit_hash == "abc1234567890"
        assert record.committed_at == "2024-01-01T00:00:00Z"

    def test_default_values(self):
        record = CommitRecord(task_id="t1", commit_hash="h", committed_at="t")
        assert record.yuque_updated_at is None
        assert record.summary_text is None
        assert record.summary_provider is None
        assert record.summary_model is None
        assert record.summary_generated_at is None
        assert record.notification_results == {}

    def test_mutable_summary_fields(self):
        """CommitRecord is mutable — summary fields can be updated."""
        record = CommitRecord(task_id="t1", commit_hash="h", committed_at="t")
        record.summary_text = "新增了登录功能"
        record.summary_provider = "qwen"
        record.summary_model = "qwen-plus"
        record.summary_generated_at = "2024-01-01T00:01:00Z"
        assert record.summary_text == "新增了登录功能"
        assert record.summary_provider == "qwen"

    def test_notification_results_dict_independence(self):
        """Each instance gets its own notification_results dict."""
        r1 = CommitRecord(task_id="t1", commit_hash="h1", committed_at="t")
        r2 = CommitRecord(task_id="t2", commit_hash="h2", committed_at="t")
        r1.notification_results["dingtalk"] = {"ok": True}
        assert r2.notification_results == {}

    def test_full_construction(self):
        record = CommitRecord(
            task_id="task-abc",
            commit_hash="deadbeef1234567",
            committed_at="2024-06-01T10:05:01Z",
            yuque_updated_at="2024-06-01T10:00:00Z",
            summary_text="修改了需求描述",
            summary_provider="qwen",
            summary_model="qwen-plus",
            summary_generated_at="2024-06-01T10:05:05Z",
            notification_results={
                "dingtalk": {"ok": True},
                "email": {"ok": False, "error": "SMTP timeout"},
            },
        )
        assert record.notification_results["email"]["error"] == "SMTP timeout"


class TestFetchResult:
    """Tests for FetchResult frozen dataclass."""

    def test_create_basic(self):
        result = FetchResult(
            doc_type="doc",
            title="测试文档",
            body="<h1>Hello</h1>",
            yuque_updated_at="2024-01-01T00:00:00Z",
        )
        assert result.doc_type == "doc"
        assert result.title == "测试文档"
        assert result.body == "<h1>Hello</h1>"
        assert result.resource_urls == []
        assert result.raw == {}

    def test_frozen_immutable(self):
        """FetchResult is frozen — cannot modify after creation."""
        result = FetchResult(
            doc_type="markdown",
            title="Doc",
            body="# Hello",
            yuque_updated_at="2024-01-01T00:00:00Z",
        )
        with pytest.raises(FrozenInstanceError):
            result.title = "Changed"  # type: ignore[misc]

    def test_lakeboard_with_resource_urls(self):
        result = FetchResult(
            doc_type="lakeboard",
            title="画板文档",
            body="",
            yuque_updated_at="2024-01-01T00:00:00Z",
            resource_urls=["https://cdn.example.com/img1.png", "https://cdn.example.com/img2.png"],
            raw={"type": "lakeboard", "id": 123},
        )
        assert result.doc_type == "lakeboard"
        assert len(result.resource_urls) == 2
        assert result.raw["type"] == "lakeboard"

    def test_all_doc_types(self):
        """All four doc types can be constructed."""
        for doc_type in ("doc", "markdown", "lakesheet", "lakeboard"):
            result = FetchResult(
                doc_type=doc_type,  # type: ignore[arg-type]
                title="t",
                body="b",
                yuque_updated_at="2024-01-01T00:00:00Z",
            )
            assert result.doc_type == doc_type


class TestCommitOutcome:
    """Tests for CommitOutcome frozen dataclass."""

    def test_no_change(self):
        outcome = CommitOutcome(status="no_change")
        assert outcome.status == "no_change"
        assert outcome.commit_hash is None
        assert outcome.committed_at is None
        assert outcome.short_hash is None

    def test_commit_ok(self):
        outcome = CommitOutcome(
            status="commit_ok",
            commit_hash="abc1234567890def",
            committed_at="2024-01-01T00:00:00Z",
            short_hash="abc1234",
        )
        assert outcome.status == "commit_ok"
        assert outcome.commit_hash == "abc1234567890def"
        assert outcome.short_hash == "abc1234"

    def test_frozen_immutable(self):
        """CommitOutcome is frozen — cannot modify after creation."""
        outcome = CommitOutcome(status="no_change")
        with pytest.raises(FrozenInstanceError):
            outcome.status = "commit_ok"  # type: ignore[misc]


class TestNotifyResult:
    """Tests for NotifyResult frozen dataclass."""

    def test_success(self):
        result = NotifyResult(ok=True, sent_at="2024-01-01T00:00:00Z")
        assert result.ok is True
        assert result.error is None
        assert result.sent_at == "2024-01-01T00:00:00Z"

    def test_failure(self):
        result = NotifyResult(ok=False, error="Connection refused")
        assert result.ok is False
        assert result.error == "Connection refused"
        assert result.sent_at is None

    def test_frozen_immutable(self):
        """NotifyResult is frozen — cannot modify after creation."""
        result = NotifyResult(ok=True)
        with pytest.raises(FrozenInstanceError):
            result.ok = False  # type: ignore[misc]


class TestTaskStatus:
    """Tests for TaskStatus Literal type."""

    def test_valid_statuses(self):
        """All defined status values are valid strings."""
        valid_statuses: list[TaskStatus] = [
            "idle",
            "fetching",
            "committing",
            "summarizing",
            "notifying",
            "commit_ok",
            "no_change",
            "fetch_timeout",
            "fetch_error",
            "invalid_url",
            "unsupported_doc_type",
            "commit_error",
        ]
        assert len(valid_statuses) == 12

    def test_task_last_status_accepts_task_status_values(self):
        """TrackingTask.last_status can hold any TaskStatus value."""
        task = TrackingTask(id="t1", yuque_url="u")
        for status in [
            "idle", "fetching", "committing", "summarizing", "notifying",
            "commit_ok", "no_change", "fetch_timeout", "fetch_error",
            "invalid_url", "unsupported_doc_type", "commit_error",
        ]:
            task.last_status = status
            assert task.last_status == status


class TestDataclassAsDict:
    """Test that dataclasses can be serialized via asdict."""

    def test_tracking_task_asdict(self):
        task = TrackingTask(
            id="t1",
            yuque_url="https://example.com/a/b/c",
            notification_channels=["dingtalk"],
        )
        d = asdict(task)
        assert d["id"] == "t1"
        assert d["notification_channels"] == ["dingtalk"]
        assert d["document_title"] is None

    def test_commit_record_asdict(self):
        record = CommitRecord(
            task_id="t1",
            commit_hash="abc",
            committed_at="2024-01-01T00:00:00Z",
            notification_results={"dingtalk": {"ok": True}},
        )
        d = asdict(record)
        assert d["notification_results"]["dingtalk"]["ok"] is True

    def test_fetch_result_asdict(self):
        result = FetchResult(
            doc_type="doc",
            title="Doc",
            body="body",
            yuque_updated_at="2024-01-01T00:00:00Z",
        )
        d = asdict(result)
        assert d["doc_type"] == "doc"
        assert d["resource_urls"] == []

    def test_commit_outcome_asdict(self):
        outcome = CommitOutcome(status="commit_ok", commit_hash="abc123")
        d = asdict(outcome)
        assert d["status"] == "commit_ok"
        assert d["commit_hash"] == "abc123"

    def test_notify_result_asdict(self):
        result = NotifyResult(ok=True, sent_at="2024-01-01T00:00:00Z")
        d = asdict(result)
        assert d["ok"] is True
        assert d["sent_at"] == "2024-01-01T00:00:00Z"
