"""DingTalk notification channel implementation.

Sends notifications via DingTalk robot webhook using text message type.
"""

# 模块说明：钉钉通知渠道实现
# 通过钉钉机器人 Webhook 发送文本消息通知。
# 核心特性：
# - 使用 text 消息类型发送纯文本通知
# - 成功判定：HTTP 200 且响应 JSON 中 errcode == 0
# - 支持自定义超时时间
# - 所有错误均被捕获并转换为 NotifyResult（不抛出异常）

from __future__ import annotations

import logging
from datetime import datetime, timezone

import requests

from src.channels import register_channel
from src.models import NotifyResult

logger = logging.getLogger(__name__)


@register_channel("dingtalk")
class DingTalkChannel:
    """DingTalk robot webhook notification channel.

    Sends plain text messages via POST to the configured webhook URL.
    Success is determined by HTTP 200 AND response JSON errcode == 0.
    """

    # 钉钉机器人通知渠道
    # 职责：
    # - 将通知消息格式化为钉钉 text 消息格式
    # - 通过 POST 请求发送到 Webhook URL
    # - 解析响应判断发送是否成功
    # - 处理超时和网络异常

    name = "dingtalk"  # 渠道名称标识

    def __init__(self, webhook_url: str, timeout_sec: int = 10) -> None:
        """初始化钉钉通知渠道。

        参数:
            webhook_url: 钉钉机器人 Webhook URL
            timeout_sec: HTTP 请求超时时间（秒）
        """
        self._webhook_url = webhook_url
        self._timeout_sec = timeout_sec

    def send(self, subject: str, body: str) -> NotifyResult:
        """Send a text notification to DingTalk.

        发送文本通知到钉钉。

        参数:
            subject: 消息主题（会与 body 拼接为完整消息）
            body: 消息正文

        返回:
            NotifyResult 实例:
            - ok=True: 发送成功（HTTP 200 且 errcode==0）
            - ok=False: 发送失败（包含错误描述）
        """
        # 构建钉钉 text 消息格式
        payload = {
            "msgtype": "text",
            "text": {"content": f"{subject}\n{body}"},
        }

        try:
            # 发送 POST 请求到 Webhook
            resp = requests.post(
                self._webhook_url,
                json=payload,
                timeout=self._timeout_sec,
            )

            # 检查 HTTP 状态码
            if resp.status_code != 200:
                error_msg = f"HTTP {resp.status_code}: {resp.text[:200]}"
                logger.error(
                    "DingTalk send failed: %s",
                    error_msg,
                    extra={"channel": "dingtalk"},
                )
                return NotifyResult(ok=False, error=error_msg)

            # 检查钉钉 API 响应中的 errcode
            data = resp.json()
            if data.get("errcode") != 0:
                error_msg = f"errcode={data.get('errcode')}, errmsg={data.get('errmsg', '')}"
                logger.error(
                    "DingTalk API error: %s",
                    error_msg,
                    extra={"channel": "dingtalk"},
                )
                return NotifyResult(ok=False, error=error_msg)

            # 发送成功
            sent_at = datetime.now(timezone.utc).isoformat()
            return NotifyResult(ok=True, sent_at=sent_at)

        except requests.Timeout:
            # 请求超时
            error_msg = f"Request timeout after {self._timeout_sec}s"
            logger.error(
                "DingTalk send timeout: %s",
                error_msg,
                extra={"channel": "dingtalk"},
            )
            return NotifyResult(ok=False, error=error_msg)

        except Exception as e:
            # 其他未预期的异常
            error_msg = f"Unexpected error: {str(e)}"
            logger.error(
                "DingTalk send error: %s",
                error_msg,
                extra={"channel": "dingtalk"},
            )
            return NotifyResult(ok=False, error=error_msg)
