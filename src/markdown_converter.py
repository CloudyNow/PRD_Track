"""Markdown_Converter: converts MCP fetch results into deterministic Markdown.

Supports four document types:
- doc (rich-text HTML) → Markdown via markdownify + BeautifulSoup
- markdown → normalize (line endings, trailing whitespace)
- lakesheet → Markdown table syntax
- lakeboard → fixed-format Markdown with sorted resource URLs

All outputs pass through _finalize() to ensure deterministic formatting.
"""

# 模块说明：Markdown 转换器
# 将 MCP 拉取的文档内容转换为确定性的 Markdown 格式。
# 支持 4 种文档类型的转换：
# - doc（富文本 HTML）→ 通过 markdownify + BeautifulSoup 转换
# - markdown → 仅做行尾规范化处理
# - lakesheet（表格）→ 转换为 Markdown 表格语法
# - lakeboard（画板）→ 固定格式 Markdown，资源 URL 按字母排序
# 所有输出经过 _finalize() 统一处理，确保格式一致性（行尾、空白、换行符）。

import json
import logging
from typing import TYPE_CHECKING

from bs4 import BeautifulSoup, Tag
from markdownify import markdownify as md

from src.exceptions import ConvertError
from src.models import FetchResult

if TYPE_CHECKING:
    pass

logger = logging.getLogger(__name__)

# HTML 标签白名单 - 只有这些标签会被 markdownify 处理
# 不在白名单中的标签会被替换为其文本内容，并记录 WARNING 日志
_WHITELIST_TAGS = frozenset([
    "h1", "h2", "h3", "h4", "h5", "h6",
    "p", "ul", "ol", "li",
    "table", "thead", "tbody", "tr", "th", "td",
    "code", "pre", "strong", "em", "a", "img",
    "br", "blockquote", "hr", "div", "span",
    "font", "u", "s", "del", "ins", "sub", "sup",  # 语雀富文本常用标签
    "b", "i", "mark", "abbr", "cite", "q",
])


class MarkdownConverter:
    """Converts FetchResult into deterministic Markdown text.

    Markdown 转换器 - 将 FetchResult 转换为确定性的 Markdown 文本。

    职责：
    - 根据 doc_type 分发到对应的转换方法
    - HTML 转换时过滤未知标签并记录警告
    - 表格转换支持 JSON 和 HTML 两种输入格式
    - 画板转换按字母序排列资源 URL 确保确定性
    - 所有输出经过 _finalize() 统一规范化
    """

    def convert(self, fetch: FetchResult) -> str:
        """Dispatch by doc_type and finalize output.

        根据文档类型分发转换，并对输出进行最终规范化。

        参数:
            fetch: MCP 拉取结果

        返回:
            规范化后的 Markdown 文本

        异常:
            ConvertError: 转换过程中发生错误时抛出
        """
        try:
            # 根据文档类型分发到对应的转换方法
            if fetch.doc_type == "doc":
                result = self._convert_html(fetch.body)
            elif fetch.doc_type == "markdown":
                result = self._normalize_markdown(fetch.body)
            elif fetch.doc_type == "lakesheet":
                result = self._convert_sheet(fetch.body)
            elif fetch.doc_type == "lakeboard":
                result = self._render_lakeboard(fetch)
            else:
                raise ConvertError(f"Unsupported doc_type: {fetch.doc_type}")
        except ConvertError:
            raise
        except Exception as e:
            raise ConvertError(f"Conversion failed: {e}") from e

        # 对转换结果进行最终规范化处理
        return self._finalize(result)

    def _convert_html(self, html: str) -> str:
        """Convert HTML to Markdown using markdownify with BeautifulSoup preprocessing.

        将 HTML 转换为 Markdown。

        流程:
            1. 使用 BeautifulSoup 解析 HTML
            2. 遍历所有标签，将不在白名单中的标签替换为其文本内容
            3. 对未知标签记录 WARNING 日志
            4. 使用 markdownify 将清理后的 HTML 转换为 Markdown

        参数:
            html: 原始 HTML 字符串

        返回:
            转换后的 Markdown 文本
        """
        soup = BeautifulSoup(html, "html.parser")

        # 遍历所有标签，将未知标签替换为纯文本
        for tag in soup.find_all(True):
            if isinstance(tag, Tag) and tag.name not in _WHITELIST_TAGS:
                logger.warning(
                    "Unknown HTML tag <%s> encountered, preserving as text",
                    tag.name,
                )
                tag.replace_with(tag.get_text())

        # 将清理后的 HTML 转换为 Markdown
        cleaned_html = str(soup)
        result = md(
            cleaned_html,
            heading_style="ATX",  # 使用 # 风格标题
            bullets="-",  # 使用 - 作为列表符号
        )
        return result

    def _normalize_markdown(self, markdown: str) -> str:
        """Normalize markdown: just pass through _finalize (called by convert).

        规范化 Markdown 文本。
        实际的规范化工作由 convert() 调用的 _finalize() 完成，
        此方法仅做透传。

        参数:
            markdown: 原始 Markdown 文本

        返回:
            原样返回（后续由 _finalize 处理）
        """
        return markdown

    def _convert_sheet(self, sheet_payload: str) -> str:
        """Convert sheet data to Markdown table.

        将表格数据转换为 Markdown 表格。

        策略:
            1. 优先尝试 JSON 解析（期望格式为二维数组 [[...], [...], ...]）
            2. JSON 解析成功且为二维数组 → 转换为 Markdown 表格
            3. JSON 解析失败 → 回退为 HTML 表格处理

        参数:
            sheet_payload: 表格数据（JSON 字符串或 HTML）

        返回:
            Markdown 表格文本
        """
        # 优先尝试 JSON 解析
        try:
            data = json.loads(sheet_payload)
            if isinstance(data, list) and len(data) > 0 and isinstance(data[0], list):
                return self._json_to_table(data)
        except (json.JSONDecodeError, TypeError, ValueError):
            pass

        # 回退：当作 HTML 表格处理
        return self._convert_html(sheet_payload)

    def _json_to_table(self, data: list) -> str:
        """Convert a list of lists to Markdown table syntax.

        将二维数组转换为 Markdown 表格语法。
        第一行作为表头，后续行作为数据行。

        参数:
            data: 二维数组（第一行为表头）

        返回:
            Markdown 表格文本
        """
        if not data:
            return ""

        lines = []

        # 表头行
        header = data[0]
        header_cells = [str(cell) if cell is not None else "" for cell in header]
        lines.append("| " + " | ".join(header_cells) + " |")

        # 分隔行
        lines.append("| " + " | ".join("---" for _ in header_cells) + " |")

        # 数据行
        for row in data[1:]:
            cells = [str(cell) if cell is not None else "" for cell in row]
            # 补齐或截断到与表头相同的列数
            while len(cells) < len(header_cells):
                cells.append("")
            cells = cells[:len(header_cells)]
            lines.append("| " + " | ".join(cells) + " |")

        return "\n".join(lines)

    def _render_lakeboard(self, fetch: FetchResult) -> str:
        """Render lakeboard as fixed-format Markdown.

        将画板文档渲染为固定格式的 Markdown。
        资源 URL 按字母序排列以确保输出确定性。

        参数:
            fetch: 包含画板信息的 FetchResult

        返回:
            固定格式的 Markdown 文本（引用块样式）
        """
        lines = [
            f"> [画板] {fetch.title}",
            f"> 最近更新时间：{fetch.yuque_updated_at}",
            "> 原始资源：",
        ]

        # 按字母序排列资源 URL，确保输出确定性
        sorted_urls = sorted(fetch.resource_urls)
        for url in sorted_urls:
            lines.append(f"> - {url}")

        return "\n".join(lines)

    def _finalize(self, text: str) -> str:
        """Finalize text output:
        - Replace \\r\\n and \\r with \\n
        - Strip trailing whitespace from each line
        - Ensure file ends with exactly one \\n

        最终规范化处理，确保输出格式一致。

        处理步骤:
            1. 统一换行符为 \\n
            2. 去除每行末尾空白
            3. 确保文件以恰好一个 \\n 结尾

        参数:
            text: 待规范化的文本

        返回:
            规范化后的文本
        """
        # 统一换行符
        text = text.replace("\r\n", "\n").replace("\r", "\n")

        # 去除每行末尾空白
        lines = text.split("\n")
        lines = [line.rstrip() for line in lines]

        # 重新拼接并确保以单个换行符结尾
        result = "\n".join(lines)
        result = result.rstrip("\n") + "\n"

        return result
