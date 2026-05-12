"""Unit tests for MarkdownConverter.

Covers:
- HTML conversion (headings, lists, tables, code blocks, images, links)
- Unknown HTML tag handling (preserved as text, warning logged)
- Markdown normalization (trailing whitespace stripped, line endings unified)
- Sheet conversion (JSON array of arrays → Markdown table)
- Lakeboard rendering (correct format, sorted URLs)
- _finalize behavior (trailing whitespace, line endings, single trailing newline)
- Determinism: same input → same output (call twice, assert equal)
"""

import logging

import pytest

from src.markdown_converter import MarkdownConverter
from src.models import FetchResult


@pytest.fixture
def converter():
    return MarkdownConverter()


# --- HTML Conversion Tests ---


class TestConvertHtml:
    """Tests for HTML → Markdown conversion."""

    def test_headings(self, converter):
        html = "<h1>Title</h1><h2>Subtitle</h2><h3>Section</h3>"
        fetch = FetchResult(
            doc_type="doc", title="Test", body=html,
            yuque_updated_at="2024-01-01T00:00:00Z",
        )
        result = converter.convert(fetch)
        assert "# Title" in result
        assert "## Subtitle" in result
        assert "### Section" in result

    def test_unordered_list(self, converter):
        html = "<ul><li>Item 1</li><li>Item 2</li></ul>"
        fetch = FetchResult(
            doc_type="doc", title="Test", body=html,
            yuque_updated_at="2024-01-01T00:00:00Z",
        )
        result = converter.convert(fetch)
        assert "- Item 1" in result
        assert "- Item 2" in result

    def test_ordered_list(self, converter):
        html = "<ol><li>First</li><li>Second</li></ol>"
        fetch = FetchResult(
            doc_type="doc", title="Test", body=html,
            yuque_updated_at="2024-01-01T00:00:00Z",
        )
        result = converter.convert(fetch)
        assert "1. First" in result
        assert "2. Second" in result

    def test_table(self, converter):
        html = (
            "<table><thead><tr><th>Name</th><th>Age</th></tr></thead>"
            "<tbody><tr><td>Alice</td><td>30</td></tr></tbody></table>"
        )
        fetch = FetchResult(
            doc_type="doc", title="Test", body=html,
            yuque_updated_at="2024-01-01T00:00:00Z",
        )
        result = converter.convert(fetch)
        assert "Name" in result
        assert "Age" in result
        assert "Alice" in result
        assert "30" in result

    def test_code_block(self, converter):
        html = "<pre><code>def hello():\n    pass</code></pre>"
        fetch = FetchResult(
            doc_type="doc", title="Test", body=html,
            yuque_updated_at="2024-01-01T00:00:00Z",
        )
        result = converter.convert(fetch)
        assert "def hello():" in result
        assert "pass" in result

    def test_images(self, converter):
        html = '<img src="https://example.com/img.png" alt="My Image">'
        fetch = FetchResult(
            doc_type="doc", title="Test", body=html,
            yuque_updated_at="2024-01-01T00:00:00Z",
        )
        result = converter.convert(fetch)
        assert "![My Image](https://example.com/img.png)" in result

    def test_links(self, converter):
        html = '<a href="https://example.com">Click here</a>'
        fetch = FetchResult(
            doc_type="doc", title="Test", body=html,
            yuque_updated_at="2024-01-01T00:00:00Z",
        )
        result = converter.convert(fetch)
        assert "[Click here](https://example.com)" in result

    def test_strong_and_em(self, converter):
        html = "<p><strong>Bold</strong> and <em>italic</em></p>"
        fetch = FetchResult(
            doc_type="doc", title="Test", body=html,
            yuque_updated_at="2024-01-01T00:00:00Z",
        )
        result = converter.convert(fetch)
        assert "**Bold**" in result
        assert "*italic*" in result


# --- Unknown HTML Tag Tests ---


class TestUnknownHtmlTags:
    """Tests for unknown HTML tag handling."""

    def test_unknown_tag_preserved_as_text(self, converter):
        html = "<p>Hello</p><custom-tag>World</custom-tag>"
        fetch = FetchResult(
            doc_type="doc", title="Test", body=html,
            yuque_updated_at="2024-01-01T00:00:00Z",
        )
        result = converter.convert(fetch)
        assert "Hello" in result
        assert "World" in result
        # The custom tag itself should not appear
        assert "<custom-tag>" not in result

    def test_unknown_tag_logs_warning(self, converter, caplog):
        html = "<p>Text</p><fancy-widget>Content</fancy-widget>"
        fetch = FetchResult(
            doc_type="doc", title="Test", body=html,
            yuque_updated_at="2024-01-01T00:00:00Z",
        )
        with caplog.at_level(logging.WARNING, logger="src.markdown_converter"):
            converter.convert(fetch)
        assert any("fancy-widget" in record.message for record in caplog.records)

    def test_multiple_unknown_tags(self, converter, caplog):
        html = "<p>A</p><foo>B</foo><bar>C</bar>"
        fetch = FetchResult(
            doc_type="doc", title="Test", body=html,
            yuque_updated_at="2024-01-01T00:00:00Z",
        )
        with caplog.at_level(logging.WARNING, logger="src.markdown_converter"):
            converter.convert(fetch)
        assert "B" in converter.convert(fetch)
        assert "C" in converter.convert(fetch)
        warning_messages = [r.message for r in caplog.records]
        assert any("foo" in msg for msg in warning_messages)
        assert any("bar" in msg for msg in warning_messages)


# --- Markdown Normalization Tests ---


class TestNormalizeMarkdown:
    """Tests for Markdown normalization."""

    def test_trailing_whitespace_stripped(self, converter):
        md_text = "Hello   \nWorld  \n"
        fetch = FetchResult(
            doc_type="markdown", title="Test", body=md_text,
            yuque_updated_at="2024-01-01T00:00:00Z",
        )
        result = converter.convert(fetch)
        for line in result.split("\n")[:-1]:  # Skip last empty line
            assert line == line.rstrip()

    def test_line_endings_unified(self, converter):
        md_text = "Line1\r\nLine2\rLine3\n"
        fetch = FetchResult(
            doc_type="markdown", title="Test", body=md_text,
            yuque_updated_at="2024-01-01T00:00:00Z",
        )
        result = converter.convert(fetch)
        assert "\r\n" not in result
        assert "\r" not in result
        assert "Line1\nLine2\nLine3\n" == result

    def test_single_trailing_newline(self, converter):
        md_text = "Content\n\n\n"
        fetch = FetchResult(
            doc_type="markdown", title="Test", body=md_text,
            yuque_updated_at="2024-01-01T00:00:00Z",
        )
        result = converter.convert(fetch)
        assert result.endswith("\n")
        assert not result.endswith("\n\n")

    def test_no_trailing_newline_gets_one(self, converter):
        md_text = "Content"
        fetch = FetchResult(
            doc_type="markdown", title="Test", body=md_text,
            yuque_updated_at="2024-01-01T00:00:00Z",
        )
        result = converter.convert(fetch)
        assert result == "Content\n"


# --- Sheet Conversion Tests ---


class TestConvertSheet:
    """Tests for sheet (lakesheet) conversion."""

    def test_json_array_to_table(self, converter):
        data = '[["Name", "Age"], ["Alice", "30"], ["Bob", "25"]]'
        fetch = FetchResult(
            doc_type="lakesheet", title="Test", body=data,
            yuque_updated_at="2024-01-01T00:00:00Z",
        )
        result = converter.convert(fetch)
        assert "| Name | Age |" in result
        assert "| --- | --- |" in result
        assert "| Alice | 30 |" in result
        assert "| Bob | 25 |" in result

    def test_json_single_row_header_only(self, converter):
        data = '[["Col1", "Col2"]]'
        fetch = FetchResult(
            doc_type="lakesheet", title="Test", body=data,
            yuque_updated_at="2024-01-01T00:00:00Z",
        )
        result = converter.convert(fetch)
        assert "| Col1 | Col2 |" in result
        assert "| --- | --- |" in result

    def test_html_table_fallback(self, converter):
        html_table = (
            "<table><thead><tr><th>X</th><th>Y</th></tr></thead>"
            "<tbody><tr><td>1</td><td>2</td></tr></tbody></table>"
        )
        fetch = FetchResult(
            doc_type="lakesheet", title="Test", body=html_table,
            yuque_updated_at="2024-01-01T00:00:00Z",
        )
        result = converter.convert(fetch)
        assert "X" in result
        assert "Y" in result
        assert "1" in result
        assert "2" in result

    def test_json_with_none_values(self, converter):
        data = '[["A", "B"], [null, "val"]]'
        fetch = FetchResult(
            doc_type="lakesheet", title="Test", body=data,
            yuque_updated_at="2024-01-01T00:00:00Z",
        )
        result = converter.convert(fetch)
        assert "| A | B |" in result
        assert "|  | val |" in result


# --- Lakeboard Rendering Tests ---


class TestRenderLakeboard:
    """Tests for lakeboard rendering."""

    def test_correct_format(self, converter):
        fetch = FetchResult(
            doc_type="lakeboard", title="My Board",
            body="",
            yuque_updated_at="2024-06-15T10:30:00Z",
            resource_urls=["https://example.com/img1.png", "https://example.com/img2.png"],
        )
        result = converter.convert(fetch)
        assert "> [画板] My Board" in result
        assert "> 最近更新时间：2024-06-15T10:30:00Z" in result
        assert "> 原始资源：" in result
        assert "> - https://example.com/img1.png" in result
        assert "> - https://example.com/img2.png" in result

    def test_urls_sorted_alphabetically(self, converter):
        fetch = FetchResult(
            doc_type="lakeboard", title="Board",
            body="",
            yuque_updated_at="2024-01-01T00:00:00Z",
            resource_urls=[
                "https://z.com/img.png",
                "https://a.com/img.png",
                "https://m.com/img.png",
            ],
        )
        result = converter.convert(fetch)
        lines = result.strip().split("\n")
        url_lines = [l for l in lines if l.startswith("> - ")]
        assert url_lines == [
            "> - https://a.com/img.png",
            "> - https://m.com/img.png",
            "> - https://z.com/img.png",
        ]

    def test_empty_resource_urls(self, converter):
        fetch = FetchResult(
            doc_type="lakeboard", title="Empty Board",
            body="",
            yuque_updated_at="2024-01-01T00:00:00Z",
            resource_urls=[],
        )
        result = converter.convert(fetch)
        assert "> [画板] Empty Board" in result
        assert "> 原始资源：" in result
        # No URL lines
        assert "> -" not in result


# --- _finalize Tests ---


class TestFinalize:
    """Tests for _finalize behavior."""

    def test_crlf_replaced(self, converter):
        result = converter._finalize("A\r\nB\r\n")
        assert "\r" not in result
        assert result == "A\nB\n"

    def test_cr_replaced(self, converter):
        result = converter._finalize("A\rB\r")
        assert "\r" not in result
        assert result == "A\nB\n"

    def test_trailing_whitespace_stripped(self, converter):
        result = converter._finalize("Hello   \nWorld  \n")
        assert result == "Hello\nWorld\n"

    def test_single_trailing_newline(self, converter):
        result = converter._finalize("Text\n\n\n")
        assert result == "Text\n"

    def test_adds_trailing_newline_if_missing(self, converter):
        result = converter._finalize("Text")
        assert result == "Text\n"

    def test_empty_input(self, converter):
        result = converter._finalize("")
        assert result == "\n"


# --- Determinism Tests ---


class TestDeterminism:
    """Tests that same input produces same output."""

    def test_html_determinism(self, converter):
        html = "<h1>Title</h1><p>Paragraph with <strong>bold</strong></p>"
        fetch = FetchResult(
            doc_type="doc", title="Test", body=html,
            yuque_updated_at="2024-01-01T00:00:00Z",
        )
        result1 = converter.convert(fetch)
        result2 = converter.convert(fetch)
        assert result1 == result2

    def test_markdown_determinism(self, converter):
        md_text = "# Hello\n\nSome text with **bold** and *italic*\n"
        fetch = FetchResult(
            doc_type="markdown", title="Test", body=md_text,
            yuque_updated_at="2024-01-01T00:00:00Z",
        )
        result1 = converter.convert(fetch)
        result2 = converter.convert(fetch)
        assert result1 == result2

    def test_sheet_determinism(self, converter):
        data = '[["A", "B"], ["1", "2"]]'
        fetch = FetchResult(
            doc_type="lakesheet", title="Test", body=data,
            yuque_updated_at="2024-01-01T00:00:00Z",
        )
        result1 = converter.convert(fetch)
        result2 = converter.convert(fetch)
        assert result1 == result2

    def test_lakeboard_determinism(self, converter):
        fetch = FetchResult(
            doc_type="lakeboard", title="Board",
            body="",
            yuque_updated_at="2024-01-01T00:00:00Z",
            resource_urls=["https://c.com", "https://a.com", "https://b.com"],
        )
        result1 = converter.convert(fetch)
        result2 = converter.convert(fetch)
        assert result1 == result2
