"""QwenProvider — LLM provider implementation using dashscope SDK.

Uses Alibaba's dashscope SDK for synchronous Generation.call API.
"""

# 模块说明：通义千问 LLM Provider 实现
# 基于阿里巴巴 dashscope SDK 实现的 LLM Provider。
# 使用同步 Generation.call API 进行摘要生成。
# 支持自定义 base_url 和超时时间配置。

from __future__ import annotations

from typing import Optional

from src.providers import register
from src.exceptions import LlmError, LlmTimeoutError


@register("qwen")
class QwenProvider:
    """LLM provider for Qwen models via dashscope SDK.

    通义千问 LLM Provider - 通过 dashscope SDK 调用 Qwen 系列模型。

    职责：
    - 初始化 dashscope SDK（设置 API Key 和可选的 base_url）
    - 调用 Generation.call API 生成摘要
    - 处理超时和 API 错误，转换为统一的异常类型
    """

    name = "qwen"  # Provider 名称标识

    def __init__(self, api_key: str, base_url: Optional[str] = None, timeout_sec: int = 60) -> None:
        """初始化 Qwen Provider。

        参数:
            api_key: dashscope API 密钥
            base_url: 自定义 API 基础 URL（可选，用于私有化部署）
            timeout_sec: API 调用超时时间（秒）
        """
        import dashscope
        # 设置全局 API Key
        dashscope.api_key = api_key
        # 设置自定义 base_url（如有）
        if base_url:
            dashscope.base_http_api_url = base_url
        self._timeout_sec = timeout_sec

    def summarize(self, diff_text: str, model: str, prompt_system: str, **kwargs) -> str:
        """Generate a summary using Qwen model.

        使用 Qwen 模型生成变更摘要。

        参数:
            diff_text: unified diff 文本（作为 user message 发送）
            model: Qwen 模型标识符（如 "qwen-plus", "qwen-turbo"）
            prompt_system: 系统提示词（指导模型生成格式）
            **kwargs: 传递给 Generation.call 的额外参数

        返回:
            生成的摘要字符串（已去除首尾空白）

        异常:
            LlmTimeoutError: API 调用超时时抛出
            LlmError: 其他 API 错误时抛出
        """
        from dashscope import Generation
        try:
            # 调用 dashscope Generation API
            resp = Generation.call(
                model=model,
                messages=[
                    {"role": "system", "content": prompt_system},  # 系统提示词
                    {"role": "user", "content": diff_text},  # diff 文本作为用户输入
                ],
                result_format="message",  # 返回格式为 message
                timeout=self._timeout_sec,
                **kwargs,
            )
        except Exception as e:
            # 判断是否为超时错误
            if "timeout" in str(e).lower():
                raise LlmTimeoutError(f"Qwen API timeout: {e}") from e
            raise LlmError(f"Qwen API call failed: {e}") from e

        # 检查 API 响应状态码
        if resp.status_code != 200:
            raise LlmError(f"Qwen API error: {resp.code} - {resp.message}")

        # 提取并返回生成的摘要文本
        return resp.output.choices[0].message.content.strip()
