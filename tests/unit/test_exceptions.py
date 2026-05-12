"""Unit tests for src/exceptions.py - hierarchical exception system."""

import pytest

from src.exceptions import (
    PrdAgentError,
    ConfigError,
    StateStoreCorruptedError,
    McpError,
    InvalidUrlError,
    FetchTimeoutError,
    FetchError,
    UnsupportedDocTypeError,
    ConvertError,
    RepoError,
    CommitError,
    LlmError,
    LlmTimeoutError,
    NotifyError,
)


class TestExceptionHierarchy:
    """Verify all exceptions inherit from the correct parent."""

    def test_prd_agent_error_is_base_exception(self):
        assert issubclass(PrdAgentError, Exception)

    @pytest.mark.parametrize(
        "exc_class",
        [
            ConfigError,
            StateStoreCorruptedError,
            McpError,
            ConvertError,
            RepoError,
            LlmError,
            NotifyError,
        ],
    )
    def test_direct_children_of_prd_agent_error(self, exc_class):
        assert issubclass(exc_class, PrdAgentError)

    @pytest.mark.parametrize(
        "exc_class",
        [InvalidUrlError, FetchTimeoutError, FetchError, UnsupportedDocTypeError],
    )
    def test_mcp_error_children(self, exc_class):
        assert issubclass(exc_class, McpError)
        assert issubclass(exc_class, PrdAgentError)

    def test_commit_error_inherits_repo_error(self):
        assert issubclass(CommitError, RepoError)
        assert issubclass(CommitError, PrdAgentError)

    def test_llm_timeout_error_inherits_llm_error(self):
        assert issubclass(LlmTimeoutError, LlmError)
        assert issubclass(LlmTimeoutError, PrdAgentError)


class TestExceptionInstantiation:
    """Verify exceptions can be raised and caught at various hierarchy levels."""

    def test_catch_mcp_error_catches_invalid_url(self):
        with pytest.raises(McpError):
            raise InvalidUrlError("bad url")

    def test_catch_prd_agent_error_catches_fetch_timeout(self):
        with pytest.raises(PrdAgentError):
            raise FetchTimeoutError("timed out")

    def test_catch_repo_error_catches_commit_error(self):
        with pytest.raises(RepoError):
            raise CommitError("commit failed")

    def test_catch_llm_error_catches_llm_timeout(self):
        with pytest.raises(LlmError):
            raise LlmTimeoutError("llm timed out")

    def test_exception_message_preserved(self):
        msg = "something went wrong"
        err = FetchError(msg)
        assert str(err) == msg


class TestConfigErrorCanonical:
    """Verify config.py uses the canonical ConfigError from src/exceptions."""

    def test_config_module_config_error_is_same_class(self):
        from config import ConfigError as ConfigConfigError

        assert ConfigConfigError is ConfigError
