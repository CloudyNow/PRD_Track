"""Unit tests for src/mcp_client.py."""

import pytest

from src.exceptions import FetchError, InvalidUrlError, UnsupportedDocTypeError
from src.mcp_client import (
    YUQUE_URL_PATTERN,
    DefaultMCPClient,
    MockMCPClient,
)
from src.models import FetchResult


class TestYuqueUrlPattern:
    """Tests for YUQUE_URL_PATTERN regex."""

    def test_valid_url_basic(self):
        """Standard three-segment Yuque URL."""
        match = YUQUE_URL_PATTERN.match(
            "https://hellobike.yuque.com/zo0rpl/am5rev/dfc1qnc6p65zvrda"
        )
        assert match is not None
        assert match.group("group_login") == "zo0rpl"
        assert match.group("book_slug") == "am5rev"
        assert match.group("id") == "dfc1qnc6p65zvrda"

    def test_valid_url_with_query_params(self):
        """URL with query parameters should still parse correctly."""
        match = YUQUE_URL_PATTERN.match(
            "https://hellobike.yuque.com/group1/book1/doc123?view=edit&mode=raw"
        )
        assert match is not None
        assert match.group("group_login") == "group1"
        assert match.group("book_slug") == "book1"
        assert match.group("id") == "doc123"

    def test_valid_url_with_trailing_slash(self):
        """URL with trailing slash."""
        match = YUQUE_URL_PATTERN.match(
            "https://hellobike.yuque.com/group1/book1/doc123/"
        )
        assert match is not None
        assert match.group("id") == "doc123"

    def test_valid_url_with_fragment(self):
        """URL with fragment (#anchor)."""
        match = YUQUE_URL_PATTERN.match(
            "https://hellobike.yuque.com/group1/book1/doc123#section-1"
        )
        assert match is not None
        assert match.group("id") == "doc123"

    def test_valid_url_http(self):
        """HTTP (non-HTTPS) URL should also match."""
        match = YUQUE_URL_PATTERN.match(
            "http://hellobike.yuque.com/group1/book1/doc123"
        )
        assert match is not None
        assert match.group("group_login") == "group1"

    def test_invalid_url_wrong_domain(self):
        """Non-Yuque domain should not match."""
        match = YUQUE_URL_PATTERN.match(
            "https://example.com/group1/book1/doc123"
        )
        assert match is None

    def test_invalid_url_missing_segments(self):
        """URL with only two path segments should not match."""
        match = YUQUE_URL_PATTERN.match(
            "https://hellobike.yuque.com/group1/book1"
        )
        assert match is None

    def test_invalid_url_empty(self):
        """Empty string should not match."""
        match = YUQUE_URL_PATTERN.match("")
        assert match is None


class TestDefaultMCPClientParseUrl:
    """Tests for DefaultMCPClient.parse_url method."""

    def setup_method(self):
        self.client = DefaultMCPClient(
            primary_tool="yuque_get_doc",
            fallback_tool=None,
            timeout_sec=30,
        )

    def test_parse_valid_url(self):
        """Valid URL returns correct dict."""
        result = self.client.parse_url(
            "https://hellobike.yuque.com/zo0rpl/am5rev/dfc1qnc6p65zvrda"
        )
        assert result == {
            "group_login": "zo0rpl",
            "book_slug": "am5rev",
            "id": "dfc1qnc6p65zvrda",
        }

    def test_parse_url_with_query_params(self):
        """URL with query params parses correctly."""
        result = self.client.parse_url(
            "https://hellobike.yuque.com/team/repo/abc123?mode=edit"
        )
        assert result == {
            "group_login": "team",
            "book_slug": "repo",
            "id": "abc123",
        }

    def test_parse_url_with_trailing_slash(self):
        """URL with trailing slash parses correctly."""
        result = self.client.parse_url(
            "https://hellobike.yuque.com/team/repo/abc123/"
        )
        assert result == {
            "group_login": "team",
            "book_slug": "repo",
            "id": "abc123",
        }

    def test_parse_invalid_url_raises(self):
        """Invalid URL raises InvalidUrlError."""
        with pytest.raises(InvalidUrlError):
            self.client.parse_url("https://example.com/not/a/yuque/url")

    def test_parse_empty_url_raises(self):
        """Empty URL raises InvalidUrlError."""
        with pytest.raises(InvalidUrlError):
            self.client.parse_url("")

    def test_parse_url_missing_id_raises(self):
        """URL with only two segments raises InvalidUrlError."""
        with pytest.raises(InvalidUrlError):
            self.client.parse_url("https://hellobike.yuque.com/group/book")

    def test_fetch_raises_fetch_error_without_token(self):
        """DefaultMCPClient.fetch raises FetchError when YUQUE_TOKEN is not configured."""
        with pytest.raises(FetchError):
            self.client.fetch(
                "https://hellobike.yuque.com/zo0rpl/am5rev/dfc1qnc6p65zvrda"
            )

    def test_fetch_invalid_url_raises_invalid_url_error(self):
        """DefaultMCPClient.fetch raises InvalidUrlError for bad URLs."""
        with pytest.raises(InvalidUrlError):
            self.client.fetch("https://example.com/bad/url")


class TestMockMCPClient:
    """Tests for MockMCPClient."""

    def test_default_doc_type(self):
        """Default MockMCPClient returns HTML doc FetchResult."""
        client = MockMCPClient()
        result = client.fetch("https://hellobike.yuque.com/g/b/d")
        assert isinstance(result, FetchResult)
        assert result.doc_type == "doc"
        assert result.title == "示例 HTML 文档"
        assert "<h1>" in result.body
        assert result.resource_urls == []

    def test_markdown_doc_type(self):
        """MockMCPClient with doc_type='markdown'."""
        client = MockMCPClient(doc_type="markdown")
        result = client.fetch("https://hellobike.yuque.com/g/b/d")
        assert result.doc_type == "markdown"
        assert result.title == "示例 Markdown 文档"
        assert "# 示例文档" in result.body

    def test_lakesheet_doc_type(self):
        """MockMCPClient with doc_type='lakesheet'."""
        client = MockMCPClient(doc_type="lakesheet")
        result = client.fetch("https://hellobike.yuque.com/g/b/d")
        assert result.doc_type == "lakesheet"
        assert result.title == "示例表格文档"
        assert "张三" in result.body

    def test_lakeboard_doc_type(self):
        """MockMCPClient with doc_type='lakeboard' and default resource_urls."""
        client = MockMCPClient(doc_type="lakeboard")
        result = client.fetch("https://hellobike.yuque.com/g/b/d")
        assert result.doc_type == "lakeboard"
        assert result.title == "示例画板文档"
        assert len(result.resource_urls) == 2

    def test_lakeboard_empty_resource_urls_raises(self):
        """Lakeboard with empty resource_urls raises UnsupportedDocTypeError."""
        client = MockMCPClient(doc_type="lakeboard", resource_urls=[])
        with pytest.raises(UnsupportedDocTypeError):
            client.fetch("https://hellobike.yuque.com/g/b/d")

    def test_custom_body_and_title(self):
        """MockMCPClient with custom body and title."""
        client = MockMCPClient(
            doc_type="doc",
            body="<p>Custom content</p>",
            title="Custom Title",
        )
        result = client.fetch("https://hellobike.yuque.com/g/b/d")
        assert result.body == "<p>Custom content</p>"
        assert result.title == "Custom Title"

    def test_custom_resource_urls(self):
        """MockMCPClient with custom resource_urls for lakeboard."""
        urls = ["https://cdn.example.com/img1.png"]
        client = MockMCPClient(doc_type="lakeboard", resource_urls=urls)
        result = client.fetch("https://hellobike.yuque.com/g/b/d")
        assert result.resource_urls == urls

    def test_fetch_result_is_frozen(self):
        """FetchResult returned by MockMCPClient is immutable."""
        client = MockMCPClient()
        result = client.fetch("https://hellobike.yuque.com/g/b/d")
        with pytest.raises(Exception):  # FrozenInstanceError
            result.title = "modified"  # type: ignore

    def test_raw_field_contains_mock_marker(self):
        """FetchResult.raw contains mock indicator."""
        client = MockMCPClient(doc_type="markdown")
        result = client.fetch("https://hellobike.yuque.com/g/b/d")
        assert result.raw["mock"] is True
        assert result.raw["doc_type"] == "markdown"
