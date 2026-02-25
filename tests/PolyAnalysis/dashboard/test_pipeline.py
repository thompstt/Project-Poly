import asyncio
import os
import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from PolyAnalysis.dashboard.pipeline import PipelineManager
from PolyAnalysis.config import Config


@pytest.fixture
def config():
    return Config(db_path=":memory:")


@pytest.mark.asyncio
async def test_start_creates_collectors(config):
    manager = PipelineManager(config)
    await manager.start()
    assert manager.is_running
    assert manager.collector_active
    assert manager.snapshot_active
    await manager.stop()


@pytest.mark.asyncio
async def test_stop_shuts_down_gracefully(config):
    manager = PipelineManager(config)
    await manager.start()
    await manager.stop()
    assert not manager.is_running
    assert not manager.collector_active
    assert not manager.snapshot_active


@pytest.mark.asyncio
async def test_status_reports_collector_states(config):
    manager = PipelineManager(config)
    status = manager.status()
    assert status["pipeline_running"] is False
    assert status["mode"] == "stopped"

    await manager.start()
    status = manager.status()
    assert status["pipeline_running"] is True
    assert status["mode"] == "managed"
    assert "price_collector" in status
    assert "snapshot" in status
    await manager.stop()


@pytest.mark.asyncio
async def test_lockfile_detection(config, tmp_path):
    lockfile = tmp_path / "pipeline.lock"
    lockfile.write_text(str(os.getpid()))
    manager = PipelineManager(config, lockfile_path=lockfile)
    await manager.start()
    status = manager.status()
    assert status["mode"] == "external"
    await manager.stop()


@pytest.mark.asyncio
async def test_stale_lockfile_removed(config, tmp_path):
    lockfile = tmp_path / "pipeline.lock"
    lockfile.write_text("99999999")  # PID that doesn't exist
    manager = PipelineManager(config, lockfile_path=lockfile)
    assert manager._is_lock_stale()
    # start() should remove stale lock and proceed to managed mode
    await manager.start()
    status = manager.status()
    assert status["mode"] == "managed"
    await manager.stop()


# --- Pipeline health state tracking tests ---


def test_pipeline_health_default_stopped():
    config = Config(db_path=":memory:")
    manager = PipelineManager(config)
    assert manager.pipeline_health == "stopped"


def test_pipeline_health_tracks_errors():
    config = Config(db_path=":memory:")
    manager = PipelineManager(config)
    manager._is_running = True
    assert manager.pipeline_health == "healthy"

    manager.record_collection_result(2, [{"market_id": "m1", "error": "timeout"}])
    assert manager.pipeline_health == "degraded"
    assert manager._consecutive_error_runs == 1
    assert len(manager._recent_errors) == 1


def test_pipeline_health_error_after_three_consecutive():
    config = Config(db_path=":memory:")
    manager = PipelineManager(config)
    manager._is_running = True
    for _ in range(3):
        manager.record_collection_result(0, [{"market_id": "m1", "error": "fail"}])
    assert manager.pipeline_health == "error"
    assert manager._consecutive_error_runs == 3


def test_pipeline_health_recovers():
    config = Config(db_path=":memory:")
    manager = PipelineManager(config)
    manager._is_running = True
    manager.record_collection_result(0, [{"market_id": "m1", "error": "fail"}])
    assert manager.pipeline_health == "degraded"
    manager.record_collection_result(2, [])
    assert manager.pipeline_health == "healthy"
    assert manager._consecutive_error_runs == 0
    assert manager._consecutive_clean_runs == 1


def test_recent_errors_ring_buffer():
    config = Config(db_path=":memory:")
    manager = PipelineManager(config)
    manager._is_running = True
    manager._max_error_history = 5
    for i in range(10):
        manager.record_collection_result(0, [{"market_id": f"m{i}", "error": f"err{i}"}])
    assert len(manager._recent_errors) == 5
    assert manager._recent_errors[0]["market_id"] == "m5"


def test_record_fatal_error():
    config = Config(db_path=":memory:")
    manager = PipelineManager(config)
    manager._is_running = True
    manager.record_fatal_error("Gamma API down")
    assert manager.pipeline_health == "degraded"
    assert len(manager._recent_errors) == 1
    assert manager._recent_errors[0]["market_id"] == "ALL"
