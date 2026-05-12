# 设计文档

## 概述

PRD 版本控制 Agent（以下简称 PRD_Agent）是一个单机单用户的 Python 应用，基于 Streamlit + APScheduler + GitPython 构建。其核心职责是：按用户配置的频率，通过 MCP 工具拉取语雀 PRD 原始内容，转为确定性 Markdown，借助本地 Git 仓库追踪每一次有效变更，并按任务维度可选地生成 AI 摘要、推送外部通知。

本设计严格对齐需求文档中的 12 条功能性需求、5 条技术约束与术语表，聚焦以下关键取舍：

- **以 Watcher 为编排核心、以组件抽象作为适配边界**：MCP 工具、State_Store、LLM 提供方、通知渠道均以抽象接口形式接入，避免具体技术（如 Qwen、钉钉、SQLite）穿透业务层。Why：需求明确要求 `LLMProvider` 零侵入扩展（约束 5），同类思想扩展到 State_Store 与 Notifier 可降低后续迁移成本。
- **以 `task_id` 而非 `document_title` 做路径键**：本地 Git 仓库目录、报告文件名均使用稳定 task_id，`document_title` 仅作为展示字段。Why：需求 4.1 与 7.7 明确要求避免语雀改名导致本地重命名或文件名跨平台不安全。
- **Markdown 转换必须确定性**：同一输入字节相同输出，画板文档走固化模板。Why：需求 3.7 要求转换过程不得引入时间戳、随机 ID；确定性是"无效变更不产生 commit"的前提。
- **v1 先用 JSON State_Store，接口允许切到 SQLite**：JSON 易于调试、无需 Schema 迁移；SQLite 作为后续扩展点仅需换实现。Why：需求 10.1 的 `state_store_type` 配置项已为此留好切换开关。
- **Streamlit + APScheduler 共享单例靠 `@st.cache_resource`**：调度器、状态存储、MCP 客户端都以缓存资源形式暴露。Why：约束 4 的硬性要求，也是 Streamlit 每次交互脚本重跑模型下避免重复轮询的唯一正确姿势。

## 架构

### 高层架构

```mermaid
flowchart TB
    subgraph UI["UI 层 (Streamlit)"]
        Home["首页<br/>任务列表 + 全局状态"]
        AddForm["添加任务表单"]
        Detail["任务详情 / 历史"]
        DiffView["Diff 查看 + 下载"]
    end

    subgraph Sched["调度层 (APScheduler)"]
        Scheduler["BackgroundScheduler<br/>max_instances=1<br/>coalesce=True"]
    end

    subgraph Biz["业务编排层"]
        Watcher["Watcher<br/>run_once(task_id)"]
    end

    subgraph Adapt["外部适配层"]
        MCP["MCP_Client"]
        MD["Markdown_Converter"]
        Repo["Repo_Manager"]
        LLM["LLM_Summarizer<br/>+ LLMProvider"]
        Notif["Notifier<br/>+ Channels"]
        Diff["Diff_Renderer"]
    end

    subgraph Data["数据访问层"]
        State["State_Store<br/>(JSON / SQLite)"]
        Git[("Git 仓库<br/>data/repos/{task_id}")]
        Logs[("日志文件<br/>data/logs/")]
    end

    Home --> Scheduler
    AddForm --> Scheduler
    AddForm --> State
    Detail --> State
    Detail --> Diff
    DiffView --> Diff

    Scheduler -- trigger --> Watcher
    Watcher --> MCP
    Watcher --> MD
    Watcher --> Repo
    Watcher --> LLM
    Watcher --> Notif
    Watcher --> State

    Repo --> Git
    Diff --> Git
    MCP -. 外部 .-> Yuque[("语雀<br/>via MCP Server")]
    LLM -. 外部 .-> LLMAPI[("LLM Provider<br/>Qwen / ...")]
    Notif -. 外部 .-> DT[("钉钉 Webhook")]
    Notif -. 外部 .-> SMTP[("SMTP 服务器")]
```

### 关键数据流

**数据流 A：用户添加追踪任务**

```
UI 表单 → 校验(URL格式/去重) → State_Store 新建记录(document_title=空)
       → Scheduler.add_job(task_id, interval=freq)
```

**数据流 B：定时触发一次追踪**

```
Scheduler → Watcher.run_once(task_id)
  1. State_Store.get_task(task_id)
  2. MCP_Client.fetch(url) → FetchResult
  3. Markdown_Converter.convert(fetch_result) → markdown_text
  4. Repo_Manager.write_and_commit(task_id, markdown_text, meta) → CommitRecord | no_change
  5. State_Store.update_task(document_title, last_fetched_at, last_committed_at, last_status)
  6. if ai_summary_enabled and commit产生:
        LLM_Summarizer.summarize(diff) → summary_text
        State_Store.update_commit_record(summary_*)
  7. if notification_enabled and commit产生:
        for channel in notification_channels:
            Notifier.send(channel, message)
            State_Store.update_commit_record(notification_results[channel])
```

**数据流 C：查看 Diff 与下载报告**

```
UI(task_id, commit_hash) → Diff_Renderer.render(task_id, commit_hash)
  → GitPython.diff(parent..commit) → difflib.unified_diff
  → Jinja2.render(diff_report.html.j2, mode=cdn|embedded)
  → st.components.v1.html() 展示
  → st.download_button(html_text, filename=f"{task_id}_{short}_{ts}.html")
```

### 组件关系：Watcher 作为编排核心

```mermaid
flowchart LR
    W((Watcher))
    W --> MC[MCP_Client]
    W --> MD[Markdown_Converter]
    W --> RM[Repo_Manager]
    W --> LS[LLM_Summarizer]
    W --> NT[Notifier]
    W --> SS[State_Store]
    LS --> LP[LLMProvider]
    NT --> DC[DingTalkChannel]
    NT --> EC[EmailChannel]
```

Watcher 本身不与任何外部服务直接耦合，所有外部 IO 均通过适配层。这是本设计的核心可测试性保证。

## 项目目录结构

```
prd-version-control-agent/
├── app.py                          # Streamlit 入口：单文件 bootstrap + 页面路由
├── config.py                       # 配置加载与校验
├── .env.example                    # 配置项模板
├── requirements.txt                # Python 依赖清单
├── README.md
│
├── src/
│   ├── __init__.py
│   ├── models.py                   # TrackingTask / CommitRecord / FetchResult 等 dataclass
│   ├── exceptions.py               # 分层自定义异常
│   ├── logger.py                   # logging 配置
│   ├── mcp_client.py               # MCP 调用封装 + URL 解析 + fallback
│   ├── markdown_converter.py       # 四类文档类型 → Markdown
│   ├── repo_manager.py             # GitPython 封装
│   ├── watcher.py                  # 编排器：run_once(task_id)
│   ├── scheduler.py                # APScheduler 封装 + st.cache_resource 工厂
│   ├── state_store.py              # State_Store 接口 + JSON/SQLite 两实现
│   ├── diff_renderer.py            # difflib + Jinja2 渲染
│   ├── llm_summarizer.py           # LLM_Summarizer 业务逻辑（截断、失败降级）
│   ├── notifier.py                 # Notifier 协调器 + 渠道抽象
│   ├── providers/
│   │   ├── __init__.py             # Provider 注册表（name -> class）
│   │   ├── base.py                 # LLMProvider 抽象基类
│   │   └── qwen.py                 # QwenProvider 实现
│   └── channels/
│       ├── __init__.py             # Channel 注册表
│       ├── base.py                 # NotificationChannel 抽象基类
│       ├── dingtalk.py             # DingTalkChannel
│       └── email.py                # EmailChannel
│
├── pages/                          # Streamlit 多页应用（可选；v1 用单页 + query_params 路由）
│   └── (预留)
│
├── templates/
│   └── diff_report.html.j2         # Diff 报告 Jinja2 模板
│
├── static/
│   └── diff2html/                  # embedded 模式所需的离线资源
│       ├── diff2html.min.css
│       └── diff2html-ui.min.js
│
├── data/                           # 运行时数据目录（.gitignore）
│   ├── repos/
│   │   └── {task_id}/              # 每个任务一个独立 Git 仓库
│   │       ├── .git/
│   │       └── content.md
│   ├── state.json                  # 或 state.db（按 state_store_type 切换）
│   └── logs/
│       └── prd_agent.log
│
└── tests/
    ├── conftest.py
    ├── unit/
    │   ├── test_mcp_client.py
    │   ├── test_markdown_converter.py
    │   ├── test_repo_manager.py
    │   ├── test_watcher.py
    │   ├── test_state_store.py
    │   ├── test_diff_renderer.py
    │   ├── test_llm_summarizer.py
    │   └── test_notifier.py
    ├── property/                   # 属性测试
    │   ├── test_converter_properties.py
    │   ├── test_watcher_properties.py
    │   └── test_state_store_properties.py
    └── integration/
        └── test_end_to_end.py
```

Why：`src/` 与 `providers/` `channels/` 分离是为了让两个扩展点（LLM 提供方、通知渠道）遵循完全一致的"抽象基类 + 注册表 + 具体实现"模式，降低读者认知负担；`data/` 与 `templates/` `static/` 明确区分运行时数据与静态资源，便于 `.gitignore`。

## 组件与接口

所有组件接口以 Python 类型注解伪代码给出。具体字段定义见"数据模型"章节。

### MCP_Client

**职责**：封装 MCP 工具调用，负责 URL 解析、主工具调用、fallback 调用与返回值统一抽象。是外部语雀服务对业务层唯一的边界。

**依赖**：`mcp`（Python SDK）或通过子进程/HTTP 适配的 MCP 运行时；`re`（URL 解析）；`config`（工具名、超时、fallback 开关）。

**接口**：

```python
# src/mcp_client.py

YUQUE_URL_PATTERN = re.compile(
    r"^https?://hellobike\.yuque\.com/"
    r"(?P<group_login>[^/]+)/(?P<book_slug>[^/]+)/(?P<id>[^/?#]+)"
)

class YuqueUrlParts(TypedDict):
    group_login: str
    book_slug: str
    id: str

@dataclass(frozen=True)
class FetchResult:
    doc_type: Literal["doc", "markdown", "lakesheet", "lakeboard"]
    title: str
    body: str                         # 正文(富文本/markdown/表格结构的统一字符串形式)
    yuque_updated_at: str             # ISO8601
    resource_urls: list[str]          # 仅 lakeboard 使用；其它类型为空
    raw: dict                         # 原始响应(用于日志/调试)

class MCPClient(Protocol):
    def fetch(self, yuque_url: str) -> FetchResult: ...

class DefaultMCPClient:
    def __init__(self, primary_tool: str, fallback_tool: str | None,
                 timeout_sec: int, mcp_session: McpSession) -> None: ...

    def parse_url(self, url: str) -> YuqueUrlParts:
        """抛 InvalidUrlError 若解析失败"""

    def fetch(self, yuque_url: str) -> FetchResult:
        """
        流程:
          1. parse_url(yuque_url) -> parts
          2. 尝试 primary_tool(parts) -> 抛 FetchTimeoutError / FetchError
          3. 若 primary 失败且 fallback 配置存在, 用 fallback_tool 重试一次
          4. 规范化为 FetchResult; 若 doc_type 不在白名单 -> UnsupportedDocTypeError
          5. 若 doc_type=='lakeboard' 且 resource_urls 为空 -> UnsupportedDocTypeError
        """
```

**MCP Python 客户端接入方案**（关键设计决策）：

Kiro IDE 中集成的 MCP 工具是通过 Agent 框架调用的，运行时 Python 进程需要独立接入 MCP。设计上给出两种方案，按优先级落地：

- **方案 A（首选）**：使用官方 `mcp` Python SDK（`pip install mcp`），以 stdio 或 SSE 方式连接到与 Kiro 共享的 MCP Server 配置（同一套 `hbdoc` / `Dragon` server 进程或配置文件）。通过 `mcp.ClientSession` 的 `call_tool(name, arguments)` 方法调用 `yuque_get_doc`。MCP 连接也通过 `@st.cache_resource` 建立单例，避免每次交互重连。
- **方案 B（保底）**：若短期内 Python SDK 与现有 MCP Server 对接存在障碍，先在 `DefaultMCPClient` 内以 `MockMCPClient` 替身返回固定样本，保证主链路（Watcher → Markdown → Git → UI）可独立跑通；真实 MCP 接入作为一次性切换点，仅替换 `MCPClient` 接口实现。

配置项（加入 `config.py`）：

- `mcp_transport`：`stdio` | `sse`
- `mcp_server_command`：stdio 模式下的启动命令（如 `["npx", "hbdoc-mcp-server"]`）
- `mcp_sse_url`：sse 模式下的 URL

Why：语雀 URL 的三段式（`group_login / book_slug / id`）已是稳定契约（需求 2.2），正则足够；把 MCP 接入策略抽到接口后是为了应对 Kiro/CLI 运行时差异。

**错误分类**：见"错误处理"章节。

### Markdown_Converter

**职责**：将 MCP 返回的四种文档类型统一转换为**确定性**的 Markdown 文本，供 Repo_Manager 写入 `content.md`。

**依赖**：`markdownify`、`beautifulsoup4`、`Jinja2`（仅用于画板固化模板）。

**接口**：

```python
# src/markdown_converter.py

class MarkdownConverter:
    def __init__(self, lakeboard_template: str) -> None: ...

    def convert(self, fetch: FetchResult) -> str:
        """
        按 fetch.doc_type 分派:
          - 'doc'       -> _convert_html(fetch.body)
          - 'markdown'  -> _normalize_markdown(fetch.body)
          - 'lakesheet' -> _convert_sheet(fetch.body)
          - 'lakeboard' -> _render_lakeboard(fetch)
        最终统一经 _finalize() 处理:
          - 换行符统一为 '\n'
          - 去除每行尾随空白
          - 末尾强制单个换行
        """

    def _convert_html(self, html: str) -> str:
        """markdownify 配置:
           heading_style='ATX', bullets='-',
           convert=['h1'..'h6','p','ul','ol','li','table','thead','tbody',
                    'tr','th','td','code','pre','strong','em','a','img','br'],
           strip=None  # 未识别标签保留纯文本, 通过 bs4 预处理
        """

    def _normalize_markdown(self, md: str) -> str: ...
    def _convert_sheet(self, sheet_payload: str) -> str: ...
    def _render_lakeboard(self, fetch: FetchResult) -> str:
        """使用 Jinja2 渲染固化模板 (需求 3.4):
           > [画板] {title}
           > 最近更新时间：{yuque_updated_at}
           > 原始资源：
           > - {url-1}
           > - {url-2}
        资源 URL 按字典序排序以保证确定性
        """
```

**关键实现决策**：

- **确定性**：不生成任何基于时钟 / UUID 的内容。`_finalize` 统一 `\n`、剥尾空格、末尾单个换行；`_render_lakeboard` 对 `resource_urls` 做稳定排序。Why：需求 3.7 + 正确性属性 P1 的硬要求。
- **未识别 HTML 标签处理**：在进入 `markdownify` 前先用 `bs4` 遍历，将白名单外标签替换为其 `.get_text()`，并记录 WARNING。Why：满足需求 3.8 并避免 markdownify 对未知标签的不可预测行为。
- **lakesheet 转换**：若 MCP 返回结构化行列（`list[list[str]]`）优先处理；若返回 HTML `<table>`，复用 HTML 分支但强制要求表格宽度/对齐。

### Repo_Manager

**职责**：管理每个追踪任务对应的本地 Git 仓库；写入 `content.md`、判定变更、提交、记录 commit 元数据。

**依赖**：`GitPython`、`os` / `pathlib`。

**接口**：

```python
# src/repo_manager.py

@dataclass(frozen=True)
class CommitOutcome:
    status: Literal["commit_ok", "no_change"]
    commit_hash: str | None           # commit_ok 时非空
    committed_at: str | None          # ISO8601
    short_hash: str | None

class RepoManager:
    GIT_AUTHOR_NAME = "PRD Agent"
    GIT_AUTHOR_EMAIL = "prd-agent@local"

    def __init__(self, repos_dir: Path) -> None: ...

    def ensure_repo(self, task_id: str) -> Repo:
        """若 {repos_dir}/{task_id} 不存在:
           - 创建目录
           - git init
           - 设置本地 user.name/user.email
           返回 git.Repo 对象"""

    def write_and_commit(
        self,
        task_id: str,
        markdown_text: str,
        document_title: str | None,
        yuque_updated_at: str,
        fetched_at: str,
    ) -> CommitOutcome:
        """流程:
           1. repo = ensure_repo(task_id)
           2. 读旧 content.md (若存在)
           3. if 新旧字节相同: return no_change  (不写文件, 避免无效 mtime 改动)
           4. 写入 content.md (UTF-8, 无 BOM, '\n')
           5. repo.index.add(['content.md'])
           6. if not repo.is_dirty(index=True, working_tree=False):
                 return no_change
           7. msg = _build_message(document_title, task_id, yuque_updated_at, fetched_at)
           8. commit = repo.index.commit(msg, author=..., committer=...)
           9. return CommitOutcome(commit_ok, commit.hexsha, commit.committed_datetime.iso, commit.hexsha[:7])
        """

    def _build_message(self, title: str | None, task_id: str,
                       yuque_updated_at: str, fetched_at: str) -> str:
        """
        title 非空 -> f"Update: {title} @ {yuque_updated_at} (fetched_at={fetched_at})"
        title 为空 -> f"Update: task-{task_id} @ {yuque_updated_at} (fetched_at={fetched_at})"
        """

    def diff_against_parent(self, task_id: str, commit_hash: str) -> str:
        """返回 content.md 的前后两个版本文本, 供 Diff_Renderer 使用;
           若 commit 无父 commit, 旧文本视为 ''"""
```

**关键实现决策**：

- **`no_change` 双重判定**：先做字节比较（避免无谓 IO），再用 `repo.is_dirty(index=True)` 兜底。Why：需求 4.5 + 正确性属性 P2 的幂等性保证。
- **首次 commit 场景**：`Repo.index.commit` 在无 HEAD 时自动创建根提交，无需特殊处理。
- **保留仓库**：删除任务时不触碰文件系统（需求 4.7）。Why：审计留痕。
- **作者固定**：Why：commit 元信息稳定，便于属性测试；不暴露系统用户身份。

### Watcher

**职责**：编排一次追踪任务的完整执行。是唯一一个写 `State_Store` 的组件（除用户交互外），通过明确的状态机保证"失败不污染"。

**依赖**：MCP_Client、Markdown_Converter、Repo_Manager、State_Store、LLM_Summarizer、Notifier。

**接口**：

```python
# src/watcher.py

TaskStatus = Literal[
    "idle",
    "fetching",
    "committing",
    "summarizing",
    "notifying",
    "commit_ok",
    "no_change",
    "fetch_timeout",
    "fetch_error",
    "invalid_url",
    "unsupported_doc_type",
    "commit_error",
]

class Watcher:
    def __init__(
        self,
        mcp: MCPClient,
        converter: MarkdownConverter,
        repo: RepoManager,
        state: StateStore,
        summarizer: LLMSummarizer,
        notifier: Notifier,
        clock: Callable[[], datetime] = datetime.utcnow,
    ) -> None: ...

    def run_once(self, task_id: str) -> TaskStatus:
        """
        阶段映射 (失败即返回, State_Store 记录 last_status):
          1. load task -> 若不存在, raise TaskNotFound (调度器捕获)
          2. fetch:       InvalidUrlError -> 'invalid_url'
                          FetchTimeoutError -> 'fetch_timeout'
                          FetchError -> 'fetch_error'
                          UnsupportedDocTypeError -> 'unsupported_doc_type'
          3. convert (异常视为 fetch_error 同类 / 另建 'convert_error' 可选)
          4. 更新 task.document_title = fetch.title (需求 1.5, 2.12)
          5. commit_outcome = repo.write_and_commit(...)
             - no_change  -> last_status='no_change', 结束
             - commit_ok  -> 继续
          6. 记录 CommitRecord(summary=None, summary_provider=None, ...)
          7. if task.ai_summary_enabled:
                summary = summarizer.summarize(diff, provider, model) [try/except]
                更新 CommitRecord.summary_*
             else:
                CommitRecord.summary = '用户未启用 AI 摘要'
          8. if task.notification_enabled and channels:
                for ch in channels:
                   result = notifier.send(ch, build_message(task, commit, summary))
                   CommitRecord.notification_results[ch] = result
                # 任何 channel 失败都不抛, 不影响 last_status='commit_ok'
          9. last_status = 'commit_ok'
        """
```

**关键实现决策**：

- **摘要与通知失败均为独立失败域**，绝不回滚 commit，也不改写 `last_status`（仍为 `commit_ok`），仅记录到 `CommitRecord.notification_results`。Why：需求 12.10 + 属性 P6。
- **时钟注入**：`clock` 参数用于测试中复现 `fetched_at` 时间戳。
- **`ai_summary_enabled=false` 短路**：`LLMProvider.summarize` 根本不会被调用。Why：属性 P7，以及需求 8.8 的固定字符串要求。
- **`document_title` 更新时机**：MCP 拉取成功后、Repo_Manager 写入前。这样首次拉取成功的 commit 一定已经带上正确 title，需求 4.4 的空 title 回退路径只会在"MCP 成功一次后，某次又失败但已有历史记录"这种很罕见的场景触发。

### Scheduler

**职责**：APScheduler 单例封装；对外暴露任务增删改查与"立即执行"；在 Streamlit 生命周期内唯一。

**依赖**：`APScheduler` (`BackgroundScheduler`)、`Watcher`（实际执行）、`@st.cache_resource`。

**接口**：

```python
# src/scheduler.py

class SchedulerService:
    def __init__(self, watcher: Watcher, max_instances: int = 1) -> None:
        self._sched = BackgroundScheduler(
            executors={"default": ThreadPoolExecutor(8)},
            job_defaults={
                "coalesce": True,       # 多次错过合并为一次
                "max_instances": 1,     # 禁止同一 job 并发 (skip_overlap)
                "misfire_grace_time": 30,
            },
        )
        self._sched.start()
        self._watcher = watcher

    def register_all(self, tasks: list[TrackingTask]) -> None: ...

    def add_job(self, task: TrackingTask) -> None:
        self._sched.add_job(
            func=self._run,
            args=[task.id],
            id=f"task-{task.id}",
            trigger="interval",
            minutes=task.polling_interval_minutes,
            replace_existing=True,
        )

    def modify_job(self, task: TrackingTask) -> None:
        """变更频率 = reschedule_job(new_trigger)"""

    def remove_job(self, task_id: str) -> None: ...

    def run_now(self, task_id: str) -> None:
        """立即执行: 以 date trigger 投递一个 run_date=now 的 job,
           不阻塞 UI 线程, 自然复用 max_instances=1 的 skip_overlap 语义"""
        self._sched.add_job(
            func=self._run,
            args=[task_id],
            id=f"task-{task_id}-manual-{uuid4()}",
            trigger="date",
            run_date=datetime.utcnow(),
        )

    def _run(self, task_id: str) -> None:
        try:
            self._watcher.run_once(task_id)
        except Exception as e:
            logger.exception("task %s failed: %s", task_id, e)

    def shutdown(self) -> None:
        self._sched.shutdown(wait=False)
```

**`@st.cache_resource` 单例模式**：

```python
# src/scheduler.py (工厂函数)
import streamlit as st

@st.cache_resource
def get_scheduler_service() -> SchedulerService:
    cfg = get_config()
    state = get_state_store()
    watcher = build_watcher(cfg, state)
    svc = SchedulerService(watcher)
    svc.register_all(state.list_tasks())
    atexit.register(svc.shutdown)
    return svc
```

**关键实现决策**：

- `max_instances=1` + `coalesce=True`：APScheduler 的标准 `skip_overlap` 组合。Why：需求 5.6。
- "立即执行"走 `date` trigger 而不是直接 spawn 线程：Why：复用 `max_instances=1` 跨 interval / date 的同 job 互斥语义（APScheduler 按 job id 去重）——但因为手动执行的 job id 带 uuid 后缀属于不同 job，实际并发防护依赖 `_run` 内部的任务级锁或 `max_instances=1` 对原 interval job 的限制。若需要"interval + 手动"严格串行，v1 选择**接受偶发并发**，原因是：最坏结果是一次多余的 MCP 拉取，Repo_Manager 的 `no_change` 判定会兜底，不会产生错误提交。Why：避免引入全局任务级锁增加复杂度。
- `misfire_grace_time=30`：应对机器休眠恢复后的错过触发。

### State_Store

**职责**：持久化追踪任务与提交记录；启动期加载；单条写入原子。

**依赖**：`json`（JSON 实现）、`sqlite3`（SQLite 实现）、`threading.Lock`、`tempfile` + `os.replace`。

**接口**：

```python
# src/state_store.py

class StateStore(Protocol):
    def list_tasks(self) -> list[TrackingTask]: ...
    def get_task(self, task_id: str) -> TrackingTask | None: ...
    def exists_by_url(self, yuque_url: str) -> bool: ...
    def create_task(self, task: TrackingTask) -> None: ...
    def update_task(self, task_id: str, **fields) -> None: ...
    def delete_task(self, task_id: str) -> None: ...
    def list_commits(self, task_id: str) -> list[CommitRecord]: ...
    def get_commit(self, task_id: str, commit_hash: str) -> CommitRecord | None: ...
    def append_commit(self, record: CommitRecord) -> None: ...
    def update_commit(self, task_id: str, commit_hash: str, **fields) -> None: ...

class JsonStateStore:
    """单文件 data/state.json, schema:
       {
         "version": 1,
         "tasks":   { task_id: {...} },
         "commits": { task_id: [ {...}, ... ] }
       }
       写入策略: 进程内 threading.Lock + 写入临时文件 fsync + os.replace
       Why: os.replace 在同文件系统下是原子的, 满足需求 6.4"""

class SqliteStateStore:
    """单文件 data/state.db; 通过 `state_store_type=sqlite` 启用"""
```

**SQLite Schema 草图**：

```sql
CREATE TABLE IF NOT EXISTS tasks (
    id                          TEXT PRIMARY KEY,
    yuque_url                   TEXT UNIQUE NOT NULL,
    document_title              TEXT,                           -- 允许 NULL
    doc_type                    TEXT,                           -- 首次拉取后写入
    polling_interval_minutes    INTEGER NOT NULL,
    ai_summary_enabled          INTEGER NOT NULL,               -- 0/1
    notification_enabled        INTEGER NOT NULL,
    notification_channels       TEXT NOT NULL,                  -- JSON 数组
    created_at                  TEXT NOT NULL,                  -- ISO8601
    last_fetched_at             TEXT,
    last_committed_at           TEXT,
    last_status                 TEXT
);

CREATE TABLE IF NOT EXISTS commits (
    task_id                     TEXT NOT NULL,
    commit_hash                 TEXT NOT NULL,
    committed_at                TEXT NOT NULL,
    yuque_updated_at            TEXT,
    summary_text                TEXT,
    summary_provider            TEXT,
    summary_model               TEXT,
    summary_generated_at        TEXT,
    notification_results        TEXT NOT NULL,                  -- JSON {channel: {ok, error?}}
    PRIMARY KEY (task_id, commit_hash),
    FOREIGN KEY (task_id) REFERENCES tasks(id)
);

CREATE INDEX IF NOT EXISTS idx_commits_task_time
    ON commits(task_id, committed_at DESC);
```

**关键实现决策**：

- **JSON 作为 v1 默认**：单文件易审查、无 schema 迁移负担。50-200 个任务规模性能足够。
- **原子写**：写临时文件 → `fsync` → `os.replace`；Why：需求 6.4。
- **启动校验**：启动时尝试读取并解析，失败则抛 `StateStoreCorruptedError` 阻止进入服务态；Why：需求 6.5。
- **URL 唯一性**：`exists_by_url` 由存储层保证，避免业务层竞态；Why：需求 1.4。

### Diff_Renderer

**职责**：基于 GitPython 取前后版本，生成 unified diff，通过 Jinja2 模板包装为 diff2html HTML 文件；支持 CDN / embedded 两种资源模式。

**依赖**：`difflib`、`Jinja2`、`GitPython`（通过 Repo_Manager）。

**接口**：

```python
# src/diff_renderer.py

class DiffRenderer:
    def __init__(self, repo: RepoManager, templates_dir: Path,
                 static_dir: Path, mode: Literal["cdn", "embedded"]) -> None:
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
        old_text, new_text = self._repo.diff_against_parent(task_id, commit_hash)
        unified = "".join(difflib.unified_diff(
            old_text.splitlines(keepends=True),
            new_text.splitlines(keepends=True),
            fromfile=f"a/content.md",
            tofile=f"b/content.md",
            n=3,
        ))
        template = self._env.get_template("diff_report.html.j2")
        return template.render(
            document_title=document_title,
            commit_hash=commit_hash,
            short_hash=commit_hash[:7],
            committed_at=committed_at,
            unified_diff=unified,
            resource_mode=self._mode,
            embedded_css=self._load("diff2html.min.css") if self._mode == "embedded" else None,
            embedded_js=self._load("diff2html-ui.min.js") if self._mode == "embedded" else None,
        )

    def build_filename(self, task_id: str, commit_hash: str, now: datetime) -> str:
        return f"{task_id}_{commit_hash[:7]}_{now.strftime('%Y%m%d%H%M%S')}.html"
```

**Jinja2 模板结构（`templates/diff_report.html.j2`）**：

```html
<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8">
  <title>Diff - {{ document_title }} - {{ short_hash }}</title>
  {% if resource_mode == "cdn" %}
    <link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/diff2html/bundles/css/diff2html.min.css">
  {% else %}
    <style>{{ embedded_css | safe }}</style>
  {% endif %}
</head>
<body>
  <header>
    <h1>{{ document_title }}</h1>
    <p>Commit: <code>{{ commit_hash }}</code> · {{ committed_at }}</p>
  </header>
  <div id="diff-container"></div>
  <textarea id="diff-source" hidden>{{ unified_diff }}</textarea>

  {% if resource_mode == "cdn" %}
    <script src="https://cdn.jsdelivr.net/npm/diff2html/bundles/js/diff2html-ui.min.js"></script>
  {% else %}
    <script>{{ embedded_js | safe }}</script>
  {% endif %}
  <script>
    const diffText = document.getElementById('diff-source').value;
    const ui = new Diff2HtmlUI(
      document.getElementById('diff-container'),
      diffText,
      { drawFileList: false, outputFormat: 'side-by-side', highlight: true }
    );
    ui.draw();
  </script>
</body>
</html>
```

**关键实现决策**：

- **下载即"返回 str"**：Streamlit `st.download_button(data=html_text, ...)` 直接吃字符串，无需落盘。Why：简化路径、避免跨请求的临时文件管理。
- **embedded 资源懒加载**：静态资源仅在 `mode==embedded` 时读取并注入，避免 CDN 模式携带多余字节。Why：需求 7.9 文件体积差异要求。
- **首次 commit**：`diff_against_parent` 在无父时返回 `("", new_text)`，difflib 自然生成全新增 diff。

### LLM_Summarizer + LLMProvider

**职责**：在 `ai_summary_enabled=true` 时，基于 `git diff` 通过抽象 `LLMProvider` 调用 LLM 生成中文摘要；处理截断、超时、错误降级。

**依赖**：`dashscope`（Qwen 原生 SDK，v1 内置）、`config`。每个 Provider 使用该平台的原生 SDK（约束 5.4）。

**接口**：

```python
# src/providers/base.py

class LLMProvider(Protocol):
    name: str

    def summarize(self, diff_text: str, model: str,
                  prompt_system: str, **kwargs) -> str:
        """返回摘要文本; 失败以 LlmError 家族异常抛出"""

# src/providers/__init__.py
_REGISTRY: dict[str, type[LLMProvider]] = {}

def register(name: str):
    def _wrap(cls):
        _REGISTRY[name] = cls
        return cls
    return _wrap

def build_provider(name: str, **init_kwargs) -> LLMProvider:
    if name not in _REGISTRY:
        raise ConfigError(f"unknown llm_provider={name}, available={list(_REGISTRY)}")
    return _REGISTRY[name](**init_kwargs)

# src/providers/qwen.py
@register("qwen")
class QwenProvider:
    name = "qwen"

    def __init__(self, api_key: str, base_url: str | None = None,
                 timeout_sec: int = 60) -> None:
        import dashscope
        dashscope.api_key = api_key
        if base_url:
            dashscope.base_http_api_url = base_url
        self._timeout_sec = timeout_sec

    def summarize(self, diff_text: str, model: str,
                  prompt_system: str, **kwargs) -> str:
        from dashscope import Generation
        resp = Generation.call(
            model=model,     # 如 "qwen-plus" / "qwen-turbo"
            messages=[
                {"role": "system", "content": prompt_system},
                {"role": "user",   "content": diff_text},
            ],
            result_format="message",
            timeout=self._timeout_sec,
            **kwargs,
        )
        if resp.status_code != 200:
            raise LlmError(f"Qwen API error: {resp.code} - {resp.message}")
        return resp.output.choices[0].message.content.strip()
```

**LLM SDK 选择**：每个 Provider 使用该平台的**原生 SDK**（约束 5.4）。v1 的 `QwenProvider` 使用 `dashscope` SDK 的同步 `Generation.call` 接口。Why：① 原生 SDK 在鉴权、错误码、重试策略、流式支持上行为更精确；② 各平台 SDK 差异由 `LLMProvider` 接口屏蔽，调用方无感知；③ 新增 Provider 时只需声明对应 SDK 依赖（如 `google-genai`、`anthropic`、`openai`、`ollama`），不影响已有实现。

**LLM_Summarizer 业务层**：

```python
# src/llm_summarizer.py

SYSTEM_PROMPT_ZH = """你是一位资深产品与研发协作助手。用户将提供一段 PRD 文档的 unified diff（Markdown 基础上的前后对比），请你产出一段简洁、结构化的中文变更摘要：
1. 按"新增 / 修改 / 删除"三类列出核心变更点，每条不超过两句话；
2. 若涉及需求条目编号或功能模块名，请显式引用；
3. 若 diff 为空或均为格式性改动，请明确说明；
4. 输出为纯文本，不要使用 Markdown 标题或代码块。"""

class LLMSummarizer:
    def __init__(self, provider: LLMProvider, model: str,
                 max_diff_chars: int, extra_params: dict | None = None) -> None: ...

    def summarize(self, diff_text: str) -> tuple[str, str, str, str]:
        """返回 (summary_text, provider_name, model, generated_at_iso)
           失败降级:
             FetchTimeoutError (超时) -> '摘要生成失败：LLM 超时'
             其他 -> f'摘要生成失败：{reason}'
           截断:
             if len(diff_text) > max_diff_chars:
                 diff_text = diff_text[:max_diff_chars]
                 suffix = '（基于截断内容生成）'
        """
```

**关键实现决策**：

- **截断在业务层、非 Provider 层**：Why：不同 Provider 的 token 计量方式不同，用字符上限（`llm_diff_truncate_chars`）是最通用的近似。
- **失败降级文本即需求字符串**：Why：需求 8.10 / 8.11 / 8.12 的固定文案要求，避免用户错误以为是模型输出。
- **提示词中文**：Why：PRD 主语为中文、摘要受众是中文团队成员。

### Notifier + NotificationChannel

**职责**：按任务配置向多个渠道推送通知；单渠道失败不影响其他渠道；完整记录每渠道的发送结果。

**依赖**：`requests`（钉钉）、`smtplib` + `email.mime.text.MIMEText`（邮件）。

**接口**：

```python
# src/channels/base.py

@dataclass(frozen=True)
class NotifyResult:
    ok: bool
    error: str | None = None
    sent_at: str | None = None        # ISO8601

class NotificationChannel(Protocol):
    name: str
    def send(self, subject: str, body: str) -> NotifyResult: ...

# src/channels/dingtalk.py
@register_channel("dingtalk")
class DingTalkChannel:
    name = "dingtalk"
    def __init__(self, webhook_url: str, timeout_sec: int = 10) -> None: ...
    def send(self, subject: str, body: str) -> NotifyResult:
        # POST {"msgtype":"text","text":{"content": f"{subject}\n{body}"}}
        # 成功判据: HTTP 200 且 JSON {"errcode":0}

# src/channels/email.py
@register_channel("email")
class EmailChannel:
    name = "email"
    def __init__(self, host: str, port: int, username: str,
                 password: str, sender: str, recipients: list[str]) -> None: ...
    def send(self, subject: str, body: str) -> NotifyResult:
        # MIMEText(body, 'plain', 'utf-8'); SMTP_SSL or SMTP+STARTTLS
        # 成功判据: smtp.send_message 无异常

# src/notifier.py

class Notifier:
    def __init__(self, channels: dict[str, NotificationChannel]) -> None: ...

    def send(self, channel_name: str, subject: str,
             body: str) -> NotifyResult: ...

    def send_all(self, channel_names: list[str],
                 subject: str, body: str) -> dict[str, NotifyResult]:
        results = {}
        for ch in channel_names:
            try:
                results[ch] = self.send(ch, subject, body)
            except Exception as e:
                results[ch] = NotifyResult(ok=False, error=str(e))
        return results
```

**消息模板（纯文本）**：

```
[PRD 变更] {document_title}
commit 时间：{commit_time_iso}
commit 短哈希：{short_hash}
查看 Diff：{diff_deeplink}

{summary_or_hint}
```

其中 `summary_or_hint`：

- `ai_summary_enabled=true` 且摘要成功：附加摘要正文；
- `ai_summary_enabled=false`：固定引导文案 `"该任务未启用 AI 摘要，请点击上方链接查看完整 Diff。"`。

**关键实现决策**：

- **钉钉固定 `text` 消息类型**：Why：需求 12.4 + 12.6 禁用 Markdown / ActionCard。
- **邮件固定 `text/plain; charset=utf-8`**：Why：需求 12.5 + 12.6 禁用 HTML 邮件。
- **单渠道异常不冒泡**：`send_all` 把异常捕获为 `NotifyResult(ok=False, error=...)`；Why：需求 12.10 + 属性 P6。
- **收件人来源**：v1 从全局配置读取（`smtp_recipients` 环境变量）；后续扩展点：`TrackingTask.email_recipients`。

### Config 与 Logger

```python
# config.py
from pydantic_settings import BaseSettings

class AppConfig(BaseSettings):
    data_dir: Path = Path("./data")
    repos_dir: Path | None = None     # None → data_dir/repos; 相对路径相对 data_dir; 绝对路径直接使用
    state_store_type: Literal["json", "sqlite"] = "json"

    @property
    def resolved_repos_dir(self) -> Path:
        if self.repos_dir is None:
            return self.data_dir / "repos"
        if self.repos_dir.is_absolute():
            return self.repos_dir
        return self.data_dir / self.repos_dir

    # MCP
    mcp_primary_tool: str = "hbdoc.yuque_get_doc"
    mcp_fallback_tool: str | None = "Dragon.get_yuque_doc"
    mcp_transport: Literal["stdio", "sse"] = "stdio"
    mcp_server_command: list[str] = []
    mcp_sse_url: str | None = None
    mcp_timeout_sec: int = 30

    # LLM
    llm_provider: str = "qwen"
    llm_model: str = "qwen-plus"
    llm_api_key: str
    llm_base_url: str | None = None
    llm_extra_params: dict = {}
    llm_diff_truncate_chars: int = 20000
    llm_timeout_sec: int = 60
    default_ai_summary_enabled: bool = True

    # Scheduler
    default_polling_interval_minutes: int = 30

    # Notification
    dingtalk_webhook_url: str | None = None
    smtp_host: str | None = None
    smtp_port: int = 465
    smtp_username: str | None = None
    smtp_password: str | None = None
    smtp_sender: str | None = None
    smtp_recipients: list[str] = []
    default_notification_channels: list[str] = []

    # Diff
    diff2html_resource_mode: Literal["cdn", "embedded"] = "cdn"

    # UI 深链
    ui_base_url: str = "http://localhost:8501"

    # 日志
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"

    # 敏感字段掩码
    def safe_dump(self) -> dict:
        d = self.model_dump()
        for k in ("llm_api_key", "smtp_password", "dingtalk_webhook_url"):
            if d.get(k):
                d[k] = "****"
        return d

    def __repr__(self) -> str:
        return f"AppConfig({self.safe_dump()})"
```

**加载顺序**：`.env` → 环境变量（覆盖 `.env`）→ 代码默认值。Why：`pydantic-settings` 内建逻辑，无需手写；保证部署时仅需配置环境变量。

**校验**：`AppConfig()` 实例化失败即抛异常，`app.py` 捕获后在 UI 显示描述性错误并阻止服务启动（需求 10.2）。

```python
# src/logger.py
def configure_logging(log_dir: Path, level: str) -> None:
    root = logging.getLogger()
    root.setLevel(level)
    fmt = logging.Formatter(
        "%(asctime)s [%(levelname)s] [%(name)s]"
        " task=%(task_id)s channel=%(channel)s %(message)s",
        defaults={"task_id": "-", "channel": "-"},
    )
    # console
    ch = logging.StreamHandler(sys.stdout); ch.setFormatter(fmt); root.addHandler(ch)
    # rotating file
    fh = RotatingFileHandler(log_dir / "prd_agent.log",
                             maxBytes=10*1024*1024, backupCount=5, encoding="utf-8")
    fh.setFormatter(fmt); root.addHandler(fh)
```

Why：`defaults={"task_id": "-", "channel": "-"}` 保证所有日志行字段对齐，即使调用方未传上下文也不会 KeyError（满足需求 11.2 的"任务 ID / 渠道若适用"要求）。

## UI 设计

### 页面划分与路由

v1 采用**单页 + `st.query_params` 路由**模式，而非 `pages/` 多页。Why：① Streamlit 多页之间无法共享 `st.cache_resource` 以外的 session 状态边界稳定；② 单页可保证 Scheduler/StateStore 单例在同一脚本上下文被持有；③ 深链（需求 12.7）天然依赖 `query_params`。

路由规则（`app.py`）：

```python
import streamlit as st
params = st.query_params

# 路由决策:
#   无参数 或 ?view=list   -> 首页 (任务列表 + 全局状态 + 侧栏表单)
#   ?view=detail&task=ID   -> 任务详情/历史页
#   ?task=ID&commit=HASH   -> Diff 查看页 (深链入口)
#   ?view=config           -> 系统信息页
```

页面组织：

1. **首页（list）**：
   - 顶部：全局状态条（调度器运行状态、最近一次全局执行时间、任务总数）。
   - 主区：追踪任务表格，列为 `document_title` / `yuque_url` / `doc_type` / `polling_interval_minutes` / `ai_summary_enabled` / `notification_enabled` / `notification_channels` / `last_fetched_at` / `last_committed_at` / `last_status`，`document_title` 为空时显示占位符 `（尚未拉取）`。
   - 每行操作按钮：`立即执行` / `修改配置` / `删除` / `查看历史`。
   - 失败状态（`fetch_*` / `unsupported_doc_type` / `commit_error`）以红色标签 + tooltip 错误信息展示。
   - 侧栏：`添加追踪任务`表单（语雀链接、轮询频率、AI 摘要开关、通知开关、通知渠道多选）。

2. **任务详情/历史（detail）**：
   - 页面标题使用当前 `document_title`；
   - 提交历史表格：时间戳倒序、`short_hash`、变更摘要、每渠道通知结果徽标；
   - 每行 `查看 Diff` 按钮 → 跳转深链 `?task=...&commit=...`。

3. **Diff 查看页**：
   - 页面标题使用当前 `document_title`；
   - 使用 `st.components.v1.html(rendered, height=900, scrolling=True)` 嵌入 diff 报告；
   - `st.download_button("下载 HTML 报告", data=rendered, file_name=built_filename, mime="text/html")`。

4. **系统信息页**：展示 `config.safe_dump()` 的结果。

### Scheduler / StateStore 单例写法

```python
# app.py
@st.cache_resource
def get_config() -> AppConfig:
    return AppConfig()  # pydantic-settings 自动读 .env + env

@st.cache_resource
def get_state_store() -> StateStore:
    cfg = get_config()
    return build_state_store(cfg)   # 按 cfg.state_store_type 分派

@st.cache_resource
def get_scheduler_service() -> SchedulerService:
    # 见前文
    ...
```

Why：`@st.cache_resource` 是进程级而非 session 级，符合"单机单用户"约束 1.1 与约束 4.1 的强制要求。

### Diff 深链格式（选定方案）

选定方案：`http://localhost:8501/?task={task_id}&commit={commit_hash}`。

- `task` 使用 UUID 字符串，`commit` 使用完整 40 位 hash（便于 Git 精确定位）；
- 由 `Notifier` 在消息体中生成（基于 `config.ui_base_url`）；
- Streamlit ≥ 1.30 的 `st.query_params` 读写均原生支持。

Why：承接需求 12.7 与"待澄清事项"中的链接问题；两个参数名都是无歧义的；不使用 `document_title` 是为了避免中文/空格/换行 URL 编码问题。

## 数据模型

```mermaid
erDiagram
    TrackingTask ||--o{ CommitRecord : "has many"

    TrackingTask {
        string id PK "UUID"
        string yuque_url "UNIQUE"
        string document_title "nullable, MCP 返回后填入"
        string doc_type "doc|markdown|lakesheet|lakeboard, nullable"
        int polling_interval_minutes "1..1440"
        bool ai_summary_enabled
        bool notification_enabled
        stringset notification_channels "dingtalk|email"
        iso8601 created_at
        iso8601 last_fetched_at "nullable"
        iso8601 last_committed_at "nullable"
        string last_status "见 TaskStatus 枚举"
    }

    CommitRecord {
        string task_id FK
        string commit_hash PK
        iso8601 committed_at
        iso8601 yuque_updated_at
        string summary_text "含 '用户未启用 AI 摘要' / '摘要生成失败：...'"
        string summary_provider "nullable"
        string summary_model "nullable"
        iso8601 summary_generated_at "nullable"
        json notification_results "{channel: {ok, error?}}"
    }
```

字段约束要点：

- `TrackingTask.id`：UUID4，字符串形式，既作主键也作本地 Git 仓库目录名。
- `TrackingTask.yuque_url`：DB 层 UNIQUE；业务层 `exists_by_url` 双重校验。
- `TrackingTask.polling_interval_minutes`：`1..1440` 闭区间（需求 5.5），超出即拒绝。
- `TrackingTask.notification_channels`：存储为 JSON 数组字符串；允许空集。
- `CommitRecord.notification_results`：形如 `{"dingtalk": {"ok": true, "sent_at": "..."}, "email": {"ok": false, "error": "smtp refused"}}`。
- `summary_text`：即使 `ai_summary_enabled=false` 也非空（固定字符串），简化 UI 渲染逻辑。

## 正确性属性

*正确性属性是一类应当在系统所有有效执行中均成立的特征或行为——本质上是对"系统该做什么"的形式化陈述。属性在人类可读规范与机器可验证保证之间搭建桥梁，使 PRD_Agent 的业务规则可以通过属性测试（Property-Based Testing）加以持续验证。*

本节基于下一小节"验收标准可测性预研"给出的分类结果，挑选其中归类为 **PROPERTY** 的验收标准，提炼为可测试的通用属性，以供后续 PBT 实施阶段直接使用。

### 属性 1：Markdown 转换确定性（Determinism）

*For any* 合法的 `FetchResult`（含四种受支持文档类型），多次调用 `Markdown_Converter.convert(fetch)` SHALL 产出字节完全相同的 Markdown 输出。

**Validates: Requirements 3.7, 3.1, 3.2, 3.3, 3.4**

### 属性 2：无变更幂等（Idempotence）

*For any* 追踪任务与合法 `FetchResult`，当 MCP 返回的内容经 `Markdown_Converter` 转换后与 `content.md` 现有内容字节相同时，`Watcher.run_once` SHALL 不产生新的 Git commit，且 `last_status` SHALL 为 `no_change`。

**Validates: Requirements 4.5, 3.7**

### 属性 3：有效变更必产生且仅产生一次 commit

*For any* 追踪任务与合法 `FetchResult`，当转换后的 Markdown 与当前 `content.md` 字节不同，且 MCP、Converter、Repo 各阶段均成功时，`Watcher.run_once` SHALL 产生且仅产生一个新的 Git commit，且其 commit message 的头部字段与当前 `document_title`、`yuque_updated_at`、`fetched_at` 满足需求 4.3/4.4 规定的格式。

**Validates: Requirements 4.3, 4.4, 4.6**

### 属性 4：document_title 跟随语雀

*For any* 追踪任务，当 MCP 拉取成功并返回 `title = T`，在 `Watcher.run_once` 结束后，该任务在 State_Store 中的 `document_title` SHALL 等于 `T`（覆盖任何此前的值）。

**Validates: Requirements 1.5, 2.12**

### 属性 5：失败不污染（Failure Containment）

*For any* 追踪任务，当 MCP 阶段或 Markdown_Converter 阶段以任一已定义异常失败时，该任务对应的 `content.md` 内容与 Git 仓库的 HEAD SHALL 与调用前完全一致。

**Validates: Requirements 2.2, 2.8, 2.9, 2.10, 3.8**

### 属性 6：通知与摘要不影响主流程（Side-effect Isolation）

*For any* 追踪任务与成功的 commit，当 LLM_Summarizer 或任一 NotificationChannel 抛出异常时，该 commit 对应的 `CommitRecord` SHALL 仍然被完整写入 State_Store，且该任务的 `last_status` SHALL 为 `commit_ok`；仅 `CommitRecord.summary_text` 或 `notification_results[channel]` 记录对应的失败信息。

**Validates: Requirements 8.10, 8.11, 12.10**

### 属性 7：AI 摘要开关严格门控

*For any* 追踪任务，当其 `ai_summary_enabled = false` 时，在 `Watcher.run_once` 的整个生命周期内，`LLMProvider.summarize` SHALL 不被调用，且新产生的 `CommitRecord.summary_text` SHALL 等于固定字符串 `用户未启用 AI 摘要`。

**Validates: Requirements 8.8, 8.13**

### 属性 8：State_Store 原子写入与往返一致（Round-trip）

*For any* 合法的 `TrackingTask` 或 `CommitRecord` 对象 `x`，在单进程内对 `x` 调用 `create_* / update_* / append_*` 后再 `get_* / list_*`，返回对象 `x'` SHALL 与 `x` 字段级相等；且在写入过程中（即使中途进程异常终止），磁盘上的 state 文件 SHALL 仍保持上一次成功写入的完整状态。

**Validates: Requirements 6.1, 6.2, 6.4**

### 属性 9：画板变更判定

*For any* 画板文档两次相邻拉取 `fetch_prev`、`fetch_curr`，若 `fetch_curr.title == fetch_prev.title` 且 `set(fetch_curr.resource_urls) == set(fetch_prev.resource_urls)`，则 `Watcher.run_once` SHALL 产生 `no_change`；否则 SHALL 产生一次 commit。

**Validates: Requirements 3.4, 3.5**

### 属性 10：URL 唯一性

*For any* 合法的语雀 URL `u`，当 `u` 已存在于 State_Store 时，再次调用 `create_task(url=u, ...)` SHALL 以业务异常被拒绝，且 State_Store 中以 `u` 为 key 的任务数 SHALL 恒等于 1。

**Validates: Requirements 1.4**

### 验收标准可测性预研

> 本节由 `prework` 工具在"Correctness Properties"章节正式落笔之前产出；完整结果已随本节交付。

摘要：需求 1 的 1.1/1.4/1.5/1.7、需求 2 的 2.2/2.5-2.12、需求 3 的 3.1-3.7、需求 4 的 4.3-4.6、需求 6 的 6.1/6.2/6.4、需求 8 的 8.4/8.8/8.10-8.12、需求 12 的 12.3/12.10 被识别为 **PROPERTY**；需求 9（UI 结构性要求）多为 **EXAMPLE**；需求 11（日志事件枚举）多为 **EXAMPLE**；需求 10.2/10.3（启动终止）为 **SMOKE**；需求 2.1 中的 MCP 调用契约本身为 **INTEGRATION**。完整分类驱动了前述十条属性的选择与合并。

## 错误处理

### 分层异常定义

```python
# src/exceptions.py

class PrdAgentError(Exception): ...

class ConfigError(PrdAgentError): ...
class StateStoreCorruptedError(PrdAgentError): ...

class McpError(PrdAgentError): ...
class InvalidUrlError(McpError): ...
class FetchTimeoutError(McpError): ...
class FetchError(McpError): ...
class UnsupportedDocTypeError(McpError): ...

class ConvertError(PrdAgentError): ...

class RepoError(PrdAgentError): ...
class CommitError(RepoError): ...

class LlmError(PrdAgentError): ...
class LlmTimeoutError(LlmError): ...

class NotifyError(PrdAgentError): ...
```

### 各阶段失败到 `last_status` 映射

| 阶段 | 异常 | `last_status` | 是否产生 CommitRecord | 继续后续阶段 |
| --- | --- | --- | --- | --- |
| 启动加载 | `StateStoreCorruptedError` | N/A | N/A | 进程终止 |
| 启动校验 | `ConfigError` | N/A | N/A | 进程终止 |
| URL 解析 | `InvalidUrlError` | `invalid_url` | 否 | 中止 |
| MCP 调用 | `FetchTimeoutError` | `fetch_timeout` | 否 | 中止 |
| MCP 调用 | `FetchError` | `fetch_error` | 否 | 中止 |
| MCP 类型 | `UnsupportedDocTypeError` | `unsupported_doc_type` | 否 | 中止 |
| 转换 | `ConvertError` | `fetch_error`（归并同级） | 否 | 中止 |
| 提交 | `CommitError` | `commit_error` | 否 | 中止 |
| 摘要 | `LlmTimeoutError` | `commit_ok` | 是，`summary_text='摘要生成失败：LLM 超时'` | 继续通知 |
| 摘要 | `LlmError` | `commit_ok` | 是，`summary_text='摘要生成失败：{reason}'` | 继续通知 |
| 通知 | `NotifyError`（任一渠道） | `commit_ok` | 是，`notification_results[ch]={ok:false,error:...}` | 继续剩余渠道 |

### 日志与 UI 展示

- 日志：每个异常路径均打 `ERROR` 级日志并包含 `task_id`；`UnsupportedDocTypeError` 同时记录实际返回的类型标识与字段缺失情况（需求 2.10）。
- UI：在任务行以红色标签 + hover tooltip 展示 `last_status` 与最近一次错误信息（从日志的尾部结构化字段中读取，或 State_Store 额外记录 `last_error_message` 字段——v1 采用后者以简化 UI 查询）。

## 测试策略

### 总体策略

**双层测试**：

- **单元测试（unittest / pytest）**：覆盖具体示例、边界条件、错误分支。
- **属性测试（Hypothesis）**：覆盖上文十条正确性属性，每条 ≥ 100 iterations，测试函数头注释遵循 `# Feature: prd-version-control-agent, Property N: {标题}` 格式。
- **集成测试**：以 `MockMCPClient` + 真实 GitPython + 真实 JSON State_Store 跑通"添加任务 → 触发 → commit → 查询历史"端到端链路。

Why 选 Hypothesis：Python 生态事实标准 PBT 库；支持 `@given` + `@settings(max_examples=100)` 精确控制迭代数；支持自定义生成器（如"随机 Markdown" / "随机语雀 URL"）。

### 单元测试重点

- `mcp_client`：URL 正则解析边界、fallback 切换、超时映射。
- `markdown_converter`：四种类型的若干代表样本、`_finalize` 的尾空白处理、未识别标签降级。
- `repo_manager`：首次 commit、连续相同内容、`document_title` 空回退消息、commit 作者固定值。
- `notifier`：单渠道失败不影响其他渠道、空渠道列表直接返回空字典。
- `llm_summarizer`：`ai_summary_enabled=false` 零调用、截断追加后缀。

### 属性测试重点

每条属性对应一个属性测试文件/函数。例：

```python
# tests/property/test_converter_properties.py
# Feature: prd-version-control-agent, Property 1: Markdown 转换确定性

from hypothesis import given, settings
from hypothesis import strategies as st

@given(fetch_result_strategy())
@settings(max_examples=100)
def test_convert_is_deterministic(fetch):
    a = converter.convert(fetch)
    b = converter.convert(fetch)
    assert a == b
```

### 不适合 PBT 的部分（按需求归类）

- **UI 布局与按钮存在性**（需求 9.1-9.8）：用 Streamlit 的 `AppTest`（v1.30+）做例化测试。
- **日志事件存在性**（需求 11.1）：用 `caplog` 做例化断言。
- **MCP 调用契约**（需求 2.1）：用 `MockMCPClient` 做集成测试（1-3 个样本即可）。
- **启动期配置缺失终止**（需求 10.2、10.3、6.5）：SMOKE 测试，单次执行。
- **下载文件名格式**（需求 7.7）：例化测试 + 正则断言。

## 技术风险与缓解

### 风险 1：Streamlit 脚本重跑导致 Scheduler 多实例

**影响**：重复轮询、重复通知。
**缓解**：约束 4 要求的 `@st.cache_resource` 必须覆盖 `SchedulerService`、`StateStore`、`MCPClient` 三者。`SchedulerService` 构造函数再加一道"全局进程内 lock"兜底：若检测到 `BackgroundScheduler.running == True` 则复用现有实例。

### 风险 2：MCP 调用方式不确定性

**影响**：Kiro IDE 内可调用的 MCP 工具在运行时 Python 进程内不一定能直接复用。
**缓解**：采用前文"MCP Python 客户端接入方案"。**方案 A（首选）**使用 `mcp` Python SDK，与现有 MCP Server 共用同一套 `stdio` 或 `sse` 配置，在 `config.mcp_transport` / `mcp_server_command` / `mcp_sse_url` 中指定；**方案 B（保底）**短期内通过 `MockMCPClient` 跑通主链路，真实 MCP 接入仅替换 `MCPClient` 接口的一个实现类即可。

### 风险 3：Qwen API Key 与计费

**影响**：未正确配置 `llm_api_key` 时应用无法生成摘要；长文档频繁调用产生费用。
**缓解**：① 启动期校验 `llm_api_key` 非空（需求 10.2）；② `llm_diff_truncate_chars` 给出默认 20000，保守降低单次调用成本；③ 任务级 `ai_summary_enabled=false` 直接短路（需求 8.8）。

### 风险 4：APScheduler 在 Streamlit 进程退出时的优雅停止

**影响**：进程被 Ctrl+C 时线程池未正常关闭，可能遗留临时文件或半写状态。
**缓解**：`SchedulerService.__init__` 内 `atexit.register(self.shutdown)`；`JsonStateStore` 使用 `os.replace` 原子写；`RepoManager.write_and_commit` 的顺序保证"先写文件、再 git add、最后 commit"三者失败时不会破坏 HEAD。

### 风险 5：diff2html 离线资源体积

**影响**：embedded 模式下 HTML 体积显著增大。
**缓解**：只在 `mode=embedded` 时读取并注入；`static/diff2html/` 选择压缩后的 `.min.css` / `.min.js`；下载按钮的 `file_name` 保持短哈希以便文件管理。

## 依赖清单预览（`requirements.txt` 草稿）

```
# UI
streamlit>=1.30

# 调度
APScheduler>=3.10

# Git
GitPython>=3.1

# MCP
mcp>=1.0                              # 若方案 A 落地

# HTML → Markdown
markdownify>=0.11
beautifulsoup4>=4.12

# Diff 渲染
Jinja2>=3.1
# difflib 为标准库, 无需声明

# LLM (Qwen 原生 SDK; 新增 Provider 时按需加对应 SDK)
dashscope>=1.20
# 未来扩展: google-genai, anthropic, openai, ollama 等

# 通知
requests>=2.31
# smtplib / email 为标准库

# 配置
pydantic>=2.5
pydantic-settings>=2.1
python-dotenv>=1.0

# 测试
pytest>=8.0
hypothesis>=6.100
pytest-asyncio>=0.23      # 若 MCP 客户端异步
```

## 向前兼容点

1. **State_Store**：`StateStore` 接口 + `JsonStateStore` / `SqliteStateStore` 两实现，通过 `state_store_type` 配置切换；接口方法仅操作领域对象，不泄漏底层存储语义。未来可无痛加 `PostgresStateStore`。
2. **LLMProvider**：`LLMProvider` 抽象 + `@register(name)` 装饰器 + `providers/__init__.py` 的注册表。新增 `GeminiProvider` / `OpenAIProvider` / `OllamaProvider` 仅需实现 `summarize` 并 `@register`，零侵入 LLM_Summarizer。
3. **NotificationChannel**：对称的 `NotificationChannel` 抽象 + `@register_channel(name)`。未来加飞书、企业微信、Slack 均为一次性小改动。
4. **MCP_Client**：`MCPClient` 接口允许在方案 A / 方案 B / 真实 Kiro agent 桥接 三种实现间零代码切换。
5. **UI 深链**：`ui_base_url` 可配置，未来部署到内网域名无需改代码。

## 未决事项

承接需求文档中的"待澄清事项"，在设计阶段给出选定方案：

- **本地 UI 深链格式**：选定为 `http://{config.ui_base_url}/?task={task_id}&commit={commit_hash}`，使用 Streamlit ≥ 1.30 的 `st.query_params` 原生读写。`ui_base_url` 默认 `http://localhost:8501`，可按部署环境覆盖。此方案与需求 12.7（"指向本地 UI 对应 Diff 页面的链接"）对齐，且与需求 9.7（Diff 查看页的渲染入口）复用同一路由参数，实现单一事实来源。
