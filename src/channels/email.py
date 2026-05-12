"""Email notification channel implementation.

Sends notifications via SMTP using plain text (text/plain; charset=utf-8).
Supports SMTP_SSL (port 465) and SMTP + STARTTLS (port 587).
"""

# 模块说明：邮件通知渠道实现
# 通过 SMTP 发送纯文本邮件通知。
# 核心特性：
# - 支持 SMTP_SSL（端口 465）和 SMTP + STARTTLS（端口 587）两种连接方式
# - 邮件格式为 text/plain，UTF-8 编码
# - 支持多收件人
# - 所有错误均被捕获并转换为 NotifyResult（不抛出异常）

from __future__ import annotations

import logging
import smtplib
from datetime import datetime, timezone
from email.mime.text import MIMEText

from src.channels import register_channel
from src.models import NotifyResult

logger = logging.getLogger(__name__)


@register_channel("email")
class EmailChannel:
    """Email notification channel via SMTP.

    Uses SMTP_SSL for port 465, SMTP with STARTTLS for port 587.
    Messages are sent as text/plain with UTF-8 encoding.
    """

    # 邮件通知渠道
    # 职责：
    # - 构建 MIME 纯文本邮件
    # - 根据端口选择 SSL 或 STARTTLS 连接方式
    # - 登录 SMTP 服务器并发送邮件
    # - 处理连接和发送异常

    name = "email"  # 渠道名称标识

    def __init__(
        self,
        host: str,
        port: int,
        username: str,
        password: str,
        sender: str,
        recipients: list[str],
    ) -> None:
        """初始化邮件通知渠道。

        参数:
            host: SMTP 服务器地址
            port: SMTP 端口（465=SSL, 587=STARTTLS）
            username: SMTP 登录用户名
            password: SMTP 登录密码
            sender: 发件人地址
            recipients: 收件人地址列表
        """
        self._host = host
        self._port = port
        self._username = username
        self._password = password
        self._sender = sender
        self._recipients = recipients

    def send(self, subject: str, body: str) -> NotifyResult:
        """Send a plain text email notification.

        发送纯文本邮件通知。

        流程:
            1. 构建 MIMEText 邮件对象
            2. 根据端口选择连接方式（465=SSL, 其他=STARTTLS）
            3. 登录 SMTP 服务器
            4. 发送邮件
            5. 关闭连接

        参数:
            subject: 邮件主题
            body: 邮件正文

        返回:
            NotifyResult 实例:
            - ok=True: 发送成功
            - ok=False: 发送失败（包含错误描述）
        """
        try:
            # 构建 MIME 纯文本邮件
            msg = MIMEText(body, "plain", "utf-8")
            msg["Subject"] = subject
            msg["From"] = self._sender
            msg["To"] = ", ".join(self._recipients)

            # 根据端口选择连接方式
            if self._port == 465:
                # SSL 直连
                smtp = smtplib.SMTP_SSL(self._host, self._port)
            else:
                # 普通连接 + STARTTLS 升级
                smtp = smtplib.SMTP(self._host, self._port)
                smtp.starttls()

            try:
                # 登录并发送
                smtp.login(self._username, self._password)
                smtp.send_message(msg)
            finally:
                # 确保连接关闭
                smtp.quit()

            # 发送成功
            sent_at = datetime.now(timezone.utc).isoformat()
            return NotifyResult(ok=True, sent_at=sent_at)

        except Exception as e:
            # 捕获所有异常，转换为 NotifyResult
            error_msg = f"Email send failed: {str(e)}"
            logger.error(
                "Email send error: %s",
                error_msg,
                extra={"channel": "email"},
            )
            return NotifyResult(ok=False, error=error_msg)
