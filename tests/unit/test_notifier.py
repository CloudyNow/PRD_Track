"""Unit tests for Notifier, DingTalkChannel, EmailChannel, and build_notification_message."""

from __future__ import annotations

from unittest.mock import MagicMock, patch, call

import pytest

from src.channels.dingtalk import DingTalkChannel
from src.channels.email import EmailChannel
from src.models import NotifyResult
from src.notifier import Notifier, build_notification_message


# ---------------------------------------------------------------------------
# DingTalkChannel tests
# ---------------------------------------------------------------------------


class TestDingTalkChannel:
    """Tests for DingTalkChannel.send()."""

    def test_send_success(self):
        """DingTalk send returns ok=True when HTTP 200 and errcode=0."""
        channel = DingTalkChannel(
            webhook_url="https://oapi.dingtalk.com/robot/send?token=test",
            timeout_sec=5,
        )

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {"errcode": 0, "errmsg": "ok"}

        with patch("src.channels.dingtalk.requests.post", return_value=mock_response) as mock_post:
            result = channel.send("Test Subject", "Test Body")

        assert result.ok is True
        assert result.sent_at is not None
        assert result.error is None

        mock_post.assert_called_once_with(
            "https://oapi.dingtalk.com/robot/send?token=test",
            json={"msgtype": "text", "text": {"content": "Test Subject\nTest Body"}},
            timeout=5,
        )

    def test_send_http_error(self):
        """DingTalk send returns ok=False when HTTP status is not 200."""
        channel = DingTalkChannel(webhook_url="https://example.com/webhook")

        mock_response = MagicMock()
        mock_response.status_code = 500
        mock_response.text = "Internal Server Error"

        with patch("src.channels.dingtalk.requests.post", return_value=mock_response):
            result = channel.send("Subject", "Body")

        assert result.ok is False
        assert "HTTP 500" in result.error

    def test_send_errcode_nonzero(self):
        """DingTalk send returns ok=False when errcode != 0."""
        channel = DingTalkChannel(webhook_url="https://example.com/webhook")

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {"errcode": 310000, "errmsg": "keywords not in content"}

        with patch("src.channels.dingtalk.requests.post", return_value=mock_response):
            result = channel.send("Subject", "Body")

        assert result.ok is False
        assert "errcode=310000" in result.error

    def test_send_timeout(self):
        """DingTalk send returns ok=False on request timeout."""
        import requests

        channel = DingTalkChannel(webhook_url="https://example.com/webhook", timeout_sec=3)

        with patch(
            "src.channels.dingtalk.requests.post",
            side_effect=requests.Timeout("Connection timed out"),
        ):
            result = channel.send("Subject", "Body")

        assert result.ok is False
        assert "timeout" in result.error.lower()

    def test_send_unexpected_exception(self):
        """DingTalk send returns ok=False on unexpected exceptions."""
        channel = DingTalkChannel(webhook_url="https://example.com/webhook")

        with patch(
            "src.channels.dingtalk.requests.post",
            side_effect=ConnectionError("DNS resolution failed"),
        ):
            result = channel.send("Subject", "Body")

        assert result.ok is False
        assert "DNS resolution failed" in result.error


# ---------------------------------------------------------------------------
# EmailChannel tests
# ---------------------------------------------------------------------------


class TestEmailChannel:
    """Tests for EmailChannel.send()."""

    def test_send_success_ssl(self):
        """Email send returns ok=True on successful SMTP_SSL delivery (port 465)."""
        channel = EmailChannel(
            host="smtp.example.com",
            port=465,
            username="user@example.com",
            password="secret",
            sender="sender@example.com",
            recipients=["recipient@example.com"],
        )

        mock_smtp = MagicMock()
        with patch("src.channels.email.smtplib.SMTP_SSL", return_value=mock_smtp):
            result = channel.send("Test Subject", "Test Body")

        assert result.ok is True
        assert result.sent_at is not None
        assert result.error is None
        mock_smtp.login.assert_called_once_with("user@example.com", "secret")
        mock_smtp.send_message.assert_called_once()
        mock_smtp.quit.assert_called_once()

    def test_send_success_starttls(self):
        """Email send returns ok=True on successful SMTP+STARTTLS delivery (port 587)."""
        channel = EmailChannel(
            host="smtp.example.com",
            port=587,
            username="user@example.com",
            password="secret",
            sender="sender@example.com",
            recipients=["a@example.com", "b@example.com"],
        )

        mock_smtp = MagicMock()
        with patch("src.channels.email.smtplib.SMTP", return_value=mock_smtp):
            result = channel.send("Subject", "Body")

        assert result.ok is True
        mock_smtp.starttls.assert_called_once()
        mock_smtp.login.assert_called_once()
        mock_smtp.send_message.assert_called_once()
        mock_smtp.quit.assert_called_once()

    def test_send_failure(self):
        """Email send returns ok=False when SMTP raises an exception."""
        channel = EmailChannel(
            host="smtp.example.com",
            port=465,
            username="user@example.com",
            password="secret",
            sender="sender@example.com",
            recipients=["recipient@example.com"],
        )

        with patch(
            "src.channels.email.smtplib.SMTP_SSL",
            side_effect=ConnectionRefusedError("Connection refused"),
        ):
            result = channel.send("Subject", "Body")

        assert result.ok is False
        assert "Connection refused" in result.error


# ---------------------------------------------------------------------------
# Notifier tests
# ---------------------------------------------------------------------------


class TestNotifier:
    """Tests for Notifier.send_all()."""

    def test_send_all_single_failure_does_not_affect_others(self):
        """A failing channel does not prevent other channels from sending."""
        ok_channel = MagicMock()
        ok_channel.send.return_value = NotifyResult(ok=True, sent_at="2024-01-01T00:00:00Z")

        fail_channel = MagicMock()
        fail_channel.send.side_effect = RuntimeError("channel exploded")

        notifier = Notifier(channels={"ok_ch": ok_channel, "fail_ch": fail_channel})

        results = notifier.send_all(["fail_ch", "ok_ch"], "Subject", "Body")

        assert results["ok_ch"].ok is True
        assert results["fail_ch"].ok is False
        assert "channel exploded" in results["fail_ch"].error

    def test_send_all_empty_channel_list_returns_empty_dict(self):
        """send_all with empty channel list returns empty dict."""
        notifier = Notifier(channels={"dingtalk": MagicMock()})

        results = notifier.send_all([], "Subject", "Body")

        assert results == {}

    def test_send_all_unknown_channel_returns_error(self):
        """send_all with unknown channel name returns NotifyResult with error."""
        notifier = Notifier(channels={})

        results = notifier.send_all(["nonexistent"], "Subject", "Body")

        assert results["nonexistent"].ok is False
        assert "not found" in results["nonexistent"].error.lower()

    def test_send_delegates_to_channel(self):
        """Notifier.send delegates to the correct channel."""
        mock_channel = MagicMock()
        mock_channel.send.return_value = NotifyResult(ok=True, sent_at="2024-01-01T00:00:00Z")

        notifier = Notifier(channels={"test": mock_channel})
        result = notifier.send("test", "Subject", "Body")

        assert result.ok is True
        mock_channel.send.assert_called_once_with("Subject", "Body")


# ---------------------------------------------------------------------------
# build_notification_message tests
# ---------------------------------------------------------------------------


class TestBuildNotificationMessage:
    """Tests for build_notification_message helper."""

    def test_with_ai_summary(self):
        """Message includes AI summary when ai_summary_enabled=True and summary provided."""
        subject, body = build_notification_message(
            document_title="需求文档 v2",
            commit_time="2024-06-15T10:30:00Z",
            short_hash="abc1234",
            diff_link="http://localhost:8501/?task=t1&commit=abc1234",
            summary_text="新增了用户登录模块的需求描述。",
            ai_summary_enabled=True,
        )

        assert subject == "[PRD 变更] 需求文档 v2"
        assert "commit 时间：2024-06-15T10:30:00Z" in body
        assert "commit 短哈希：abc1234" in body
        assert "http://localhost:8501/?task=t1&commit=abc1234" in body
        assert "新增了用户登录模块的需求描述。" in body
        assert "未启用 AI 摘要" not in body

    def test_without_ai_summary(self):
        """Message includes guidance text when ai_summary_enabled=False."""
        subject, body = build_notification_message(
            document_title="产品需求文档",
            commit_time="2024-06-15T10:30:00Z",
            short_hash="def5678",
            diff_link="http://localhost:8501/?task=t2&commit=def5678",
            summary_text=None,
            ai_summary_enabled=False,
        )

        assert subject == "[PRD 变更] 产品需求文档"
        assert "该任务未启用 AI 摘要" in body
        assert "点击上方链接查看完整 Diff" in body

    def test_ai_enabled_but_no_summary(self):
        """When ai_summary_enabled=True but summary_text is None, show guidance."""
        subject, body = build_notification_message(
            document_title="Doc",
            commit_time="2024-01-01T00:00:00Z",
            short_hash="1234567",
            diff_link="http://localhost:8501/?task=t3&commit=1234567",
            summary_text=None,
            ai_summary_enabled=True,
        )

        # When summary is None even with AI enabled, fall back to guidance
        assert "该任务未启用 AI 摘要" in body
