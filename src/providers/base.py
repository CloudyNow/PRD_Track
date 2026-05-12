"""LLMProvider Protocol — abstract interface for LLM providers.

All LLM provider implementations must conform to this protocol.
"""

# 模块说明：LLM Provider 协议接口
# 定义了所有 LLM Provider 实现必须遵循的抽象接口。
# 使用 Python Protocol（结构化子类型）实现鸭子类型约束。
# 任何实现了 name 属性和 summarize 方法的类都自动满足此协议。

from typing import Protocol


class LLMProvider(Protocol):
    """Protocol defining the interface for LLM provider implementations.

    LLM Provider 协议 - 定义 LLM 提供方的统一接口。

    所有 Provider 实现必须提供：
    - name 属性：Provider 名称标识
    - summarize 方法：基于 diff 文本生成摘要
    """

    name: str  # Provider 名称标识（如 "qwen"）

    def summarize(self, diff_text: str, model: str, prompt_system: str, **kwargs) -> str:
        """Generate a summary from diff text.

        基于 diff 文本生成变更摘要。

        参数:
            diff_text: unified diff 文本
            model: 模型标识符（如 "qwen-plus"）
            prompt_system: 系统提示词
            **kwargs: Provider 特定的额外参数

        返回:
            生成的摘要字符串

        异常:
            LlmError: LLM 调用失败时抛出
            LlmTimeoutError: LLM 调用超时时抛出
        """
        ...
