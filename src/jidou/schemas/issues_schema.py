"""Pydantic schemas for ``GET /api/admin/issues`` (the dashboard attention panel)."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

ScheduleName = Literal["sync", "rss_import", "metadata_refresh"]


class FileIssues(BaseModel):
    """Files that need manual attention."""

    unmatched: int = Field(description="Files in status unmatched")
    errored: int = Field(description="Files in status error")


class ShowIssues(BaseModel):
    """Shows with data-quality problems (same checks as the Data Quality tab)."""

    total: int = Field(description="Unique shows with any problem below")
    no_path: int = Field(description="Shows with no local path")
    no_content_type: int = Field(description="Shows with no content type")
    no_episodes: int = Field(description="Non-movie shows with no episodes")


class MissingEpisodeIssues(BaseModel):
    """Aired episodes with no tracked file."""

    episodes: int = Field(description="Aired, untracked episodes (Specials excluded)")
    shows: int = Field(description="Shows with at least one such episode")


class OrphanIssues(BaseModel):
    """Orphaned tracking records left behind by a rematch."""

    records: int = Field(description="Unresolved orphaned tracking records")


class FailedTaskIssues(BaseModel):
    """Background tasks that failed recently."""

    count: int = Field(description="Tasks that failed in the last 7 days")
    latest_type: str | None = Field(description="Type of the most recent failed task")
    latest_at: datetime | None = Field(description="When the most recent failed task failed")


class ServiceFailure(BaseModel):
    """One failing internal check."""

    name: str = Field(description="Check name, such as database, redis or celery")
    error: str | None = Field(description="Why the check failed")


class ServiceIssues(BaseModel):
    """Internal services that are failing (cached for about 60 seconds)."""

    failing: list[ServiceFailure] = Field(description="Checks that are not ok")
    checked_at: datetime = Field(description="When the cached checks ran")


class ScheduleIssues(BaseModel):
    """Schedules that are switched off."""

    off: list[ScheduleName] = Field(description="Names of the schedules that are off")


class IssuesResponse(BaseModel):
    """Dashboard issues; a kind is ``null`` when it is switched off in Settings."""

    files: FileIssues | None = None
    shows: ShowIssues | None = None
    missing_episodes: MissingEpisodeIssues | None = None
    orphans: OrphanIssues | None = None
    failed_tasks: FailedTaskIssues | None = None
    services: ServiceIssues | None = None
    schedules: ScheduleIssues | None = None
