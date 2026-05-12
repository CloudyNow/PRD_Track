# 需求文档

## 简介

PRD 版本控制 Agent 是一个基于 Python 的 AI Agent 应用，旨在解决产品经理在语雀（Yuque）修改 PRD 后，开发与测试人员无法及时感知具体改动的痛点。

系统通过预配置的 MCP（Model Context Protocol）工具定时拉取语雀文档内容，将富文本/HTML 转换为 Markdown，借助本地 Git 仓库记录每一次有效变更。在用户启用 AI 摘要能力时，调用 LLM 对 `git diff` 生成自然语言变更摘要；在关闭 AI 摘要时，用户仍可通过 Diff 报告自行分析。系统可按任务维度向钉钉机器人或邮件（SMTP）推送变更通知，并通过 Streamlit 构建的 Web 界面向用户展示追踪列表、历史版本、可视化 Diff 报告及 HTML 报告下载。

本文档定义该系统首个可交付版本（v1）的功能性与非功能性需求，范围覆盖项目脚手架、数据采集与 Git 同步、调度与状态管理、Web UI、AI 摘要、外部通知共六大能力域，同时在末尾列出 v1 的非功能性/技术约束与待澄清事项。

## 术语表

- **PRD_Agent**：本系统整体，即 PRD 版本控制 Agent 应用。
- **Watcher**：负责对单个 PRD 链接执行"拉取—转换—比对—提交—通知"流程的组件。
- **MCP_Client**：封装 MCP 工具调用的适配层，负责从语雀获取 PRD 原始内容；v1 默认使用 `hbdoc.yuque_get_doc` 作为主拉取工具，备选使用 `Dragon.get_yuque_doc`。
- **Markdown_Converter**：将语雀富文本/HTML/表格/画板等内容转换为 Markdown 的组件。
- **Repo_Manager**：基于 GitPython 管理本地 Git 仓库（每个 PRD 链接一个独立仓库）的组件。
- **Scheduler**：基于 APScheduler 的定时调度器，负责按配置频率触发 Watcher。
- **State_Store**：持久化追踪任务与状态的存储层（JSON 或 SQLite）。
- **Diff_Renderer**：基于 `git diff` 生成 HTML 可视化 Diff 报告并支持报告下载的组件（diff2html 风格）。
- **LLM_Summarizer**：在 AI 摘要开关开启时，调用外部 LLM 对 Diff 生成摘要的组件，通过 `LLMProvider` 抽象接口访问具体提供方。
- **LLMProvider**：LLM 多提供方统一抽象接口，封装不同提供方（Qwen、Gemini、OpenAI、Claude、Ollama 等）的鉴权、请求构造与响应解析差异；每个具体 Provider 实现类 SHALL 使用该平台的原生 SDK（如 Qwen 使用 `dashscope`、Gemini 使用 `google-genai`、Claude 使用 `anthropic`、OpenAI 使用 `openai`、Ollama 使用 `ollama`），而非统一通过某一家的兼容端点访问；v1 内置基于 `dashscope` SDK 的 Qwen 实现。
- **Notifier / 通知通道**：向外部通道（钉钉机器人 webhook、邮件 SMTP）推送变更通知的组件。
- **UI**：基于 Streamlit 构建的 Web 界面。
- **追踪任务**：用户通过 UI 注册的一条 PRD 监控条目，包含语雀链接、轮询频率、AI 摘要开关、通知开关与通知渠道等元数据。
- **有效变更**：本次拉取生成的 Markdown 内容与上一次提交的 Markdown 内容在字节层面不相等。
- **变更摘要**：由 LLM_Summarizer 基于 `git diff` 生成的自然语言描述文本（仅在 AI 摘要开关开启时产生）。
- **ai_summary_enabled**：追踪任务级别的布尔字段，控制是否对该任务调用 LLM 生成变更摘要。
- **notification_enabled**：追踪任务级别的布尔字段，控制是否对该任务发送外部通知。
- **notification_channels**：追踪任务级别的字符串集合字段，取值为 `dingtalk`、`email` 等，标识启用的通知渠道。
- **document_title**：由 `hbdoc.yuque_get_doc` 返回的语雀文档标题，作为该追踪任务在 PRD_Agent 内部（UI、通知、commit message、Diff 报告等）的唯一展示名称；首次 MCP 拉取成功后写入 State_Store，并在每次后续拉取成功后用最新值覆盖，以跟随语雀侧的改名。
- **repos_dir**：PRD 追踪任务的本地 Git 仓库根目录；所有任务的 `{task_id}` 子目录均挂在该目录下；默认值为 `{data_dir}/repos`；配置为相对路径时相对 `data_dir` 解析，配置为绝对路径时直接使用。
- **unsupported_doc_type**：任务执行状态之一，表示 MCP 返回的语雀文档类型当前版本不受支持，或虽类型受支持但缺失必要字段（如画板缺失可用资源 URL）。

## 需求

### 需求 1：PRD 追踪任务管理

**User Story:** 作为产品经理或开发者，我想通过 UI 添加、查看和删除 PRD 追踪任务，以便集中管理需要监控的语雀文档。

#### Acceptance Criteria

1. WHEN 用户在 UI 中提交一个语雀 PRD 链接、轮询频率、AI 摘要开关取值与通知配置（开关与渠道集合），THE PRD_Agent SHALL 在 State_Store 中创建一条包含唯一任务 ID、链接、轮询频率、`ai_summary_enabled`、`notification_enabled`、`notification_channels`、`document_title`、创建时间与状态字段的追踪任务记录。
2. WHEN 用户提交追踪任务，THE PRD_Agent SHALL 将新建记录的 `document_title` 字段置空，直到首次 MCP 拉取成功后由 MCP 返回值填充，SHALL 不向用户索取任务名称输入。
3. IF 用户提交的链接格式不符合语雀文档 URL 规范，THEN THE PRD_Agent SHALL 拒绝创建追踪任务并在 UI 返回描述性错误信息。
4. IF 用户提交的链接已存在于 State_Store 的追踪任务列表中，THEN THE PRD_Agent SHALL 拒绝重复创建并在 UI 返回描述性错误信息。
5. WHEN 某次 MCP 拉取成功，THE PRD_Agent SHALL 将 MCP 返回的文档标题写入该追踪任务的 `document_title` 字段，并覆盖该字段上一次的值。
6. WHEN 用户在 UI 请求查看追踪列表，THE PRD_Agent SHALL 返回全部追踪任务，包含任务 ID、`document_title`、语雀链接、文档类型、轮询频率、`ai_summary_enabled`、`notification_enabled`、`notification_channels`、最近一次拉取时间、最近一次提交时间与当前状态，其中 `document_title` 作为任务识别的主要显示字段、语雀链接作为次要信息字段。
7. WHEN 用户在 UI 请求删除指定追踪任务，THE PRD_Agent SHALL 从 State_Store 中移除对应记录并停止该任务的后续调度。
8. WHEN 用户在 UI 修改指定追踪任务的轮询频率、`ai_summary_enabled`、`notification_enabled` 或 `notification_channels`，THE PRD_Agent SHALL 更新 State_Store 中的对应字段并在下一个调度周期生效。

### 需求 2：PRD 内容拉取（MCP 集成）

**User Story:** 作为系统，我需要通过已配置的 MCP 工具从语雀拉取 PRD 原始内容，以便进行后续的版本比对。

#### Acceptance Criteria

1. WHEN Scheduler 触发指定追踪任务，THE MCP_Client SHALL 默认调用 `hbdoc.yuque_get_doc` 拉取该 PRD 的原始内容、文档类型标识与元数据（至少包含文档标题与最近更新时间）。
2. THE MCP_Client SHALL 从任务的语雀 URL 中解析 `group_login`、`book_slug`、`id` 三段路径作为 `hbdoc.yuque_get_doc` 的入参；IF URL 无法解析出上述三段，THEN THE MCP_Client SHALL 拒绝本次拉取并将任务执行状态标记为 `invalid_url`。
3. WHERE 配置项 `mcp_fallback_tool` 取值为 `Dragon.get_yuque_doc`，IF `hbdoc.yuque_get_doc` 调用失败，THEN THE MCP_Client SHALL 以相同 URL 调用 `Dragon.get_yuque_doc` 作为一次性导出式备选，并 SHALL 仅取其返回的文档正文与标题用于后续流程，SHALL 不将其生成的本地文件作为最终数据源持久化。
4. THE MCP_Client SHALL 支持拉取以下语雀文档类型：普通文档（富文本 HTML）、Markdown 文档、表格文档（lakesheet）、画板文档（lakeboard）。
5. WHEN MCP 返回的文档类型为普通文档或 Markdown 文档，THE MCP_Client SHALL 将 `hbdoc.yuque_get_doc` 返回的 YAML 格式正文文本以字符串形式传递给 Markdown_Converter。
6. WHEN MCP 返回的文档类型为表格文档（lakesheet），THE MCP_Client SHALL 将结构化行列数据或其 HTML 表现传递给 Markdown_Converter，并附带文档类型标识。
7. WHEN MCP 返回的文档类型为画板文档（lakeboard），THE MCP_Client SHALL 从响应中提取文档标题、全部可用的原始资源 URL（画板链接或画板内嵌图片 URL）与最近更新时间，并与文档类型标识一并传递给 Markdown_Converter。
8. IF MCP 调用在 30 秒内未返回成功响应，THEN THE MCP_Client SHALL 中止本次拉取并将本次任务执行状态标记为 `fetch_timeout`。
9. IF MCP 调用返回错误响应，THEN THE MCP_Client SHALL 中止本次拉取并将本次任务执行状态标记为 `fetch_error`，同时在日志中记录错误码与错误信息。
10. IF MCP 返回的文档类型不在受支持列表中，OR 画板文档响应中不包含任何可用的资源 URL，THEN THE MCP_Client SHALL 将本次任务执行状态标记为 `unsupported_doc_type`，在日志中记录实际返回的类型标识与字段缺失情况，并在 UI 的任务行以描述性提示向用户说明"当前版本尚未支持该类型或该画板缺失可用资源"。
11. WHEN MCP 调用成功返回受支持类型的内容，THE MCP_Client SHALL 将原始内容、文档类型标识、文档标题与拉取时间戳一并传递给 Markdown_Converter。
12. WHEN MCP 调用成功返回受支持类型的内容，THE MCP_Client SHALL 将 MCP 返回的文档标题透传给 Watcher，由 Watcher 用于更新该追踪任务 State_Store 中的 `document_title` 字段。

### 需求 3：内容到 Markdown 转换

**User Story:** 作为系统，我需要将语雀返回的不同类型内容转换为 Markdown，以便在 Git 中获得最佳的 Diff 效果。

#### Acceptance Criteria

1. WHEN Markdown_Converter 接收到普通文档（富文本 HTML）原始内容，THE Markdown_Converter SHALL 将该内容转换为 UTF-8 编码的 Markdown 文本，并保留原文档的标题层级、有序列表、无序列表、表格、代码块、行内代码、粗体、斜体与超链接。
2. WHEN Markdown_Converter 接收到 Markdown 文档原始内容，THE Markdown_Converter SHALL 对其进行规范化输出（统一换行符、统一尾随空白），但 SHALL 保留原文语义结构。
3. WHEN Markdown_Converter 接收到表格文档（lakesheet）内容，THE Markdown_Converter SHALL 将其转换为 Markdown 表格语法（`|` 分隔列、`---` 分隔表头与数据行），并尽可能保留行列顺序与单元格文本。
4. WHEN Markdown_Converter 接收到画板文档（lakeboard）内容，THE Markdown_Converter SHALL 仅基于文档标题、MCP 提供的原始资源 URL 列表与最近更新时间生成 Markdown 内容，格式如下，且 SHALL 不尝试对图像内容进行像素级 Diff：

    ```
    > [画板] {document_title}
    > 最近更新时间：{ISO8601 时间戳}
    > 原始资源：
    > - {资源URL-1}
    > - {资源URL-2}
    ```

5. WHEN 画板文档的 `document_title` 或任一原始资源 URL 相对上一次提交发生变化，THE PRD_Agent SHALL 将本次画板内容视为有效变更并触发 Repo_Manager 的提交流程；WHEN 画板文档的 `document_title` 与全部资源 URL 相对上一次提交均未变化，THE PRD_Agent SHALL 将本次执行状态标记为 `no_change`。
6. THE Markdown_Converter SHALL 保留普通文档与 Markdown 文档中的图片引用，并以 `![alt](url)` 形式输出。
7. FOR ALL 语雀原始内容，相同输入 SHALL 产生字节相同的 Markdown 输出（转换过程必须是确定性的，不得引入时间戳、随机 ID 等非稳定信息；画板场景下的"最近更新时间"字段视为输入的一部分，而非转换过程注入的信息）。
8. IF 转换过程中出现无法识别的 HTML 标签，THEN THE Markdown_Converter SHALL 保留该标签的纯文本内容并在日志中记录警告。

### 需求 4：Git 仓库与版本提交

**User Story:** 作为系统，我需要为每个 PRD 链接维护一个独立的本地 Git 仓库，以便利用 Git 自身能力追踪版本变更。

#### Acceptance Criteria

1. WHEN 首次为某个追踪任务执行拉取，THE Repo_Manager SHALL 在 `repos_dir` 下创建名为 `{task_id}` 的子目录并在其中执行 `git init`，目录命名 SHALL 使用稳定的 `task_id`、SHALL 不使用 `document_title`，以避免语雀侧改名导致本地目录 rename。
2. WHEN Markdown_Converter 产出 Markdown 文本，THE Repo_Manager SHALL 将文本写入该任务仓库下的固定文件（文件名为 `content.md`）。
3. WHERE 某次提交对应的追踪任务 `document_title` 字段非空，WHEN 写入 `content.md` 后仓库内存在未提交变更，THE Repo_Manager SHALL 执行 `git add content.md` 与 `git commit`，提交信息格式 SHALL 为 `Update: {document_title} @ {yuque_updated_at} (fetched_at={fetched_at})`，其中 `yuque_updated_at` 为语雀文档最近更新时间、`fetched_at` 为本次拉取时间戳。
4. WHERE 某次提交对应的追踪任务 `document_title` 字段为空（首次拉取失败后的重试场景），WHEN 写入 `content.md` 后仓库内存在未提交变更，THE Repo_Manager SHALL 执行 `git add content.md` 与 `git commit`，提交信息 SHALL 回退使用 `Update: task-{task_id} @ {yuque_updated_at} (fetched_at={fetched_at})` 作为占位。
5. IF 本次写入后 `git status` 显示工作区无变更，THEN THE Repo_Manager SHALL 跳过 commit 并将本次执行状态标记为 `no_change`。
6. WHEN 每次成功提交后，THE Repo_Manager SHALL 将本次 commit 的哈希、时间戳与对应追踪任务 ID 记录到 State_Store。
7. WHEN 用户删除某个追踪任务，THE Repo_Manager SHALL 保留该任务对应的本地 Git 仓库目录（不自动删除），以便历史可追溯。

### 需求 5：定时调度

**User Story:** 作为用户，我希望系统按我设置的频率自动拉取 PRD，以便无需手动触发即可感知变更。

#### Acceptance Criteria

1. WHEN PRD_Agent 启动，THE Scheduler SHALL 从 State_Store 加载全部追踪任务并为每个任务注册一个按其轮询频率触发的定时作业。
2. WHEN 用户在 UI 新增追踪任务，THE Scheduler SHALL 在 60 秒内为该任务注册定时作业。
3. WHEN 用户在 UI 修改某任务的轮询频率，THE Scheduler SHALL 使用新频率替换该任务现有的定时作业。
4. WHEN 用户在 UI 删除某任务，THE Scheduler SHALL 移除该任务的定时作业。
5. THE Scheduler SHALL 支持最小轮询频率为 1 分钟、最大轮询频率为 24 小时的配置范围。
6. IF 某任务的上一轮执行尚未结束而下一次触发时间到达，THEN THE Scheduler SHALL 跳过本次触发并在日志中记录 `skip_overlap` 事件。
7. WHEN 用户在 UI 对指定任务点击"立即执行"，THE Scheduler SHALL 在当前调度线程外立即触发该任务的一次拉取流程。

### 需求 6：状态持久化

**User Story:** 作为系统，我需要将追踪任务与执行历史持久化，以便重启后恢复运行。

#### Acceptance Criteria

1. THE State_Store SHALL 持久化全部追踪任务，字段包含任务 ID、语雀链接、`document_title`（由 MCP 返回值写入，首次拉取前为空）、文档类型、轮询频率、`ai_summary_enabled`、`notification_enabled`、`notification_channels`、创建时间、最近一次拉取时间、最近一次提交时间、最近一次执行状态。
2. THE State_Store SHALL 持久化每个任务的提交历史，字段包含 commit 哈希、提交时间戳、语雀文档最近更新时间、变更摘要文本（可能为空或 `用户未启用 AI 摘要`）、通知发送记录（渠道与结果）。
3. WHEN PRD_Agent 启动，THE State_Store SHALL 在 5 秒内完成数据加载并对外可查询。
4. WHEN State_Store 发生写入，THE State_Store SHALL 保证单条记录的写入是原子的（要么全部成功，要么全部回滚）。
5. IF State_Store 在启动时发现数据文件损坏或不可读，THEN THE PRD_Agent SHALL 在 UI 与日志中返回描述性错误并阻止系统进入正常服务状态。

### 需求 7：变更 Diff 可视化与报告下载

**User Story:** 作为开发或测试人员，我想直观地查看某次 PRD 变更的增删改，并能把 Diff 报告保存成文件带走，以便离线分享与归档。

#### Acceptance Criteria

1. WHEN 用户在 UI 选择某任务的某次提交，THE Diff_Renderer SHALL 基于该 commit 与其父 commit 生成一份 HTML 格式的 Diff 报告。
2. THE Diff_Renderer SHALL 在 HTML 报告中以不同视觉样式区分新增行、删除行与修改行。
3. WHEN 用户在 UI 选择某任务的首次提交（无父 commit），THE Diff_Renderer SHALL 将全部内容视为新增并生成对应 HTML 报告。
4. THE Diff_Renderer SHALL 在 HTML 报告中标注本次提交的哈希、提交时间戳与该追踪任务当前的 `document_title`。
5. WHEN 用户在 UI 查看某任务的历史记录，THE PRD_Agent SHALL 按提交时间倒序列出该任务的全部 commit，每条记录包含时间戳、commit 哈希与变更摘要（在 AI 摘要关闭时显示固定字符串 `用户未启用 AI 摘要`）。
6. THE UI SHALL 在 Diff 报告页提供"下载 HTML 报告"入口。
7. WHEN 用户点击"下载 HTML 报告"，THE Diff_Renderer SHALL 生成一个自包含的 HTML 文件供浏览器下载，文件命名格式 SHALL 为 `{task_id}_{commit短哈希}_{时间戳}.html`（短哈希取 commit 哈希前 7 位，时间戳为 `YYYYMMDDHHmmss`），文件名 SHALL 不使用 `document_title`，以保证文件名在跨操作系统下安全可用。
8. WHERE 配置项 `diff2html_resource_mode` 取值为 `embedded`，THE 下载生成的 HTML 文件 SHALL 在无外部网络环境下仍可完整渲染（diff2html 静态资源以内嵌方式包含在 HTML 中）。
9. WHERE 配置项 `diff2html_resource_mode` 取值为 `cdn`，THE 下载生成的 HTML 文件 SHALL 通过 CDN 加载 diff2html 资源，文件体积 SHALL 显著小于 `embedded` 模式。

### 需求 8：AI 变更摘要（可选能力）

**User Story:** 作为用户，我希望可以按任务选择是否启用 AI 摘要；启用时自动获得一段自然语言摘要，关闭时仍可通过 Diff 报告自行分析变更，避免不必要的 LLM 调用。

#### Acceptance Criteria

1. THE PRD_Agent SHALL 为每个追踪任务维护布尔字段 `ai_summary_enabled`，创建任务时其默认值取自全局配置项 `default_ai_summary_enabled`。
2. THE UI SHALL 在"添加追踪任务"表单与"任务详情"页面提供 `ai_summary_enabled` 的开关控件，允许用户随时开启或关闭。
3. WHEN 用户在 UI 切换某任务的 `ai_summary_enabled`，THE PRD_Agent SHALL 在 State_Store 中更新该字段，并在该任务下一次 commit 时按新值决定是否调用 LLM。
4. WHERE 某追踪任务的 `ai_summary_enabled` 为 true，WHEN Repo_Manager 成功完成一次 commit，THE LLM_Summarizer SHALL 读取该 commit 相对父 commit 的 `git diff` 内容并通过 `LLMProvider` 抽象接口调用已配置的 LLM 生成变更摘要。
5. THE LLM_Summarizer SHALL 通过统一的 `LLMProvider` 抽象接口调用 LLM，具体实现由配置项 `llm_provider` 决定，调用方 SHALL 不依赖任何具体提供方的 SDK 细节。
6. THE PRD_Agent SHALL 在 v1 内置一个 Qwen Provider 实现，使配置 `llm_provider=qwen` 时 LLM_Summarizer 可立即工作。
7. THE PRD_Agent SHALL 允许在不修改 `LLMProvider` 接口与调用方代码的前提下，通过新增一个 Provider 实现类的方式接入新的 LLM 提供方（如 Gemini、OpenAI、Claude、Ollama 等）。
8. WHERE 某追踪任务的 `ai_summary_enabled` 为 false，WHEN Repo_Manager 成功完成一次 commit，THE PRD_Agent SHALL 跳过 LLM 调用并将该 commit 对应的摘要字段置为固定字符串 `用户未启用 AI 摘要`。
9. WHERE `ai_summary_enabled` 为 true，THE LLM_Summarizer SHALL 将生成的变更摘要文本、使用的提供方标识、模型名称与生成时间戳一并存入 State_Store 中该 commit 对应的记录。
10. WHERE `ai_summary_enabled` 为 true，IF LLM 调用在 60 秒内未返回成功响应，THEN THE LLM_Summarizer SHALL 中止本次摘要生成并将摘要文本置为固定字符串 `摘要生成失败：LLM 超时`。
11. WHERE `ai_summary_enabled` 为 true，IF LLM 调用返回错误响应，THEN THE LLM_Summarizer SHALL 中止本次摘要生成并将摘要文本置为 `摘要生成失败：{错误信息}`。
12. WHERE `ai_summary_enabled` 为 true，IF 单次 `git diff` 的字符数超过配置上限，THEN THE LLM_Summarizer SHALL 对 diff 进行截断后再调用 LLM，并在摘要结尾追加 `（基于截断内容生成）` 标记。
13. THE PRD_Agent SHALL 确保无论 `ai_summary_enabled` 取值如何，用户均可通过需求 7 定义的 Diff 报告查看该 commit 的逐行变更。

### 需求 9：Streamlit Web UI

**User Story:** 作为用户，我希望通过浏览器访问一个简约的 Web 界面来完成所有操作，无需使用命令行。

#### Acceptance Criteria

1. WHEN 用户启动 PRD_Agent 并访问 UI 地址，THE UI SHALL 在首屏展示追踪任务列表、添加任务入口与全局状态指示（调度器运行状态、最近一次执行时间）。
2. THE UI SHALL 提供"添加追踪任务"表单，字段仅包含语雀链接、轮询频率（分钟）、`ai_summary_enabled` 开关、`notification_enabled` 开关、`notification_channels` 多选，SHALL 不提供任务名称输入项。
3. THE UI SHALL 在追踪任务列表中以 `document_title` 作为每条任务的主显示列（任务识别的主要依据），并将语雀链接作为次要信息列展示。
4. WHERE 某追踪任务的 `document_title` 字段为空（首次 MCP 拉取尚未成功），THE UI SHALL 在该任务的 `document_title` 显示位置渲染占位文案"（尚未拉取）"。
5. THE UI SHALL 为每条追踪任务提供"立即执行"、"修改配置"（含频率、AI 摘要开关、通知开关与通知渠道）、"删除"与"查看历史"四个操作。
6. WHEN 用户点击某任务的"查看历史"，THE UI SHALL 展示该任务提交历史列表，每条记录包含时间戳、commit 短哈希、变更摘要（关闭 AI 摘要时显示 `用户未启用 AI 摘要`）、通知发送结果与"查看 Diff"按钮，列表页面标题 SHALL 使用该任务当前的 `document_title`。
7. WHEN 用户点击某条提交的"查看 Diff"，THE UI SHALL 在当前页面或弹层中渲染需求 7 定义的 HTML Diff 报告，并提供"下载 HTML 报告"入口，页面标题位置 SHALL 使用该任务当前的 `document_title`。
8. WHEN 任务执行失败（`fetch_timeout`、`fetch_error`、`invalid_url`、`unsupported_doc_type` 或 commit 失败），THE UI SHALL 在对应任务行以醒目样式展示失败状态与最近一次错误信息。

### 需求 10：配置管理

**User Story:** 作为部署者，我希望通过配置文件或环境变量统一管理系统行为与外部凭据，以便在不同环境中部署。

#### Acceptance Criteria

1. THE PRD_Agent SHALL 通过 `config.py` 或环境变量读取以下配置项：
   - `data_dir`：本地数据目录路径；
   - `repos_dir`：PRD 追踪任务的本地 Git 仓库根目录，可选；未配置时默认 `{data_dir}/repos`，相对路径相对 `data_dir` 解析，绝对路径直接使用；
   - `state_store_type`：State_Store 类型，取值 `json` 或 `sqlite`；
   - `mcp_primary_tool`：MCP 主拉取工具标识，默认 `hbdoc.yuque_get_doc`；
   - `mcp_fallback_tool`：MCP 备选拉取工具标识，可选，默认 `Dragon.get_yuque_doc`；
   - `llm_provider`：LLM 提供方标识，字符串枚举；v1 至少包含 `qwen`；
   - `llm_model`：LLM 模型名称，按所选 provider 的命名语义填入（如 Qwen 的 `qwen-plus`）；
   - `llm_api_key`：LLM 凭据；
   - `llm_base_url`：LLM 服务 Base URL，可选，仅在非默认端点时填写；
   - `llm_extra_params`：按 provider 的扩展参数，键值 JSON，可选；
   - `default_polling_interval_minutes`：默认轮询频率；
   - `llm_diff_truncate_chars`：LLM diff 截断字符上限；
   - `default_ai_summary_enabled`：全局 AI 摘要默认开关（布尔）；
   - `dingtalk_webhook_url`：钉钉机器人 webhook URL；
   - `smtp_host`、`smtp_port`、`smtp_username`、`smtp_password`、`smtp_sender`：SMTP 服务器地址、端口、账号、密码、发件人地址；
   - `default_notification_channels`：默认通知渠道列表（如 `["dingtalk"]` 或 `["dingtalk", "email"]`）；
   - `diff2html_resource_mode`：diff2html 静态资源加载模式，取值 `cdn` 或 `embedded`；
   - `log_level`：日志级别，取值 `DEBUG`、`INFO`、`WARNING`、`ERROR` 之一。
2. IF 启动时缺失任一必填配置项，THEN THE PRD_Agent SHALL 在启动阶段终止并输出描述性错误说明缺失的具体项。
3. IF `llm_provider` 取值对应的 Provider 实现类未注册，THEN THE PRD_Agent SHALL 在启动阶段终止并输出描述性错误说明当前可用的 Provider 列表。
4. THE PRD_Agent SHALL 在日志与 UI 中以掩码形式（如 `****`）展示 `llm_api_key`、`dingtalk_webhook_url`、`smtp_password` 等敏感凭据，并 SHALL 禁止以明文形式回显这些凭据。
5. WHEN 用户在 UI 查看系统信息，THE UI SHALL 展示当前 `llm_provider`、`llm_model`、`state_store_type`、`mcp_primary_tool`、`mcp_fallback_tool`、`default_ai_summary_enabled`、`default_notification_channels`、`diff2html_resource_mode`、`repos_dir`（以最终解析后的绝对路径明文展示），并以掩码展示 `llm_api_key`、`dingtalk_webhook_url` 与 `smtp_password`。

### 需求 11：日志与可观测性

**User Story:** 作为运维人员，我希望系统记录关键运行事件，以便排查问题。

#### Acceptance Criteria

1. THE PRD_Agent SHALL 为以下事件输出日志：
   - 任务创建、任务删除、任务频率修改；
   - 每次 MCP 拉取的开始与结束（含所用 MCP 工具标识与文档类型）；
   - 每次 commit 的成功与跳过；
   - 每次 LLM 调用的开始与结束（含 `llm_provider` 与 `llm_model`，仅在 `ai_summary_enabled` 为 true 时发生）；
   - 每次通知发送的开始与结束（含渠道与结果）；
   - 用户对 `ai_summary_enabled` 与 `notification_enabled` / `notification_channels` 的变更事件；
   - 每次异常。
2. THE PRD_Agent SHALL 为每条日志记录时间戳、日志级别、任务 ID（若适用）、渠道标识（若适用）与事件描述。
3. THE PRD_Agent SHALL 将日志同时输出到控制台与本地日志文件。
4. THE PRD_Agent SHALL 支持通过配置项 `log_level` 切换日志级别为 `DEBUG`、`INFO`、`WARNING`、`ERROR` 中的一项。

### 需求 12：外部通知（v1 范围内的可选能力）

**User Story:** 作为团队成员，我希望 PRD 发生变更时能主动收到钉钉或邮件提醒，无需打开 UI 就能感知更新。

#### Acceptance Criteria

1. THE PRD_Agent SHALL 为每个追踪任务维护字段 `notification_enabled`（布尔）与 `notification_channels`（字符串集合，取值来自 `dingtalk`、`email`），任务创建时默认值取自全局配置项 `default_notification_channels` 与相应开关。
2. THE UI SHALL 在"添加追踪任务"与"任务详情"处提供 `notification_enabled` 开关与 `notification_channels` 多选控件。
3. WHERE 某追踪任务的 `notification_enabled` 为 true AND `notification_channels` 非空，WHEN Repo_Manager 成功完成一次 commit，THE Notifier SHALL 向该任务配置的全部通知渠道推送一条变更通知。
4. THE Notifier SHALL 支持钉钉机器人渠道，调用方式为向配置的 `dingtalk_webhook_url` 发送 POST 请求，请求体的钉钉消息类型 SHALL 为 `text`。
5. THE Notifier SHALL 支持邮件渠道，调用方式为通过配置的 SMTP 服务器以配置的发件人地址发送邮件，邮件正文 MIME 类型 SHALL 为 `text/plain; charset=utf-8`。
6. THE Notifier SHALL 以纯文本格式构造通知消息体，SHALL NOT 使用钉钉 Markdown 或 ActionCard 消息类型，SHALL NOT 使用 HTML 邮件正文。
7. THE 通知消息 SHALL 至少包含以下纯文本字段：该追踪任务当前的 `document_title`、commit 时间戳、commit 短哈希（前 7 位）、指向本地 UI 对应 Diff 页面的链接。
8. WHERE 对应任务的 `ai_summary_enabled` 为 true AND 变更摘要已生成，THE 通知消息 SHALL 在上述字段之后以纯文本形式附加变更摘要。
9. WHERE 对应任务的 `ai_summary_enabled` 为 false，THE 通知消息 SHALL 以纯文本描述性文案引导接收方点击 Diff 链接自行查看。
10. IF 某个渠道的通知发送失败，THEN THE Notifier SHALL 在日志中记录渠道、错误码、错误信息与 commit 哈希，并继续尝试剩余渠道；通知失败 SHALL 不影响本次 commit 主流程与后续调度。
11. THE PRD_Agent SHALL 通过配置或环境变量注入 `dingtalk_webhook_url` 与 SMTP 凭据，并 SHALL 在 UI 与日志中以掩码形式展示这些凭据。

## 非功能性约束 / 技术约束

本章节记录 v1 在部署形态与实现技术栈上的强制约束，后续设计与实现阶段必须遵循。

### 约束 1：v1 部署形态

1. THE PRD_Agent SHALL 以单机单用户方式运行，通过 Streamlit 默认端口 `8501` 启动。
2. THE PRD_Agent SHALL 不提供用户认证、权限控制或多用户数据隔离能力（v1 范围内不需要）。
3. THE PRD_Agent 在 v1 范围内 SHALL 允许以裸 Python 进程方式部署，容器化镜像视为可选增强、非必需产物。
4. THE PRD_Agent SHALL 允许用户通过配置项 `repos_dir` 将本地 Git 仓库根目录指向任意路径（例如外接磁盘、云盘同步目录），由用户自主管理仓库的物理位置；PRD_Agent 不限制仓库物理位置、也不在该目录之外创建追踪任务仓库。

### 约束 2：HTML → Markdown 转换实现

1. THE Markdown_Converter SHALL 使用 `markdownify` 库配合 `beautifulsoup4` 完成 HTML → Markdown 的转换，以获得较纯 `beautifulsoup4` 更好的表格结构保留能力。
2. THE Markdown_Converter SHALL 基于上述库的可配置项显式开启表格、代码块与列表的保留策略。

### 约束 3：Diff 报告渲染实现

1. THE Diff_Renderer SHALL 使用 Python 标准库 `difflib` 产出 unified diff 文本。
2. THE Diff_Renderer SHALL 通过 `Jinja2` 模板将 unified diff 文本注入一个引用 `diff2html` 的 HTML 模板中，生成最终可渲染的 Diff 报告。
3. THE Diff_Renderer SHALL 根据配置项 `diff2html_resource_mode` 的取值分别以 CDN 引用或资源内嵌的方式加载 `diff2html` 静态资源。
4. THE Diff_Renderer SHALL 在 `embedded` 模式下生成可在无外部网络环境离线查看的自包含 HTML 文件。

### 约束 4：Streamlit 调度器单例

1. THE PRD_Agent SHALL 使用 `@st.cache_resource` 装饰器初始化 APScheduler 实例，以保证在 Streamlit 应用生命周期内仅存在一个 Scheduler 实例，避免 Streamlit 每次交互脚本重跑导致的重复轮询。
2. THE Scheduler 实例 SHALL 作为全局唯一对象由 UI 线程与 Watcher 共享。

### 约束 5：LLM 适配器架构

1. THE PRD_Agent SHALL 通过 `LLMProvider` 抽象接口屏蔽各 LLM 提供方之间的调用差异，LLM_Summarizer 仅依赖该接口。
2. THE PRD_Agent SHALL 在 v1 内置 Qwen Provider 实现，并将 `llm_provider=qwen` 作为开箱即用的默认路径。
3. THE PRD_Agent SHALL 允许通过新增一个实现 `LLMProvider` 接口的类来接入 Gemini、OpenAI、Claude、Ollama 等新的提供方，SHALL 不要求修改 `LLMProvider` 接口定义或 LLM_Summarizer 调用方的代码。
4. THE PRD_Agent SHALL 允许每个 `LLMProvider` 实现使用该平台的原生 SDK（Qwen→`dashscope`、Gemini→`google-genai`、Claude→`anthropic`、OpenAI→`openai`、Ollama→`ollama`），SHALL NOT 强制所有 Provider 通过 OpenAI 兼容端点或任何单一家厂商的统一兼容层访问。
5. THE PRD_Agent SHALL 在 v1 内置基于 `dashscope` SDK 的 `QwenProvider` 实现，并以同步方式调用其生成接口。

## 待澄清事项

本阶段尚有以下问题留待设计阶段确认：

- **本地 UI 深链格式**：通知消息中的 Diff 页面链接需要一个稳定的本地 URL Scheme（例如 `http://localhost:8501/?task={id}&commit={hash}`），其具体形式受 Streamlit 路由能力限制，需在设计阶段确认可实现方案。
