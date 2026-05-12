"""State Store: persistence layer for tracking tasks and commit records.

Defines the StateStore Protocol and a JSON-file-based implementation (JsonStateStore).
The JSON store uses atomic writes (threading.Lock + tempfile + fsync + os.replace)
to ensure data integrity.
"""

# 模块说明：状态持久化层
# 定义了 StateStore 协议接口和基于 JSON 文件的实现（JsonStateStore）。
# 核心特性：
# - 线程安全：使用 threading.Lock 保护所有读写操作
# - 原子写入：通过 tempfile + fsync + os.replace 确保数据完整性
# - 数据模型：tasks（追踪任务）和 commits（提交记录）两个顶层集合
# - 容错处理：文件损坏时抛出 StateStoreCorruptedError

from __future__ import annotations

import json
import os
import tempfile
import threading
from dataclasses import asdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Protocol

from src.exceptions import StateStoreCorruptedError
from src.models import CommitRecord, TrackingTask


class StateStore(Protocol):
    """Abstract protocol for state persistence.

    状态存储协议 - 定义了任务和提交记录的 CRUD 接口。
    所有具体实现（JSON、SQLite 等）必须遵循此协议。
    """

    def list_tasks(self) -> List[TrackingTask]: ...

    def get_task(self, task_id: str) -> Optional[TrackingTask]: ...

    def exists_by_url(self, yuque_url: str) -> bool: ...

    def create_task(self, task: TrackingTask) -> None: ...

    def update_task(self, task_id: str, **fields: Any) -> None: ...

    def delete_task(self, task_id: str) -> None: ...

    def list_commits(self, task_id: str) -> List[CommitRecord]: ...

    def get_commit(self, task_id: str, commit_hash: str) -> Optional[CommitRecord]: ...

    def append_commit(self, record: CommitRecord) -> None: ...

    def update_commit(self, task_id: str, commit_hash: str, **fields: Any) -> None: ...


def _task_from_dict(data: Dict[str, Any]) -> TrackingTask:
    """Construct a TrackingTask from a dictionary.

    从字典构造 TrackingTask 实例，对缺失字段使用默认值。

    参数:
        data: 包含任务字段的字典

    返回:
        TrackingTask 实例
    """
    return TrackingTask(
        id=data["id"],
        yuque_url=data["yuque_url"],
        document_title=data.get("document_title"),
        doc_type=data.get("doc_type"),
        polling_interval_minutes=data.get("polling_interval_minutes", 30),
        ai_summary_enabled=data.get("ai_summary_enabled", True),
        notification_enabled=data.get("notification_enabled", False),
        notification_channels=data.get("notification_channels", []),
        created_at=data.get("created_at", ""),
        last_fetched_at=data.get("last_fetched_at"),
        last_committed_at=data.get("last_committed_at"),
        last_status=data.get("last_status"),
        tracking_enabled=data.get("tracking_enabled", True),
        last_error_message=data.get("last_error_message"),
    )


def _commit_from_dict(data: Dict[str, Any]) -> CommitRecord:
    """Construct a CommitRecord from a dictionary.

    从字典构造 CommitRecord 实例，对缺失字段使用默认值。

    参数:
        data: 包含提交记录字段的字典

    返回:
        CommitRecord 实例
    """
    return CommitRecord(
        task_id=data["task_id"],
        commit_hash=data["commit_hash"],
        committed_at=data["committed_at"],
        yuque_updated_at=data.get("yuque_updated_at"),
        summary_text=data.get("summary_text"),
        summary_provider=data.get("summary_provider"),
        summary_model=data.get("summary_model"),
        summary_generated_at=data.get("summary_generated_at"),
        notification_results=data.get("notification_results", {}),
    )


# 空状态文件的初始 Schema 结构
_EMPTY_SCHEMA: Dict[str, Any] = {"version": 1, "tasks": {}, "commits": {}}


class JsonStateStore:
    """JSON-file-based state store implementation.

    Schema:
        {
            "version": 1,
            "tasks": { task_id: { ... } },
            "commits": { task_id: [ { ... }, ... ] }
        }

    Atomic write strategy:
        1. Acquire threading.Lock
        2. Write to a temporary file in the same directory
        3. os.fsync the file descriptor
        4. os.replace the temp file over the target (atomic on same filesystem)
    """

    # JSON 文件状态存储实现
    # 职责：
    # - 将任务和提交记录持久化到单个 JSON 文件
    # - 通过线程锁保证并发安全
    # - 通过原子写入（tempfile + fsync + os.replace）保证数据完整性
    # - 启动时自动加载或创建状态文件

    def __init__(self, file_path: Path) -> None:
        """初始化 JSON 状态存储。

        参数:
            file_path: 状态文件路径（如 data/state.json）
        """
        self._file_path = file_path
        self._lock = threading.Lock()  # 线程锁，保护所有读写操作
        self._data: Dict[str, Any] = self._load_or_create()

    def _load_or_create(self) -> Dict[str, Any]:
        """Load existing state file or create a new one with empty schema.

        加载已有状态文件，或创建新的空状态文件。

        返回:
            状态数据字典

        异常:
            StateStoreCorruptedError: 文件损坏或无法解析时抛出
        """
        if not self._file_path.exists():
            # 文件不存在，创建目录并写入空 Schema
            self._file_path.parent.mkdir(parents=True, exist_ok=True)
            self._atomic_write(_EMPTY_SCHEMA)
            return {**_EMPTY_SCHEMA, "tasks": {}, "commits": {}}

        try:
            text = self._file_path.read_text(encoding="utf-8")
            data = json.loads(text)
            # 校验基本结构：必须是 dict 且包含 version 字段
            if not isinstance(data, dict) or "version" not in data:
                raise StateStoreCorruptedError(
                    f"State file is corrupted: missing 'version' key in {self._file_path}"
                )
            # 确保顶层必要键存在
            data.setdefault("tasks", {})
            data.setdefault("commits", {})
            return data
        except (json.JSONDecodeError, UnicodeDecodeError, OSError) as exc:
            raise StateStoreCorruptedError(
                f"State file is corrupted or unreadable: {self._file_path} ({exc})"
            ) from exc

    def _atomic_write(self, data: Dict[str, Any]) -> None:
        """Write data to file atomically using tempfile + fsync + os.replace.

        原子写入数据到文件。

        流程:
            1. 在同目录下创建临时文件
            2. 将 JSON 数据写入临时文件
            3. 调用 fsync 确保数据落盘
            4. 使用 os.replace 原子替换目标文件（同文件系统下为原子操作）

        参数:
            data: 要写入的状态数据字典
        """
        self._file_path.parent.mkdir(parents=True, exist_ok=True)
        fd = None
        tmp_path = None
        try:
            # 在同目录下创建临时文件（确保与目标文件在同一文件系统）
            fd_int, tmp_path = tempfile.mkstemp(
                dir=str(self._file_path.parent),
                prefix=".state_",
                suffix=".tmp",
            )
            fd = os.fdopen(fd_int, "w", encoding="utf-8")
            json.dump(data, fd, ensure_ascii=False, indent=2)
            fd.flush()
            os.fsync(fd.fileno())  # 确保数据写入磁盘
            fd.close()
            fd = None
            # 原子替换目标文件
            os.replace(tmp_path, str(self._file_path))
        except Exception:
            # 异常时清理临时文件
            if fd is not None:
                fd.close()
            if tmp_path and os.path.exists(tmp_path):
                os.unlink(tmp_path)
            raise

    def _save(self) -> None:
        """Persist current in-memory state to disk atomically.

        将当前内存中的状态数据原子写入磁盘。
        """
        self._atomic_write(self._data)

    # --- 任务操作 ---

    def list_tasks(self) -> List[TrackingTask]:
        """Return all tracking tasks.

        返回所有追踪任务列表。

        返回:
            TrackingTask 实例列表
        """
        with self._lock:
            return [_task_from_dict(t) for t in self._data["tasks"].values()]

    def get_task(self, task_id: str) -> Optional[TrackingTask]:
        """Return a task by ID, or None if not found.

        根据任务 ID 获取任务，不存在时返回 None。

        参数:
            task_id: 任务唯一标识符

        返回:
            TrackingTask 实例或 None
        """
        with self._lock:
            task_data = self._data["tasks"].get(task_id)
            if task_data is None:
                return None
            return _task_from_dict(task_data)

    def exists_by_url(self, yuque_url: str) -> bool:
        """Check if any task already tracks the given URL.

        检查是否已有任务追踪指定的语雀 URL（防止重复添加）。

        参数:
            yuque_url: 语雀文档 URL

        返回:
            True 表示已存在，False 表示不存在
        """
        with self._lock:
            for task_data in self._data["tasks"].values():
                if task_data.get("yuque_url") == yuque_url:
                    return True
            return False

    def create_task(self, task: TrackingTask) -> None:
        """Persist a new tracking task.

        创建并持久化一个新的追踪任务。
        同时为该任务初始化空的提交记录列表。

        参数:
            task: 要创建的 TrackingTask 实例
        """
        with self._lock:
            self._data["tasks"][task.id] = asdict(task)
            self._data["commits"].setdefault(task.id, [])  # 初始化提交记录列表
            self._save()

    def update_task(self, task_id: str, **fields: Any) -> None:
        """Update specific fields of an existing task.

        更新已有任务的指定字段。任务不存在时静默返回。

        参数:
            task_id: 任务唯一标识符
            **fields: 要更新的字段键值对
        """
        with self._lock:
            if task_id not in self._data["tasks"]:
                return
            self._data["tasks"][task_id].update(fields)
            self._save()

    def delete_task(self, task_id: str) -> None:
        """Remove a task and its commit records from the store.

        删除任务及其所有关联的提交记录。

        参数:
            task_id: 任务唯一标识符
        """
        with self._lock:
            self._data["tasks"].pop(task_id, None)
            self._data["commits"].pop(task_id, None)
            self._save()

    # --- 提交记录操作 ---

    def list_commits(self, task_id: str) -> List[CommitRecord]:
        """Return all commits for a task, sorted by committed_at descending.

        返回指定任务的所有提交记录，按提交时间倒序排列。

        参数:
            task_id: 任务唯一标识符

        返回:
            CommitRecord 实例列表（最新的在前）
        """
        with self._lock:
            commits_data = self._data["commits"].get(task_id, [])
            commits = [_commit_from_dict(c) for c in commits_data]
            commits.sort(key=lambda c: c.committed_at, reverse=True)
            return commits

    def get_commit(self, task_id: str, commit_hash: str) -> Optional[CommitRecord]:
        """Return a specific commit record, or None if not found.

        根据任务 ID 和 commit hash 获取特定提交记录。

        参数:
            task_id: 任务唯一标识符
            commit_hash: Git commit 完整哈希值

        返回:
            CommitRecord 实例或 None
        """
        with self._lock:
            for commit_data in self._data["commits"].get(task_id, []):
                if commit_data.get("commit_hash") == commit_hash:
                    return _commit_from_dict(commit_data)
            return None

    def append_commit(self, record: CommitRecord) -> None:
        """Append a new commit record for the task.

        追加一条新的提交记录。

        参数:
            record: 要追加的 CommitRecord 实例
        """
        with self._lock:
            self._data["commits"].setdefault(record.task_id, [])
            self._data["commits"][record.task_id].append(asdict(record))
            self._save()

    def update_commit(self, task_id: str, commit_hash: str, **fields: Any) -> None:
        """Update specific fields of an existing commit record.

        更新已有提交记录的指定字段（如摘要文本、通知结果等）。

        参数:
            task_id: 任务唯一标识符
            commit_hash: Git commit 完整哈希值
            **fields: 要更新的字段键值对
        """
        with self._lock:
            for commit_data in self._data["commits"].get(task_id, []):
                if commit_data.get("commit_hash") == commit_hash:
                    commit_data.update(fields)
                    self._save()
                    return
