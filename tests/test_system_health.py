"""Tests for the shared internal health checks and their 60 s cached variant."""

import asyncio
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from jidou.services import system_health

_OK: dict[str, Any] = {"ok": True, "latency_ms": 0.1}


@pytest.fixture(autouse=True)
def _fresh_cache() -> Iterator[None]:
    system_health._reset_cache_for_tests()
    yield
    system_health._reset_cache_for_tests()


def _db_session() -> AsyncMock:
    session = AsyncMock()
    result = MagicMock()
    result.scalar_one_or_none.return_value = "rev1"
    session.execute = AsyncMock(return_value=result)
    return session


def _services(redis_ok: bool = True) -> dict[str, dict[str, Any]]:
    return {"database": dict(_OK), "redis": {**_OK, "ok": redis_ok}, "celery": dict(_OK)}


def _celery(pong: Any = None) -> MagicMock:
    celery = MagicMock()
    celery.control.inspect.return_value.ping.return_value = pong or {"w1@h": {}}
    return celery


def _settings(redis_url: str | None = "redis://localhost:6379/0") -> MagicMock:
    s = MagicMock()
    s.redis_url = redis_url
    s.tmdb_api_key = "key"
    s.sftp_host = "sftp.example.com"
    s.llm_provider = "none"
    s.llm_model = ""
    return s


async def test_cache_hit_within_ttl_does_not_recompute() -> None:
    compute = AsyncMock(return_value=_services())
    with patch.object(system_health, "run_internal_checks", compute):
        first = await system_health.get_cached_internal_health(_db_session())
        second = await system_health.get_cached_internal_health(_db_session())

    assert compute.await_count == 1
    assert second.checked_at == first.checked_at
    assert second.services == first.services


async def test_cache_miss_after_ttl_recomputes(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = [datetime(2026, 12, 6, 12, 0, tzinfo=UTC)]
    monkeypatch.setattr(system_health, "_now", lambda: clock[0])
    compute = AsyncMock(return_value=_services())
    with patch.object(system_health, "run_internal_checks", compute):
        await system_health.get_cached_internal_health(_db_session(), ttl_seconds=60)
        clock[0] += timedelta(seconds=61)
        again = await system_health.get_cached_internal_health(_db_session(), ttl_seconds=60)

    assert compute.await_count == 2
    assert again.checked_at == clock[0]


async def test_concurrent_calls_share_one_computation() -> None:
    async def slow(*_a: Any, **_k: Any) -> dict[str, dict[str, Any]]:
        await asyncio.sleep(0.05)
        return _services()

    compute = AsyncMock(side_effect=slow)
    with patch.object(system_health, "run_internal_checks", compute):
        results = await asyncio.gather(
            *(system_health.get_cached_internal_health(_db_session()) for _ in range(3))
        )

    assert compute.await_count == 1
    assert len({r.checked_at for r in results}) == 1


async def test_result_with_redis_down_is_not_cached() -> None:
    compute = AsyncMock(return_value=_services(redis_ok=False))
    with patch.object(system_health, "run_internal_checks", compute):
        await system_health.get_cached_internal_health(_db_session())
        await system_health.get_cached_internal_health(_db_session())

    assert compute.await_count == 2


async def test_cached_variant_asks_to_skip_worker_ping() -> None:
    compute = AsyncMock(return_value=_services())
    with patch.object(system_health, "run_internal_checks", compute):
        await system_health.get_cached_internal_health(_db_session())

    assert compute.await_args.kwargs == {"skip_worker_ping_if_redis_down": True}


async def test_redis_down_skips_worker_ping() -> None:
    celery = _celery()
    with (
        patch.object(system_health, "settings", _settings()),
        patch.object(system_health, "celery_app", celery),
        patch.object(
            system_health, "ping_redis", AsyncMock(side_effect=ConnectionError("refused"))
        ),
    ):
        services = await system_health.run_internal_checks(
            _db_session(), skip_worker_ping_if_redis_down=True
        )

    celery.control.inspect.assert_not_called()
    assert services["redis"]["ok"] is False
    assert services["celery"]["ok"] is False
    assert "Redis" in services["celery"]["error"]


async def test_skip_flag_false_still_pings_celery() -> None:
    celery = _celery()
    with (
        patch.object(system_health, "settings", _settings()),
        patch.object(system_health, "celery_app", celery),
        patch.object(
            system_health, "ping_redis", AsyncMock(side_effect=ConnectionError("refused"))
        ),
    ):
        services = await system_health.run_internal_checks(_db_session())

    celery.control.inspect.assert_called_once()
    assert services["celery"]["ok"] is True
    assert list(services) == ["database", "redis", "celery", "tmdb", "sftp", "llm"]


async def test_failed_database_probe_rolls_back_the_session() -> None:
    """A failed probe must not leave the request session in an aborted transaction."""
    db = _db_session()
    db.execute = AsyncMock(side_effect=RuntimeError("connection reset"))
    db.rollback = AsyncMock()
    with (
        patch.object(system_health, "settings", _settings()),
        patch.object(system_health, "celery_app", _celery()),
        patch.object(system_health, "ping_redis", AsyncMock(return_value=None)),
    ):
        services = await system_health.run_internal_checks(db)

    assert services["database"]["ok"] is False
    db.rollback.assert_awaited_once()
