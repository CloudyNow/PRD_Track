"""Unit tests for config.py."""

import os
from pathlib import Path

import pytest

from config import AppConfig, ConfigError, load_config, _KNOWN_PROVIDERS


class TestResolvedReposDir:
    """Test resolved_repos_dir property logic."""

    def test_none_repos_dir_defaults_to_data_dir_repos(self):
        """When repos_dir is None, resolved path is data_dir/repos."""
        config = AppConfig(llm_api_key="test-key", repos_dir=None)
        assert config.resolved_repos_dir == config.data_dir / "repos"

    def test_relative_repos_dir_resolves_relative_to_data_dir(self):
        """When repos_dir is relative, it resolves relative to data_dir."""
        config = AppConfig(
            llm_api_key="test-key",
            data_dir=Path("/opt/app/data"),
            repos_dir=Path("my_repos"),
        )
        assert config.resolved_repos_dir == Path("/opt/app/data/my_repos")

    def test_absolute_repos_dir_used_directly(self):
        """When repos_dir is absolute, it is used as-is."""
        config = AppConfig(
            llm_api_key="test-key",
            repos_dir=Path("/mnt/external/repos"),
        )
        assert config.resolved_repos_dir == Path("/mnt/external/repos")

    def test_default_data_dir_with_none_repos_dir(self):
        """Default data_dir (./data) with None repos_dir gives ./data/repos."""
        config = AppConfig(llm_api_key="test-key")
        assert config.resolved_repos_dir == Path("./data") / "repos"


class TestSafeDump:
    """Test safe_dump() masks sensitive fields."""

    def test_masks_llm_api_key(self):
        config = AppConfig(llm_api_key="sk-secret-123")
        dump = config.safe_dump()
        assert dump["llm_api_key"] == "****"

    def test_masks_smtp_password(self):
        config = AppConfig(llm_api_key="test-key", smtp_password="my-pass")
        dump = config.safe_dump()
        assert dump["smtp_password"] == "****"

    def test_masks_dingtalk_webhook_url(self):
        config = AppConfig(
            llm_api_key="test-key",
            dingtalk_webhook_url="https://oapi.dingtalk.com/robot/send?token=abc",
        )
        dump = config.safe_dump()
        assert dump["dingtalk_webhook_url"] == "****"

    def test_none_sensitive_fields_not_masked(self):
        """None/empty sensitive fields are not replaced with ****."""
        config = AppConfig(llm_api_key="test-key")
        dump = config.safe_dump()
        assert dump["smtp_password"] is None
        assert dump["dingtalk_webhook_url"] is None

    def test_non_sensitive_fields_preserved(self):
        config = AppConfig(llm_api_key="test-key", llm_model="qwen-max")
        dump = config.safe_dump()
        assert dump["llm_model"] == "qwen-max"
        assert dump["llm_provider"] == "qwen"


class TestRepr:
    """Test __repr__ uses safe_dump."""

    def test_repr_masks_api_key(self):
        config = AppConfig(llm_api_key="sk-secret-123")
        repr_str = repr(config)
        assert "sk-secret-123" not in repr_str
        assert "****" in repr_str


class TestLoadConfig:
    """Test load_config() startup validation."""

    def test_missing_required_field_raises_config_error(self, monkeypatch):
        """Missing llm_api_key raises ConfigError."""
        # Ensure no env var or .env provides the key
        monkeypatch.delenv("LLM_API_KEY", raising=False)
        with pytest.raises(ConfigError, match="配置加载失败"):
            load_config(_env_file=None)

    def test_valid_config_loads_successfully(self):
        config = load_config(llm_api_key="test-key")
        assert config.llm_api_key == "test-key"
        assert config.llm_provider == "qwen"

    def test_unregistered_provider_raises_config_error(self):
        """Unknown llm_provider raises ConfigError with available list."""
        with pytest.raises(ConfigError, match="未注册"):
            load_config(llm_api_key="test-key", llm_provider="unknown_provider")

    def test_registered_provider_passes_validation(self):
        """Known provider (qwen) passes validation."""
        config = load_config(llm_api_key="test-key", llm_provider="qwen")
        assert config.llm_provider == "qwen"


class TestAppConfigFields:
    """Test default values and field types."""

    def test_default_values(self):
        config = AppConfig(llm_api_key="test-key")
        assert config.data_dir == Path("./data")
        assert config.state_store_type == "json"
        assert config.mcp_primary_tool == "hbdoc.yuque_get_doc"
        assert config.mcp_fallback_tool == "Dragon.get_yuque_doc"
        assert config.mcp_transport == "stdio"
        assert config.mcp_timeout_sec == 30
        assert config.llm_provider == "qwen"
        assert config.llm_model == "qwen-plus"
        assert config.llm_diff_truncate_chars == 20000
        assert config.llm_timeout_sec == 60
        assert config.default_ai_summary_enabled is True
        assert config.default_polling_interval_minutes == 30
        assert config.smtp_port == 465
        assert config.smtp_recipients == []
        assert config.default_notification_channels == []
        assert config.diff2html_resource_mode == "cdn"
        assert config.ui_base_url == "http://localhost:8501"
        assert config.log_level == "INFO"
