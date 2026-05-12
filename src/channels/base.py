"""NotificationChannel protocol definition.

Defines the abstract interface that all notification channels must implement.
"""

# 模块说明：通知渠道协议接口
# 定义了所有通知渠道实现必须遵循的抽象接口。
# 使用 Python Protocol（结构化子类型）实现鸭子类型约束。
# 任何实现了 name 属性和 send 方法的类都自动满足此协议。

from __future__ import annotations

from typing import Protocol

from src.models import NotifyResult


class NotificationChannel(Protocol):
    """Protocol for notification channel implementations.

    Each channel must expose a `name` attribute and a `send` method
    that delivers a message and returns a NotifyResult.
    """

    # 通知渠道协议 - 定义通知渠道的统一接口
    # 所有渠道实现必须提供：
    # - name 属性：渠道名称标识（如 "dingtalk", "email"）
    # - send 方法：发送消息并返回 NotifyResult

    name: str  # 渠道名称标识

    def send(self, subject: str, body: str) -> NotifyResult:
        """发送通知消息。

        参数:
            subject: 消息主题
            body: 消息正文

        返回:
            NotifyResult 实例（包含发送状态和错误信息）
        """
        ...
