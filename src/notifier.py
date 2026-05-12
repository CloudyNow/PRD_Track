"""Notifier coordinator and message template helper.

Orchestrates sending notifications across multiple channels.
Single channel failure does not affect other channels.
"""

# 模块说明：通知协调器
# 负责将通知消息分发到多个通知渠道。
# 核心特性：
# - 单个渠道失败不影响其他渠道的发送
# - 提供统一的消息模板构建函数
# - 支持动态注册的通知渠道

from __future__ import annotations

import logging
from typing import Optional

from src.channels.base import NotificationChannel
from src.models import NotifyResult

logger = logging.getLogger(__name__)


class Notifier:
    """Notification coordinator that dispatches messages to registered channels.

    Ensures that a failure in one channel does not prevent delivery to others.
    """

    # 通知协调器
    # 职责：
    # - 管理已注册的通知渠道实例
    # - 将消息分发到指定的渠道
    # - 确保单个渠道失败不影响其他渠道
    # - 收集并返回所有渠道的发送结果

    def __init__(self, channels: dict[str, NotificationChannel]) -> None:
        """初始化通知协调器。

        参数:
            channels: 已注册的通知渠道字典 {渠道名: 渠道实例}
        """
        self._channels = channels

    def send(self, channel_name: str, subject: str, body: str) -> NotifyResult:
        """Send a notification via a specific channel.

        通过指定渠道发送通知。

        参数:
            channel_name: 渠道名称（如 "dingtalk", "email"）
            subject: 消息主题
            body: 消息正文

        返回:
            NotifyResult 实例

        异常:
            ValueError: 渠道名称未注册时抛出
        """
        if channel_name not in self._channels:
            raise ValueError(f"Channel not found: {channel_name}")
        return self._channels[channel_name].send(subject, body)

    def send_all(
        self, channel_names: list[str], subject: str, body: str
    ) -> dict[str, NotifyResult]:
        """Send to all specified channels. Single channel failure doesn't affect others.

        向所有指定渠道发送通知，单个渠道失败不影响其他渠道。

        参数:
            channel_names: 要发送的渠道名称列表
            subject: 消息主题
            body: 消息正文

        返回:
            字典 {渠道名: NotifyResult}，包含每个渠道的发送结果
        """
        results: dict[str, NotifyResult] = {}
        for ch in channel_names:
            try:
                results[ch] = self.send(ch, subject, body)
            except Exception as e:
                # 单个渠道失败时记录错误并继续处理其他渠道
                logger.error(
                    "Channel '%s' send failed: %s",
                    ch,
                    str(e),
                    extra={"channel": ch},
                )
                results[ch] = NotifyResult(ok=False, error=str(e))
        return results


def build_notification_message(
    document_title: str,
    commit_time: str,
    short_hash: str,
    diff_link: str,
    summary_text: Optional[str],
    ai_summary_enabled: bool,
) -> tuple[str, str]:
    """Build notification message subject and body.

    构建通知消息的主题和正文。

    参数:
        document_title: PRD 文档标题
        commit_time: 提交时间（ISO8601）
        short_hash: commit 哈希前 7 位
        diff_link: Diff 查看页面的 URL
        summary_text: AI 生成的摘要文本（可能为 None）
        ai_summary_enabled: 该任务是否启用了 AI 摘要

    返回:
        (subject, body) 元组:
        - subject: 通知主题（如 "[PRD 变更] 文档标题"）
        - body: 通知正文（包含 commit 信息、diff 链接和摘要）
    """
    # 构建通知主题
    subject = f"[PRD 变更] {document_title}"

    # 构建通知正文
    lines = [
        f"commit 时间：{commit_time}",
        f"commit 短哈希：{short_hash}",
        f"查看 Diff：{diff_link}",
        "",
    ]

    # 根据 AI 摘要开关和摘要内容决定正文末尾内容
    if ai_summary_enabled and summary_text:
        lines.append(summary_text)
    else:
        lines.append("该任务未启用 AI 摘要，请点击上方链接查看完整 Diff。")

    body = "\n".join(lines)
    return subject, body
