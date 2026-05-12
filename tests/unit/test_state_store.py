"""Unit tests for src/state_store.py — StateStore Protocol and JsonStateStore."""

import json
from pathlib import Path

import pytest

from src.exceptions import StateStoreCorruptedError
from src.models import CommitRecord, TrackingTask
from src.state_store import JsonStateStore


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def state_file(tmp_path: Path) -> Path:
    """Return a path for a state.json file in a temp directory."""
    return tmp_path / "state.json"


@pytest.fixture
def store(state_file: Path) -> JsonStateStore:
    """Create a fresh JsonStateStore instance (auto-creates file)."""
    return JsonStateStore(file_path=state_file)


def _make_task(
    task_id: str = "task-1",
    yuque_url: str = "https://hellobike.yuque.com/group/book/doc1",
    **kwargs,
) -> TrackingTask:
    """Helper to create a TrackingTask with sensible defaults."""
    return TrackingTask(
        id=task_id,
        yuque_url=yuque_url,
        created_at="2024-01-01T00:00:00Z",
        **kwargs,
    )


def _make_commit(
    task_id: str = "task-1",
    commit_hash: str = "abc1234567890def",
    committed_at: str = "2024-01-01T10:00:00Z",
    **kwargs,
) -> CommitRecord:
    """Helper to create a CommitRecord with sensible defaults."""
    return CommitRecord(
        task_id=task_id,
        commit_hash=commit_hash,
        committed_at=committed_at,
        **kwargs,
    )


# ---------------------------------------------------------------------------
# Initialization tests
# ---------------------------------------------------------------------------


class TestJsonStateStoreInit:
    """Tests for JsonStateStore initialization behavior."""

    def test_creates_file_if_not_exists(self, state_file: Path):
        """If the file doesn't exist, init creates it with empty schema."""
        assert not state_file.exists()
        JsonStateStore(file_path=state_file)
        assert state_file.exists()

        data = json.loads(state_file.read_text())
        assert data["version"] == 1
        assert data["tasks"] == {}
        assert data["commits"] == {}

    def test_creates_parent_directories(self, tmp_path: Path):
        """If parent directories don't exist, they are created."""
        deep_path = tmp_path / "a" / "b" / "c" / "state.json"
        JsonStateStore(file_path=deep_path)
        assert deep_path.exists()

    def test_loads_existing_valid_file(self, state_file: Path):
        """If a valid state file exists, it is loaded correctly."""
        existing_data = {
            "version": 1,
            "tasks": {
                "t1": {
                    "id": "t1",
                    "yuque_url": "https://hellobike.yuque.com/g/b/d",
                    "polling_interval_minutes": 15,
                }
            },
            "commits": {},
        }
        state_file.write_text(json.dumps(existing_data), encoding="utf-8")

        store = JsonStateStore(file_path=state_file)
        task = store.get_task("t1")
        assert task is not None
        assert task.polling_interval_minutes == 15

    def test_raises_on_corrupted_json(self, state_file: Path):
        """If the file contains invalid JSON, raise StateStoreCorruptedError."""
        state_file.write_text("not valid json {{{", encoding="utf-8")
        with pytest.raises(StateStoreCorruptedError):
            JsonStateStore(file_path=state_file)

    def test_raises_on_missing_version_key(self, state_file: Path):
        """If the file is valid JSON but missing 'version', raise error."""
        state_file.write_text(json.dumps({"tasks": {}}), encoding="utf-8")
        with pytest.raises(StateStoreCorruptedError):
            JsonStateStore(file_path=state_file)

    def test_raises_on_non_dict_json(self, state_file: Path):
        """If the file contains a JSON array instead of object, raise error."""
        state_file.write_text("[1, 2, 3]", encoding="utf-8")
        with pytest.raises(StateStoreCorruptedError):
            JsonStateStore(file_path=state_file)

    def test_raises_on_binary_garbage(self, state_file: Path):
        """If the file contains binary garbage, raise error."""
        state_file.write_bytes(b"\x00\x01\x02\xff\xfe")
        with pytest.raises(StateStoreCorruptedError):
            JsonStateStore(file_path=state_file)


# ---------------------------------------------------------------------------
# Task CRUD tests
# ---------------------------------------------------------------------------


class TestTaskOperations:
    """Tests for task create/read/update/delete operations."""

    def test_create_and_get_task(self, store: JsonStateStore):
        """create_task persists a task that can be retrieved with get_task."""
        task = _make_task()
        store.create_task(task)

        retrieved = store.get_task("task-1")
        assert retrieved is not None
        assert retrieved.id == "task-1"
        assert retrieved.yuque_url == "https://hellobike.yuque.com/group/book/doc1"
        assert retrieved.created_at == "2024-01-01T00:00:00Z"

    def test_get_task_returns_none_for_missing(self, store: JsonStateStore):
        """get_task returns None when task_id doesn't exist."""
        assert store.get_task("nonexistent") is None

    def test_list_tasks_empty(self, store: JsonStateStore):
        """list_tasks returns empty list when no tasks exist."""
        assert store.list_tasks() == []

    def test_list_tasks_multiple(self, store: JsonStateStore):
        """list_tasks returns all created tasks."""
        store.create_task(_make_task("t1", "url1"))
        store.create_task(_make_task("t2", "url2"))
        store.create_task(_make_task("t3", "url3"))

        tasks = store.list_tasks()
        assert len(tasks) == 3
        ids = {t.id for t in tasks}
        assert ids == {"t1", "t2", "t3"}

    def test_update_task_fields(self, store: JsonStateStore):
        """update_task modifies specific fields without affecting others."""
        task = _make_task(polling_interval_minutes=30)
        store.create_task(task)

        store.update_task("task-1", last_status="commit_ok", last_fetched_at="2024-06-01T00:00:00Z")

        updated = store.get_task("task-1")
        assert updated is not None
        assert updated.last_status == "commit_ok"
        assert updated.last_fetched_at == "2024-06-01T00:00:00Z"
        # Unchanged fields remain
        assert updated.polling_interval_minutes == 30

    def test_update_task_nonexistent_is_noop(self, store: JsonStateStore):
        """update_task on a nonexistent task does nothing (no error)."""
        store.update_task("nonexistent", last_status="idle")
        # No exception raised

    def test_delete_task(self, store: JsonStateStore):
        """delete_task removes the task from the store."""
        store.create_task(_make_task())
        assert store.get_task("task-1") is not None

        store.delete_task("task-1")
        assert store.get_task("task-1") is None

    def test_delete_task_removes_commits(self, store: JsonStateStore):
        """delete_task also removes associated commit records."""
        store.create_task(_make_task())
        store.append_commit(_make_commit())

        store.delete_task("task-1")
        assert store.list_commits("task-1") == []

    def test_delete_nonexistent_is_noop(self, store: JsonStateStore):
        """delete_task on a nonexistent task does nothing."""
        store.delete_task("nonexistent")
        # No exception raised

    def test_task_roundtrip_preserves_all_fields(self, store: JsonStateStore):
        """All TrackingTask fields survive a create→get roundtrip."""
        task = TrackingTask(
            id="full-task",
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
        store.create_task(task)

        retrieved = store.get_task("full-task")
        assert retrieved is not None
        assert retrieved.id == task.id
        assert retrieved.yuque_url == task.yuque_url
        assert retrieved.document_title == task.document_title
        assert retrieved.doc_type == task.doc_type
        assert retrieved.polling_interval_minutes == task.polling_interval_minutes
        assert retrieved.ai_summary_enabled == task.ai_summary_enabled
        assert retrieved.notification_enabled == task.notification_enabled
        assert retrieved.notification_channels == task.notification_channels
        assert retrieved.created_at == task.created_at
        assert retrieved.last_fetched_at == task.last_fetched_at
        assert retrieved.last_committed_at == task.last_committed_at
        assert retrieved.last_status == task.last_status


# ---------------------------------------------------------------------------
# URL uniqueness tests
# ---------------------------------------------------------------------------


class TestExistsByUrl:
    """Tests for exists_by_url URL uniqueness check."""

    def test_returns_false_when_no_tasks(self, store: JsonStateStore):
        """exists_by_url returns False when store is empty."""
        assert store.exists_by_url("https://hellobike.yuque.com/g/b/d") is False

    def test_returns_true_for_existing_url(self, store: JsonStateStore):
        """exists_by_url returns True when a task with that URL exists."""
        url = "https://hellobike.yuque.com/group/book/doc1"
        store.create_task(_make_task(yuque_url=url))
        assert store.exists_by_url(url) is True

    def test_returns_false_for_different_url(self, store: JsonStateStore):
        """exists_by_url returns False for a URL not tracked by any task."""
        store.create_task(_make_task(yuque_url="https://hellobike.yuque.com/g/b/d1"))
        assert store.exists_by_url("https://hellobike.yuque.com/g/b/d2") is False

    def test_returns_false_after_task_deleted(self, store: JsonStateStore):
        """exists_by_url returns False after the task with that URL is deleted."""
        url = "https://hellobike.yuque.com/group/book/doc1"
        store.create_task(_make_task(yuque_url=url))
        store.delete_task("task-1")
        assert store.exists_by_url(url) is False


# ---------------------------------------------------------------------------
# Commit operations tests
# ---------------------------------------------------------------------------


class TestCommitOperations:
    """Tests for commit append/get/list/update operations."""

    def test_append_and_get_commit(self, store: JsonStateStore):
        """append_commit persists a record retrievable by get_commit."""
        store.create_task(_make_task())
        record = _make_commit()
        store.append_commit(record)

        retrieved = store.get_commit("task-1", "abc1234567890def")
        assert retrieved is not None
        assert retrieved.task_id == "task-1"
        assert retrieved.commit_hash == "abc1234567890def"
        assert retrieved.committed_at == "2024-01-01T10:00:00Z"

    def test_get_commit_returns_none_for_missing(self, store: JsonStateStore):
        """get_commit returns None when commit doesn't exist."""
        store.create_task(_make_task())
        assert store.get_commit("task-1", "nonexistent") is None

    def test_list_commits_empty(self, store: JsonStateStore):
        """list_commits returns empty list when no commits exist."""
        store.create_task(_make_task())
        assert store.list_commits("task-1") == []

    def test_list_commits_sorted_descending(self, store: JsonStateStore):
        """list_commits returns commits sorted by committed_at descending."""
        store.create_task(_make_task())
        store.append_commit(_make_commit(committed_at="2024-01-01T08:00:00Z", commit_hash="h1"))
        store.append_commit(_make_commit(committed_at="2024-01-01T12:00:00Z", commit_hash="h2"))
        store.append_commit(_make_commit(committed_at="2024-01-01T10:00:00Z", commit_hash="h3"))

        commits = store.list_commits("task-1")
        assert len(commits) == 3
        assert commits[0].commit_hash == "h2"  # 12:00 (most recent)
        assert commits[1].commit_hash == "h3"  # 10:00
        assert commits[2].commit_hash == "h1"  # 08:00 (oldest)

    def test_list_commits_for_nonexistent_task(self, store: JsonStateStore):
        """list_commits returns empty list for a task that doesn't exist."""
        assert store.list_commits("nonexistent") == []

    def test_update_commit_fields(self, store: JsonStateStore):
        """update_commit modifies specific fields of a commit record."""
        store.create_task(_make_task())
        store.append_commit(_make_commit())

        store.update_commit(
            "task-1",
            "abc1234567890def",
            summary_text="变更摘要",
            summary_provider="qwen",
        )

        updated = store.get_commit("task-1", "abc1234567890def")
        assert updated is not None
        assert updated.summary_text == "变更摘要"
        assert updated.summary_provider == "qwen"
        # Unchanged fields remain
        assert updated.committed_at == "2024-01-01T10:00:00Z"

    def test_update_commit_nonexistent_is_noop(self, store: JsonStateStore):
        """update_commit on a nonexistent commit does nothing."""
        store.create_task(_make_task())
        store.update_commit("task-1", "nonexistent", summary_text="test")
        # No exception raised

    def test_commit_roundtrip_preserves_all_fields(self, store: JsonStateStore):
        """All CommitRecord fields survive an append→get roundtrip."""
        store.create_task(_make_task())
        record = CommitRecord(
            task_id="task-1",
            commit_hash="deadbeef12345678",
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
        store.append_commit(record)

        retrieved = store.get_commit("task-1", "deadbeef12345678")
        assert retrieved is not None
        assert retrieved.task_id == record.task_id
        assert retrieved.commit_hash == record.commit_hash
        assert retrieved.committed_at == record.committed_at
        assert retrieved.yuque_updated_at == record.yuque_updated_at
        assert retrieved.summary_text == record.summary_text
        assert retrieved.summary_provider == record.summary_provider
        assert retrieved.summary_model == record.summary_model
        assert retrieved.summary_generated_at == record.summary_generated_at
        assert retrieved.notification_results == record.notification_results


# ---------------------------------------------------------------------------
# Persistence tests
# ---------------------------------------------------------------------------


class TestPersistence:
    """Tests verifying data survives across store instances."""

    def test_task_persists_across_instances(self, state_file: Path):
        """Data written by one instance is readable by a new instance."""
        store1 = JsonStateStore(file_path=state_file)
        store1.create_task(_make_task())

        store2 = JsonStateStore(file_path=state_file)
        task = store2.get_task("task-1")
        assert task is not None
        assert task.yuque_url == "https://hellobike.yuque.com/group/book/doc1"

    def test_commit_persists_across_instances(self, state_file: Path):
        """Commit records written by one instance are readable by a new instance."""
        store1 = JsonStateStore(file_path=state_file)
        store1.create_task(_make_task())
        store1.append_commit(_make_commit())

        store2 = JsonStateStore(file_path=state_file)
        commit = store2.get_commit("task-1", "abc1234567890def")
        assert commit is not None

    def test_delete_persists_across_instances(self, state_file: Path):
        """Deletions are persisted to disk."""
        store1 = JsonStateStore(file_path=state_file)
        store1.create_task(_make_task())
        store1.delete_task("task-1")

        store2 = JsonStateStore(file_path=state_file)
        assert store2.get_task("task-1") is None


# ---------------------------------------------------------------------------
# Atomic write tests
# ---------------------------------------------------------------------------


class TestAtomicWrite:
    """Tests verifying atomic write behavior."""

    def test_file_is_valid_json_after_write(self, state_file: Path):
        """After any operation, the file contains valid JSON."""
        store = JsonStateStore(file_path=state_file)
        store.create_task(_make_task())

        data = json.loads(state_file.read_text(encoding="utf-8"))
        assert data["version"] == 1
        assert "task-1" in data["tasks"]

    def test_no_temp_files_left_after_write(self, state_file: Path):
        """No temporary files remain in the directory after a successful write."""
        store = JsonStateStore(file_path=state_file)
        store.create_task(_make_task())

        parent = state_file.parent
        temp_files = list(parent.glob(".state_*.tmp"))
        assert temp_files == []
