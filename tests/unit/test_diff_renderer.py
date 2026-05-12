"""Unit tests for DiffRenderer."""

from datetime import datetime
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from src.diff_renderer import DiffRenderer


@pytest.fixture
def mock_repo():
    """Create a mock RepoManager."""
    return MagicMock()


@pytest.fixture
def templates_dir():
    """Return the real templates directory."""
    return Path(__file__).parent.parent.parent / "templates"


@pytest.fixture
def static_dir():
    """Return the real static/diff2html directory."""
    return Path(__file__).parent.parent.parent / "static" / "diff2html"


@pytest.fixture
def renderer_cdn(mock_repo, templates_dir, static_dir):
    """Create a DiffRenderer in CDN mode."""
    return DiffRenderer(
        repo=mock_repo,
        templates_dir=templates_dir,
        static_dir=static_dir,
        mode="cdn",
    )


@pytest.fixture
def renderer_embedded(mock_repo, templates_dir, static_dir):
    """Create a DiffRenderer in embedded mode."""
    return DiffRenderer(
        repo=mock_repo,
        templates_dir=templates_dir,
        static_dir=static_dir,
        mode="embedded",
    )


class TestRenderHtml:
    """Tests for DiffRenderer.render_html."""

    def test_render_html_contains_document_title_and_commit_info(
        self, renderer_cdn, mock_repo
    ):
        """render_html returns valid HTML containing document_title, commit_hash, committed_at."""
        mock_repo.diff_against_parent.return_value = (
            "old content\n",
            "new content\n",
        )

        html = renderer_cdn.render_html(
            task_id="task-001",
            commit_hash="abc1234567890def",
            document_title="测试文档标题",
            committed_at="2024-01-15T10:30:00+08:00",
        )

        assert "测试文档标题" in html
        assert "abc1234567890def" in html
        assert "2024-01-15T10:30:00+08:00" in html
        assert "<!DOCTYPE html>" in html
        assert "</html>" in html

    def test_render_html_first_commit_all_new(self, renderer_cdn, mock_repo):
        """render_html with first commit (old_text empty) shows all-new diff."""
        mock_repo.diff_against_parent.return_value = (
            "",
            "# New Document\n\nThis is new content.\n",
        )

        html = renderer_cdn.render_html(
            task_id="task-002",
            commit_hash="def4567890abcdef",
            document_title="新文档",
            committed_at="2024-01-15T11:00:00+08:00",
        )

        # Should contain the new content as additions in the diff
        assert "+# New Document" in html
        assert "+This is new content." in html

    def test_render_html_with_changes_shows_unified_diff(
        self, renderer_cdn, mock_repo
    ):
        """render_html with changes shows unified diff format."""
        mock_repo.diff_against_parent.return_value = (
            "line1\nline2\nline3\n",
            "line1\nmodified line2\nline3\n",
        )

        html = renderer_cdn.render_html(
            task_id="task-003",
            commit_hash="1234567890abcdef",
            document_title="变更文档",
            committed_at="2024-01-15T12:00:00+08:00",
        )

        # Unified diff markers
        assert "---" in html
        assert "+++" in html
        assert "-line2" in html
        assert "+modified line2" in html

    def test_cdn_mode_contains_cdn_links(self, renderer_cdn, mock_repo):
        """CDN mode: HTML contains CDN links."""
        mock_repo.diff_against_parent.return_value = ("old\n", "new\n")

        html = renderer_cdn.render_html(
            task_id="task-004",
            commit_hash="aabbccdd11223344",
            document_title="CDN测试",
            committed_at="2024-01-15T13:00:00+08:00",
        )

        assert "cdn.jsdelivr.net/npm/diff2html/bundles/css/diff2html.min.css" in html
        assert "cdn.jsdelivr.net/npm/diff2html/bundles/js/diff2html-ui.min.js" in html
        # Should NOT contain embedded style/script tags with content
        assert "<style>/*" not in html

    def test_embedded_mode_contains_embedded_css_js(
        self, renderer_embedded, mock_repo
    ):
        """Embedded mode: HTML contains embedded CSS/JS content (when static files exist)."""
        mock_repo.diff_against_parent.return_value = ("old\n", "new\n")

        html = renderer_embedded.render_html(
            task_id="task-005",
            commit_hash="eeff001122334455",
            document_title="Embedded测试",
            committed_at="2024-01-15T14:00:00+08:00",
        )

        # Should contain the placeholder CSS/JS content from static files
        assert "diff2html CSS" in html
        assert "diff2html JS" in html
        # Should NOT contain CDN <link> or <script src> tags
        assert '<link rel="stylesheet" href="https://cdn.jsdelivr.net' not in html
        assert '<script src="https://cdn.jsdelivr.net' not in html


class TestBuildFilename:
    """Tests for DiffRenderer.build_filename."""

    def test_build_filename_format(self, renderer_cdn):
        """build_filename format is {task_id}_{short_hash}_{YYYYMMDDHHmmss}.html."""
        now = datetime(2024, 1, 15, 10, 30, 45)
        filename = renderer_cdn.build_filename(
            task_id="task-001",
            commit_hash="abc1234567890def",
            now=now,
        )

        assert filename == "task-001_abc1234_20240115103045.html"

    def test_build_filename_uses_first_7_chars_of_hash(self, renderer_cdn):
        """build_filename uses first 7 characters of commit hash."""
        now = datetime(2024, 6, 20, 8, 0, 0)
        filename = renderer_cdn.build_filename(
            task_id="my-task",
            commit_hash="1234567890abcdef",
            now=now,
        )

        assert "1234567" in filename
        assert "1234567890" not in filename

    def test_build_filename_default_now(self, renderer_cdn):
        """build_filename uses current time when now is not provided."""
        filename = renderer_cdn.build_filename(
            task_id="task-x",
            commit_hash="fedcba9876543210",
        )

        # Should end with .html and contain the task_id and short hash
        assert filename.startswith("task-x_fedcba9_")
        assert filename.endswith(".html")
        # Timestamp part should be 14 digits
        ts_part = filename.split("_")[2].replace(".html", "")
        assert len(ts_part) == 14
        assert ts_part.isdigit()
