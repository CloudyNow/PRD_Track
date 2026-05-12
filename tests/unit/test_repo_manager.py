"""Unit tests for src/repo_manager.py."""

from pathlib import Path

import pytest
from git import Repo

from src.repo_manager import GIT_AUTHOR_EMAIL, GIT_AUTHOR_NAME, RepoManager


class TestEnsureRepo:
    """Tests for RepoManager.ensure_repo."""

    def test_creates_directory_and_initializes_git_repo(self, tmp_repos_dir: Path) -> None:
        """ensure_repo creates the task directory and initializes a git repo."""
        manager = RepoManager(tmp_repos_dir)
        repo = manager.ensure_repo("task-001")

        repo_path = tmp_repos_dir / "task-001"
        assert repo_path.exists()
        assert (repo_path / ".git").exists()
        assert isinstance(repo, Repo)

    def test_is_idempotent(self, tmp_repos_dir: Path) -> None:
        """Calling ensure_repo twice doesn't error and returns a valid repo."""
        manager = RepoManager(tmp_repos_dir)

        repo1 = manager.ensure_repo("task-002")
        repo2 = manager.ensure_repo("task-002")

        assert isinstance(repo1, Repo)
        assert isinstance(repo2, Repo)
        assert repo1.working_dir == repo2.working_dir

    def test_sets_git_user_config(self, tmp_repos_dir: Path) -> None:
        """ensure_repo sets local user.name and user.email."""
        manager = RepoManager(tmp_repos_dir)
        repo = manager.ensure_repo("task-003")

        reader = repo.config_reader()
        assert reader.get_value("user", "name") == GIT_AUTHOR_NAME
        assert reader.get_value("user", "email") == GIT_AUTHOR_EMAIL


class TestWriteAndCommit:
    """Tests for RepoManager.write_and_commit."""

    def test_new_content_creates_commit(self, tmp_repos_dir: Path) -> None:
        """write_and_commit with new content creates a commit."""
        manager = RepoManager(tmp_repos_dir)
        outcome = manager.write_and_commit(
            task_id="task-010",
            markdown_text="# Hello World\n",
            document_title="My PRD",
            yuque_updated_at="2024-01-15T10:00:00Z",
            fetched_at="2024-01-15T10:01:00Z",
        )

        assert outcome.status == "commit_ok"
        assert outcome.commit_hash is not None
        assert len(outcome.commit_hash) == 40
        assert outcome.short_hash == outcome.commit_hash[:7]
        assert outcome.committed_at is not None

    def test_same_content_returns_no_change(self, tmp_repos_dir: Path) -> None:
        """write_and_commit with same content returns no_change."""
        manager = RepoManager(tmp_repos_dir)
        content = "# Same Content\n"

        # First commit
        manager.write_and_commit(
            task_id="task-011",
            markdown_text=content,
            document_title="Doc",
            yuque_updated_at="2024-01-15T10:00:00Z",
            fetched_at="2024-01-15T10:01:00Z",
        )

        # Second call with same content
        outcome = manager.write_and_commit(
            task_id="task-011",
            markdown_text=content,
            document_title="Doc",
            yuque_updated_at="2024-01-15T11:00:00Z",
            fetched_at="2024-01-15T11:01:00Z",
        )

        assert outcome.status == "no_change"
        assert outcome.commit_hash is None

    def test_different_content_creates_exactly_one_commit(self, tmp_repos_dir: Path) -> None:
        """write_and_commit with different content creates exactly one new commit."""
        manager = RepoManager(tmp_repos_dir)

        # First commit
        outcome1 = manager.write_and_commit(
            task_id="task-012",
            markdown_text="# Version 1\n",
            document_title="Doc",
            yuque_updated_at="2024-01-15T10:00:00Z",
            fetched_at="2024-01-15T10:01:00Z",
        )

        # Second commit with different content
        outcome2 = manager.write_and_commit(
            task_id="task-012",
            markdown_text="# Version 2\n",
            document_title="Doc",
            yuque_updated_at="2024-01-15T11:00:00Z",
            fetched_at="2024-01-15T11:01:00Z",
        )

        assert outcome1.status == "commit_ok"
        assert outcome2.status == "commit_ok"
        assert outcome1.commit_hash != outcome2.commit_hash

        # Verify exactly 2 commits in the repo
        repo = Repo(str(tmp_repos_dir / "task-012"))
        commits = list(repo.iter_commits())
        assert len(commits) == 2

    def test_commit_message_with_document_title(self, tmp_repos_dir: Path) -> None:
        """Commit message uses document_title when available."""
        manager = RepoManager(tmp_repos_dir)
        manager.write_and_commit(
            task_id="task-013",
            markdown_text="# Content\n",
            document_title="需求文档 v2",
            yuque_updated_at="2024-01-15T10:00:00Z",
            fetched_at="2024-01-15T10:01:00Z",
        )

        repo = Repo(str(tmp_repos_dir / "task-013"))
        commit = repo.head.commit
        assert commit.message == "Update: 需求文档 v2 @ 2024-01-15T10:00:00Z (fetched_at=2024-01-15T10:01:00Z)"

    def test_commit_message_without_document_title(self, tmp_repos_dir: Path) -> None:
        """Commit message falls back to task-{task_id} when title is None."""
        manager = RepoManager(tmp_repos_dir)
        manager.write_and_commit(
            task_id="task-014",
            markdown_text="# Content\n",
            document_title=None,
            yuque_updated_at="2024-01-15T10:00:00Z",
            fetched_at="2024-01-15T10:01:00Z",
        )

        repo = Repo(str(tmp_repos_dir / "task-014"))
        commit = repo.head.commit
        assert commit.message == "Update: task-task-014 @ 2024-01-15T10:00:00Z (fetched_at=2024-01-15T10:01:00Z)"

    def test_commit_message_with_empty_title(self, tmp_repos_dir: Path) -> None:
        """Commit message falls back to task-{task_id} when title is empty string."""
        manager = RepoManager(tmp_repos_dir)
        manager.write_and_commit(
            task_id="task-015",
            markdown_text="# Content\n",
            document_title="",
            yuque_updated_at="2024-01-15T10:00:00Z",
            fetched_at="2024-01-15T10:01:00Z",
        )

        repo = Repo(str(tmp_repos_dir / "task-015"))
        commit = repo.head.commit
        assert commit.message == "Update: task-task-015 @ 2024-01-15T10:00:00Z (fetched_at=2024-01-15T10:01:00Z)"

    def test_author_and_committer_is_prd_agent(self, tmp_repos_dir: Path) -> None:
        """Commit author and committer are set to PRD Agent."""
        manager = RepoManager(tmp_repos_dir)
        manager.write_and_commit(
            task_id="task-016",
            markdown_text="# Content\n",
            document_title="Doc",
            yuque_updated_at="2024-01-15T10:00:00Z",
            fetched_at="2024-01-15T10:01:00Z",
        )

        repo = Repo(str(tmp_repos_dir / "task-016"))
        commit = repo.head.commit
        assert commit.author.name == GIT_AUTHOR_NAME
        assert commit.author.email == GIT_AUTHOR_EMAIL
        assert commit.committer.name == GIT_AUTHOR_NAME
        assert commit.committer.email == GIT_AUTHOR_EMAIL


class TestDiffAgainstParent:
    """Tests for RepoManager.diff_against_parent."""

    def test_first_commit_old_text_is_empty(self, tmp_repos_dir: Path) -> None:
        """For the first commit, old_text should be empty string."""
        manager = RepoManager(tmp_repos_dir)
        outcome = manager.write_and_commit(
            task_id="task-020",
            markdown_text="# First Version\n",
            document_title="Doc",
            yuque_updated_at="2024-01-15T10:00:00Z",
            fetched_at="2024-01-15T10:01:00Z",
        )

        old_text, new_text = manager.diff_against_parent("task-020", outcome.commit_hash)
        assert old_text == ""
        assert new_text == "# First Version\n"

    def test_subsequent_commit_returns_both_versions(self, tmp_repos_dir: Path) -> None:
        """For subsequent commits, returns old and new content.md text."""
        manager = RepoManager(tmp_repos_dir)

        # First commit
        manager.write_and_commit(
            task_id="task-021",
            markdown_text="# Version 1\n",
            document_title="Doc",
            yuque_updated_at="2024-01-15T10:00:00Z",
            fetched_at="2024-01-15T10:01:00Z",
        )

        # Second commit
        outcome2 = manager.write_and_commit(
            task_id="task-021",
            markdown_text="# Version 2\nNew paragraph.\n",
            document_title="Doc",
            yuque_updated_at="2024-01-15T11:00:00Z",
            fetched_at="2024-01-15T11:01:00Z",
        )

        old_text, new_text = manager.diff_against_parent("task-021", outcome2.commit_hash)
        assert old_text == "# Version 1\n"
        assert new_text == "# Version 2\nNew paragraph.\n"
