"""Logging configuration for PRD 版本控制 Agent.

Provides dual-output logging (console + rotating file) with structured fields
for task_id and channel context.
"""

# 模块说明：日志配置模块
# 提供双输出日志（控制台 + 滚动文件），日志格式中包含 task_id 和 channel 结构化字段。
# 特性：
# - 控制台输出到 stdout，方便开发调试
# - 文件输出使用 RotatingFileHandler，单文件最大 10MB，保留 5 个备份
# - 自定义 Formatter 确保即使调用方未传递 extra 参数，日志行也能正常格式化

from __future__ import annotations

import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

# 日志格式模板 - 包含时间、级别、模块名、task_id、channel 和消息
_LOG_FORMAT = (
    "%(asctime)s [%(levelname)s] [%(name)s]"
    " task=%(task_id)s channel=%(channel)s %(message)s"
)

# 默认字段值 - 当调用方未通过 extra 传递时使用
_DEFAULTS = {"task_id": "-", "channel": "-"}


class _DefaultsFormatter(logging.Formatter):
    """Formatter that injects default values for missing LogRecord fields.

    This ensures log lines always contain task_id and channel fields even
    when the caller does not pass them via `extra`.
    """

    # 自定义日志格式化器 - 为缺失的 LogRecord 字段注入默认值
    # 职责：
    # - 确保日志行始终包含 task_id 和 channel 字段
    # - 即使调用方未传递 extra={"task_id": ..., "channel": ...} 也不会报错

    def __init__(self, fmt: str, defaults: dict, **kwargs):
        """初始化格式化器。

        参数:
            fmt: 日志格式字符串
            defaults: 默认字段值字典（如 {"task_id": "-", "channel": "-"}）
        """
        super().__init__(fmt, **kwargs)
        self._defaults = defaults

    def format(self, record: logging.LogRecord) -> str:
        """格式化日志记录，为缺失字段注入默认值。

        参数:
            record: 日志记录对象

        返回:
            格式化后的日志字符串
        """
        # 遍历默认字段，若 record 中不存在则注入默认值
        for key, value in self._defaults.items():
            if not hasattr(record, key):
                setattr(record, key, value)
        return super().format(record)


def configure_logging(log_dir: Path, level: str = "INFO") -> None:
    """Configure root logger with console and rotating file handlers.

    Log format includes task_id and channel fields with safe defaults
    so that log lines remain aligned even when callers do not provide context.

    配置根日志器，添加控制台和滚动文件两个 Handler。

    参数:
        log_dir: 日志文件存放目录（不存在时自动创建）
        level: 日志级别字符串（DEBUG/INFO/WARNING/ERROR）

    行为:
        - 创建日志目录（如不存在）
        - 添加 StreamHandler 输出到 stdout
        - 添加 RotatingFileHandler 输出到 log_dir/prd_agent.log
        - 文件最大 10MB，保留 5 个备份文件
    """
    # 确保日志目录存在
    log_dir.mkdir(parents=True, exist_ok=True)

    root = logging.getLogger()
    root.setLevel(level)

    # 创建自定义格式化器（带默认字段注入）
    fmt = _DefaultsFormatter(_LOG_FORMAT, defaults=_DEFAULTS)

    # 控制台 Handler → 输出到 stdout
    ch = logging.StreamHandler(sys.stdout)
    ch.setFormatter(fmt)
    root.addHandler(ch)

    # 滚动文件 Handler → 输出到日志文件
    fh = RotatingFileHandler(
        log_dir / "prd_agent.log",
        maxBytes=10 * 1024 * 1024,  # 单文件最大 10 MB
        backupCount=5,  # 保留 5 个备份
        encoding="utf-8",
    )
    fh.setFormatter(fmt)
    root.addHandler(fh)
