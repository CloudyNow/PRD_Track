"""Data models for PRD 版本控制 Agent.

Defines the core dataclasses and type aliases used across the application:
- TrackingTask: mutable dataclass representing a PRD tracking task
- CommitRecord: mutable dataclass representing a Git commit record
- FetchResult: frozen dataclass representing an MCP fetch result
- CommitOutcome: frozen dataclass representing a commit operation outcome
- NotifyResult: frozen dataclass representing a notification send result
- TaskStatus: Literal type for task execution states
"""

# 模块说明：核心数据模型定义
# 定义了整个应用中使用的数据结构，包括：
# - TrackingTask: 追踪任务（可变），记录用户注册的 PRD 追踪配置
# - CommitRecord: 提交记录（可变），记录每次 Git 提交的元数据和摘要
# - FetchResult: 拉取结果（不可变），MCP 拉取文档后的标准化输出
# - CommitOutcome: 提交结果（不可变），Git 写入操作的返回值
# - NotifyResult: 通知结果（不可变），通知渠道发送后的状态
# - TaskStatus: 任务状态字面量类型，约束所有合法的状态值

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Literal, Optional


# 任务执行状态类型 - 使用 Literal 约束所有合法状态值
# idle: 空闲等待中
# fetching/committing/summarizing/notifying: 各阶段执行中
# commit_ok: 本次执行产生了新提交
# no_change: 文档内容无变化
# fetch_timeout/fetch_error/invalid_url/unsupported_doc_type/commit_error: 各类错误状态
TaskStatus = Literal[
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
    "paused",
]


@dataclass
class TrackingTask:
    """A PRD tracking task registered by the user.

    Mutable dataclass — fields like document_title, last_fetched_at,
    last_committed_at, and last_status are updated during task execution.
    """

    # 追踪任务数据类 - 用户注册的 PRD 文档追踪配置
    # 职责：
    # - 存储任务的唯一标识和目标语雀 URL
    # - 记录轮询频率、AI 摘要开关、通知配置等用户偏好
    # - 维护运行时状态（最近拉取时间、最近提交时间、最近状态）

    id: str  # 任务唯一标识符（UUID 前 12 位）
    yuque_url: str  # 语雀文档 URL
    document_title: Optional[str] = None  # 文档标题（首次拉取后填充）
    doc_type: Optional[str] = None  # 文档类型（doc/markdown/lakesheet/lakeboard）
    polling_interval_minutes: int = 30  # 轮询间隔（分钟）
    ai_summary_enabled: bool = True  # 是否启用 AI 摘要
    notification_enabled: bool = False  # 是否启用通知
    notification_channels: List[str] = field(default_factory=list)  # 通知渠道列表
    created_at: str = ""  # 任务创建时间（ISO8601）
    last_fetched_at: Optional[str] = None  # 最近一次拉取时间
    last_committed_at: Optional[str] = None  # 最近一次提交时间
    last_status: Optional[str] = None  # 最近一次执行状态
    tracking_enabled: bool = True  # 是否启用追踪（False 时暂停轮询）
    last_error_message: Optional[str] = None  # 最近一次错误信息


@dataclass
class CommitRecord:
    """A record of a Git commit produced by the Watcher.

    Mutable dataclass — summary and notification fields are updated
    after the commit is created.
    """

    # 提交记录数据类 - 记录每次 Git 提交的完整信息
    # 职责：
    # - 关联任务 ID 和 commit hash
    # - 记录提交时间和语雀文档更新时间
    # - 存储 AI 摘要结果（文本、Provider、模型、生成时间）
    # - 存储各通知渠道的发送结果

    task_id: str  # 所属任务 ID
    commit_hash: str  # Git commit 完整哈希值
    committed_at: str  # 提交时间（ISO8601）
    yuque_updated_at: Optional[str] = None  # 语雀文档的更新时间
    summary_text: Optional[str] = None  # AI 生成的变更摘要文本
    summary_provider: Optional[str] = None  # 摘要使用的 LLM Provider 名称
    summary_model: Optional[str] = None  # 摘要使用的模型名称
    summary_generated_at: Optional[str] = None  # 摘要生成时间（ISO8601）
    notification_results: Dict[str, dict] = field(default_factory=dict)  # 通知结果 {渠道名: {ok, error, sent_at}}


@dataclass(frozen=True)
class FetchResult:
    """Result of an MCP fetch operation.

    Frozen dataclass — immutable after creation.
    """

    # MCP 拉取结果数据类（不可变）
    # 职责：
    # - 标准化 MCP 工具返回的文档数据
    # - 包含文档类型、标题、正文、更新时间等核心字段
    # - resource_urls 用于画板类型文档的资源链接列表

    doc_type: Literal["doc", "markdown", "lakesheet", "lakeboard"]  # 文档类型
    title: str  # 文档标题
    body: str  # 文档正文内容（HTML/Markdown/JSON 等原始格式）
    yuque_updated_at: str  # 语雀侧的文档更新时间
    resource_urls: List[str] = field(default_factory=list)  # 资源 URL 列表（画板类型使用）
    raw: dict = field(default_factory=dict)  # MCP 返回的原始数据（用于调试）


@dataclass(frozen=True)
class CommitOutcome:
    """Outcome of a Repo_Manager write_and_commit operation.

    Frozen dataclass — immutable after creation.
    """

    # Git 提交操作结果数据类（不可变）
    # 职责：
    # - 表示 write_and_commit 操作的结果
    # - status 为 "commit_ok" 表示产生了新提交
    # - status 为 "no_change" 表示内容无变化，未产生提交

    status: Literal["commit_ok", "no_change"]  # 操作结果状态
    commit_hash: Optional[str] = None  # 新提交的完整哈希值（no_change 时为 None）
    committed_at: Optional[str] = None  # 提交时间（ISO8601）
    short_hash: Optional[str] = None  # 提交哈希的前 7 位缩写


@dataclass(frozen=True)
class NotifyResult:
    """Result of a notification channel send operation.

    Frozen dataclass — immutable after creation.
    """

    # 通知发送结果数据类（不可变）
    # 职责：
    # - 表示单个通知渠道的发送结果
    # - ok=True 表示发送成功，ok=False 表示发送失败
    # - 失败时 error 字段包含错误描述

    ok: bool  # 是否发送成功
    error: Optional[str] = None  # 错误信息（成功时为 None）
    sent_at: Optional[str] = None  # 发送成功时间（ISO8601）
