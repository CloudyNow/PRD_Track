"""Unit tests for LLM_Summarizer."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from src.exceptions import LlmError, LlmTimeoutError
from src.llm_summarizer import SYSTEM_PROMPT_ZH, LLMSummarizer


@pytest.fixture
def mock_provider() -> MagicMock:
    """Create a mock LLMProvider."""
    provider = MagicMock()
    provider.name = "test-provider"
    provider.summarize.return_value = "这是一段摘要文本"
    return provider


@pytest.fixture
def summarizer(mock_provider: MagicMock) -> LLMSummarizer:
    """Create an LLMSummarizer with default settings."""
    return LLMSummarizer(
        provider=mock_provider,
        model="test-model",
        max_diff_chars=5000,
    )


class TestSummarizeSuccess:
    """Test successful summarization."""

    def test_returns_summary_tuple(self, summarizer: LLMSummarizer, mock_provider: MagicMock):
        """Success case: returns (summary, provider_name, model, timestamp)."""
        diff = "--- a/content.md\n+++ b/content.md\n@@ -1 +1 @@\n-old\n+new"

        result = summarizer.summarize(diff)

        assert len(result) == 4
        summary, provider_name, model, generated_at = result
        assert summary == "这是一段摘要文本"
        assert provider_name == "test-provider"
        assert model == "test-model"
        # generated_at should be a valid ISO format timestamp
        assert "T" in generated_at

    def test_provider_called_with_correct_args(
        self, summarizer: LLMSummarizer, mock_provider: MagicMock
    ):
        """Provider.summarize is called with correct args (system prompt, model, diff_text)."""
        diff = "some diff content"

        summarizer.summarize(diff)

        mock_provider.summarize.assert_called_once_with(
            diff, "test-model", SYSTEM_PROMPT_ZH
        )

    def test_extra_params_passed_through(self, mock_provider: MagicMock):
        """Extra params are passed through to provider.summarize."""
        extra = {"temperature": 0.7, "top_p": 0.9}
        summarizer = LLMSummarizer(
            provider=mock_provider,
            model="test-model",
            max_diff_chars=5000,
            extra_params=extra,
        )
        diff = "some diff"

        summarizer.summarize(diff)

        mock_provider.summarize.assert_called_once_with(
            diff, "test-model", SYSTEM_PROMPT_ZH, temperature=0.7, top_p=0.9
        )


class TestTruncation:
    """Test diff truncation logic."""

    def test_diff_exceeding_max_chars_gets_truncated(self, mock_provider: MagicMock):
        """Truncation: diff exceeding max_diff_chars gets truncated, suffix appended."""
        mock_provider.summarize.return_value = "摘要内容"
        summarizer = LLMSummarizer(
            provider=mock_provider,
            model="test-model",
            max_diff_chars=10,
        )
        diff = "a" * 20  # exceeds max_diff_chars of 10

        summary, _, _, _ = summarizer.summarize(diff)

        # Summary should have the truncation suffix
        assert summary == "摘要内容（基于截断内容生成）"
        # Provider should receive truncated diff
        call_args = mock_provider.summarize.call_args
        assert len(call_args[0][0]) == 10

    def test_diff_at_max_chars_not_truncated(self, mock_provider: MagicMock):
        """Diff exactly at max_diff_chars is not truncated."""
        mock_provider.summarize.return_value = "摘要内容"
        summarizer = LLMSummarizer(
            provider=mock_provider,
            model="test-model",
            max_diff_chars=10,
        )
        diff = "a" * 10  # exactly at limit

        summary, _, _, _ = summarizer.summarize(diff)

        assert summary == "摘要内容"
        assert "截断" not in summary


class TestFailureDegradation:
    """Test failure degradation behavior."""

    def test_timeout_returns_degraded_message(
        self, summarizer: LLMSummarizer, mock_provider: MagicMock
    ):
        """Timeout: returns degraded message '摘要生成失败：LLM 超时'."""
        mock_provider.summarize.side_effect = LlmTimeoutError("connection timed out")

        summary, provider_name, model, generated_at = summarizer.summarize("diff")

        assert summary == "摘要生成失败：LLM 超时"
        assert provider_name == "test-provider"
        assert model == "test-model"
        assert "T" in generated_at

    def test_llm_error_returns_degraded_message(
        self, summarizer: LLMSummarizer, mock_provider: MagicMock
    ):
        """LlmError: returns degraded message '摘要生成失败：{reason}'."""
        mock_provider.summarize.side_effect = LlmError("API rate limit exceeded")

        summary, _, _, _ = summarizer.summarize("diff")

        assert summary == "摘要生成失败：API rate limit exceeded"

    def test_generic_exception_returns_degraded_message(
        self, summarizer: LLMSummarizer, mock_provider: MagicMock
    ):
        """Generic Exception: returns degraded message '摘要生成失败：{reason}'."""
        mock_provider.summarize.side_effect = RuntimeError("unexpected failure")

        summary, _, _, _ = summarizer.summarize("diff")

        assert summary == "摘要生成失败：unexpected failure"

    def test_truncation_suffix_not_appended_on_failure(self, mock_provider: MagicMock):
        """When provider fails on truncated input, suffix is NOT appended."""
        mock_provider.summarize.side_effect = LlmTimeoutError("timeout")
        summarizer = LLMSummarizer(
            provider=mock_provider,
            model="test-model",
            max_diff_chars=5,
        )
        diff = "a" * 100  # will be truncated

        summary, _, _, _ = summarizer.summarize(diff)

        # Degraded message should not have truncation suffix
        assert summary == "摘要生成失败：LLM 超时"
