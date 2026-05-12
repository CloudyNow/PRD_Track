# PRD 版本控制 Agent — 详细使用文档

## 目录

1. [系统概述](#系统概述)
2. [安装与部署](#安装与部署)
3. [首次启动](#首次启动)
4. [界面操作指南](#界面操作指南)
5. [配置详解](#配置详解)
6. [通知配置](#通知配置)
7. [AI 摘要配置](#ai-摘要配置)
8. [常见问题与排查](#常见问题与排查)
9. [进阶用法](#进阶用法)

---

## 系统概述

### 解决什么问题？

产品经理在语雀修改 PRD 后，开发和测试人员往往不能及时获知具体的改动细节。本工具通过：

- **定时轮询**语雀文档，自动检测变更
- **Git 版本管理**记录每一次有效变更
- **可视化 Diff**直观展示增删改
- **AI 摘要**自动生成变更要点（可选）
- **钉钉/邮件通知**主动推送变更消息

### 工作原理

```
语雀 PRD 文档
     │
     ▼ (定时拉取)
MCP Client 获取文档内容
     │
     ▼ (HTML → Markdown)
Markdown Converter 转换
     │
     ▼ (写入 + git commit)
本地 Git 仓库记录版本
     │
     ├──▶ AI 摘要（可选）
     └──▶ 钉钉/邮件通知（可选）
```

### 支持的文档类型

| 类型 | 说明 | Diff 方式 |
|------|------|-----------|
| 普通文档（富文本） | 语雀默认文档格式 | 逐行 Markdown Diff |
| Markdown 文档 | 语雀 Markdown 模式 | 逐行 Markdown Diff |
| 表格文档（lakesheet） | 语雀在线表格 | Markdown 表格 Diff |
| 画板文档（lakeboard） | 语雀画板/思维导图 | 标题+资源链接变更 |

---

## 安装与部署

### 环境要求

- **Python**: 3.9 或更高版本
- **Git**: 系统已安装（用于版本管理）
- **操作系统**: macOS / Linux / Windows

### 安装步骤

```bash
# 1. 克隆或下载项目
cd /path/to/project

# 2. 创建虚拟环境（推荐）
python -m venv venv
source venv/bin/activate  # macOS/Linux
# venv\Scripts\activate   # Windows

# 3. 安装依赖
pip install -r requirements.txt

# 4. 复制配置模板
cp .env.example .env

# 5. 编辑配置（至少填入 LLM API Key）
# 如果不需要 AI 摘要功能，可以填任意值并关闭 AI 摘要开关
```

### 最小配置

如果你只想快速体验核心功能（追踪 + Diff），只需配置：

```dotenv
# .env 最小配置
llm_api_key=sk-your-dashscope-api-key
```

> 💡 如果暂时没有 DashScope API Key，可以填入任意字符串，然后在添加任务时关闭 AI 摘要开关。

---

## 首次启动

### 启动应用

```bash
streamlit run app.py
```

启动后终端会显示：

```
  You can now view your Streamlit app in your browser.

  Local URL: http://localhost:8501
  Network URL: http://192.168.x.x:8501
```

### 访问界面

浏览器打开 `http://localhost:8501`，你会看到：

- 顶部：调度器状态（🟢 运行中）、最近执行时间、任务总数
- 主区域：追踪任务列表（首次为空）
- 左侧边栏：添加追踪任务的表单

---

## 界面操作指南

### 添加追踪任务

1. 在左侧边栏找到"添加追踪任务"表单
2. 填写以下信息：
   - **语雀链接**：粘贴语雀文档的完整 URL
     - 格式：`https://hellobike.yuque.com/{团队}/{知识库}/{文档ID}`
     - 示例：`https://hellobike.yuque.com/zo0rpl/am5rev/dfc1qnc6p65zvrda`
   - **轮询频率**：多少分钟检查一次（1~1440 分钟，默认 30）
   - **AI 摘要开关**：是否自动生成变更摘要
   - **通知开关**：是否在变更时发送通知
   - **通知渠道**：选择钉钉和/或邮件
3. 点击"提交"

> ⚠️ 链接必须是语雀 hellobike 域名下的三段式 URL，否则会提示格式错误。

### 查看任务列表

首页表格展示所有追踪任务：

| 列 | 说明 |
|----|------|
| 文档标题 | 首次拉取成功后自动填入语雀文档标题；未拉取时显示"（尚未拉取）" |
| 链接 | 语雀文档链接（可点击跳转） |
| 频率 | 轮询间隔（分钟） |
| AI 摘要 | ✅ 开启 / ❌ 关闭 |
| 通知 | ✅ 开启 / ❌ 关闭 |
| 状态 | 🟢 commit_ok / ⚪ no_change / 🔴 错误状态 |
| 最近拉取 | 上次拉取时间 |

### 任务操作按钮

每个任务行右侧有四个操作：

- **立即执行**：不等轮询，马上拉取一次（用于首次添加后立即验证）
- **修改配置**：跳转到任务详情页修改频率、开关等
- **删除**：移除追踪任务（本地 Git 仓库保留，不会丢失历史）
- **查看历史**：查看该任务的所有版本提交记录

### 查看提交历史

点击"查看历史"后进入任务详情页：

- 页面标题显示文档名称
- 上方展示任务元信息
- 下方是提交历史表格（按时间倒序）：
  - 提交时间
  - Commit 短哈希
  - 变更摘要（AI 生成或"用户未启用 AI 摘要"）
  - 通知发送结果（✅/❌）
  - "查看 Diff"按钮

### 查看 Diff 报告

点击"查看 Diff"后：

- 页面内嵌渲染 diff2html 格式的 Diff 报告
- 以颜色区分：
  - 🟢 绿色背景 = 新增行
  - 🔴 红色背景 = 删除行
  - 🟡 黄色背景 = 修改行
- 支持并排（side-by-side）对比视图
- 点击"下载 HTML 报告"可保存为离线可查看的 HTML 文件

### 修改任务配置

在任务详情页展开"修改配置"：

- 可修改：轮询频率、AI 摘要开关、通知开关、通知渠道
- 点击"保存"后立即生效（下一次轮询使用新配置）

### 查看系统配置

通过 URL `http://localhost:8501/?view=config` 访问系统配置页：

- 展示当前所有配置项的值
- 敏感信息（API Key、密码、Webhook URL）以 `****` 掩码显示
- 展示 repos_dir 的实际绝对路径

---

## 配置详解

### 配置加载优先级

```
.env 文件 → 环境变量（覆盖 .env）→ 代码默认值
```

### 核心配置项

#### 数据存储

```dotenv
# 所有运行时数据的根目录
data_dir=./data

# Git 仓库存放位置（可指向外部磁盘/云盘同步目录）
# 不配置时默认为 {data_dir}/repos
# 相对路径：相对 data_dir 解析
# 绝对路径：直接使用
repos_dir=/Users/yourname/Documents/prd-repos
```

#### MCP 工具

```dotenv
# 主拉取工具（默认使用 hbdoc 的 yuque_get_doc）
mcp_primary_tool=hbdoc.yuque_get_doc

# 备选工具（主工具失败时尝试）
mcp_fallback_tool=Dragon.get_yuque_doc

# 拉取超时（秒）
mcp_timeout_sec=30
```

#### LLM（AI 摘要）

```dotenv
# 提供方（v1 仅支持 qwen）
llm_provider=qwen

# 模型名称（推荐 qwen-plus 或 qwen-turbo）
llm_model=qwen-plus

# DashScope API Key（必填，从 https://dashscope.console.aliyun.com/ 获取）
llm_api_key=sk-xxxxxxxxxxxxxxxx

# Diff 文本超过此字符数时截断后再调用 LLM
llm_diff_truncate_chars=20000

# LLM 调用超时（秒）
llm_timeout_sec=60

# 新任务默认是否开启 AI 摘要
default_ai_summary_enabled=true
```

#### 调度

```dotenv
# 新任务的默认轮询间隔（分钟）
default_polling_interval_minutes=30
```

#### Diff 渲染

```dotenv
# cdn: 通过 CDN 加载 diff2html（需联网，文件小）
# embedded: 内嵌 CSS/JS（离线可用，文件大）
diff2html_resource_mode=cdn
```

#### 日志

```dotenv
# DEBUG / INFO / WARNING / ERROR
log_level=INFO
```

---

## 通知配置

### 钉钉机器人

1. 在钉钉群中添加"自定义机器人"
2. 获取 Webhook URL
3. 配置：

```dotenv
dingtalk_webhook_url=https://oapi.dingtalk.com/robot/send?access_token=your-token
default_notification_channels=["dingtalk"]
```

> 💡 钉钉机器人可能需要设置安全关键词。建议将"PRD"或"变更"设为关键词，因为通知消息中包含"[PRD 变更]"前缀。

### 邮件通知

```dotenv
smtp_host=smtp.example.com
smtp_port=465
smtp_username=your-email@example.com
smtp_password=your-password
smtp_sender=your-email@example.com
smtp_recipients=["dev1@example.com","dev2@example.com"]
default_notification_channels=["email"]
```

> 💡 端口 465 使用 SSL，端口 587 使用 STARTTLS，系统会自动适配。

### 同时启用多渠道

```dotenv
default_notification_channels=["dingtalk","email"]
```

### 通知消息格式

通知为纯文本，内容包含：

```
[PRD 变更] 需求文档标题
commit 时间：2024-06-15T10:30:00Z
commit 短哈希：abc1234
查看 Diff：http://localhost:8501/?task=xxx&commit=abc1234...

新增了用户登录模块的需求描述。（AI 摘要内容）
```

---

## AI 摘要配置

### 获取 DashScope API Key

1. 访问 [DashScope 控制台](https://dashscope.console.aliyun.com/)
2. 注册/登录阿里云账号
3. 开通 DashScope 服务
4. 在"API-KEY 管理"中创建 Key
5. 将 Key 填入 `.env` 的 `llm_api_key`

### 模型选择

| 模型 | 特点 | 推荐场景 |
|------|------|----------|
| `qwen-plus` | 效果好，速度适中 | 默认推荐 |
| `qwen-turbo` | 速度快，成本低 | 高频轮询场景 |
| `qwen-max` | 效果最好，成本高 | 重要文档 |

### 关闭 AI 摘要

如果不需要 AI 摘要功能：

1. 全局关闭：`.env` 中设置 `default_ai_summary_enabled=false`
2. 单任务关闭：在 UI 中取消勾选"AI 摘要开关"

关闭后：
- 不会调用 LLM API（零费用）
- 摘要字段显示"用户未启用 AI 摘要"
- 仍可通过 Diff 报告自行查看变更详情

---

## 常见问题与排查

### Q: 启动时报 "配置加载失败"

**原因**：缺少必填配置项（`llm_api_key`）

**解决**：确保 `.env` 文件存在且 `llm_api_key` 已填写。如果不需要 AI 摘要，也需要填入任意非空值。

### Q: 添加任务后状态一直是 "idle"

**原因**：任务刚添加，等待第一次轮询触发

**解决**：点击"立即执行"按钮手动触发一次拉取。

### Q: 状态显示 "fetch_error"

**原因**：MCP 拉取文档失败

**排查**：
1. 检查语雀链接是否正确（三段式 URL）
2. 检查网络连接
3. 查看日志文件 `data/logs/prd_agent.log` 获取详细错误信息

### Q: 状态显示 "invalid_url"

**原因**：语雀链接格式不正确

**解决**：确保链接格式为 `https://hellobike.yuque.com/{团队}/{知识库}/{文档ID}`

### Q: 状态显示 "unsupported_doc_type"

**原因**：文档类型不在支持列表中，或画板文档缺少资源 URL

**解决**：目前支持普通文档、Markdown、表格、画板四种类型。

### Q: AI 摘要显示 "摘要生成失败：LLM 超时"

**原因**：DashScope API 响应超时

**解决**：
1. 检查网络连接
2. 增大 `llm_timeout_sec`（默认 60 秒）
3. 换用更快的模型（如 `qwen-turbo`）

### Q: 通知没有收到

**排查**：
1. 确认任务的"通知开关"已开启
2. 确认"通知渠道"已选择
3. 检查钉钉 Webhook URL 是否正确
4. 检查 SMTP 配置是否正确
5. 查看日志中的通知发送记录

### Q: 如何查看日志？

日志文件位于 `data/logs/prd_agent.log`，同时也输出到终端。

```bash
# 实时查看日志
tail -f data/logs/prd_agent.log
```

### Q: 删除任务后历史数据还在吗？

**是的**。删除任务只移除调度和状态记录，本地 Git 仓库（`repos_dir/{task_id}/`）保留不删除，可随时通过 `git log` 查看历史。

---

## 进阶用法

### 自定义仓库存放位置

将 Git 仓库放到外部磁盘或云盘同步目录：

```dotenv
repos_dir=/Volumes/ExternalDisk/prd-repos
```

或放到 iCloud 同步目录（macOS）：

```dotenv
repos_dir=/Users/yourname/Library/Mobile Documents/com~apple~CloudDocs/prd-repos
```

### 使用 Git 命令查看历史

每个任务的仓库在 `repos_dir/{task_id}/` 下，可以直接用 Git 命令操作：

```bash
cd data/repos/{task_id}

# 查看提交历史
git log --oneline

# 查看某次提交的详细 diff
git show {commit_hash}

# 对比两个版本
git diff {hash1} {hash2}
```

### 后台运行

使用 `nohup` 或 `screen` 在后台运行：

```bash
# 方式 1: nohup
nohup streamlit run app.py --server.port 8501 > /dev/null 2>&1 &

# 方式 2: screen
screen -S prd-agent
streamlit run app.py
# Ctrl+A, D 分离会话
```

### 修改端口

```bash
streamlit run app.py --server.port 9000
```

同时更新 `.env`：

```dotenv
ui_base_url=http://localhost:9000
```

### 数据备份

关键数据文件：
- `data/state.json` — 任务配置和提交记录
- `data/repos/` — 所有 Git 仓库（完整历史）

备份这两个即可完整恢复。

### 迁移到新机器

1. 复制整个项目目录（含 `data/`）
2. 在新机器安装依赖
3. 确保 `.env` 配置正确
4. 启动即可继续运行

---

## 版本信息

- **版本**: v1.0
- **技术栈**: Python + Streamlit + APScheduler + GitPython + DashScope
- **部署形态**: 单机单用户
