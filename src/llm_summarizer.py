"""LLM_Summarizer — 业务层摘要生成逻辑。

负责在 ai_summary_enabled=true 时，基于 git diff 通过抽象 LLMProvider
调用 LLM 生成中文摘要；处理截断、超时、错误降级。
"""

# 模块说明：LLM 摘要生成器
# 业务层的摘要生成逻辑封装。
# 核心功能：
# - 对超长 diff 文本进行截断处理（防止超出 LLM 上下文窗口）
# - 调用 LLMProvider 生成中文变更摘要
# - 处理超时和错误的降级策略（返回错误描述而非抛出异常）
# - 记录生成时间戳和使用的 Provider/Model 信息

from __future__ import annotations

from datetime import datetime

from src.exceptions import LlmError, LlmTimeoutError
from src.providers.base import LLMProvider

# LLM 系统提示词 - 列出改动点并标注所属模块/章节
SYSTEM_PROMPT_ZH = (
    "你是一个PRD文档变更分析助手。用户会提供一段PRD文档的unified diff(前后对比)。\n"
    "请按以下格式列出改动点:\n\n"
    "[所属模块/章节] 改动类型: 改动内容\n\n"
    "文档的标题格式说明(用于判断所属模块):\n"
    "- 一级标题: == 标题 == (两个等号)\n"
    "- 二级标题: ==== 标题 ==== (四个等号)\n"
    "- 三级标题: ====== 标题 ====== (六个等号)\n"
    "- 也可能是数字编号如: 1. xxx, 1.1 xxx\n\n"
    "示例输出:\n"
    "[需求描述 > 小哈商户管理] 新增: 商户列表页增加业务线筛选条件\n"
    "[需求描述 > 合同模版管理 > 页面说明] 修改: 合同模版编辑页新增生效状态字段\n"
    "[需求列表] 删除: 移除了批量导出功能\n\n"
    "要求:\n"
    "1. 每条改动必须标注所属模块(从diff上下文中的标题判断,用 > 表示层级)\n"
    "2. 如果无法确定模块,用[通用]标注\n"
    "3. 改动类型只用: 新增/修改/删除\n"
    "4. 每条一句话概括\n"
    "5. 如果只是格式调整,直接说'仅格式调整,无实质内容变更'\n"
    "6. 输出纯文本,不要用Markdown标题或代码块"
)


class LLMSummarizer:
    """业务层摘要生成器，封装截断、降级与时间戳逻辑。

    LLM 摘要生成器
    职责：
    - 对 diff 文本进行长度截断
    - 调用 LLMProvider 生成摘要
    - 处理超时和错误的降级
    - 返回摘要文本及元数据（Provider、Model、生成时间）
    """

    def __init__(
        self,
        provider: LLMProvider,
        model: str,
        max_diff_chars: int,
        extra_params: dict | None = None,
    ) -> None:
        """初始化摘要生成器。

        参数:
            provider: LLM Provider 实例（如 QwenProvider）
            model: 模型标识符（如 "qwen-plus"）
            max_diff_chars: diff 文本最大字符数（超出则截断）
            extra_params: 传递给 Provider 的额外参数
        """
        self._provider = provider
        self._model = model
        self._max_diff_chars = max_diff_chars
        self._extra_params = extra_params or {}

    def summarize(self, diff_text: str) -> tuple[str, str, str, str]:
        """生成变更摘要。

        参数:
            diff_text: unified diff 文本

        返回:
            (summary_text, provider_name, model, generated_at_iso) 四元组
            - summary_text: 生成的摘要文本（失败时为错误描述）
            - provider_name: 使用的 Provider 名称
            - model: 使用的模型名称
            - generated_at_iso: 生成时间（ISO8601 格式）

        降级策略:
            - LLM 超时 → 返回 "摘要生成失败：LLM 超时"
            - 其他错误 → 返回 "摘要生成失败：{错误信息}"
            - 截断后生成 → 摘要末尾追加 "（基于截断内容生成）"
        """
        # 截断处理：超过最大字符数时截断并标记
        truncated = False
        if len(diff_text) > self._max_diff_chars:
            diff_text = diff_text[: self._max_diff_chars]
            truncated = True

        # 记录生成时间
        generated_at = datetime.utcnow().isoformat()

        try:
            # 调用 LLM Provider 生成摘要
            summary = self._provider.summarize(
                diff_text, self._model, SYSTEM_PROMPT_ZH, **self._extra_params
            )
        except LlmTimeoutError:
            # LLM 超时降级
            summary = "摘要生成失败：LLM 超时"
        except (LlmError, Exception) as exc:
            # 其他错误降级
            summary = f"摘要生成失败：{exc}"
        else:
            # 生成成功，若基于截断内容则追加提示
            if truncated:
                summary += "（基于截断内容生成）"

        return (summary, self._provider.name, self._model, generated_at)
