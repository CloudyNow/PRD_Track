"""Unit tests for LLM provider registry and QwenProvider."""

import sys
from unittest.mock import MagicMock, patch

import pytest

# Create a mock dashscope module before importing providers
mock_dashscope = MagicMock()
mock_dashscope.api_key = None
mock_dashscope.base_http_api_url = None
sys.modules.setdefault("dashscope", mock_dashscope)

from src.exceptions import ConfigError, LlmError, LlmTimeoutError  # noqa: E402
from src.providers import _REGISTRY, build_provider, list_providers  # noqa: E402
from src.providers.qwen import QwenProvider  # noqa: E402


class TestProviderRegistry:
    """Tests for the provider registry (register, build_provider, list_providers)."""

    def test_build_provider_qwen_returns_instance(self):
        """build_provider('qwen', ...) returns a QwenProvider instance."""
        provider = build_provider("qwen", api_key="test-key")
        assert isinstance(provider, QwenProvider)

    def test_build_provider_unknown_raises_config_error(self):
        """build_provider('unknown', ...) raises ConfigError."""
        with pytest.raises(ConfigError, match="unknown llm_provider=unknown"):
            build_provider("unknown", api_key="test")

    def test_list_providers_includes_qwen(self):
        """list_providers() includes 'qwen'."""
        providers = list_providers()
        assert "qwen" in providers

    def test_qwen_provider_name(self):
        """QwenProvider.name == 'qwen'."""
        assert QwenProvider.name == "qwen"


class TestQwenProviderSummarize:
    """Tests for QwenProvider.summarize with mocked dashscope."""

    def test_summarize_success(self):
        """Successful summarize returns content string."""
        # Build a mock response mimicking dashscope's response structure
        mock_choice = MagicMock()
        mock_choice.message.content = "  Summary of changes  "

        mock_output = MagicMock()
        mock_output.choices = [mock_choice]

        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.output = mock_output

        mock_dashscope.Generation.call.return_value = mock_resp

        provider = build_provider("qwen", api_key="test-key")
        result = provider.summarize(
            diff_text="--- a/content.md\n+++ b/content.md\n@@ -1 +1 @@\n-old\n+new",
            model="qwen-plus",
            prompt_system="You are a helpful assistant.",
        )

        assert result == "Summary of changes"
        mock_dashscope.Generation.call.assert_called_once()

        # Verify the call arguments
        call_kwargs = mock_dashscope.Generation.call.call_args
        assert call_kwargs.kwargs["model"] == "qwen-plus"
        assert call_kwargs.kwargs["result_format"] == "message"
        messages = call_kwargs.kwargs["messages"]
        assert messages[0]["role"] == "system"
        assert messages[0]["content"] == "You are a helpful assistant."
        assert messages[1]["role"] == "user"
        assert "old" in messages[1]["content"]

    def test_summarize_timeout_raises_llm_timeout_error(self):
        """Timeout during API call raises LlmTimeoutError."""
        mock_dashscope.Generation.call.side_effect = Exception("Connection timeout exceeded")

        provider = build_provider("qwen", api_key="test-key")

        with pytest.raises(LlmTimeoutError, match="Qwen API timeout"):
            provider.summarize(
                diff_text="some diff",
                model="qwen-plus",
                prompt_system="system prompt",
            )

    def test_summarize_error_response_raises_llm_error(self):
        """Non-200 status code raises LlmError."""
        mock_resp = MagicMock()
        mock_resp.status_code = 400
        mock_resp.code = "InvalidParameter"
        mock_resp.message = "Model not found"

        mock_dashscope.Generation.call.return_value = mock_resp
        mock_dashscope.Generation.call.side_effect = None

        provider = build_provider("qwen", api_key="test-key")

        with pytest.raises(LlmError, match="Qwen API error: InvalidParameter - Model not found"):
            provider.summarize(
                diff_text="some diff",
                model="nonexistent-model",
                prompt_system="system prompt",
            )

    def test_summarize_generic_exception_raises_llm_error(self):
        """Non-timeout exception raises LlmError."""
        mock_dashscope.Generation.call.side_effect = Exception("Network unreachable")

        provider = build_provider("qwen", api_key="test-key")

        with pytest.raises(LlmError, match="Qwen API call failed"):
            provider.summarize(
                diff_text="some diff",
                model="qwen-plus",
                prompt_system="system prompt",
            )

    def setup_method(self):
        """Reset mock state before each test."""
        mock_dashscope.Generation.call.reset_mock()
        mock_dashscope.Generation.call.side_effect = None
