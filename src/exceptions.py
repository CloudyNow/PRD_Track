"""Hierarchical exception system for PRD 版本控制 Agent.

All application-specific exceptions inherit from PrdAgentError.
"""

# 模块说明：分层异常体系
# 所有应用自定义异常均继承自 PrdAgentError 基类。
# 异常层次结构：
# PrdAgentError
# ├── ConfigError          - 配置错误
# ├── StateStoreCorruptedError - 状态存储损坏
# ├── McpError             - MCP 相关错误基类
# │   ├── InvalidUrlError      - URL 解析失败
# │   ├── FetchTimeoutError    - 拉取超时
# │   ├── FetchError           - 拉取返回错误
# │   └── UnsupportedDocTypeError - 不支持的文档类型
# ├── ConvertError         - Markdown 转换失败
# ├── RepoError            - Git 仓库操作错误基类
# │   └── CommitError          - Git 提交失败
# ├── LlmError             - LLM 相关错误基类
# │   └── LlmTimeoutError     - LLM 调用超时
# └── NotifyError          - 通知发送失败


class PrdAgentError(Exception):
    """Base exception for all PRD Agent errors.

    所有 PRD Agent 自定义异常的基类。
    用于统一捕获应用层面的所有异常。
    """


class ConfigError(PrdAgentError):
    """Raised when configuration is invalid or incomplete.

    配置错误 - 当配置缺失必填项、格式错误或 Provider 未注册时抛出。
    """


class StateStoreCorruptedError(PrdAgentError):
    """Raised when the state store data file is corrupted or unreadable.

    状态存储损坏 - 当 JSON 状态文件无法解析或缺少必要字段时抛出。
    """


class McpError(PrdAgentError):
    """Base exception for MCP-related errors.

    MCP 错误基类 - 所有 MCP 文档拉取相关异常的父类。
    """


class InvalidUrlError(McpError):
    """Raised when a Yuque URL cannot be parsed.

    URL 解析失败 - 当语雀 URL 不符合预期格式时抛出。
    预期格式: https://hellobike.yuque.com/{group}/{book}/{doc_id}
    """


class FetchTimeoutError(McpError):
    """Raised when an MCP fetch exceeds the timeout threshold.

    拉取超时 - 当 MCP 工具调用超过配置的超时时间时抛出。
    """


class FetchError(McpError):
    """Raised when an MCP fetch returns an error response.

    拉取错误 - 当 MCP 工具返回非成功响应时抛出。
    """


class UnsupportedDocTypeError(McpError):
    """Raised when the document type is unsupported or missing required fields.

    不支持的文档类型 - 当文档类型不在白名单中，
    或画板类型缺少 resource_urls 时抛出。
    """


class ConvertError(PrdAgentError):
    """Raised when Markdown conversion fails.

    转换错误 - 当 HTML/Sheet/Lakeboard 转换为 Markdown 失败时抛出。
    """


class RepoError(PrdAgentError):
    """Base exception for Git repository operations.

    Git 仓库错误基类 - 所有 Git 操作相关异常的父类。
    """


class CommitError(RepoError):
    """Raised when a Git commit operation fails.

    提交错误 - 当 Git 提交操作失败时抛出（如仓库初始化失败、写入失败等）。
    """


class LlmError(PrdAgentError):
    """Base exception for LLM-related errors.

    LLM 错误基类 - 所有 LLM 调用相关异常的父类。
    """


class LlmTimeoutError(LlmError):
    """Raised when an LLM call exceeds the timeout threshold.

    LLM 超时 - 当 LLM API 调用超过配置的超时时间时抛出。
    """


class NotifyError(PrdAgentError):
    """Raised when a notification channel fails to send.

    通知错误 - 当通知渠道发送消息失败时抛出。
    """
