"""Watcher — 业务编排器。

负责编排完整的 fetch → convert → commit → summarize → notify 流水线。
每次 run_once(task_id) 执行一个任务的完整周期。
"""

# 模块说明：业务编排器（Watcher）
# 串联整个文档追踪流水线的核心模块。
# 流水线步骤：
# 1. 从 StateStore 加载任务配置
# 2. 通过 MCP 客户端拉取语雀文档
# 3. 使用 MarkdownConverter 转换为 Markdown
# 4. 通过 RepoManager 写入 Git 仓库并判断是否有变更
# 5. 若有变更，记录 commit 到 StateStore
# 6. 可选：通过 LLMSummarizer 生成 AI 变更摘要
# 7. 可选：通过 Notifier 发送通知
# 设计原则：
# - 每个步骤的异常独立处理，不影响后续步骤
# - 摘要和通知失败采用降级策略（记录错误但不中断流程）
# - 所有状态变更通过 StateStore 持久化

from __future__ import annotations

import difflib
import logging
from datetime import datetime
from typing import Callable

from config import AppConfig
from src.exceptions import (
    CommitError,
    ConvertError,
    FetchError,
    FetchTimeoutError,
    InvalidUrlError,
    UnsupportedDocTypeError,
)
from src.llm_summarizer import LLMSummarizer
from src.markdown_converter import MarkdownConverter
from src.mcp_client import MCPClient
from src.models import CommitRecord
from src.notifier import Notifier, build_notification_message
from src.repo_manager import RepoManager
from src.state_store import StateStore

logger = logging.getLogger(__name__)


class Watcher:
    """编排 fetch-convert-commit-summarize-notify 流水线。

    业务编排器 - 串联文档追踪的完整流程。

    职责：
    - 加载任务配置
    - 调用 MCP 拉取文档
    - 转换为 Markdown
    - 写入 Git 仓库并提交
    - 可选：生成 AI 摘要
    - 可选：发送通知
    - 记录执行状态到 StateStore
    """

    def __init__(
        self,
        mcp: MCPClient,
        converter: MarkdownConverter,
        repo: RepoManager,
        state: StateStore,
        summarizer: LLMSummarizer,
        notifier: Notifier,
        config: AppConfig,
        clock: Callable[[], datetime] = datetime.utcnow,
    ) -> None:
        """初始化 Watcher。

        参数:
            mcp: MCP 客户端实例（用于拉取文档）
            converter: Markdown 转换器实例
            repo: Git 仓库管理器实例
            state: 状态存储实例
            summarizer: LLM 摘要生成器实例
            notifier: 通知协调器实例
            config: 应用配置实例
            clock: 时钟函数（默认 datetime.utcnow，测试时可注入）
        """
        self._mcp = mcp
        self._converter = converter
        self._repo = repo
        self._state = state
        self._summarizer = summarizer
        self._notifier = notifier
        self._config = config
        self._clock = clock
        # 任务级锁：防止同一任务并发执行（连点"立即执行"时只执行一次）
        import threading
        self._task_locks: dict[str, threading.Lock] = {}
        self._locks_lock = threading.Lock()

    def _get_task_lock(self, task_id: str):
        """获取指定任务的锁（懒创建）。"""
        with self._locks_lock:
            if task_id not in self._task_locks:
                import threading
                self._task_locks[task_id] = threading.Lock()
            return self._task_locks[task_id]

    def run_once(self, task_id: str) -> str:
        """Execute one fetch-convert-commit cycle for a task.

        执行一次完整的追踪流程。
        同一任务同一时间只允许一个 run_once 在执行，重复调用直接跳过。

        参数:
            task_id: 追踪任务的唯一标识符

        返回:
            最终的任务状态字符串（如 "commit_ok", "no_change", "fetch_error", "skipped" 等）

        流程:
            1. 获取任务锁（非阻塞，获取不到直接返回 skipped）
            2. 从 StateStore 加载任务
            3. 通过 MCP 拉取文档内容
            4. 转换为 Markdown
            4. 写入 Git 并判断是否有变更
            5. 若有变更，记录 commit 并可选生成摘要/发送通知
        """
        # 任务级锁：非阻塞获取，获取不到说明该任务正在执行中，直接跳过
        task_lock = self._get_task_lock(task_id)
        if not task_lock.acquire(blocking=False):
            logger.info("任务 %s 正在执行中，跳过重复请求", task_id, extra={"task_id": task_id})
            return "skipped"

        try:
            return self._do_run_once(task_id)
        finally:
            task_lock.release()

    def _do_run_once(self, task_id: str) -> str:
        """实际执行逻辑（已持有任务锁）。"""
        # 步骤 1：加载任务
        task = self._state.get_task(task_id)
        if task is None:
            logger.error("Task not found: %s", task_id, extra={"task_id": task_id})
            return "fetch_error"

        # 检查任务是否已暂停追踪（仅影响自动轮询，手动触发不受限）
        # 注意：手动触发时由 scheduler.run_now 调用，会传入 force=True 参数
        # 但当前 run_once 不区分来源，所以暂停检查移到 scheduler._run 中处理

        # 步骤 2：拉取文档
        try:
            fetch_result = self._mcp.fetch(task.yuque_url)
        except InvalidUrlError as e:
            logger.warning("Invalid URL for task %s: %s", task_id, e, extra={"task_id": task_id})
            self._state.update_task(task_id, last_status="invalid_url", last_error_message=str(e))
            return "invalid_url"
        except FetchTimeoutError as e:
            logger.warning("Fetch timeout for task %s: %s", task_id, e, extra={"task_id": task_id})
            self._state.update_task(task_id, last_status="fetch_timeout", last_error_message=str(e))
            return "fetch_timeout"
        except FetchError as e:
            logger.warning("Fetch error for task %s: %s", task_id, e, extra={"task_id": task_id})
            self._state.update_task(task_id, last_status="fetch_error", last_error_message=str(e))
            return "fetch_error"
        except UnsupportedDocTypeError as e:
            logger.warning("Unsupported doc type for task %s: %s", task_id, e, extra={"task_id": task_id})
            self._state.update_task(task_id, last_status="unsupported_doc_type", last_error_message=str(e))
            return "unsupported_doc_type"

        # 步骤 3：更新文档标题和最近拉取时间
        self._state.update_task(
            task_id,
            document_title=fetch_result.title,
            last_fetched_at=self._clock().isoformat(),
        )

        # 步骤 4：转换为 Markdown
        try:
            markdown_text = self._converter.convert(fetch_result)
        except ConvertError as e:
            logger.warning("Convert error for task %s: %s", task_id, e, extra={"task_id": task_id})
            self._state.update_task(task_id, last_status="fetch_error", last_error_message=str(e))
            return "fetch_error"

        # 防护：检查转换后的内容是否为空或过短（可能是错误信息）
        if not markdown_text or len(markdown_text.strip()) < 5:
            logger.warning("转换后内容为空或过短，跳过提交", extra={"task_id": task_id})
            self._state.update_task(task_id, last_status="fetch_error", last_error_message="转换后内容为空或过短")
            return "fetch_error"

        # 防护：检查新内容是否疑似错误信息（首行以错误前缀开头）
        first_line = markdown_text.strip().split("\n")[0].strip()
        error_indicators = ["HTTP", "Error", "❌", "获取", "Network Error", "请求失败"]
        if len(markdown_text.strip()) < 100:
            for indicator in error_indicators:
                if first_line.startswith(indicator):
                    logger.warning("转换后内容疑似错误信息，跳过提交: %s", first_line[:80], extra={"task_id": task_id})
                    self._state.update_task(task_id, last_status="fetch_error", last_error_message=f"内容疑似错误: {first_line[:80]}")
                    return "fetch_error"

        # 步骤 5：写入 Git 仓库并提交
        try:
            outcome = self._repo.write_and_commit(
                task_id,
                markdown_text,
                task.document_title or fetch_result.title,
                fetch_result.yuque_updated_at,
                self._clock().isoformat(),
            )
        except CommitError as e:
            logger.error("Commit error for task %s: %s", task_id, e, extra={"task_id": task_id})
            self._state.update_task(task_id, last_status="commit_error", last_error_message=str(e))
            return "commit_error"

        # 内容无变化，更新状态后返回
        if outcome.status == "no_change":
            self._state.update_task(task_id, last_status="no_change", last_error_message=None)
            logger.info("✅ 任务 %s 执行完成：文档无变更", task_id, extra={"task_id": task_id})
            return "no_change"

        # 步骤 6：记录提交信息到 StateStore
        self._state.append_commit(
            CommitRecord(
                task_id=task_id,
                commit_hash=outcome.commit_hash,
                committed_at=outcome.committed_at,
                yuque_updated_at=fetch_result.yuque_updated_at,
            )
        )
        self._state.update_task(
            task_id,
            last_committed_at=outcome.committed_at,
            last_status="commit_ok",
            last_error_message=None,
        )

        # 步骤 7：生成 AI 摘要（条件执行，失败降级）
        self._do_summarize(task_id, outcome.commit_hash)

        # 步骤 8：发送通知（条件执行，失败降级）
        self._do_notify(task_id, outcome.commit_hash, outcome.short_hash, outcome.committed_at)

        # 步骤 9：返回最终状态
        logger.info("✅ 任务 %s 执行成功：检测到变更并已提交 (commit=%s)", task_id, outcome.short_hash, extra={"task_id": task_id})
        return "commit_ok"

    def _do_summarize(self, task_id: str, commit_hash: str) -> None:
        """Run AI summarization if enabled. Failures are caught and degraded.

        执行 AI 摘要生成（条件执行）。

        行为:
            - ai_summary_enabled=True: 生成 unified diff 并调用 LLM 生成摘要
            - ai_summary_enabled=False: 记录"用户未启用 AI 摘要"
            - 生成失败时降级：记录错误信息到 summary_text 字段

        参数:
            task_id: 任务唯一标识符
            commit_hash: 本次提交的哈希值
        """
        # 重新加载任务以获取最新的 ai_summary_enabled 设置
        task = self._state.get_task(task_id)
        if task is None:
            return

        if task.ai_summary_enabled:
            try:
                # 获取 commit 前后的内容差异
                old_text, new_text = self._repo.diff_against_parent(task_id, commit_hash)

                # 第一次提交（无旧内容）不生成 AI 摘要
                if not old_text.strip():
                    self._state.update_commit(
                        task_id, commit_hash,
                        summary_text="首次提交，无需生成变更摘要",
                    )
                    return

                # 生成 unified diff 格式（n=10 提供更多上下文，帮助 AI 识别所属模块标题）
                diff_text = "\n".join(
                    difflib.unified_diff(
                        old_text.splitlines(),
                        new_text.splitlines(),
                        lineterm="",
                        n=10,
                    )
                )
                # 调用 LLM 生成摘要
                summary_text, provider_name, model, generated_at = self._summarizer.summarize(diff_text)
                # 更新提交记录中的摘要信息
                self._state.update_commit(
                    task_id,
                    commit_hash,
                    summary_text=summary_text,
                    summary_provider=provider_name,
                    summary_model=model,
                    summary_generated_at=generated_at,
                )
            except Exception as e:
                # 摘要生成失败，降级处理：记录错误但不中断流程
                logger.error(
                    "Summarize failed for task %s, commit %s: %s",
                    task_id, commit_hash, e,
                    extra={"task_id": task_id},
                )
                self._state.update_commit(
                    task_id,
                    commit_hash,
                    summary_text=f"摘要生成失败：{e}",
                )
        else:
            # 用户未启用 AI 摘要，记录提示信息
            self._state.update_commit(
                task_id,
                commit_hash,
                summary_text="用户未启用 AI 摘要",
            )

    def _do_notify(
        self, task_id: str, commit_hash: str, short_hash: str | None, committed_at: str | None
    ) -> None:
        """Send notifications if enabled. Failures are caught and recorded.

        发送通知（条件执行）。

        行为:
            - 仅在 notification_enabled=True 且 notification_channels 非空时执行
            - 构建通知消息（包含文档标题、commit 信息、diff 链接、摘要）
            - 通过 Notifier 发送到所有配置的渠道
            - 单个渠道失败不影响其他渠道
            - 发送结果记录到提交记录的 notification_results 字段

        参数:
            task_id: 任务唯一标识符
            commit_hash: 本次提交的完整哈希值
            short_hash: 提交哈希的前 7 位缩写
            committed_at: 提交时间（ISO8601）
        """
        # 重新加载任务以获取最新的通知设置
        task = self._state.get_task(task_id)
        if task is None:
            return

        # 未启用通知或无通知渠道时跳过
        if not task.notification_enabled or not task.notification_channels:
            return

        try:
            # 获取摘要文本用于通知内容
            commit_record = self._state.get_commit(task_id, commit_hash)
            summary_text = commit_record.summary_text if commit_record else None

            # 构建 Diff 查看页面的深链接
            diff_link = f"{self._config.ui_base_url}/?page=diff&task_id={task_id}&commit={commit_hash}"

            # 构建通知消息（主题 + 正文）
            subject, body = build_notification_message(
                document_title=task.document_title or task_id,
                commit_time=committed_at or "",
                short_hash=short_hash or commit_hash[:7],
                diff_link=diff_link,
                summary_text=summary_text,
                ai_summary_enabled=task.ai_summary_enabled,
            )

            # 发送到所有配置的通知渠道
            results = self._notifier.send_all(task.notification_channels, subject, body)
            # 将发送结果记录到提交记录
            notification_results = {
                ch: {"ok": r.ok, "error": r.error, "sent_at": r.sent_at}
                for ch, r in results.items()
            }
            self._state.update_commit(
                task_id,
                commit_hash,
                notification_results=notification_results,
            )
        except Exception as e:
            # 通知发送失败，降级处理：记录错误但不中断流程
            logger.error(
                "Notify failed for task %s, commit %s: %s",
                task_id, commit_hash, e,
                extra={"task_id": task_id},
            )
            self._state.update_commit(
                task_id,
                commit_hash,
                notification_results={"_error": {"ok": False, "error": str(e), "sent_at": None}},
            )
