"""Unit tests for the dashboard issues service and route (no database)."""

from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from jidou.database import get_session
from jidou.main import app
from jidou.schemas.issues_schema import (
    FailedTaskIssues,
    FileIssues,
    IssuesResponse,
    MissingEpisodeIssues,
    OrphanIssues,
    ScheduleIssues,
    ServiceIssues,
    ShowIssues,
)
from jidou.services import dashboard_issues
from jidou.services.dashboard_issues import DashboardIssues
from jidou.services.data_quality import ShowDataQuality
from jidou.services.settings_service import (
    ISSUES_FAILED_TASKS_ENABLED,
    ISSUES_FILES_ENABLED,
    ISSUES_MISSING_EPISODES_ENABLED,
    ISSUES_ORPHANS_ENABLED,
    ISSUES_SCHEDULES_ENABLED,
    ISSUES_SERVICES_ENABLED,
    ISSUES_SHOWS_ENABLED,
    METADATA_REFRESH_ENABLED,
)
from jidou.services.system_health import CachedHealth

_NOW = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)

# response field -> (settings key, private collector method)
_KINDS = {
    "files": (ISSUES_FILES_ENABLED, "_files"),
    "shows": (ISSUES_SHOWS_ENABLED, "_shows"),
    "missing_episodes": (ISSUES_MISSING_EPISODES_ENABLED, "_missing_episodes"),
    "orphans": (ISSUES_ORPHANS_ENABLED, "_orphans"),
    "failed_tasks": (ISSUES_FAILED_TASKS_ENABLED, "_failed_tasks"),
    "services": (ISSUES_SERVICES_ENABLED, "_services"),
    "schedules": (ISSUES_SCHEDULES_ENABLED, "_schedules"),
}


def _values(**on: bool) -> dict[str, Any]:
    """Settings values with every kind off except those named in *on*."""
    values: dict[str, Any] = {key: False for key, _ in _KINDS.values()}
    values[METADATA_REFRESH_ENABLED] = False
    for field, enabled in on.items():
        values[_KINDS[field][0]] = enabled
    return values


@pytest.fixture
def patch_settings() -> Iterator[Callable[[dict[str, Any]], None]]:
    """Patch ``get_all_settings`` inside the service for one test."""
    patcher = patch.object(dashboard_issues, "get_all_settings", AsyncMock())

    def install(values: dict[str, Any]) -> None:
        dashboard_issues.get_all_settings.return_value = values  # type: ignore[attr-defined]

    patcher.start()
    yield install
    patcher.stop()


async def test_all_kinds_off_returns_all_none_and_runs_nothing(
    monkeypatch: pytest.MonkeyPatch, patch_settings: Callable[[dict[str, Any]], None]
) -> None:
    patch_settings(_values())
    for _, method in _KINDS.values():
        monkeypatch.setattr(
            DashboardIssues, method, AsyncMock(side_effect=AssertionError(f"{method} ran"))
        )
    session = AsyncMock()

    result = await DashboardIssues(session).collect()

    assert result == IssuesResponse()
    session.scalar.assert_not_called()
    session.execute.assert_not_called()


_SAMPLES: dict[str, Any] = {
    "files": FileIssues(unmatched=1, errored=2),
    "shows": ShowIssues(total=1, no_path=1, no_content_type=0, no_episodes=0),
    "missing_episodes": MissingEpisodeIssues(episodes=3, shows=1),
    "orphans": OrphanIssues(records=4),
    "failed_tasks": FailedTaskIssues(count=1, latest_type="sync", latest_at=_NOW),
    "services": ServiceIssues(failing=[], checked_at=_NOW),
    "schedules": ScheduleIssues(off=["sync"]),
}


@pytest.mark.parametrize("field", list(_KINDS))
async def test_only_enabled_kind_is_collected(
    field: str,
    monkeypatch: pytest.MonkeyPatch,
    patch_settings: Callable[[dict[str, Any]], None],
) -> None:
    patch_settings(_values(**{field: True}))
    mocks = {}
    for name, (_, method) in _KINDS.items():
        mocks[name] = AsyncMock(return_value=_SAMPLES[name])
        monkeypatch.setattr(DashboardIssues, method, mocks[name])

    result = await DashboardIssues(AsyncMock()).collect()

    assert {n for n, m in mocks.items() if m.await_count} == {field}
    assert getattr(result, field) == _SAMPLES[field]
    assert all(getattr(result, k) is None for k in _KINDS if k != field)


@pytest.mark.parametrize(
    ("sync", "rss", "metadata", "expected"),
    [
        (True, True, True, []),
        (False, True, True, ["sync"]),
        (True, False, True, ["rss_import"]),
        (True, True, False, ["metadata_refresh"]),
        (False, False, True, ["sync", "rss_import"]),
        (False, True, False, ["sync", "metadata_refresh"]),
        (True, False, False, ["rss_import", "metadata_refresh"]),
        (False, False, False, ["sync", "rss_import", "metadata_refresh"]),
    ],
)
async def test_schedules_lists_only_switched_off(
    sync: bool,
    rss: bool,
    metadata: bool,
    expected: list[str],
    patch_settings: Callable[[dict[str, Any]], None],
) -> None:
    values = _values(schedules=True)
    values[METADATA_REFRESH_ENABLED] = metadata
    patch_settings(values)
    env = MagicMock(sync_schedule_enabled=sync, rss_import_schedule_enabled=rss)

    with patch.object(dashboard_issues, "settings", env):
        result = await DashboardIssues(AsyncMock()).collect()

    assert result.schedules is not None
    assert result.schedules.off == expected


async def test_services_lists_failures_with_errors(
    patch_settings: Callable[[dict[str, Any]], None],
) -> None:
    patch_settings(_values(services=True))
    health = CachedHealth(
        services={
            "database": {"ok": True, "latency_ms": 1.0},
            "redis": {"ok": False, "latency_ms": 0.0, "error": "refused"},
            "celery": {"ok": False, "latency_ms": 0.0, "error": "Skipped: Redis is unreachable"},
            "sftp": {"ok": False, "configured": False, "error": "SFTP_HOST not set"},
        },
        checked_at=_NOW,
    )

    with patch.object(
        dashboard_issues, "get_cached_internal_health", AsyncMock(return_value=health)
    ):
        result = await DashboardIssues(AsyncMock()).collect()

    assert result.services is not None
    assert [(f.name, f.error) for f in result.services.failing] == [
        ("redis", "refused"),
        ("celery", "Skipped: Redis is unreachable"),
        ("sftp", "SFTP_HOST not set"),
    ]
    assert result.services.checked_at == _NOW


async def test_shows_maps_data_quality_counts(
    patch_settings: Callable[[dict[str, Any]], None],
) -> None:
    patch_settings(_values(shows=True))
    dq = ShowDataQuality(total=5, no_path=2, no_content_type=3, no_episodes=4, orphan=1)

    with patch.object(dashboard_issues, "count_show_data_quality", AsyncMock(return_value=dq)):
        result = await DashboardIssues(AsyncMock()).collect()

    assert result.shows is not None
    assert (
        result.shows.total,
        result.shows.no_path,
        result.shows.no_content_type,
        result.shows.no_episodes,
    ) == (5, 2, 3, 4)


async def test_empty_database_is_all_zero(
    patch_settings: Callable[[dict[str, Any]], None],
) -> None:
    patch_settings(_values(files=True, missing_episodes=True, orphans=True, failed_tasks=True))
    session = AsyncMock()
    session.scalar.return_value = None
    executed = MagicMock()
    executed.one.return_value = (0, 0)
    executed.first.return_value = None
    session.execute.return_value = executed

    result = await DashboardIssues(session).collect()

    assert result.files == FileIssues(unmatched=0, errored=0)
    assert result.missing_episodes is not None
    assert (result.missing_episodes.episodes, result.missing_episodes.shows) == (0, 0)
    assert result.orphans is not None
    assert result.orphans.records == 0
    assert result.failed_tasks is not None
    assert (result.failed_tasks.count, result.failed_tasks.latest_type) == (0, None)
    assert result.failed_tasks.latest_at is None


@pytest.fixture
def client() -> Iterator[TestClient]:
    async def override() -> Any:
        yield AsyncMock()

    app.dependency_overrides[get_session] = override
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_route_returns_null_for_switched_off_kinds(client: TestClient) -> None:
    fake = MagicMock()
    fake.collect = AsyncMock(return_value=IssuesResponse(files=FileIssues(unmatched=2, errored=1)))
    with patch("jidou.api.routes.admin.DashboardIssues", return_value=fake):
        response = client.get("/api/admin/issues")

    assert response.status_code == 200
    body = response.json()
    assert body["files"] == {"unmatched": 2, "errored": 1}
    assert [k for k, v in body.items() if v is None] == [
        "shows",
        "missing_episodes",
        "orphans",
        "failed_tasks",
        "services",
        "schedules",
    ]
