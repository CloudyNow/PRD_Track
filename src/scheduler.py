"""Scheduler — APScheduler 封装与任务调度管理。

基于 BackgroundScheduler 实现定时调度，配置 max_instances=1、coalesce=True、
misfire_grace_time=30 实现 skip_overlap 行为。
"""

# 模块说明：任务调度器
# 基于 APScheduler 的 BackgroundScheduler 实现定时任务调度。
# 核心特性：
# - max_instances=1: 同一任务同时只允许一个实例运行（防止重叠）
# - coalesce=True: 多次错过的执行合并为一次
# - misfire_grace_time=30: 错过执行的宽限时间为 30 秒
# - 支持动态添加、修改、删除调度任务
# - 支持立即触发执行（非阻塞）
# - 进程退出时自动优雅关闭调度器

from __future__ import annotations

import atexit
import logging
from datetime import datetime
from uuid import uuid4

from apscheduler.executors.pool import ThreadPoolExecutor
from apscheduler.schedulers.background import BackgroundScheduler

from src.models import TrackingTask
from src.watcher import Watcher

logger = logging.getLogger(__name__)


class SchedulerService:
    """APScheduler wrapper with task management.

    Configured with max_instances=1, coalesce=True, misfire_grace_time=30
    to implement skip_overlap behavior.
    """

    # 调度服务 - APScheduler 的业务封装
    # 职责：
    # - 管理所有追踪任务的定时调度
    # - 提供任务的注册、修改、删除、立即执行接口
    # - 确保同一任务不会并发执行（skip_overlap）
    # - 进程退出时自动优雅关闭

    def __init__(self, watcher: Watcher, max_instances: int = 1) -> None:
        """初始化调度服务。

        参数:
            watcher: Watcher 实例（用于执行实际的追踪流程）
            max_instances: 同一任务的最大并发实例数（默认 1）
        """
        # 创建后台调度器，配置线程池和任务默认参数
        self._sched = BackgroundScheduler(
            executors={"default": ThreadPoolExecutor(8)},  # 8 线程的执行器池
            job_defaults={
                "coalesce": True,  # 合并错过的执行
                "max_instances": max_instances,  # 同一任务最大并发数
                "misfire_grace_time": 30,  # 错过执行的宽限时间（秒）
            },
        )
        self._sched.start()  # 启动调度器
        self._watcher = watcher
        # 注册进程退出时的清理钩子
        atexit.register(self.shutdown)

    @property
    def running(self) -> bool:
        """调度器是否正在运行。"""
        return self._sched.running

    def register_all(self, tasks: list[TrackingTask]) -> None:
        """Register all existing tasks on startup.

        启动时注册所有已有任务的调度。
        仅为 tracking_enabled=True 的任务注册 job。

        参数:
            tasks: 所有已有的追踪任务列表
        """
        for task in tasks:
            if task.tracking_enabled:
                self.add_job(task)

    def add_job(self, task: TrackingTask) -> None:
        """Add or replace a scheduled job for a task.

        为任务添加或替换定时调度。
        使用 interval 触发器，按任务配置的轮询频率执行。

        参数:
            task: 追踪任务实例
        """
        self._sched.add_job(
            func=self._run,
            args=[task.id],
            id=f"task-{task.id}",  # 使用固定 ID 格式，便于后续管理
            trigger="interval",
            minutes=task.polling_interval_minutes,
            replace_existing=True,  # 已存在则替换
        )

    def modify_job(self, task: TrackingTask) -> None:
        """Update the polling frequency for an existing task.

        修改已有任务的轮询频率。
        若任务不存在则自动添加。

        参数:
            task: 更新后的追踪任务实例
        """
        try:
            self._sched.reschedule_job(
                f"task-{task.id}",
                trigger="interval",
                minutes=task.polling_interval_minutes,
            )
        except Exception:
            # 任务不存在时，直接添加
            self.add_job(task)

    def remove_job(self, task_id: str) -> None:
        """Remove a scheduled job for a task.

        移除任务的定时调度。

        参数:
            task_id: 任务唯一标识符
        """
        try:
            self._sched.remove_job(f"task-{task_id}")
        except Exception:
            pass  # 任务可能不存在，静默处理

    def run_now(self, task_id: str) -> None:
        """Trigger immediate execution of a task (non-blocking).

        立即触发一次任务执行（非阻塞）。
        使用 date 触发器和唯一 ID，不影响已有的定时调度。

        参数:
            task_id: 任务唯一标识符
        """
        self._sched.add_job(
            func=self._run_manual,
            args=[task_id],
            id=f"task-{task_id}-manual-{uuid4().hex[:8]}",  # 唯一 ID 避免冲突
            trigger="date",
            run_date=datetime.now(),
        )

    def _run(self, task_id: str) -> None:
        """自动轮询触发的执行（检查 tracking_enabled，失败后 30 秒再试一轮）。"""
        import time

        try:
            # 自动轮询时检查是否暂停
            task = self._watcher._state.get_task(task_id)
            if task and not task.tracking_enabled:
                logger.info("任务 %s 已暂停，跳过自动轮询", task_id, extra={"task_id": task_id})
                return

            # 第一轮执行
            result = self._watcher.run_once(task_id)

            # 如果第一轮失败（fetch 类错误），等 30 秒再试一轮
            if result in ("fetch_error", "fetch_timeout"):
                logger.info(
                    "任务 %s 第一轮拉取失败(%s)，30 秒后重试第二轮",
                    task_id, result, extra={"task_id": task_id}
                )
                time.sleep(30)
                self._watcher.run_once(task_id)

        except Exception as e:
            logger.exception(
                "Task %s execution failed: %s", task_id, e, extra={"task_id": task_id}
            )

    def _run_manual(self, task_id: str) -> None:
        """手动触发的执行（不检查 tracking_enabled，始终执行）。"""
        try:
            self._watcher.run_once(task_id)
        except Exception as e:
            logger.exception(
                "Task %s manual execution failed: %s", task_id, e, extra={"task_id": task_id}
            )

    def shutdown(self) -> None:
        """Gracefully shut down the scheduler.

        优雅关闭调度器（不等待正在执行的任务完成）。
        """
        if self._sched.running:
            self._sched.shutdown(wait=False)


def get_scheduler_service(
    watcher: Watcher, tasks: list[TrackingTask]
) -> SchedulerService:
    """Factory function to be wrapped with @st.cache_resource in app.py.

    调度服务工厂函数 - 用于 Streamlit 的 @st.cache_resource 缓存。

    创建 SchedulerService 实例，注册所有已有任务，并返回。
    确保整个 Streamlit 应用生命周期内只有一个调度器实例。

    参数:
        watcher: Watcher 实例
        tasks: 所有已有的追踪任务列表

    返回:
        初始化完成的 SchedulerService 实例
    """
    svc = SchedulerService(watcher)
    svc.register_all(tasks)
    return svc
