"""Diff renderer for PRD 版本控制 Agent.

Generates HTML diff reports using difflib unified diff + Jinja2 templates
with diff2html for visualization. Supports CDN and embedded resource modes.
"""

# 模块说明：Diff 渲染器
# 生成 HTML 格式的文档变更报告。
# 核心功能：
# - 从 Git 仓库获取 commit 前后的内容差异
# - 使用 difflib 生成 unified diff 格式
# - 通过 Jinja2 模板 + diff2html 库渲染为可视化 HTML 报告
# 资源模式：
# - cdn: 从 jsdelivr CDN 加载 diff2html 的 CSS/JS（文件更小）
# - embedded: 将 CSS/JS 内联到 HTML 中（支持离线查看）

from __future__ import annotations

import difflib
from datetime import datetime
from pathlib import Path
from typing import Literal

from jinja2 import Environment, FileSystemLoader, select_autoescape

from src.repo_manager import RepoManager


class DiffRenderer:
    """Renders HTML diff reports for commit changes.

    Supports two resource modes:
    - cdn: loads diff2html CSS/JS from jsdelivr CDN (smaller file size)
    - embedded: inlines CSS/JS into HTML for offline viewing
    """

    # Diff HTML 渲染器
    # 职责：
    # - 获取 commit 前后的文档内容差异
    # - 生成 unified diff 格式文本
    # - 渲染为带有 diff2html 可视化的 HTML 报告
    # - 支持 CDN 和内嵌两种资源加载模式

    def __init__(
        self,
        repo: RepoManager,
        templates_dir: Path,
        static_dir: Path,
        mode: Literal["cdn", "embedded"] = "cdn",
    ) -> None:
        """初始化 Diff 渲染器。

        参数:
            repo: Git 仓库管理器实例（用于获取 diff 内容）
            templates_dir: Jinja2 模板目录路径
            static_dir: 静态资源目录路径（diff2html CSS/JS）
            mode: 资源加载模式（"cdn" 或 "embedded"）
        """
        self._repo = repo
        self._static_dir = static_dir
        self._mode = mode
        # 初始化 Jinja2 模板环境
        self._env = Environment(
            loader=FileSystemLoader(str(templates_dir)),
            autoescape=select_autoescape(["html"]),
        )

    def render_html(
        self,
        task_id: str,
        commit_hash: str,
        document_title: str,
        committed_at: str,
    ) -> str:
        """Render a diff report as HTML string.

        渲染 Diff 报告为 HTML 字符串。

        流程:
            1. 从仓库获取 commit 前后的 content.md 内容
            2. 使用 difflib 生成 unified diff
            3. 加载 Jinja2 模板
            4. 若为 embedded 模式，读取本地 CSS/JS 文件
            5. 渲染模板并返回 HTML 字符串

        参数:
            task_id: 任务唯一标识符
            commit_hash: Git commit 完整哈希值
            document_title: 文档标题（显示在报告中）
            committed_at: 提交时间（显示在报告中）

        返回:
            完整的 HTML 报告字符串
        """
        # 获取 commit 前后的内容
        old_text, new_text = self._repo.diff_against_parent(task_id, commit_hash)
        # 生成 unified diff 格式
        unified = "".join(difflib.unified_diff(
            old_text.splitlines(keepends=True),
            new_text.splitlines(keepends=True),
            fromfile="a/content.md",
            tofile="b/content.md",
            n=3,  # 上下文行数
        ))

        # 加载 Jinja2 模板
        template = self._env.get_template("diff_report.html.j2")

        # embedded 模式下读取本地 CSS/JS 文件内容
        embedded_css = None
        embedded_js = None
        if self._mode == "embedded":
            css_path = self._static_dir / "diff2html.min.css"
            js_path = self._static_dir / "diff2html-ui.min.js"
            if css_path.exists():
                embedded_css = css_path.read_text(encoding="utf-8")
            if js_path.exists():
                embedded_js = js_path.read_text(encoding="utf-8")

        # 渲染模板
        return template.render(
            document_title=document_title,
            commit_hash=commit_hash,
            short_hash=commit_hash[:7],
            committed_at=committed_at,
            unified_diff=unified,
            resource_mode=self._mode,
            embedded_css=embedded_css,
            embedded_js=embedded_js,
        )

    def build_filename(self, task_id: str, commit_hash: str, now: datetime = None) -> str:
        """Build download filename: {task_id}_{short_hash}_{YYYYMMDDHHmmss}.html

        构建下载文件名。

        格式: {task_id}_{commit_hash前7位}_{时间戳}.html

        参数:
            task_id: 任务唯一标识符
            commit_hash: Git commit 完整哈希值
            now: 当前时间（默认 UTC now，测试时可注入）

        返回:
            格式化的文件名字符串
        """
        if now is None:
            now = datetime.utcnow()
        return f"{task_id}_{commit_hash[:7]}_{now.strftime('%Y%m%d%H%M%S')}.html"
