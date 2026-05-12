"""Unit tests for src/scheduler.py — SchedulerService."""

import time
from unittest.mock import MagicMock, patch

import pytest

from src.models import TrackingTask
from src.scheduler import SchedulerService, get_scheduler_service


@pytest.fixture
def mock_watcher():
    """Create a mock Watcher instance."""
    return MagicMock()


@pytest.fixture
def scheduler(mock_watcher):
    """Create a SchedulerService and ensure it shuts down after the test."""
    svc = SchedulerService(mock_watcher)
    yield svc
    svc.shutdown()


@pytest.fixture
def sample_task():
    """Create a sample TrackingTask."""
    return TrackingTask(
        id="task-001",
        yuque_url="https://hellobike.yuque.com/group/book/doc1",
        polling_interval_minutes=5,
    )


class TestSchedulerServiceStartup:
    """Tests for scheduler startup and running state."""

    def test_scheduler_starts_and_is_running(self, scheduler):
        """SchedulerService starts and reports running=True."""
        assert scheduler.running is True


class TestAddJob:
    """Tests for add_job method."""

    def test_add_job_registers_a_job(self, scheduler, sample_task):
        """add_job registers a job that can be found by the scheduler."""
        scheduler.add_job(sample_task)

        job = scheduler._sched.get_job(f"task-{sample_task.id}")
        assert job is not None
        assert job.id == f"task-{sample_task.id}"


class TestModifyJob:
    """Tests for modify_job method."""

    def test_modify_job_changes_interval(self, scheduler, sample_task):
        """modify_job changes the polling interval of an existing job."""
        scheduler.add_job(sample_task)

        # Modify the task's interval
        sample_task.polling_interval_minutes = 10
        scheduler.modify_job(sample_task)

        job = scheduler._sched.get_job(f"task-{sample_task.id}")
        assert job is not None
        # The interval trigger should reflect the new interval
        assert job.trigger.interval.total_seconds() == 10 * 60

    def test_modify_job_adds_if_not_exists(self, scheduler, sample_task):
        """modify_job adds the job if it doesn't already exist."""
        scheduler.modify_job(sample_task)

        job = scheduler._sched.get_job(f"task-{sample_task.id}")
        assert job is not None


class TestRemoveJob:
    """Tests for remove_job method."""

    def test_remove_job_removes_existing_job(self, scheduler, sample_task):
        """remove_job removes a previously added job."""
        scheduler.add_job(sample_task)
        scheduler.remove_job(sample_task.id)

        job = scheduler._sched.get_job(f"task-{sample_task.id}")
        assert job is None

    def test_remove_job_no_error_if_not_exists(self, scheduler):
        """remove_job does not raise if the job doesn't exist."""
        # Should not raise
        scheduler.remove_job("nonexistent-task")


class TestRunNow:
    """Tests for run_now method."""

    def test_run_now_triggers_immediate_execution(self, scheduler, mock_watcher):
        """run_now triggers the watcher.run_once for the given task_id."""
        scheduler.run_now("task-001")

        # Give APScheduler time to process the job
        time.sleep(0.5)

        mock_watcher.run_once.assert_called_with("task-001")


class TestShutdown:
    """Tests for shutdown method."""

    def test_shutdown_stops_scheduler(self, mock_watcher):
        """shutdown stops the scheduler so running becomes False."""
        svc = SchedulerService(mock_watcher)
        assert svc.running is True

        svc.shutdown()
        assert svc.running is False

    def test_shutdown_idempotent(self, mock_watcher):
        """Calling shutdown multiple times does not raise."""
        svc = SchedulerService(mock_watcher)
        svc.shutdown()
        # Second call should not raise
        svc.shutdown()


class TestRunCatchesExceptions:
    """Tests for _run exception handling."""

    def test_run_catches_watcher_exceptions(self, scheduler, mock_watcher):
        """_run catches exceptions from watcher.run_once without propagating."""
        mock_watcher.run_once.side_effect = RuntimeError("Something went wrong")

        # Should not raise
        scheduler._run("task-001")

        mock_watcher.run_once.assert_called_once_with("task-001")


class TestGetSchedulerService:
    """Tests for the factory function."""

    def test_get_scheduler_service_creates_and_registers(self, mock_watcher):
        """get_scheduler_service creates a service and registers all tasks."""
        tasks = [
            TrackingTask(
                id="t1",
                yuque_url="https://hellobike.yuque.com/g/b/d1",
                polling_interval_minutes=5,
            ),
            TrackingTask(
                id="t2",
                yuque_url="https://hellobike.yuque.com/g/b/d2",
                polling_interval_minutes=10,
            ),
        ]

        svc = get_scheduler_service(mock_watcher, tasks)
        try:
            assert svc.running is True
            assert svc._sched.get_job("task-t1") is not None
            assert svc._sched.get_job("task-t2") is not None
        finally:
            svc.shutdown()
