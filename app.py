"""PRD 版本控制 Agent — Streamlit 入口。

单页应用，使用 st.query_params 进行路由：
- 无参数 / ?view=list → 首页（任务列表 + 全局状态 + 添加表单）
- ?view=detail&task=ID → 任务详情/历史页
- ?task=ID&commit=HASH → Diff 查看页
- ?view=config → 系统信息页
"""

# 模块说明：Streamlit 应用入口
# 基于 Streamlit 构建的单页 Web 应用，提供 PRD 版本控制 Agent 的用户界面。
# 路由机制：通过 st.query_params 实现页面导航
# 页面结构：
# - 首页：全局状态栏 + 任务列表 + 侧边栏添加表单
# - 详情页：任务配置编辑 + 提交历史列表
# - Diff 页：HTML 可视化 Diff 报告 + 下载按钮
# - 配置页：系统配置信息展示（敏感字段脱敏）
# 单例模式：通过 @st.cache_resource 确保核心组件全局唯一

from __future__ import annotations

import re
from datetime import datetime, timezone, timedelta
from pathlib import Path
from uuid import uuid4

import streamlit as st
import streamlit.components.v1 as components

# 本地时区（UTC+8）
LOCAL_TZ = timezone(timedelta(hours=8))


def format_local_time(iso_str: str) -> str:
    """将 ISO8601 UTC 时间字符串转为本地时间（UTC+8）的可读格式。

    示例: "2026-05-11T09:23:51.414809" → "2026-05-11 17:23:51"
    """
    if not iso_str:
        return "—"
    try:
        # 兼容多种格式
        s = iso_str.rstrip("Z")
        dt = datetime.fromisoformat(s)
        # 假定无时区的是 UTC
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        local_dt = dt.astimezone(LOCAL_TZ)
        return local_dt.strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        return iso_str  # 解析失败则原样返回


# ---------------------------------------------------------------------------
# 单例初始化 - 通过 @st.cache_resource 确保全局唯一实例
# ---------------------------------------------------------------------------

# 语雀 URL 格式校验正则表达式
YUQUE_URL_REGEX = re.compile(
    r"^https?://hellobike\.yuque\.com/[^/]+/[^/]+/[^/?#]+"
)


@st.cache_resource
def init_config():
    """Load application configuration (singleton).

    加载应用配置（单例）。
    使用 @st.cache_resource 确保整个应用生命周期内只加载一次。

    返回:
        AppConfig 实例
    """
    from config import load_config

    return load_config()


@st.cache_resource
def init_state_store():
    """Initialize the JSON state store (singleton).

    初始化 JSON 状态存储（单例）。
    状态文件路径为 {data_dir}/state.json。

    返回:
        JsonStateStore 实例
    """
    from src.state_store import JsonStateStore

    cfg = init_config()
    return JsonStateStore(cfg.data_dir / "state.json")


@st.cache_resource
def init_scheduler():
    """Build all dependencies and create the scheduler service (singleton).

    构建所有依赖并创建调度服务（单例）。

    初始化流程:
        1. 加载配置和状态存储
        2. 创建 MCP 客户端
        3. 创建 Markdown 转换器
        4. 创建 Git 仓库管理器
        5. 创建 LLM Provider 和摘要生成器
        6. 创建通知渠道和协调器
        7. 创建 Watcher 编排器
        8. 创建调度服务并注册所有已有任务

    返回:
        SchedulerService 实例
    """
    from src.channels import build_channel
    from src.llm_summarizer import LLMSummarizer
    from src.markdown_converter import MarkdownConverter
    from src.mcp_client import DefaultMCPClient
    from src.notifier import Notifier
    from src.providers import build_provider
    from src.repo_manager import RepoManager
    from src.scheduler import SchedulerService
    from src.watcher import Watcher

    cfg = init_config()
    store = init_state_store()

    # 创建 MCP 客户端（根据 fetch_mode 选择）
    if cfg.fetch_mode == "yuque_token":
        from src.mcp_client import YuqueTokenClient
        mcp = YuqueTokenClient(
            yuque_token=cfg.yuque_token or "",
            base_url=cfg.yuque_base_url,
            timeout_sec=cfg.mcp_timeout_sec,
        )
    elif cfg.fetch_mode == "custom_mcp":
        mcp = DefaultMCPClient(
            primary_tool=cfg.mcp_primary_tool,
            fallback_tool=cfg.mcp_fallback_tool,
            timeout_sec=cfg.mcp_timeout_sec,
            yuque_token=cfg.yuque_token,
            access_key=cfg.access_key,
            mcp_command=cfg.custom_mcp_command or None,
            tool_name=cfg.custom_mcp_tool_name,
        )
    else:  # doc_mcp (默认)
        mcp = DefaultMCPClient(
            primary_tool=cfg.mcp_primary_tool,
            fallback_tool=cfg.mcp_fallback_tool,
            timeout_sec=cfg.mcp_timeout_sec,
            yuque_token=cfg.yuque_token,
            access_key=cfg.access_key,
        )

    # 创建 Markdown 转换器
    converter = MarkdownConverter()

    # 创建 Git 仓库管理器
    repo = RepoManager(cfg.resolved_repos_dir)

    # 创建 LLM Provider 和摘要生成器
    provider = build_provider(
        cfg.llm_provider,
        api_key=cfg.llm_api_key,
        base_url=cfg.llm_base_url,
        timeout_sec=cfg.llm_timeout_sec,
    )
    summarizer = LLMSummarizer(
        provider=provider,
        model=cfg.llm_model,
        max_diff_chars=cfg.llm_diff_truncate_chars,
        extra_params=cfg.llm_extra_params,
    )

    # 创建通知渠道
    channels: dict = {}
    if cfg.dingtalk_webhook_url:
        channels["dingtalk"] = build_channel("dingtalk", webhook_url=cfg.dingtalk_webhook_url)
    if cfg.smtp_host:
        channels["email"] = build_channel(
            "email",
            host=cfg.smtp_host,
            port=cfg.smtp_port,
            username=cfg.smtp_username,
            password=cfg.smtp_password,
            sender=cfg.smtp_sender,
            recipients=cfg.smtp_recipients,
        )
    # 创建通知协调器
    notifier = Notifier(channels)

    # 创建 Watcher 编排器
    watcher = Watcher(
        mcp=mcp,
        converter=converter,
        repo=repo,
        state=store,
        summarizer=summarizer,
        notifier=notifier,
        config=cfg,
    )

    # 创建调度服务并注册所有已有任务
    svc = SchedulerService(watcher)
    svc.register_all(store.list_tasks())
    return svc


# ---------------------------------------------------------------------------
# 路由分发
# ---------------------------------------------------------------------------


def main():
    """Application entry point with query_params routing.

    应用入口 - 基于 query_params 进行页面路由分发。

    路由规则:
        - ?task=ID&commit=HASH → Diff 查看页
        - ?view=detail&task=ID → 任务详情页
        - ?view=config → 系统配置页
        - 其他 → 首页
    """
    st.set_page_config(page_title="PRD 版本控制 Agent", page_icon="📄", layout="wide")

    params = st.query_params

    view = params.get("view", "list")
    task_id = params.get("task")
    commit_hash = params.get("commit")

    # 路由分发
    if task_id and commit_hash:
        page_diff_view(task_id, commit_hash)
    elif view == "detail" and task_id:
        page_task_detail(task_id)
    elif view == "config":
        page_config()
    else:
        page_home()


# ---------------------------------------------------------------------------
# 首页
# ---------------------------------------------------------------------------


def page_home():
    """Home page: global status bar + task list + sidebar add form.

    首页 - 展示全局状态、任务列表和添加任务表单。

    布局:
        - 顶部：全局状态栏（调度器状态、最近执行时间、任务总数）
        - 中部：任务列表（每行显示任务信息和操作按钮）
        - 侧边栏：添加追踪任务表单
    """
    store = init_state_store()
    scheduler = init_scheduler()

    # 自定义样式（轻量美化）
    st.markdown('''
<style>
    .stButton > button {
        border-radius: 8px;
        font-size: 13px;
        padding: 4px 12px;
        transition: all 0.2s;
    }
    .stButton > button:hover {
        transform: translateY(-1px);
        box-shadow: 0 2px 8px rgba(0,0,0,0.15);
    }
    hr { border-color: #f0f0f0 !important; }
    [data-testid="stSidebar"] {
        background: linear-gradient(180deg, #f8fafc 0%, #f1f5f9 100%);
    }
    [data-testid="stPopover"] {
        border-radius: 12px;
    }
</style>
''', unsafe_allow_html=True)

    # --- 全局状态栏 ---
    # 自定义 CSS 美化界面
    st.markdown('''
<style>
    .stButton > button {
        border-radius: 8px;
        font-size: 13px;
        padding: 4px 12px;
        transition: all 0.2s;
    }
    .stButton > button:hover {
        transform: translateY(-1px);
        box-shadow: 0 2px 8px rgba(0,0,0,0.15);
    }
    hr { border-color: #f0f0f0 !important; }
    [data-testid="stSidebar"] {
        background: linear-gradient(180deg, #f8fafc 0%, #f1f5f9 100%);
    }
</style>
''', unsafe_allow_html=True)

    st.title("📄 PRD 版本控制 Agent")

    # 顶部导航栏
    nav_cols = st.columns([5, 1, 1])
    with nav_cols[1]:
        if st.button("⚙️ 设置", key="nav_config"):
            st.query_params["view"] = "config"
            st.rerun()
    with nav_cols[2]:
        if st.button("⏹️ 关闭", key="nav_stop"):
            import os, signal
            st.warning("应用即将关闭...")
            os.kill(os.getpid(), signal.SIGTERM)

    col1, col2, col3 = st.columns(3)
    tasks = store.list_tasks()

    with col1:
        # 调度器运行状态
        status_text = "🟢 运行中" if scheduler.running else "🔴 已停止"
        st.metric("调度器状态", status_text)
    with col2:
        # 所有任务中最近的执行时间
        last_times = [t.last_fetched_at for t in tasks if t.last_fetched_at]
        last_exec = format_local_time(max(last_times)) if last_times else "暂无"
        st.metric("最近执行时间", last_exec)
    with col3:
        # 追踪任务总数
        st.metric("追踪任务总数", len(tasks))

    st.divider()

    # --- 任务列表 ---
    if not tasks:
        st.info("暂无追踪任务，请在左侧边栏添加。")
    else:
        # 表头
        header_cols = st.columns([2, 3, 1, 1, 1, 1, 2, 2, 3])
        with header_cols[0]:
            st.markdown("**文档标题**")
        with header_cols[1]:
            st.markdown("**语雀链接**")
        with header_cols[2]:
            st.markdown("**频率**")
        with header_cols[3]:
            st.markdown("**AI摘要**")
        with header_cols[4]:
            st.markdown("**通知**")
        with header_cols[5]:
            st.markdown("**追踪**")
        with header_cols[6]:
            st.markdown("**状态**")
        with header_cols[7]:
            st.markdown("**最近拉取**")
        with header_cols[8]:
            st.markdown("**操作**")
        st.divider()

        for task in tasks:
            _render_task_row(task, scheduler, store)

    # 注意事项提示
    st.caption("💡 如果多次拉取文档失败，请检查网络配置，MCP 工具会受到 VPN 影响。")

    # --- 页面自动刷新（每 30 秒） ---
    components.html(
        '<script>setTimeout(function(){window.parent.location.reload()}, 30000)</script>',
        height=0,
    )

    # --- 侧边栏：添加任务表单 ---
    _render_sidebar_form(store, scheduler)


def _render_task_row(task, scheduler, store):
    """Render a single task row with status and action buttons.

    渲染单个任务行，包含状态显示和操作按钮。

    参数:
        task: TrackingTask 实例
        scheduler: SchedulerService 实例
        store: StateStore 实例
    """
    # 根据状态确定显示颜色
    status = task.last_status or "idle"
    if status in ("fetch_error", "fetch_timeout", "invalid_url", "unsupported_doc_type", "commit_error"):
        status_display = f"🔴 {status}"  # 错误状态 - 红色
    elif status == "commit_ok":
        status_display = f"🟢 {status}"  # 成功状态 - 绿色
    elif status == "no_change":
        status_display = f"⚪ {status}"  # 无变化 - 白色
    elif status == "paused":
        status_display = f"⏸️ {status}"  # 暂停状态
    else:
        status_display = f"⚫ {status}"  # 其他状态 - 黑色

    title = task.document_title or "（尚未拉取）"

    # 暂停的任务使用灰色样式
    container_style = ""
    if not task.tracking_enabled:
        container_style = "opacity: 0.5;"

    with st.container():
        if container_style:
            st.markdown(f'<div style="{container_style}">', unsafe_allow_html=True)

        cols = st.columns([2, 3, 1, 1, 1, 1, 2, 2, 3])

        with cols[0]:
            st.markdown(f"**{title}**")  # 文档标题
        with cols[1]:
            st.markdown(f"[链接]({task.yuque_url})")  # 语雀链接
        with cols[2]:
            st.text(f"{task.polling_interval_minutes}分")  # 轮询频率
        with cols[3]:
            st.text("✅" if task.ai_summary_enabled else "❌")  # AI 摘要开关
        with cols[4]:
            st.text("✅" if task.notification_enabled else "❌")  # 通知开关
        with cols[5]:
            st.text("▶️" if task.tracking_enabled else "⏸️")  # 追踪状态
        with cols[6]:
            st.markdown(status_display)  # 最近状态
            # 错误信息展示
            if status in ("fetch_error", "fetch_timeout", "invalid_url", "unsupported_doc_type", "commit_error"):
                if task.last_error_message:
                    st.caption(f"⚠️ {task.last_error_message[:60]}...")
        with cols[7]:
            st.text(format_local_time(task.last_fetched_at) if task.last_fetched_at else "—")  # 最近拉取时间
        with cols[8]:
            # 操作按钮
            btn_cols = st.columns(5)
            with btn_cols[0]:
                # 防重提交：3 秒内不允许重复点击同一任务的"立即执行"
                cooldown_key = f"_run_cooldown_{task.id}"
                now = datetime.now()
                last_run = st.session_state.get(cooldown_key)
                in_cooldown = bool(last_run and (now - last_run).total_seconds() < 3)

                if in_cooldown:
                    st.button("⏳ 执行中...", key=f"run_{task.id}", disabled=True)
                else:
                    if st.button("立即执行", key=f"run_{task.id}"):
                        st.session_state[cooldown_key] = now
                        scheduler.run_now(task.id)
                        st.toast(f"已触发任务: {title}")
                        st.rerun()
            with btn_cols[1]:
                # 暂停/恢复按钮
                if task.tracking_enabled:
                    if st.button("暂停", key=f"pause_{task.id}"):
                        store.update_task(task.id, tracking_enabled=False)
                        scheduler.remove_job(task.id)
                        st.toast(f"已暂停任务: {title}")
                        st.rerun()
                else:
                    if st.button("恢复", key=f"resume_{task.id}"):
                        store.update_task(task.id, tracking_enabled=True)
                        updated_task = store.get_task(task.id)
                        if updated_task:
                            scheduler.add_job(updated_task)
                        st.toast(f"已恢复任务: {title}")
                        st.rerun()
            with btn_cols[2]:
                with st.popover("⚙️ 配置", use_container_width=True):
                    with st.form(f"edit_form_{task.id}"):
                        new_interval = st.number_input(
                            "轮询频率(分钟)", min_value=1, max_value=1440,
                            value=task.polling_interval_minutes, key=f"interval_{task.id}"
                        )
                        new_ai = st.checkbox("AI 摘要", value=task.ai_summary_enabled, key=f"ai_{task.id}")
                        new_notif = st.checkbox("通知", value=task.notification_enabled, key=f"notif_{task.id}")
                        new_channels = st.multiselect(
                            "通知渠道", options=["dingtalk", "email"],
                            default=task.notification_channels, key=f"ch_{task.id}"
                        )
                        if st.form_submit_button("保存"):
                            store.update_task(
                                task.id,
                                polling_interval_minutes=int(new_interval),
                                ai_summary_enabled=new_ai,
                                notification_enabled=new_notif,
                                notification_channels=new_channels,
                            )
                            updated = store.get_task(task.id)
                            if updated:
                                scheduler.modify_job(updated)
                            st.toast("配置已保存")
                            st.rerun()
            with btn_cols[3]:
                with st.popover("🗑️ 删除", use_container_width=True):
                    st.warning(f"确定要删除追踪任务「{title}」吗？\n\n⚠️ 此操作将同时删除本地 Git 仓库，不可恢复！")
                    if st.button("确认删除", key=f"confirm_del_{task.id}", type="primary"):
                        scheduler.remove_job(task.id)
                        import shutil
                        cfg = init_config()
                        repo_path = cfg.resolved_repos_dir / task.id
                        if repo_path.exists():
                            shutil.rmtree(repo_path, ignore_errors=True)
                        store.delete_task(task.id)
                        st.toast(f"已删除任务及仓库: {title}")
                        st.rerun()
            with btn_cols[4]:
                if st.button("查看历史", key=f"hist_{task.id}"):
                    st.query_params["view"] = "detail"
                    st.query_params["task"] = task.id
                    st.rerun()

        if container_style:
            st.markdown('</div>', unsafe_allow_html=True)


def _render_sidebar_form(store, scheduler):
    """Render the sidebar form for adding a new tracking task.

    渲染侧边栏的添加任务表单。

    表单字段:
        - 语雀链接（必填，需符合格式）
        - 轮询频率（1-1440 分钟）
        - AI 摘要开关
        - 通知开关
        - 通知渠道选择

    校验规则:
        - URL 必须符合语雀链接格式
        - 不允许重复添加同一 URL

    参数:
        store: StateStore 实例
        scheduler: SchedulerService 实例
    """
    from src.models import TrackingTask

    with st.sidebar:
        st.header("添加追踪任务")

        with st.form("add_task_form", clear_on_submit=True):
            yuque_url = st.text_input("语雀链接", placeholder="https://hellobike.yuque.com/...")
            polling_interval = st.number_input(
                "轮询频率/分钟", min_value=1, max_value=1440, value=30
            )
            ai_summary = st.checkbox("AI 摘要开关", value=True)
            notification = st.checkbox("通知开关", value=False)
            channels = st.multiselect("通知渠道", options=["dingtalk", "email"])

            submitted = st.form_submit_button("提交")

            if submitted:
                # 校验 URL 格式
                if not yuque_url or not YUQUE_URL_REGEX.match(yuque_url.strip()):
                    st.error("请输入有效的语雀文档链接（格式: https://hellobike.yuque.com/...）")
                elif store.exists_by_url(yuque_url.strip()):
                    # 校验是否重复
                    st.error("该链接已被追踪，请勿重复添加。")
                else:
                    # 创建新任务
                    new_task = TrackingTask(
                        id=uuid4().hex[:12],  # 生成 12 位唯一 ID
                        yuque_url=yuque_url.strip(),
                        polling_interval_minutes=int(polling_interval),
                        ai_summary_enabled=ai_summary,
                        notification_enabled=notification,
                        notification_channels=channels,
                        created_at=datetime.utcnow().isoformat(),
                    )
                    store.create_task(new_task)
                    scheduler.add_job(new_task)
                    st.success(f"已添加追踪任务: {yuque_url.strip()}")
                    st.rerun()


# ---------------------------------------------------------------------------
# 任务详情/历史页
# ---------------------------------------------------------------------------


def page_task_detail(task_id: str):
    """Task detail/history page with config editing and commit history.

    任务详情页 - 展示任务信息、配置编辑和提交历史。

    布局:
        - 顶部：任务元数据信息
        - 中部：可展开的配置编辑表单
        - 底部：提交历史列表

    参数:
        task_id: 任务唯一标识符
    """
    store = init_state_store()
    scheduler = init_scheduler()

    task = store.get_task(task_id)
    if task is None:
        st.error(f"任务不存在: {task_id}")
        if st.button("返回首页", key="back_home_notfound"):
            st.query_params.clear()
            st.rerun()
        return

    title = task.document_title or "（尚未拉取）"
    st.title(f"📋 {title}")

    # --- 任务元数据 ---
    st.subheader("任务信息")
    meta_cols = st.columns(2)
    with meta_cols[0]:
        st.markdown(f"**语雀链接:** [{task.yuque_url}]({task.yuque_url})")
        st.markdown(f"**轮询频率:** {task.polling_interval_minutes} 分钟")
        st.markdown(f"**AI 摘要:** {'✅ 开启' if task.ai_summary_enabled else '❌ 关闭'}")
    with meta_cols[1]:
        st.markdown(f"**通知开关:** {'✅ 开启' if task.notification_enabled else '❌ 关闭'}")
        st.markdown(f"**通知渠道:** {', '.join(task.notification_channels) if task.notification_channels else '无'}")
        st.markdown(f"**创建时间:** {format_local_time(task.created_at)}")
        st.markdown(f"**最近状态:** {task.last_status or 'idle'}")

    st.divider()

    # --- 配置编辑表单 ---
    with st.expander("修改配置", expanded=False):
        with st.form(f"edit_task_{task_id}", clear_on_submit=False):
            new_interval = st.number_input(
                "轮询频率/分钟",
                min_value=1,
                max_value=1440,
                value=task.polling_interval_minutes,
            )
            new_ai_summary = st.checkbox(
                "AI 摘要开关",
                value=task.ai_summary_enabled,
            )
            new_notification = st.checkbox(
                "通知开关",
                value=task.notification_enabled,
            )
            new_channels = st.multiselect(
                "通知渠道",
                options=["dingtalk", "email"],
                default=task.notification_channels,
            )
            save_btn = st.form_submit_button("保存")

            if save_btn:
                # 更新任务配置
                store.update_task(
                    task_id,
                    polling_interval_minutes=int(new_interval),
                    ai_summary_enabled=new_ai_summary,
                    notification_enabled=new_notification,
                    notification_channels=new_channels,
                )
                # 同步更新调度器中的轮询频率
                updated_task = store.get_task(task_id)
                if updated_task:
                    scheduler.modify_job(updated_task)
                st.success("配置已保存")
                st.rerun()

    st.divider()

    # --- 提交历史列表 ---
    st.subheader("提交历史")
    commits = store.list_commits(task_id)

    if not commits:
        st.info("暂无提交记录。")
    else:
        for commit in commits:
            with st.container():
                cols = st.columns([2, 1, 3, 2, 1])
                with cols[0]:
                    st.text(format_local_time(commit.committed_at))  # 提交时间
                with cols[1]:
                    st.code(commit.commit_hash[:7], language=None)  # 短哈希
                with cols[2]:
                    # 摘要预览
                    summary = commit.summary_text or ""
                    if summary == "用户未启用 AI 摘要":
                        st.markdown(f"*{summary}*")
                    else:
                        st.text(summary[:80] + ("..." if len(summary) > 80 else ""))
                with cols[3]:
                    # 通知结果徽章
                    if commit.notification_results:
                        badges = []
                        for ch, result in commit.notification_results.items():
                            ok = result.get("ok", False) if isinstance(result, dict) else False
                            badges.append(f"{'✅' if ok else '❌'} {ch}")
                        st.markdown(" ".join(badges))
                    else:
                        st.text("—")
                with cols[4]:
                    # 查看 Diff 按钮
                    if st.button("查看 Diff", key=f"diff_{commit.commit_hash}"):
                        st.query_params["task"] = task_id
                        st.query_params["commit"] = commit.commit_hash
                        st.query_params.pop("view", None)
                        st.rerun()

    st.divider()

    # --- 返回按钮 ---
    if st.button("返回首页", key="back_home_detail"):
        st.query_params.clear()
        st.rerun()


def page_diff_view(task_id: str, commit_hash: str):
    """Diff view page with HTML rendering and download.

    Diff 查看页 - 展示 HTML 可视化 Diff 报告。

    功能:
        - 渲染 diff2html 可视化报告
        - 提供 HTML 报告下载按钮
        - 返回历史页导航

    参数:
        task_id: 任务唯一标识符
        commit_hash: Git commit 完整哈希值
    """
    from src.diff_renderer import DiffRenderer
    from src.repo_manager import RepoManager

    cfg = init_config()
    store = init_state_store()

    task = store.get_task(task_id)
    if task is None:
        st.error(f"任务不存在: {task_id}")
        if st.button("返回首页", key="back_home_diff_notfound"):
            st.query_params.clear()
            st.rerun()
        return

    title = task.document_title or task_id

    # 从提交记录获取提交时间
    commit_record = store.get_commit(task_id, commit_hash)
    committed_at = commit_record.committed_at if commit_record else ""

    st.title(f"📝 Diff — {title}")
    st.caption(f"Commit: `{commit_hash[:7]}` · {format_local_time(committed_at)}")

    # 渲染 Diff HTML 报告
    repo = RepoManager(cfg.resolved_repos_dir)
    renderer = DiffRenderer(
        repo=repo,
        templates_dir=Path("templates"),
        static_dir=Path("static/diff2html"),
        mode=cfg.diff2html_resource_mode,
    )

    try:
        html = renderer.render_html(task_id, commit_hash, title, committed_at)
    except Exception as e:
        st.error(f"Diff 渲染失败: {e}")
        if st.button("返回历史", key="back_detail_diff_error"):
            st.query_params["view"] = "detail"
            st.query_params["task"] = task_id
            st.query_params.pop("commit", None)
            st.rerun()
        return

    # 展示 Diff HTML（使用 iframe 组件）
    components.html(html, height=800, scrolling=True)

    # 下载按钮区域
    dl_cols = st.columns(2)
    filename = renderer.build_filename(task_id, commit_hash)

    with dl_cols[0]:
        st.download_button(
            "📄 下载 HTML 报告",
            data=html,
            file_name=filename,
            mime="text/html",
        )

    with dl_cols[1]:
        # 下载该版本的 Markdown 原文
        from src.repo_manager import RepoManager as _RM
        _repo = _RM(cfg.resolved_repos_dir)
        try:
            _, md_content = _repo.diff_against_parent(task_id, commit_hash)
            md_filename = f"{task_id}_{commit_hash[:7]}.md"
            st.download_button(
                "📝 下载该版本 PRD (.md)",
                data=md_content,
                file_name=md_filename,
                mime="text/markdown",
            )
        except Exception:
            st.caption("（无法获取该版本 Markdown）")

    # 返回按钮
    if st.button("返回历史", key="back_detail_from_diff"):
        st.query_params["view"] = "detail"
        st.query_params["task"] = task_id
        st.query_params.pop("commit", None)
        st.rerun()


def _save_env(config_dict: dict, env_path: str = ".env"):
    """Write config dict to .env file, preserving comment lines.

    将配置字典写入 .env 文件，保留原有注释行（以 # 开头）。

    参数:
        config_dict: 要写入的配置键值对
        env_path: .env 文件路径，默认为项目根目录的 .env
    """
    import json as _json

    env_file = Path(env_path)

    # 读取原有内容，保留注释行
    comment_lines = []
    if env_file.exists():
        with open(env_file, "r", encoding="utf-8") as f:
            for line in f:
                stripped = line.strip()
                if stripped.startswith("#") or stripped == "":
                    comment_lines.append(line.rstrip("\n"))

    # 构建新的 .env 内容
    lines = []
    # 先写入保留的注释行
    for cl in comment_lines:
        lines.append(cl)

    lines.append("")  # 空行分隔

    # 写入配置项
    for key, value in config_dict.items():
        if value is None:
            continue
        # 列表类型转为 JSON 数组格式
        if isinstance(value, list):
            value = _json.dumps(value, ensure_ascii=False)
        # 布尔类型转为小写字符串
        elif isinstance(value, bool):
            value = "true" if value else "false"
        else:
            value = str(value)
        lines.append(f"{key}={value}")

    with open(env_file, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def page_config():
    """Editable system configuration page.

    系统配置页 - 可编辑的设置页面。

    功能:
        - 分组展示所有配置项，支持在 UI 上修改
        - 敏感字段（API Key、Token、密码）使用密码输入框
        - 保存后写回 .env 文件
        - 提供重启应用按钮
    """
    import json as _json

    cfg = init_config()
    raw_cfg = cfg.model_dump()

    # 敏感字段列表
    sensitive_fields = {"llm_api_key", "smtp_password", "dingtalk_webhook_url", "yuque_token", "access_key"}

    # 读取当前 .env 文件中的原始值（用于敏感字段保留逻辑）
    env_path = Path(".env")
    existing_env: dict = {}
    if env_path.exists():
        with open(env_path, "r", encoding="utf-8") as f:
            for line in f:
                stripped = line.strip()
                if stripped and not stripped.startswith("#") and "=" in stripped:
                    k, _, v = stripped.partition("=")
                    existing_env[k.strip().lower()] = v.strip()

    st.title("⚙️ 系统配置")

    with st.form("config_form"):
        # ---- 基础路径 ----
        st.subheader("📁 基础路径")
        data_dir = st.text_input(
            "data_dir（数据存储目录）",
            value=str(raw_cfg.get("data_dir", "./data")),
        )
        repos_dir_val = raw_cfg.get("repos_dir")
        repos_dir = st.text_input(
            "repos_dir（Git 仓库目录）",
            value=str(repos_dir_val) if repos_dir_val else "",
            help="留空则使用 data_dir/repos",
        )
        # 显示解析后的绝对路径
        resolved_repos = str(cfg.resolved_repos_dir.resolve())
        st.caption(f"📍 当前解析后的绝对路径: `{resolved_repos}`")

        # ---- MCP 配置 ----
        st.subheader("🔌 MCP 配置")
        fetch_mode = st.selectbox(
            "fetch_mode（拉取模式）",
            options=["doc_mcp", "yuque_token", "custom_mcp"],
            index=["doc_mcp", "yuque_token", "custom_mcp"].index(raw_cfg.get("fetch_mode", "doc_mcp")),
            help="doc_mcp=公司内部MCP, yuque_token=语雀Token直连, custom_mcp=自定义MCP命令"
        )
        mcp_timeout_sec = st.number_input(
            "mcp_timeout_sec（MCP 超时秒数）",
            min_value=1,
            max_value=600,
            value=int(raw_cfg.get("mcp_timeout_sec", 30)),
        )
        yuque_token = st.text_input(
            "yuque_token（语雀 Token）",
            value="",
            type="password",
            placeholder="已配置" if raw_cfg.get("yuque_token") else "未配置",
        )
        access_key = st.text_input(
            "access_key（公司AI平台密钥，doc_mcp模式必需）",
            value="",
            type="password",
            placeholder="已配置" if raw_cfg.get("access_key") else "未配置",
        )
        yuque_base_url = st.text_input(
            "yuque_base_url（语雀域名）",
            value=raw_cfg.get("yuque_base_url", "https://hellobike.yuque.com"),
            help="企业版如 https://hellobike.yuque.com，公共版为 https://www.yuque.com"
        )
        custom_mcp_command = st.text_input(
            "custom_mcp_command（自定义MCP启动命令）",
            value=" ".join(raw_cfg.get("custom_mcp_command", [])),
            help="仅 custom_mcp 模式使用，如: npx -y @your/mcp-server --stdio"
        )
        custom_mcp_tool_name = st.text_input(
            "custom_mcp_tool_name（自定义MCP工具名）",
            value=raw_cfg.get("custom_mcp_tool_name", "yuque_get_doc"),
            help="仅 custom_mcp 模式使用，自定义 MCP server 的工具名称"
        )

        # ---- LLM 配置 ----
        st.subheader("🤖 LLM 配置")
        llm_provider = st.selectbox(
            "llm_provider（LLM 提供方）",
            options=["qwen", "openai", "azure", "anthropic"],
            index=["qwen", "openai", "azure", "anthropic"].index(raw_cfg.get("llm_provider", "qwen"))
            if raw_cfg.get("llm_provider", "qwen") in ["qwen", "openai", "azure", "anthropic"]
            else 0,
        )
        llm_model = st.text_input(
            "llm_model（LLM 模型）",
            value=raw_cfg.get("llm_model", "qwen-plus"),
        )
        llm_api_key = st.text_input(
            "llm_api_key（LLM API 密钥）",
            value="",
            type="password",
            placeholder="已配置" if raw_cfg.get("llm_api_key") else "未配置",
        )
        llm_base_url = st.text_input(
            "llm_base_url（LLM API 基础 URL）",
            value=raw_cfg.get("llm_base_url") or "",
            help="留空使用默认 URL",
        )
        llm_diff_truncate_chars = st.number_input(
            "llm_diff_truncate_chars（Diff 截断字符数）",
            min_value=1000,
            max_value=200000,
            value=int(raw_cfg.get("llm_diff_truncate_chars", 20000)),
        )
        llm_timeout_sec = st.number_input(
            "llm_timeout_sec（LLM 超时秒数）",
            min_value=1,
            max_value=600,
            value=int(raw_cfg.get("llm_timeout_sec", 60)),
        )
        default_ai_summary_enabled = st.checkbox(
            "default_ai_summary_enabled（默认启用 AI 摘要）",
            value=bool(raw_cfg.get("default_ai_summary_enabled", True)),
        )

        # ---- 调度配置 ----
        st.subheader("⏱️ 调度配置")
        default_polling_interval_minutes = st.number_input(
            "default_polling_interval_minutes（默认轮询间隔/分钟）",
            min_value=1,
            max_value=1440,
            value=int(raw_cfg.get("default_polling_interval_minutes", 30)),
        )

        # ---- 通知配置 ----
        st.subheader("🔔 通知配置")
        dingtalk_webhook_url = st.text_input(
            "dingtalk_webhook_url（钉钉 Webhook）",
            value="",
            type="password",
            placeholder="已配置" if raw_cfg.get("dingtalk_webhook_url") else "未配置",
        )
        smtp_host = st.text_input(
            "smtp_host（SMTP 服务器）",
            value=raw_cfg.get("smtp_host") or "",
        )
        smtp_port = st.number_input(
            "smtp_port（SMTP 端口）",
            min_value=1,
            max_value=65535,
            value=int(raw_cfg.get("smtp_port", 465)),
        )
        smtp_username = st.text_input(
            "smtp_username（SMTP 用户名）",
            value=raw_cfg.get("smtp_username") or "",
        )
        smtp_password = st.text_input(
            "smtp_password（SMTP 密码）",
            value="",
            type="password",
            placeholder="已配置" if raw_cfg.get("smtp_password") else "未配置",
        )
        smtp_sender = st.text_input(
            "smtp_sender（发件人地址）",
            value=raw_cfg.get("smtp_sender") or "",
        )
        smtp_recipients_val = raw_cfg.get("smtp_recipients", [])
        smtp_recipients = st.text_input(
            "smtp_recipients（收件人列表，逗号分隔）",
            value=", ".join(smtp_recipients_val) if smtp_recipients_val else "",
            help="多个收件人用逗号分隔，如: a@b.com, c@d.com",
        )
        default_channels_val = raw_cfg.get("default_notification_channels", [])
        default_notification_channels = st.text_input(
            "default_notification_channels（默认通知渠道，逗号分隔）",
            value=", ".join(default_channels_val) if default_channels_val else "",
            help="可选值: dingtalk, email（逗号分隔）",
        )

        # ---- Diff 渲染 ----
        st.subheader("🎨 Diff 渲染")
        diff2html_resource_mode = st.selectbox(
            "diff2html_resource_mode（资源加载模式）",
            options=["cdn", "embedded"],
            index=["cdn", "embedded"].index(raw_cfg.get("diff2html_resource_mode", "cdn"))
            if raw_cfg.get("diff2html_resource_mode", "cdn") in ["cdn", "embedded"]
            else 0,
        )

        # ---- 其他 ----
        st.subheader("🔧 其他")
        ui_base_url = st.text_input(
            "ui_base_url（UI 基础 URL）",
            value=raw_cfg.get("ui_base_url", "http://localhost:8501"),
        )
        log_level = st.selectbox(
            "log_level（日志级别）",
            options=["DEBUG", "INFO", "WARNING", "ERROR"],
            index=["DEBUG", "INFO", "WARNING", "ERROR"].index(raw_cfg.get("log_level", "INFO"))
            if raw_cfg.get("log_level", "INFO") in ["DEBUG", "INFO", "WARNING", "ERROR"]
            else 1,
        )

        # ---- 保存按钮 ----
        submitted = st.form_submit_button("💾 保存配置")

    if submitted:
        # 构建要写入的配置字典
        new_config = {}

        # 基础路径
        if data_dir and data_dir != "./data":
            new_config["data_dir"] = data_dir
        if repos_dir:
            new_config["repos_dir"] = repos_dir

        # MCP 配置
        new_config["fetch_mode"] = fetch_mode
        new_config["mcp_timeout_sec"] = int(mcp_timeout_sec)
        new_config["yuque_base_url"] = yuque_base_url
        if custom_mcp_command.strip():
            new_config["custom_mcp_command"] = custom_mcp_command.strip().split()
        new_config["custom_mcp_tool_name"] = custom_mcp_tool_name
        # 敏感字段：仅在用户输入了新值时覆盖
        if yuque_token and yuque_token.strip():
            new_config["yuque_token"] = yuque_token.strip()
        elif existing_env.get("yuque_token"):
            new_config["yuque_token"] = existing_env["yuque_token"]
        if access_key and access_key.strip():
            new_config["ACCESS_KEY"] = access_key.strip()
        elif existing_env.get("access_key"):
            new_config["ACCESS_KEY"] = existing_env["access_key"]

        # LLM 配置
        new_config["llm_provider"] = llm_provider
        new_config["llm_model"] = llm_model
        if llm_api_key and llm_api_key.strip():
            new_config["llm_api_key"] = llm_api_key.strip()
        elif existing_env.get("llm_api_key"):
            new_config["llm_api_key"] = existing_env["llm_api_key"]
        if llm_base_url:
            new_config["llm_base_url"] = llm_base_url
        new_config["llm_diff_truncate_chars"] = int(llm_diff_truncate_chars)
        new_config["llm_timeout_sec"] = int(llm_timeout_sec)
        new_config["default_ai_summary_enabled"] = default_ai_summary_enabled

        # 调度配置
        new_config["default_polling_interval_minutes"] = int(default_polling_interval_minutes)

        # 通知配置
        if dingtalk_webhook_url and dingtalk_webhook_url.strip():
            new_config["dingtalk_webhook_url"] = dingtalk_webhook_url.strip()
        elif existing_env.get("dingtalk_webhook_url"):
            new_config["dingtalk_webhook_url"] = existing_env["dingtalk_webhook_url"]
        if smtp_host:
            new_config["smtp_host"] = smtp_host
        new_config["smtp_port"] = int(smtp_port)
        if smtp_username:
            new_config["smtp_username"] = smtp_username
        if smtp_password and smtp_password.strip():
            new_config["smtp_password"] = smtp_password.strip()
        elif existing_env.get("smtp_password"):
            new_config["smtp_password"] = existing_env["smtp_password"]
        if smtp_sender:
            new_config["smtp_sender"] = smtp_sender
        # 列表字段：逗号分隔转为列表
        if smtp_recipients.strip():
            new_config["smtp_recipients"] = [
                s.strip() for s in smtp_recipients.split(",") if s.strip()
            ]
        if default_notification_channels.strip():
            new_config["default_notification_channels"] = [
                s.strip() for s in default_notification_channels.split(",") if s.strip()
            ]

        # Diff 渲染
        new_config["diff2html_resource_mode"] = diff2html_resource_mode

        # 其他
        new_config["ui_base_url"] = ui_base_url
        new_config["log_level"] = log_level

        # 写入 .env 文件
        _save_env(new_config)
        st.success("配置已保存，重启应用后生效")

    # 重启按钮（放在 form 外部）
    if st.button("🔄 重启应用", key="restart_app"):
        st.cache_resource.clear()
        st.rerun()

    st.divider()

    # 返回按钮
    if st.button("返回首页", key="back_home_config"):
        st.query_params.clear()
        st.rerun()


# ---------------------------------------------------------------------------
# 入口
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    main()
else:
    # 当被 streamlit 导入时（streamlit run app.py），也执行 main
    main()
