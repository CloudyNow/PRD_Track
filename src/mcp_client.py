"""MCP Client for fetching Yuque documents.

Provides URL parsing, primary/fallback tool invocation, and a mock client
for testing the main pipeline without real MCP connectivity.
"""

# 模块说明：MCP 文档拉取客户端
# 提供语雀文档 URL 解析、主/备工具调用机制，以及用于测试的 Mock 客户端。
# 核心组件：
# - YUQUE_URL_PATTERN: 语雀 URL 正则表达式
# - MCPClient: 协议接口定义
# - DefaultMCPClient: 默认实现（含 URL 解析，MCP 集成待接入）
# - MockMCPClient: 测试用 Mock 实现，返回固定样本数据

from __future__ import annotations

import re
from typing import Literal, Optional, Protocol

from src.exceptions import (
    FetchError,
    FetchTimeoutError,
    InvalidUrlError,
    UnsupportedDocTypeError,
)
from src.models import FetchResult

# 语雀 URL 正则表达式
# 匹配格式: https://hellobike.yuque.com/{group_login}/{book_slug}/{id}
# 支持可选的查询参数(?...)和尾部斜杠
YUQUE_URL_PATTERN = re.compile(
    r"^https?://hellobike\.yuque\.com/"
    r"(?P<group_login>[^/]+)/(?P<book_slug>[^/]+)/(?P<id>[^/?#]+)"
    r"[/?#]?.*$"
)


class MCPClient(Protocol):
    """Protocol for MCP document fetching.

    MCP 客户端协议 - 定义文档拉取的统一接口。
    所有 MCP 客户端实现（Default、Mock）必须遵循此协议。
    """

    def fetch(self, yuque_url: str) -> FetchResult: ...


class DefaultMCPClient:
    """Default MCP client with primary/fallback tool support.

    The actual MCP call is a placeholder (raises NotImplementedError).
    Real MCP integration will be added later when the Python SDK is connected.
    """

    # 默认 MCP 客户端 - 支持主/备工具切换
    # 职责：
    # - 解析语雀 URL 为组件（group_login, book_slug, id）
    # - 调用主工具拉取文档，失败时切换到备选工具
    # - 当前为占位实现，实际 MCP SDK 集成待后续完成

    def __init__(
        self,
        primary_tool: str,
        fallback_tool: Optional[str] = None,
        timeout_sec: int = 30,
        yuque_token: Optional[str] = None,
        access_key: Optional[str] = None,
        mcp_command: Optional[list] = None,
        tool_name: str = "yuque_get_doc",
    ) -> None:
        """初始化 MCP 客户端。

        参数:
            primary_tool: 主 MCP 工具名称（如 "hbdoc.yuque_get_doc"）
            fallback_tool: 备选 MCP 工具名称（可选）
            timeout_sec: 请求超时时间（秒）
            yuque_token: 语雀 API Token（doc-mcp 需要）
            access_key: 烛龙 MCP 访问密钥
            mcp_command: 自定义 MCP server 启动命令（custom_mcp 模式使用）
            tool_name: MCP 工具调用名称（custom_mcp 模式使用）
        """
        self._primary_tool = primary_tool
        self._fallback_tool = fallback_tool
        self._timeout_sec = timeout_sec
        self._yuque_token = yuque_token or ""
        self._access_key = access_key or ""
        self._mcp_command = mcp_command
        self._tool_name = tool_name

    def parse_url(self, url: str) -> dict:
        """Parse a Yuque URL into its components.

        解析语雀 URL 为组件字典。

        参数:
            url: 语雀文档 URL

        返回:
            包含 group_login、book_slug、id 三个键的字典

        异常:
            InvalidUrlError: URL 不符合预期格式时抛出
        """
        match = YUQUE_URL_PATTERN.match(url)
        if not match:
            raise InvalidUrlError(f"Cannot parse Yuque URL: {url}")
        return {
            "group_login": match.group("group_login"),
            "book_slug": match.group("book_slug"),
            "id": match.group("id"),
        }

    def fetch(self, yuque_url: str) -> FetchResult:
        """通过长驻 doc-mcp server 进程拉取语雀文档（Kiro 同款方式）。

        维护一个长驻的 doc-mcp 子进程，复用 TCP 连接，提高稳定性和速度。
        后台线程持续读取 stdout 并放入队列，主线程发送请求后从队列取响应。

        参数:
            yuque_url: 语雀文档 URL

        返回:
            FetchResult 实例

        异常:
            InvalidUrlError: URL 解析失败
            FetchTimeoutError: 拉取超时
            FetchError: 拉取返回错误
        """
        import logging
        import time

        logger = logging.getLogger(__name__)

        # 1. 解析 URL
        parts = self.parse_url(yuque_url)

        if not self._yuque_token:
            raise FetchError("YUQUE_TOKEN 未配置。请在设置页或 .env 中配置。")

        # 2. 带重试的拉取（5 次，间隔 3 秒）
        max_retries = 5
        last_error = None

        for attempt in range(max_retries):
            logger.info(
                "doc-mcp 拉取 (attempt %d/%d): %s",
                attempt + 1, max_retries, yuque_url,
                extra={"task_id": "-"}
            )
            try:
                # 确保长驻进程在运行
                self._ensure_persistent_process()
                result = self._send_and_receive(parts)
                logger.info("doc-mcp 拉取成功: %s", parts["id"], extra={"task_id": "-"})
                return result
            except UnsupportedDocTypeError:
                raise
            except Exception as e:
                last_error = e
                logger.warning(
                    "doc-mcp 拉取失败 (attempt %d/%d): %s",
                    attempt + 1, max_retries, str(e)[:200],
                    extra={"task_id": "-"}
                )
                # 进程可能挂了，kill 后下次重试会重新启动
                self._kill_persistent_process()
                if attempt < max_retries - 1:
                    time.sleep(3)

        # 抛出最终异常
        if isinstance(last_error, FetchTimeoutError):
            raise last_error
        raise FetchError(f"doc-mcp 拉取失败（已重试 {max_retries} 次）: {str(last_error)[:200]}")

    def _ensure_persistent_process(self):
        """确保长驻 doc-mcp 进程已启动并完成初始化。"""
        import json
        import os
        import subprocess
        import threading
        import queue
        import time

        # 如果进程已在运行，直接返回
        if hasattr(self, '_proc') and self._proc and self._proc.poll() is None:
            return

        env = os.environ.copy()
        env["YUQUE_TOKEN"] = self._yuque_token
        env["ACCESS_KEY"] = self._access_key or ""
        env["NODE_TLS_REJECT_UNAUTHORIZED"] = "0"

        mcp_cmd = self._mcp_command or [
            "npx", "-y",
            "--registry=http://nodepackages.hellobike.cn:4873/",
            "@hb/doc-mcp-server@latest", "--stdio"
        ]

        self._proc = subprocess.Popen(
            mcp_cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=env,
        )

        # 创建响应队列和后台读取线程
        self._response_queue = queue.Queue()

        def _reader():
            """后台线程：持续读取 stdout，把 JSON 行放入队列。"""
            while True:
                try:
                    line = self._proc.stdout.readline()
                    if not line:
                        break  # 进程退出
                    line = line.strip()
                    if line.startswith("{"):
                        self._response_queue.put(line)
                except Exception:
                    break

        self._reader_thread = threading.Thread(target=_reader, daemon=True)
        self._reader_thread.start()

        # 发送 initialize 请求
        init_req = json.dumps({
            "jsonrpc": "2.0", "id": 0,
            "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "prd-agent", "version": "1.0.0"}
            }
        }) + "\n"
        self._proc.stdin.write(init_req)
        self._proc.stdin.flush()

        # 等待 initialize 响应（最多 20 秒）
        start = time.time()
        while time.time() - start < 20:
            try:
                line = self._response_queue.get(timeout=1)
                resp = json.loads(line)
                if resp.get("id") == 0:
                    # 初始化成功，发送 initialized 通知
                    notif = json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n"
                    self._proc.stdin.write(notif)
                    self._proc.stdin.flush()
                    return
            except queue.Empty:
                if self._proc.poll() is not None:
                    raise FetchError("doc-mcp 进程启动后退出")
            except json.JSONDecodeError:
                continue

        raise FetchError("doc-mcp 初始化超时（20s）")

    def _send_and_receive(self, parts: dict) -> FetchResult:
        """向长驻进程发送 tool call 请求并等待响应。"""
        import json
        import queue

        if not hasattr(self, '_req_counter'):
            self._req_counter = 100
        self._req_counter += 1
        req_id = self._req_counter

        tool_name = self._tool_name if hasattr(self, '_tool_name') else "yuque_get_doc"

        tool_req = json.dumps({
            "jsonrpc": "2.0", "id": req_id,
            "method": "tools/call",
            "params": {
                "name": tool_name,
                "arguments": {
                    "group_login": parts["group_login"],
                    "book_slug": parts["book_slug"],
                    "id": parts["id"],
                    "include_images": True,
                }
            }
        }) + "\n"

        # 清空队列中的旧响应
        while not self._response_queue.empty():
            try:
                self._response_queue.get_nowait()
            except queue.Empty:
                break

        # 发送请求
        if self._proc.poll() is not None:
            raise FetchError("doc-mcp 进程已退出")
        self._proc.stdin.write(tool_req)
        self._proc.stdin.flush()

        # 等待匹配的响应（最多 timeout 秒）
        import time
        start = time.time()
        while time.time() - start < self._timeout_sec:
            try:
                line = self._response_queue.get(timeout=2)
                resp = json.loads(line)
                if resp.get("id") == req_id:
                    return self._handle_tool_response(resp, parts)
            except queue.Empty:
                if self._proc.poll() is not None:
                    raise FetchError("doc-mcp 进程在等待响应时退出")
            except json.JSONDecodeError:
                continue

        raise FetchTimeoutError(f"doc-mcp 响应超时（{self._timeout_sec}s）")

    def _kill_persistent_process(self):
        """终止长驻进程。"""
        if hasattr(self, '_proc') and self._proc:
            try:
                self._proc.kill()
                self._proc.wait(timeout=5)
            except Exception:
                pass
            self._proc = None

    def _handle_tool_response(self, resp: dict, parts: dict) -> FetchResult:
        """处理 doc-mcp 的 JSON-RPC tool call 响应。"""
        if "error" in resp:
            err_msg = resp["error"].get("message", str(resp["error"]))
            raise FetchError(f"doc-mcp 工具错误: {err_msg}")

        result = resp.get("result", {})
        text_content = ""
        for item in result.get("content", []):
            if item.get("type") == "text":
                text_content += item.get("text", "")

        if not text_content:
            raise FetchError("doc-mcp 返回内容为空")

        # 检测 doc-mcp 返回的是否为错误信息而非文档内容
        # 策略：检查首行是否以已知错误前缀开头，或内容是否过短且包含错误关键词
        error_prefixes = [
            "获取语雀文档失败:",
            "获取语雀文档失败：",
            "❌",
            "Network Error:",
            "Network Error：",
            "HTTP",
            "Error:",
            "Error：",
            "请求失败:",
            "请求失败：",
        ]
        first_line = text_content.strip().split("\n")[0].strip()
        for prefix in error_prefixes:
            if first_line.startswith(prefix):
                raise FetchError(f"doc-mcp 返回错误: {text_content[:200]}")

        # 额外检测：如果内容很短（<50字符）且包含典型错误关键词，也视为错误
        if len(text_content.strip()) < 50:
            short_error_keywords = ["500", "404", "403", "timeout", "ECONNRESET", "socket hang up"]
            for kw in short_error_keywords:
                if kw.lower() in text_content.lower():
                    raise FetchError(f"doc-mcp 返回疑似错误（内容过短）: {text_content[:200]}")

        return self._parse_doc_content(text_content, parts)

    def _parse_doc_content(self, text: str, parts: dict) -> FetchResult:
        """解析 doc-mcp 返回的文档文本为 FetchResult。

        doc-mcp 正常返回格式：
        === 语雀文档信息 ===
        - 标题: xxx
        - 图片数量: n
        === 文档内容 ===
        (正文)
        """
        from datetime import datetime

        title = ""
        body = ""
        images = []

        if "=== 语雀文档信息 ===" in text:
            # 结构化输出
            parts_split = text.split("=== 文档内容", 1)
            header = parts_split[0] if parts_split else ""
            body_part = parts_split[1] if len(parts_split) > 1 else text

            # 提取标题
            for line in header.split("\n"):
                if "标题:" in line:
                    title = line.split("标题:", 1)[1].strip()
                    break

            # 提取正文
            body_lines = body_part.split("\n")
            start_idx = 0
            for i, line in enumerate(body_lines):
                if "===" in line or not line.strip():
                    start_idx = i + 1
                else:
                    break
            body = "\n".join(body_lines[start_idx:]).strip()

            # 提取图片
            if "=== 图片信息 ===" in text:
                import re
                img_section = text.split("=== 图片信息 ===", 1)[1]
                images = re.findall(r'https?://[^\s\)]+', img_section)
        else:
            body = text.strip()
            title = self._extract_title_from_markdown(body) or parts.get("id", "")

        if not body:
            raise FetchError("doc-mcp 返回的文档正文为空")

        # 判断文档类型
        doc_type = "markdown" if (body.startswith("#") or "\n#" in body) else "doc"

        return FetchResult(
            doc_type=doc_type,
            title=title or parts.get("id", "未知文档"),
            body=body,
            yuque_updated_at=datetime.utcnow().isoformat(),
            resource_urls=images,
            raw={"source": "doc_mcp", "parts": parts},
        )

    def _extract_image_urls(self, html: str) -> list:
        """从 HTML 中提取所有图片 URL。"""
        import re
        return re.findall(r'<img[^>]+src=["\']([^"\']+)["\']', html)

    def _extract_title_from_markdown(self, md: str) -> str:
        """从 Markdown 内容中提取第一个 # 标题。"""
        for line in md.split("\n"):
            line = line.strip()
            if line.startswith("# "):
                return line[2:].strip()
        return ""


class YuqueTokenClient:
    """通过语雀 Open API + Token 直接拉取文档。

    适用于：有语雀个人 Token 的用户（不依赖公司 MCP）。
    语雀 API 文档：https://www.yuque.com/yuque/developer/api
    """

    def __init__(self, yuque_token: str, base_url: str = "https://www.yuque.com", timeout_sec: int = 30):
        self._token = yuque_token
        self._base_url = base_url.rstrip("/")
        self._timeout_sec = timeout_sec

    def parse_url(self, url: str) -> dict:
        """解析语雀 URL，兼容多种域名格式。"""
        import re
        # 兼容 hellobike.yuque.com 和 www.yuque.com
        pattern = re.compile(
            r"^https?://[^/]*yuque\.com/"
            r"(?P<group_login>[^/]+)/(?P<book_slug>[^/]+)/(?P<id>[^/?#]+)"
        )
        match = pattern.match(url)
        if not match:
            raise InvalidUrlError(f"Cannot parse Yuque URL: {url}")
        return {
            "group_login": match.group("group_login"),
            "book_slug": match.group("book_slug"),
            "id": match.group("id"),
        }

    def fetch(self, yuque_url: str) -> FetchResult:
        """通过语雀 HTTP API 拉取文档。"""
        import requests
        import logging
        import time
        from datetime import datetime

        logger = logging.getLogger(__name__)
        parts = self.parse_url(yuque_url)

        if not self._token:
            raise FetchError("yuque_token 未配置。请在设置页配置语雀 Token。")

        namespace = f"{parts['group_login']}/{parts['book_slug']}"
        doc_slug = parts["id"]
        api_url = f"{self._base_url}/api/v2/repos/{namespace}/docs/{doc_slug}"

        headers = {
            "X-Auth-Token": self._token,
            "Content-Type": "application/json",
        }

        logger.info("语雀 API 拉取: %s", api_url, extra={"task_id": "-"})

        # 带重试
        max_retries = 3
        last_error = None

        for attempt in range(max_retries):
            try:
                resp = requests.get(api_url, headers=headers, timeout=self._timeout_sec)

                if resp.status_code == 401:
                    raise FetchError("语雀 Token 无效或已过期，请重新配置")
                if resp.status_code == 404:
                    raise FetchError(f"文档不存在或无权限访问: {yuque_url}")
                if resp.status_code != 200:
                    raise FetchError(f"语雀 API 返回 HTTP {resp.status_code}: {resp.text[:200]}")

                data = resp.json().get("data", {})
                title = data.get("title", "")
                body_html = data.get("body_html", "")
                body_raw = data.get("body", "")
                updated_at = data.get("content_updated_at") or data.get("updated_at", "")
                doc_format = data.get("format", "")

                if not title and not body_html and not body_raw:
                    raise FetchError(f"语雀 API 返回空文档: {api_url}")

                # 判断文档类型
                if doc_format == "markdown":
                    doc_type = "markdown"
                    body = body_raw or body_html
                else:
                    doc_type = "doc"
                    body = body_html

                return FetchResult(
                    doc_type=doc_type,
                    title=title,
                    body=body,
                    yuque_updated_at=updated_at,
                    resource_urls=[],
                    raw=data,
                )

            except requests.Timeout:
                last_error = FetchTimeoutError(f"语雀 API 超时（{self._timeout_sec}s）")
            except (FetchError, FetchTimeoutError):
                raise
            except requests.RequestException as e:
                last_error = FetchError(f"语雀 API 请求失败: {e}")

            if attempt < max_retries - 1:
                time.sleep(3)

        raise last_error or FetchError("语雀 API 拉取失败")


class MockMCPClient:
    """Mock MCP client (方案 B 保底) for testing without real MCP connectivity.

    Returns fixed sample data for all 4 document types.
    """

    # Mock MCP 客户端 - 用于测试的模拟实现
    # 职责：
    # - 无需真实 MCP 连接即可测试完整流水线
    # - 支持 4 种文档类型的固定样本数据
    # - 可自定义返回的文档内容、标题和资源 URL

    _DOC_TYPE = Literal["doc", "markdown", "lakesheet", "lakeboard"]

    # 各文档类型的默认样本正文
    _DEFAULT_BODIES: dict[str, str] = {
        "doc": "<h1>示例文档</h1><p>这是一个示例 HTML 文档内容。</p>",
        "markdown": "# 示例文档\n\n这是一个示例 Markdown 文档内容。\n",
        "lakesheet": '[["姓名","年龄","城市"],["张三","28","杭州"],["李四","32","北京"]]',
        "lakeboard": "",
    }

    # 各文档类型的默认标题
    _DEFAULT_TITLES: dict[str, str] = {
        "doc": "示例 HTML 文档",
        "markdown": "示例 Markdown 文档",
        "lakesheet": "示例表格文档",
        "lakeboard": "示例画板文档",
    }

    # 各文档类型的默认资源 URL 列表
    _DEFAULT_RESOURCE_URLS: dict[str, list[str]] = {
        "doc": [],
        "markdown": [],
        "lakesheet": [],
        "lakeboard": [
            "https://cdn.yuque.com/resource1.png",
            "https://cdn.yuque.com/resource2.png",
        ],
    }

    def __init__(
        self,
        doc_type: Literal["doc", "markdown", "lakesheet", "lakeboard"] = "doc",
        body: Optional[str] = None,
        title: Optional[str] = None,
        resource_urls: Optional[list[str]] = None,
    ) -> None:
        """初始化 Mock 客户端。

        参数:
            doc_type: 模拟的文档类型（默认 "doc"）
            body: 自定义正文内容（None 时使用默认样本）
            title: 自定义标题（None 时使用默认样本）
            resource_urls: 自定义资源 URL 列表（None 时使用默认样本）
        """
        self._doc_type = doc_type
        self._body = body if body is not None else self._DEFAULT_BODIES[doc_type]
        self._title = title if title is not None else self._DEFAULT_TITLES[doc_type]

        if resource_urls is not None:
            self._resource_urls = resource_urls
        else:
            self._resource_urls = self._DEFAULT_RESOURCE_URLS[doc_type]

    def fetch(self, yuque_url: str) -> FetchResult:
        """Return fixed sample data for testing.

        返回固定的测试样本数据。

        参数:
            yuque_url: 语雀文档 URL（Mock 实现中不实际使用）

        返回:
            FetchResult 实例

        异常:
            UnsupportedDocTypeError: 画板类型且 resource_urls 为空时抛出
        """
        # 画板类型必须有资源 URL，否则视为不支持
        if self._doc_type == "lakeboard" and not self._resource_urls:
            raise UnsupportedDocTypeError(
                "Lakeboard document requires non-empty resource_urls"
            )

        return FetchResult(
            doc_type=self._doc_type,
            title=self._title,
            body=self._body,
            yuque_updated_at="2024-01-15T10:30:00+08:00",
            resource_urls=list(self._resource_urls),
            raw={"mock": True, "doc_type": self._doc_type},
        )
