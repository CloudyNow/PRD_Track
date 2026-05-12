"""Unit tests for src/logger.py - logging configuration."""

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

import pytest

from src.logger import configure_logging


@pytest.fixture(autouse=True)
def _reset_root_logger():
    """Remove all handlers from root logger before and after each test."""
    root = logging.getLogger()
    root.handlers.clear()
    yield
    root.handlers.clear()
    root.setLevel(logging.WARNING)


def _get_our_handlers(root: logging.Logger):
    """Filter out pytest's LogCaptureHandler, return only our handlers."""
    return [
        h for h in root.handlers
        if type(h).__name__ != "LogCaptureHandler"
    ]


class TestConfigureLogging:
    """Test configure_logging sets up handlers correctly."""

    def test_creates_log_dir_if_not_exists(self, tmp_path: Path):
        log_dir = tmp_path / "logs" / "nested"
        assert not log_dir.exists()
        configure_logging(log_dir, "INFO")
        assert log_dir.exists()

    def test_adds_two_handlers_to_root(self, tmp_path: Path):
        configure_logging(tmp_path, "INFO")
        root = logging.getLogger()
        handlers = _get_our_handlers(root)
        assert len(handlers) == 2

    def test_has_stream_handler(self, tmp_path: Path):
        configure_logging(tmp_path, "INFO")
        root = logging.getLogger()
        handlers = _get_our_handlers(root)
        stream_handlers = [h for h in handlers if isinstance(h, logging.StreamHandler) and not isinstance(h, RotatingFileHandler)]
        assert len(stream_handlers) == 1

    def test_has_rotating_file_handler(self, tmp_path: Path):
        configure_logging(tmp_path, "INFO")
        root = logging.getLogger()
        handlers = _get_our_handlers(root)
        file_handlers = [h for h in handlers if isinstance(h, RotatingFileHandler)]
        assert len(file_handlers) == 1

    def test_log_file_created(self, tmp_path: Path):
        configure_logging(tmp_path, "INFO")
        logger = logging.getLogger("test")
        logger.info("hello")
        log_file = tmp_path / "prd_agent.log"
        assert log_file.exists()
        content = log_file.read_text(encoding="utf-8")
        assert "hello" in content

    def test_sets_root_level(self, tmp_path: Path):
        configure_logging(tmp_path, "DEBUG")
        root = logging.getLogger()
        assert root.level == logging.DEBUG

    def test_sets_root_level_warning(self, tmp_path: Path):
        configure_logging(tmp_path, "WARNING")
        root = logging.getLogger()
        assert root.level == logging.WARNING


class TestLogFormat:
    """Test log format includes task_id and channel fields."""

    def test_default_task_id_and_channel(self, tmp_path: Path):
        configure_logging(tmp_path, "INFO")
        logger = logging.getLogger("test.format")
        logger.info("test message")

        log_file = tmp_path / "prd_agent.log"
        content = log_file.read_text(encoding="utf-8")
        assert "task=-" in content
        assert "channel=-" in content
        assert "[INFO]" in content
        assert "[test.format]" in content

    def test_custom_task_id_and_channel(self, tmp_path: Path):
        configure_logging(tmp_path, "INFO")
        logger = logging.getLogger("test.custom")
        logger.info(
            "custom context",
            extra={"task_id": "task-123", "channel": "dingtalk"},
        )

        log_file = tmp_path / "prd_agent.log"
        content = log_file.read_text(encoding="utf-8")
        assert "task=task-123" in content
        assert "channel=dingtalk" in content

    def test_format_contains_timestamp(self, tmp_path: Path):
        configure_logging(tmp_path, "INFO")
        logger = logging.getLogger("test.ts")
        logger.info("ts check")

        log_file = tmp_path / "prd_agent.log"
        content = log_file.read_text(encoding="utf-8")
        # asctime format includes date-like pattern
        assert "20" in content  # year prefix


class TestRotatingFileHandler:
    """Test rotating file handler configuration."""

    def test_max_bytes_configured(self, tmp_path: Path):
        configure_logging(tmp_path, "INFO")
        root = logging.getLogger()
        handlers = _get_our_handlers(root)
        file_handlers = [h for h in handlers if isinstance(h, RotatingFileHandler)]
        assert len(file_handlers) == 1
        fh = file_handlers[0]
        assert fh.maxBytes == 10 * 1024 * 1024

    def test_backup_count_configured(self, tmp_path: Path):
        configure_logging(tmp_path, "INFO")
        root = logging.getLogger()
        handlers = _get_our_handlers(root)
        file_handlers = [h for h in handlers if isinstance(h, RotatingFileHandler)]
        assert len(file_handlers) == 1
        fh = file_handlers[0]
        assert fh.backupCount == 5
