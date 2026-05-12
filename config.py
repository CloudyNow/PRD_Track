"""Application configuration using pydantic-settings.

Loads settings from .env file and environment variables.
Load order: .env → environment variables (override .env) → code defaults.
"""

# 模块说明：应用配置管理模块
# 使用 pydantic-settings 实现类型安全的配置加载。
# 加载优先级：.env 文件 → 环境变量（覆盖 .env）→ 代码默认值。
# 所有配置项均可通过环境变量覆盖，敏感字段（如 API Key）在输出时自动脱敏。

from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Literal, Optional

from pydantic_settings import BaseSettings

from src.exceptions import ConfigError


class AppConfig(BaseSettings):
    """PRD Agent application configuration.

    Required fields (no default):
      - llm_api_key

    All other fields have sensible defaults and can be overridden via
    environment variables or .env file.
    """

    # 应用配置类 - 管理所有运行时配置项
    # 职责：
    # - 定义所有配置字段及其默认值
    # - 从 .env 文件和环境变量中自动加载配置
    # - 提供脱敏输出方法，防止敏感信息泄露
    # - 提供 repos 目录路径解析逻辑

    # ---- 基础路径配置 ----
    data_dir: Path = Path("./data")  # 数据存储根目录
    repos_dir: Optional[Path] = None  # Git 仓库目录（None 时使用 data_dir/repos）
    state_store_type: Literal["json", "sqlite"] = "json"  # 状态存储类型

    # ---- MCP 相关配置 ----
    mcp_primary_tool: str = "hbdoc.yuque_get_doc"  # MCP 主工具名称
    mcp_fallback_tool: Optional[str] = "Dragon.get_yuque_doc"  # MCP 备选工具名称
    mcp_transport: Literal["stdio", "sse"] = "stdio"  # MCP 传输协议
    mcp_server_command: List[str] = []  # MCP 服务器启动命令
    mcp_sse_url: Optional[str] = None  # MCP SSE 模式的 URL
    mcp_timeout_sec: int = 30  # MCP 请求超时时间（秒）
    yuque_token: Optional[str] = None  # 语雀 API Token（doc-mcp 需要）
    access_key: Optional[str] = None  # 烛龙 MCP 访问密钥

    # ---- 拉取模式 ----
    fetch_mode: Literal["doc_mcp", "yuque_token", "custom_mcp"] = "doc_mcp"
    yuque_base_url: str = "https://hellobike.yuque.com"  # 语雀域名（企业版或公共版）
    custom_mcp_command: List[str] = []  # 自定义 MCP server 启动命令
    custom_mcp_tool_name: str = "yuque_get_doc"  # 自定义 MCP 的工具名

    # ---- LLM 相关配置 ----
    llm_provider: str = "qwen"  # LLM 提供方名称（需已注册）
    llm_model: str = "qwen-plus"  # LLM 模型标识符
    llm_api_key: Optional[str] = None  # LLM API 密钥（AI 摘要功能需要，不用可留空）
    llm_base_url: Optional[str] = None  # LLM API 自定义基础 URL
    llm_extra_params: Dict = {}  # 传递给 LLM 的额外参数
    llm_diff_truncate_chars: int = 20000  # Diff 文本截断阈值（字符数）
    llm_timeout_sec: int = 60  # LLM 请求超时时间（秒）
    default_ai_summary_enabled: bool = True  # 新任务默认是否启用 AI 摘要

    # ---- 调度器配置 ----
    default_polling_interval_minutes: int = 30  # 默认轮询间隔（分钟）

    # ---- 通知配置 ----
    dingtalk_webhook_url: Optional[str] = None  # 钉钉机器人 Webhook URL
    smtp_host: Optional[str] = None  # SMTP 服务器地址
    smtp_port: int = 465  # SMTP 端口（465=SSL, 587=STARTTLS）
    smtp_username: Optional[str] = None  # SMTP 用户名
    smtp_password: Optional[str] = None  # SMTP 密码
    smtp_sender: Optional[str] = None  # 发件人地址
    smtp_recipients: List[str] = []  # 收件人列表
    default_notification_channels: List[str] = []  # 默认通知渠道列表

    # ---- Diff 渲染配置 ----
    diff2html_resource_mode: Literal["cdn", "embedded"] = "cdn"  # diff2html 资源加载模式

    # ---- UI 配置 ----
    ui_base_url: str = "http://localhost:8501"  # Streamlit UI 基础 URL（用于生成深链接）

    # ---- 日志配置 ----
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"  # 日志级别

    # pydantic-settings 模型配置：指定 .env 文件路径和编码，允许额外字段（向前兼容）
    model_config = {
        "env_file": ".env",
        "env_file_encoding": "utf-8",
        "extra": "ignore",
    }

    @property
    def resolved_repos_dir(self) -> Path:
        """Resolve the repos directory path.

        - None → data_dir/repos
        - Relative path → relative to data_dir
        - Absolute path → use directly
        """
        # 解析 Git 仓库目录的实际路径
        # 规则：
        # - repos_dir 为 None → 使用 data_dir/repos
        # - repos_dir 为相对路径 → 相对于 data_dir 解析
        # - repos_dir 为绝对路径 → 直接使用
        if self.repos_dir is None:
            return self.data_dir / "repos"
        if self.repos_dir.is_absolute():
            return self.repos_dir
        return self.data_dir / self.repos_dir

    def safe_dump(self) -> dict:
        """Return config as dict with sensitive fields masked.

        返回配置字典，敏感字段（API Key、密码、Webhook URL）用 '****' 替代。
        用于日志输出和 UI 展示，防止敏感信息泄露。
        """
        d = self.model_dump()
        # 对敏感字段进行脱敏处理
        for k in ("llm_api_key", "smtp_password", "dingtalk_webhook_url", "yuque_token", "access_key"):
            if d.get(k):
                d[k] = "****"
        return d

    def __repr__(self) -> str:
        return f"AppConfig({self.safe_dump()})"


# 已注册的 LLM Provider 名称集合（由 src/providers 模块在导入时填充）
_KNOWN_PROVIDERS: set = {"qwen"}


def register_provider(name: str) -> None:
    """Register a known LLM provider name for startup validation.

    注册一个 LLM Provider 名称，用于启动时校验 llm_provider 配置是否合法。

    参数:
        name: Provider 名称（如 "qwen"）
    """
    _KNOWN_PROVIDERS.add(name)


def load_config(**overrides) -> AppConfig:
    """Load and validate application configuration.

    加载并校验应用配置。

    参数:
        **overrides: 可选的配置覆盖项，优先级最高

    返回:
        校验通过的 AppConfig 实例

    异常:
        ConfigError: 必填字段缺失、格式错误或 llm_provider 未注册时抛出
    """
    try:
        config = AppConfig(**overrides)
    except Exception as e:
        raise ConfigError(f"配置加载失败，缺失必填项或格式错误: {e}") from e

    # 校验 llm_provider 是否已注册
    if config.llm_provider not in _KNOWN_PROVIDERS:
        available = ", ".join(sorted(_KNOWN_PROVIDERS))
        raise ConfigError(
            f"llm_provider '{config.llm_provider}' 未注册。"
            f"当前可用的 Provider: [{available}]"
        )

    return config
