"""API routes for runtime-configurable application settings."""

import logging
from typing import Any, Final

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from jidou.database import get_session
from jidou.schemas.settings_schema import AppSettingsPatch, AppSettingsRead
from jidou.services.settings_service import (
    CALENDAR_ENABLED,
    DASHBOARD_PAGE_ENABLED,
    DISCOVER_ENABLED,
    ISSUES_FAILED_TASKS_ENABLED,
    ISSUES_FILES_ENABLED,
    ISSUES_MISSING_EPISODES_ENABLED,
    ISSUES_ORPHANS_ENABLED,
    ISSUES_SCHEDULES_ENABLED,
    ISSUES_SERVICES_ENABLED,
    ISSUES_SHOWS_ENABLED,
    METADATA_REFRESH_ENABLED,
    METADATA_REFRESH_HOURS,
    METADATA_REFRESH_LIMIT,
    RECENT_EPISODES_ENABLED,
    RECENT_EPISODES_PREFER_POSTERS,
    RECENT_MOVIES_ENABLED,
    SHOW_ADULT_CONTENT,
    SIMILAR_TITLES_COUNT,
    SIMILAR_TITLES_ENABLED,
    SIMILAR_TITLES_INCLUDE_EXTERNAL,
    get_all_settings,
    resolve_metadata_refresh_hours,
    resolve_metadata_refresh_limit,
    set_setting,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/settings", tags=["settings"])

# PATCH body field -> persisted settings key. Iterated in this order.
_PATCH_FIELD_TO_KEY: Final[dict[str, str]] = {
    "show_adult_content": SHOW_ADULT_CONTENT,
    "calendar_enabled": CALENDAR_ENABLED,
    "discover_enabled": DISCOVER_ENABLED,
    "dashboard_page_enabled": DASHBOARD_PAGE_ENABLED,
    "recent_episodes_enabled": RECENT_EPISODES_ENABLED,
    "recent_movies_enabled": RECENT_MOVIES_ENABLED,
    "recent_episodes_prefer_posters": RECENT_EPISODES_PREFER_POSTERS,
    "similar_titles_enabled": SIMILAR_TITLES_ENABLED,
    "similar_titles_count": SIMILAR_TITLES_COUNT,
    "similar_titles_include_external": SIMILAR_TITLES_INCLUDE_EXTERNAL,
    "metadata_refresh_schedule_enabled": METADATA_REFRESH_ENABLED,
    "metadata_refresh_schedule_hours": METADATA_REFRESH_HOURS,
    "metadata_refresh_limit_per_run": METADATA_REFRESH_LIMIT,
    "issues_files_enabled": ISSUES_FILES_ENABLED,
    "issues_shows_enabled": ISSUES_SHOWS_ENABLED,
    "issues_missing_episodes_enabled": ISSUES_MISSING_EPISODES_ENABLED,
    "issues_orphans_enabled": ISSUES_ORPHANS_ENABLED,
    "issues_failed_tasks_enabled": ISSUES_FAILED_TASKS_ENABLED,
    "issues_services_enabled": ISSUES_SERVICES_ENABLED,
    "issues_schedules_enabled": ISSUES_SCHEDULES_ENABLED,
}


def _to_read_model(values: dict[str, Any]) -> AppSettingsRead:
    """Map the service layer's dotted setting keys onto the flat API schema."""
    return AppSettingsRead(
        show_adult_content=bool(values[SHOW_ADULT_CONTENT]),
        calendar_enabled=bool(values[CALENDAR_ENABLED]),
        discover_enabled=bool(values[DISCOVER_ENABLED]),
        dashboard_page_enabled=bool(values[DASHBOARD_PAGE_ENABLED]),
        recent_episodes_enabled=bool(values[RECENT_EPISODES_ENABLED]),
        recent_movies_enabled=bool(values[RECENT_MOVIES_ENABLED]),
        recent_episodes_prefer_posters=bool(values[RECENT_EPISODES_PREFER_POSTERS]),
        similar_titles_enabled=bool(values[SIMILAR_TITLES_ENABLED]),
        similar_titles_count=int(values[SIMILAR_TITLES_COUNT]),
        similar_titles_include_external=bool(values[SIMILAR_TITLES_INCLUDE_EXTERNAL]),
        metadata_refresh_schedule_enabled=bool(values[METADATA_REFRESH_ENABLED]),
        # Report what the job will actually use, not a hand-edited invalid value.
        metadata_refresh_schedule_hours=resolve_metadata_refresh_hours(
            values[METADATA_REFRESH_HOURS]
        ),
        metadata_refresh_limit_per_run=resolve_metadata_refresh_limit(
            values[METADATA_REFRESH_LIMIT]
        ),
        issues_files_enabled=bool(values[ISSUES_FILES_ENABLED]),
        issues_shows_enabled=bool(values[ISSUES_SHOWS_ENABLED]),
        issues_missing_episodes_enabled=bool(values[ISSUES_MISSING_EPISODES_ENABLED]),
        issues_orphans_enabled=bool(values[ISSUES_ORPHANS_ENABLED]),
        issues_failed_tasks_enabled=bool(values[ISSUES_FAILED_TASKS_ENABLED]),
        issues_services_enabled=bool(values[ISSUES_SERVICES_ENABLED]),
        issues_schedules_enabled=bool(values[ISSUES_SCHEDULES_ENABLED]),
    )


@router.get("", response_model=AppSettingsRead)
async def get_settings(
    db_session: AsyncSession = Depends(get_session),  # noqa: B008
) -> AppSettingsRead:
    """Return the current value of every known application setting.

    Args:
        db_session: DB session (injected).

    Returns:
        Current settings, with defaults filled in for any that have never
        been explicitly set.
    """
    values = await get_all_settings(db_session)
    return _to_read_model(values)


@router.patch("", response_model=AppSettingsRead)
async def update_settings(
    payload: AppSettingsPatch,
    db_session: AsyncSession = Depends(get_session),  # noqa: B008
) -> AppSettingsRead:
    """Update one or more application settings.

    Only fields present in the request body are changed; omitted fields are
    left untouched.

    Args:
        payload: Partial settings update.
        db_session: DB session (injected).

    Returns:
        The full settings state after applying the update.
    """
    changed = [f for f in _PATCH_FIELD_TO_KEY if f in payload.model_fields_set]
    for field in changed:
        await set_setting(db_session, _PATCH_FIELD_TO_KEY[field], getattr(payload, field))
    if changed:
        await db_session.flush()

    values = await get_all_settings(db_session)
    return _to_read_model(values)
