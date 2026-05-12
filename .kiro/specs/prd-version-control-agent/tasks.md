# Implementation Plan: PRD 版本控制 Agent

## Overview

基于需求文档与设计文档，按照从底层到上层的顺序实现 PRD 版本控制 Agent。技术栈为 Python + Streamlit + APScheduler + GitPython + markdownify + beautifulsoup4 + difflib + Jinja2 + diff2html + dashscope + pydantic-settings。

实现顺序：项目脚手架 → 数据层 → 核心业务组件 → LLM 与通知 → 编排与调度 → Diff 渲染 → Streamlit UI → 集成测试。

## Tasks

- [x] 1. 项目脚手架与基础设施
  - [x] 1.1 初始化项目目录结构与依赖
    - 创建顶层目录结构：`src/`、`src/providers/`、`src/channels/`、`templates/`、`static/diff2html/`、`data/`、`tests/unit/`、`tests/property/`、`tests/integration/`
    - 创建 `requirements.txt`，包含所有依赖（streamlit>=1.30, APScheduler>=3.10, GitPython>=3.1, markdownify>=0.11, beautifulsoup4>=4.12, Jinja2>=3.1, dashscope>=1.20, requests>=2.31, pydantic>=2.5, pydantic-settings>=2.1, python-dotenv>=1.0, pytest>=8.0, hypothesis>=6.100）
    - 创建 `.env.example` 配置模板，列出所有配置项及注释说明
    - 创建 `src/__init__.py`、`src/providers/__init__.py`、`src/channels/__init__.py`、`tests/conftest.py`
    - _Requirements: 10.1_

  - [x] 1.2 实现配置加载与校验（config.py）
    - 使用 `pydantic-settings` 的 `BaseSettings` 实现 `AppConfig` 类
    - 实现 `resolved_repos_dir` 属性（None→data_dir/repos、相对路径→相对 data_dir、绝对路径→直接使用）
    - 实现 `safe_dump()` 方法，对 `llm_api_key`、`smtp_password`、`dingtalk_webhook_url` 做掩码处理
    - 实现启动期校验：缺失必填项抛 `ConfigError`、`llm_provider` 未注册抛 `ConfigError`
    - _Requirements: 10.1, 10.2, 10.3, 10.4_

  - [x] 1.3 实现日志模块（src/logger.py）与异常体系（src/exceptions.py）
    - `src/logger.py`：实现 `configure_logging(log_dir, level)` 函数，配置 console + RotatingFileHandler 双输出，格式含 `task_id`、`channel` 字段（defaults 兜底）
    - `src/exceptions.py`：实现分层异常体系（PrdAgentError → ConfigError / StateStoreCorruptedError / McpError / ConvertError / RepoError / LlmError / NotifyError 及其子类）
    - _Requirements: 11.1, 11.2, 11.3, 11.4_

  - [x] 1.4 实现数据模型（src/models.py）
    - 定义 `TrackingTask` dataclass（id, yuque_url, document_title, doc_type, polling_interval_minutes, ai_summary_enabled, notification_enabled, notification_channels, created_at, last_fetched_at, last_committed_at, last_status）
    - 定义 `CommitRecord` dataclass（task_id, commit_hash, committed_at, yuque_updated_at, summary_text, summary_provider, summary_model, summary_generated_at, notification_results）
    - 定义 `FetchResult` frozen dataclass（doc_type, title, body, yuque_updated_at, resource_urls, raw）
    - 定义 `CommitOutcome` frozen dataclass（status, commit_hash, committed_at, short_hash）
    - 定义 `NotifyResult` frozen dataclass（ok, error, sent_at）
    - 定义 `TaskStatus` Literal 类型枚举
    - _Requirements: 1.1, 6.1, 6.2_

- [x] 2. 数据层：State_Store
  - [x] 2.1 实现 StateStore 接口与 JsonStateStore
    - `src/state_store.py`：定义 `StateStore` Protocol（list_tasks, get_task, exists_by_url, create_task, update_task, delete_task, list_commits, get_commit, append_commit, update_commit）
    - 实现 `JsonStateStore` 类：单文件 `data/state.json`，schema 含 version/tasks/commits
    - 实现原子写入：threading.Lock + 写临时文件 + fsync + os.replace
    - 实现启动校验：数据文件损坏或不可读时抛 `StateStoreCorruptedError`
    - 实现 URL 唯一性校验（`exists_by_url`）
    - _Requirements: 6.1, 6.2, 6.3, 6.4, 6.5, 1.4_

  - [ ]* 2.2 State_Store 属性测试
    - **Property 8: State_Store 原子写入与往返一致（Round-trip）**
    - **Property 10: URL 唯一性**
    - 使用 Hypothesis 生成随机 TrackingTask 和 CommitRecord，验证 create→get 往返一致性
    - 验证 URL 唯一性约束：相同 URL 二次创建必须被拒绝
    - **Validates: Requirements 6.1, 6.2, 6.4, 1.4**

- [ ] 3. Checkpoint - 确保基础设施与数据层测试通过
  - Ensure all tests pass, ask the user if questions arise.

- [x] 4. 核心业务组件：MCP_Client
  - [x] 4.1 实现 MCP_Client（src/mcp_client.py）
    - 实现 `YUQUE_URL_PATTERN` 正则，解析 `group_login`、`book_slug`、`id` 三段路径
    - 定义 `MCPClient` Protocol 与 `DefaultMCPClient` 类
    - 实现 `parse_url` 方法：解析失败抛 `InvalidUrlError`
    - 实现 `fetch` 方法：主工具调用 + fallback 逻辑 + 超时处理（30s）+ 错误映射
    - 实现 `MockMCPClient`（方案 B 保底）：返回固定样本数据，保证主链路可独立跑通
    - 支持四种文档类型识别：doc、markdown、lakesheet、lakeboard
    - 画板文档校验：resource_urls 为空时抛 `UnsupportedDocTypeError`
    - _Requirements: 2.1, 2.2, 2.3, 2.4, 2.5, 2.6, 2.7, 2.8, 2.9, 2.10, 2.11, 2.12_

- [x] 5. 核心业务组件：Markdown_Converter
  - [x] 5.1 实现 Markdown_Converter（src/markdown_converter.py）
    - 实现 `MarkdownConverter` 类，含 `convert` 分派方法
    - 实现 `_convert_html`：使用 markdownify + beautifulsoup4，配置 heading_style='ATX'、bullets='-'，白名单外标签保留纯文本并记录 WARNING
    - 实现 `_normalize_markdown`：统一换行符、去除尾随空白、保留语义结构
    - 实现 `_convert_sheet`：将表格数据转为 Markdown 表格语法（`|` 分隔列、`---` 分隔表头）
    - 实现 `_render_lakeboard`：使用 Jinja2 固化模板，resource_urls 按字典序排序保证确定性
    - 实现 `_finalize`：换行符统一 `\n`、去除每行尾随空白、末尾强制单个换行
    - 保留图片引用为 `![alt](url)` 形式
    - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, 3.7, 3.8_

  - [ ]* 5.2 Markdown_Converter 属性测试
    - **Property 1: Markdown 转换确定性（Determinism）**
    - 使用 Hypothesis 生成随机 FetchResult（覆盖四种文档类型），验证多次调用 `convert` 产出字节相同的输出
    - **Validates: Requirements 3.7, 3.1, 3.2, 3.3, 3.4**

- [x] 6. 核心业务组件：Repo_Manager
  - [x] 6.1 实现 Repo_Manager（src/repo_manager.py）
    - 实现 `RepoManager` 类，含 `ensure_repo`、`write_and_commit`、`diff_against_parent` 方法
    - `ensure_repo`：在 repos_dir/{task_id} 下 git init，设置本地 user.name/user.email
    - `write_and_commit`：字节比较 → 写入 content.md → git add → is_dirty 判定 → commit
    - `_build_message`：document_title 非空用标准格式，为空用 task-{task_id} 占位
    - `diff_against_parent`：返回 commit 与父 commit 的 content.md 前后文本（无父时旧文本为空字符串）
    - 固定 GIT_AUTHOR_NAME="PRD Agent"、GIT_AUTHOR_EMAIL="prd-agent@local"
    - _Requirements: 4.1, 4.2, 4.3, 4.4, 4.5, 4.6, 4.7_

  - [ ]* 6.2 Repo_Manager 属性测试
    - **Property 2: 无变更幂等（Idempotence）**
    - **Property 3: 有效变更必产生且仅产生一次 commit**
    - 使用 Hypothesis 生成随机 Markdown 文本，验证相同内容不产生新 commit、不同内容恰好产生一次 commit
    - **Validates: Requirements 4.5, 4.3, 4.4, 4.6**

- [ ] 7. Checkpoint - 确保核心组件测试通过
  - Ensure all tests pass, ask the user if questions arise.

- [x] 8. LLM 适配层
  - [x] 8.1 实现 LLMProvider 抽象与 QwenProvider
    - `src/providers/base.py`：定义 `LLMProvider` Protocol（name 属性 + summarize 方法）
    - `src/providers/__init__.py`：实现 `_REGISTRY` 注册表、`@register(name)` 装饰器、`build_provider(name, **kwargs)` 工厂函数
    - `src/providers/qwen.py`：实现 `QwenProvider`，使用 dashscope SDK 的同步 `Generation.call` 接口，处理超时与错误响应
    - _Requirements: 8.5, 8.6, 8.7_

  - [x] 8.2 实现 LLM_Summarizer（src/llm_summarizer.py）
    - 实现 `LLMSummarizer` 类，含 `summarize(diff_text)` 方法
    - 实现 diff 截断逻辑：超过 `max_diff_chars` 时截断并追加 `（基于截断内容生成）` 后缀
    - 实现失败降级：超时→`摘要生成失败：LLM 超时`、其他错误→`摘要生成失败：{错误信息}`
    - 定义中文系统提示词 `SYSTEM_PROMPT_ZH`
    - 返回 (summary_text, provider_name, model, generated_at_iso) 四元组
    - _Requirements: 8.4, 8.9, 8.10, 8.11, 8.12_

- [x] 9. 通知适配层
  - [x] 9.1 实现 Notifier + DingTalkChannel + EmailChannel
    - `src/channels/base.py`：定义 `NotificationChannel` Protocol（name 属性 + send 方法）
    - `src/channels/__init__.py`：实现渠道注册表与 `@register_channel(name)` 装饰器
    - `src/channels/dingtalk.py`：实现 `DingTalkChannel`，POST webhook，msgtype=text，判断 errcode=0
    - `src/channels/email.py`：实现 `EmailChannel`，SMTP_SSL/STARTTLS，MIMEText plain/utf-8
    - `src/notifier.py`：实现 `Notifier` 协调器，`send_all` 方法逐渠道发送，单渠道异常不冒泡
    - 实现纯文本消息模板：含 document_title、commit 时间戳、短哈希、Diff 深链、摘要或引导文案
    - _Requirements: 12.1, 12.2, 12.3, 12.4, 12.5, 12.6, 12.7, 12.8, 12.9, 12.10, 12.11_

- [x] 10. 编排层：Watcher
  - [x] 10.1 实现 Watcher 编排器（src/watcher.py）
    - 实现 `Watcher` 类，注入 MCP_Client、MarkdownConverter、RepoManager、StateStore、LLMSummarizer、Notifier、clock
    - 实现 `run_once(task_id)` 方法，按阶段执行：load_task → fetch → convert → update_document_title → write_and_commit → summarize(条件) → notify(条件)
    - 实现失败状态映射：各阶段异常→对应 last_status，中止后续阶段
    - 实现 ai_summary_enabled=false 短路：跳过 LLM 调用，summary_text 置为固定字符串
    - 实现通知失败隔离：任一渠道失败不影响 last_status=commit_ok
    - 实现 CommitRecord 写入：无论摘要/通知成功与否，commit 记录完整写入 State_Store
    - _Requirements: 1.5, 2.12, 4.3, 4.4, 4.5, 8.4, 8.8, 12.3, 12.10_

  - [ ]* 10.2 Watcher 属性测试
    - **Property 5: 失败不污染（Failure Containment）**
    - **Property 6: 通知与摘要不影响主流程（Side-effect Isolation）**
    - **Property 7: AI 摘要开关严格门控**
    - **Property 4: document_title 跟随语雀**
    - **Property 9: 画板变更判定**
    - 使用 Mock 注入各组件，Hypothesis 生成随机场景，验证五条属性
    - **Validates: Requirements 1.5, 2.12, 4.5, 8.8, 8.10, 8.11, 12.10, 3.4, 3.5**

- [x] 11. 调度层：Scheduler
  - [x] 11.1 实现 Scheduler（src/scheduler.py）
    - 实现 `SchedulerService` 类，封装 APScheduler `BackgroundScheduler`
    - 配置 max_instances=1、coalesce=True、misfire_grace_time=30
    - 实现 `register_all`、`add_job`、`modify_job`、`remove_job`、`run_now` 方法
    - `run_now` 使用 date trigger + run_date=now 实现立即执行
    - 实现 `@st.cache_resource` 工厂函数 `get_scheduler_service()`，保证 Streamlit 生命周期内单例
    - 实现 `atexit.register(shutdown)` 优雅停止
    - _Requirements: 5.1, 5.2, 5.3, 5.4, 5.5, 5.6, 5.7_

- [ ] 12. Checkpoint - 确保编排与调度层测试通过
  - Ensure all tests pass, ask the user if questions arise.

- [x] 13. Diff 渲染
  - [x] 13.1 实现 Diff_Renderer（src/diff_renderer.py）+ Jinja2 模板 + diff2html 静态资源
    - 实现 `DiffRenderer` 类，注入 RepoManager、templates_dir、static_dir、mode(cdn/embedded)
    - 实现 `render_html` 方法：调用 repo.diff_against_parent → difflib.unified_diff → Jinja2 渲染
    - 实现 `build_filename` 方法：`{task_id}_{commit[:7]}_{YYYYMMDDHHmmss}.html`
    - 创建 `templates/diff_report.html.j2` 模板：支持 cdn/embedded 两种资源模式、diff2html 渲染
    - 下载 diff2html 压缩资源到 `static/diff2html/`（diff2html.min.css + diff2html-ui.min.js）
    - embedded 模式：CSS/JS 内嵌到 HTML，生成自包含离线可渲染文件
    - cdn 模式：通过 jsdelivr CDN 加载资源
    - _Requirements: 7.1, 7.2, 7.3, 7.4, 7.7, 7.8, 7.9_

- [x] 14. Streamlit UI：首页与添加任务
  - [x] 14.1 实现 app.py 入口与首页（任务列表 + 全局状态 + 添加表单）
    - 创建 `app.py`：Streamlit 入口，实现 `st.query_params` 路由分派（list/detail/diff/config）
    - 实现 `@st.cache_resource` 单例初始化：get_config、get_state_store、get_scheduler_service
    - 实现首页视图：顶部全局状态条（调度器运行状态、最近执行时间、任务总数）
    - 实现追踪任务列表表格：document_title（空时显示"（尚未拉取）"）、yuque_url、doc_type、频率、AI 摘要开关、通知开关、通知渠道、最近拉取/提交时间、状态
    - 实现每行操作按钮：立即执行、修改配置、删除、查看历史
    - 实现失败状态醒目展示（红色标签 + tooltip 错误信息）
    - 实现侧栏"添加追踪任务"表单：语雀链接、轮询频率、AI 摘要开关、通知开关、通知渠道多选（无任务名称输入项）
    - 实现表单校验：URL 格式校验 + 去重校验，失败返回描述性错误
    - _Requirements: 9.1, 9.2, 9.3, 9.4, 9.5, 9.8, 1.1, 1.2, 1.3, 1.4, 1.6, 1.7, 1.8_

- [x] 15. Streamlit UI：任务详情、历史与 Diff 查看
  - [x] 15.1 实现任务详情/历史页 + Diff 查看页 + 下载功能
    - 实现任务详情/历史页（?view=detail&task=ID）：页面标题使用 document_title，提交历史表格（时间戳倒序、短哈希、变更摘要、通知结果徽标、查看 Diff 按钮）
    - 实现 Diff 查看页（?task=ID&commit=HASH）：页面标题使用 document_title，st.components.v1.html 嵌入渲染，st.download_button 提供 HTML 报告下载
    - 实现"修改配置"弹窗/表单：修改频率、AI 摘要开关、通知开关、通知渠道
    - _Requirements: 9.5, 9.6, 9.7, 7.5, 7.6, 1.8_

  - [x] 15.2 实现系统信息页
    - 实现系统信息页（?view=config）：展示 config.safe_dump() 结果
    - 展示 llm_provider、llm_model、state_store_type、mcp_primary_tool、mcp_fallback_tool、default_ai_summary_enabled、default_notification_channels、diff2html_resource_mode、repos_dir（绝对路径明文）
    - 敏感字段以掩码展示
    - _Requirements: 10.5_

- [ ] 16. Checkpoint - 确保 UI 层功能可用
  - Ensure all tests pass, ask the user if questions arise.

- [x] 17. 集成测试与文档
  - [x] 17.1 端到端集成测试
    - `tests/integration/test_end_to_end.py`：使用 MockMCPClient + 真实 GitPython + 真实 JsonStateStore
    - 测试完整链路：添加任务 → Watcher.run_once 触发 → commit 产生 → 查询历史 → Diff 渲染
    - 测试 no_change 场景：相同内容二次执行不产生新 commit
    - 测试失败场景：MCP 超时/错误时状态正确记录
    - 测试 AI 摘要开关：enabled=true 时调用 LLM（Mock）、enabled=false 时跳过
    - 测试通知失败隔离：渠道失败不影响 commit 记录
    - _Requirements: 全部功能性需求的端到端验证_

  - [x] 17.2 编写 README.md
    - 项目简介与功能概述
    - 快速开始：环境要求、安装依赖、配置 .env、启动命令
    - 配置项说明表格
    - 架构简图
    - 开发指南：目录结构、测试运行方式
    - _Requirements: 部署与使用文档_

- [ ] 18. Final checkpoint - 确保所有测试通过
  - Ensure all tests pass, ask the user if questions arise.

## Notes

- Tasks marked with `*` are optional and can be skipped for faster MVP
- 每个任务引用了具体的需求条目，确保需求全覆盖
- Checkpoints 确保增量验证，避免问题累积
- 属性测试验证设计文档中定义的 10 条正确性属性
- MCP_Client 优先实现 MockMCPClient（方案 B），真实 MCP 接入作为后续切换点
- 所有 `@st.cache_resource` 单例在 app.py 中统一初始化
