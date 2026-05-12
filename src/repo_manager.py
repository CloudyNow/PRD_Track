"""Git repository manager for PRD 版本控制 Agent.

Manages per-task local Git repositories: initialization, content writing,
commit creation, and diff retrieval.
"""

# 模块说明：Git 仓库管理器
# 为每个追踪任务管理独立的本地 Git 仓库。
# 核心功能：
# - 仓库初始化：为新任务创建 Git 仓库并配置用户信息
# - 内容写入与提交：将 Markdown 内容写入 content.md 并在有变更时自动提交
# - Diff 获取：获取指定 commit 相对于父 commit 的内容变更
# 设计原则：
# - 每个任务一个独立仓库（repos_dir/{task_id}/）
# - 使用字节级比较避免无意义提交
# - 统一的 commit 作者信息（PRD Agent）

from __future__ import annotations

from pathlib import Path

import git
from git import Actor, Repo

from src.exceptions import CommitError
from src.models import CommitOutcome

# Git 提交者常量
GIT_AUTHOR_NAME = "PRD Agent"  # Git 提交作者名称
GIT_AUTHOR_EMAIL = "prd-agent@local"  # Git 提交作者邮箱


class RepoManager:
    """Manages local Git repositories for PRD tracking tasks.

    Each task gets its own repository under repos_dir/{task_id}.
    """

    # Git 仓库管理器
    # 职责：
    # - 为每个任务维护独立的 Git 仓库
    # - 处理仓库初始化、内容写入、提交创建
    # - 提供 commit 间的 diff 获取能力

    def __init__(self, repos_dir: Path) -> None:
        """初始化仓库管理器。

        参数:
            repos_dir: 所有任务仓库的父目录路径
        """
        self._repos_dir = repos_dir

    def ensure_repo(self, task_id: str) -> Repo:
        """Ensure a Git repository exists for the given task.

        确保指定任务的 Git 仓库存在。

        流程:
            1. 检查仓库目录是否存在
            2. 不存在则创建目录并执行 git init
            3. 存在但非有效仓库则重新初始化
            4. 设置本地 user.name 和 user.email

        参数:
            task_id: 任务唯一标识符

        返回:
            git.Repo 对象
        """
        repo_path = self._repos_dir / task_id

        if not repo_path.exists():
            # 目录不存在，创建并初始化仓库
            repo_path.mkdir(parents=True, exist_ok=True)
            repo = Repo.init(str(repo_path))
        else:
            try:
                repo = Repo(str(repo_path))
            except git.InvalidGitRepositoryError:
                # 目录存在但不是有效的 Git 仓库，重新初始化
                repo = Repo.init(str(repo_path))

        # 设置本地 Git 配置（作者信息）
        with repo.config_writer() as cw:
            cw.set_value("user", "name", GIT_AUTHOR_NAME)
            cw.set_value("user", "email", GIT_AUTHOR_EMAIL)

        return repo

    def write_and_commit(
        self,
        task_id: str,
        markdown_text: str,
        document_title: str | None,
        yuque_updated_at: str,
        fetched_at: str,
    ) -> CommitOutcome:
        """Write markdown content and commit if changed.

        写入 Markdown 内容到 content.md，若内容有变更则创建 Git 提交。

        参数:
            task_id: 任务唯一标识符
            markdown_text: 要写入的 Markdown 文本
            document_title: 文档标题（用于 commit message）
            yuque_updated_at: 语雀文档更新时间
            fetched_at: 本次拉取时间

        返回:
            CommitOutcome 实例（status 为 "commit_ok" 或 "no_change"）

        异常:
            CommitError: Git 提交操作失败时抛出
        """
        try:
            repo = self.ensure_repo(task_id)
            content_path = Path(repo.working_dir) / "content.md"

            # 读取现有内容用于比较
            old_text = ""
            if content_path.exists():
                old_text = content_path.read_text(encoding="utf-8")

            # 统一换行符后进行比较
            new_text = markdown_text.replace("\r\n", "\n").replace("\r", "\n")

            # 字节级比较：内容完全相同则跳过写入
            if new_text == old_text:
                return CommitOutcome(status="no_change")

            # 写入 content.md（UTF-8 编码，无 BOM，\n 换行）
            content_path.write_bytes(new_text.encode("utf-8"))

            # 写入/更新 README.txt（文件名即 PRD 标题，方便在文件夹中辨别）
            readme_path = Path(repo.working_dir) / "README.txt"
            readme_content = f"PRD 文档标题: {document_title or task_id}\n任务 ID: {task_id}\n"
            readme_path.write_text(readme_content, encoding="utf-8")

            # 将文件加入暂存区
            repo.index.add(["content.md", "README.txt"])

            # 安全检查：确认暂存区确实有变更
            if not repo.is_dirty(index=True, working_tree=False):
                return CommitOutcome(status="no_change")

            # 构建 commit message
            msg = self._build_message(document_title, task_id, yuque_updated_at, fetched_at)

            # 创建 Git 提交
            author = Actor(GIT_AUTHOR_NAME, GIT_AUTHOR_EMAIL)
            committer = Actor(GIT_AUTHOR_NAME, GIT_AUTHOR_EMAIL)
            commit = repo.index.commit(msg, author=author, committer=committer)

            return CommitOutcome(
                status="commit_ok",
                commit_hash=commit.hexsha,
                committed_at=commit.committed_datetime.isoformat(),
                short_hash=commit.hexsha[:7],
            )

        except CommitError:
            raise
        except Exception as e:
            raise CommitError(f"Failed to commit for task {task_id}: {e}") from e

    def _build_message(
        self,
        document_title: str | None,
        task_id: str,
        yuque_updated_at: str,
        fetched_at: str,
    ) -> str:
        """Build the commit message.

        构建 Git commit message。

        规则:
            - 有文档标题时使用标题
            - 无标题时使用 task-{task_id} 作为标识

        参数:
            document_title: 文档标题（可能为 None）
            task_id: 任务 ID
            yuque_updated_at: 语雀文档更新时间
            fetched_at: 本次拉取时间

        返回:
            格式化的 commit message 字符串
        """
        if document_title is not None and document_title.strip():
            return f"Update: {document_title} @ {yuque_updated_at} (fetched_at={fetched_at})"
        else:
            return f"Update: task-{task_id} @ {yuque_updated_at} (fetched_at={fetched_at})"

    def diff_against_parent(self, task_id: str, commit_hash: str) -> tuple[str, str]:
        """Get the old and new content.md text for a given commit.

        获取指定 commit 的 content.md 变更前后内容。

        参数:
            task_id: 任务唯一标识符
            commit_hash: Git commit 完整哈希值

        返回:
            (old_text, new_text) 元组:
            - 首次提交（无父 commit）时 old_text 为空字符串
            - 否则 old_text 为父 commit 中的 content.md 内容

        异常:
            CommitError: 无法找到 commit 或仓库时抛出
        """
        try:
            repo = self.ensure_repo(task_id)
            commit = repo.commit(commit_hash)

            # 获取当前 commit 的 content.md 内容（new_text）
            new_text = ""
            try:
                blob = commit.tree / "content.md"
                new_text = blob.data_stream.read().decode("utf-8")
            except (KeyError, TypeError):
                new_text = ""

            # 获取父 commit 的 content.md 内容（old_text）
            old_text = ""
            if commit.parents:
                parent = commit.parents[0]
                try:
                    blob = parent.tree / "content.md"
                    old_text = blob.data_stream.read().decode("utf-8")
                except (KeyError, TypeError):
                    old_text = ""

            return (old_text, new_text)

        except Exception as e:
            if isinstance(e, CommitError):
                raise
            raise CommitError(
                f"Failed to get diff for task {task_id}, commit {commit_hash}: {e}"
            ) from e
