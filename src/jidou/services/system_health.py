"""Internal health checks shared by ``/admin/health`` and the dashboard issues.

Only internal dependencies are probed (database, Redis, Celery workers) plus
configuration presence for TMDB/SFTP/LLM. No external service is contacted.
"""

import asyncio
import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from jidou.config import settings
from jidou.services.health_probes import ProbeFailedError, ping_redis, run_probe
from jidou.workers.celery_app import celery_app

logger = logging.getLogger(__name__)

#: How long a cached result is served before the next request recomputes it.
HEALTH_CACHE_TTL_SECONDS = 60.0


async def _read_alembic_version(db_session: AsyncSession) -> str | None:
    """Return the applied alembic revision, or None if it can't be read.

    Args:
        db_session: DB session.

    Returns:
        The revision id, or None when the lookup fails (the session is rolled back).
    """
    try:
        result = await db_session.execute(text("SELECT version_num FROM alembic_version LIMIT 1"))
        return result.scalar_one_or_none()
    except Exception as exc:
        logger.warning("Could not read alembic_version: %s", exc)
        await db_session.rollback()
        return None


def _config_checks() -> dict[str, dict[str, Any]]:
    """Presence-only checks for TMDB, SFTP and LLM configuration.

    No network calls: TMDB is rate-limited, and live SFTP/LLM tests are available via
    POST /config/test/*.

    Returns:
        Per-service result dicts keyed ``tmdb``, ``sftp``, ``llm``.
    """
    results: dict[str, dict[str, Any]] = {
        "tmdb": {"ok": bool(settings.tmdb_api_key), "configured": bool(settings.tmdb_api_key)},
        "sftp": {"ok": bool(settings.sftp_host), "configured": bool(settings.sftp_host)},
    }
    if not settings.tmdb_api_key:
        results["tmdb"]["error"] = "TMDB_API_KEY not set"
    if not settings.sftp_host:
        results["sftp"]["error"] = "SFTP_HOST not set"
    llm_configured = settings.llm_provider.lower() != "none" and bool(settings.llm_model)
    results["llm"] = {"ok": True, "configured": llm_configured}
    if llm_configured:
        results["llm"]["provider"] = settings.llm_provider
        results["llm"]["model"] = settings.llm_model
    else:
        results["llm"]["error"] = (
            "LLM_MODEL not set" if settings.llm_provider.lower() != "none" else "not configured"
        )
    return results


async def run_internal_checks(
    db_session: AsyncSession, *, skip_worker_ping_if_redis_down: bool = False
) -> dict[str, dict[str, Any]]:
    """Run every internal health check.

    Args:
        db_session: DB session used for the database probe.
        skip_worker_ping_if_redis_down: Workers are reached through Redis, so when
            Redis is unreachable the (up to 2 s) worker ping cannot succeed; skip it
            and report the worker check as failed without waiting.

    Returns:
        Per-service result dicts keyed ``database``, ``redis``, ``celery``, ``tmdb``,
        ``sftp``, ``llm``, in that order.
    """

    async def check_database() -> dict[str, Any]:
        try:
            await db_session.execute(text("SELECT 1"))
            # Surface the applied migration revision so a stale schema after a deploy
            # is visible here instead of only showing up as a downstream 500.
            return {"alembic_version": await _read_alembic_version(db_session)}
        except Exception:
            # The probe reports the failure, but the caller's session would stay in an
            # aborted transaction and fail its own commit; reset it before re-raising.
            await db_session.rollback()
            raise

    async def check_celery() -> dict[str, Any]:
        # A reachable broker doesn't prove a worker is consuming; ping workers directly.
        pong = await asyncio.to_thread(celery_app.control.inspect(timeout=2.0).ping)
        if not pong:
            raise ProbeFailedError("No Celery workers responded to ping")
        return {"workers": list(pong.keys())}

    redis_url = settings.redis_url
    database = (await run_probe(check_database)).as_dict()
    # Redis is required, as in /api/health: unconfigured is a failure, not a skip.
    redis: dict[str, Any] = (
        (await run_probe(lambda: ping_redis(redis_url))).as_dict()
        if redis_url
        else {"ok": False, "configured": False, "error": "REDIS_URL not set"}
    )
    if skip_worker_ping_if_redis_down and not redis.get("ok"):
        celery: dict[str, Any] = {
            "ok": False,
            "latency_ms": 0.0,
            "error": "Skipped: Redis is unreachable",
        }
    else:
        celery = (await run_probe(check_celery)).as_dict()
    return {"database": database, "redis": redis, "celery": celery, **_config_checks()}


@dataclass(frozen=True, slots=True)
class CachedHealth:
    """A health result and when it was produced.

    Attributes:
        services: Per-service results from :func:`run_internal_checks`.
        checked_at: UTC time the checks ran.
    """

    services: dict[str, dict[str, Any]]
    checked_at: datetime


_cache: CachedHealth | None = None
_lock = asyncio.Lock()


def _now() -> datetime:
    """Return the current UTC time (a seam for tests)."""
    return datetime.now(UTC)


def _reset_cache_for_tests() -> None:
    """Drop the cached result so a test starts cold."""
    global _cache, _lock
    _cache = None
    _lock = asyncio.Lock()


async def get_cached_internal_health(
    db_session: AsyncSession, *, ttl_seconds: float = HEALTH_CACHE_TTL_SECONDS
) -> CachedHealth:
    """Return internal health, recomputing at most once per *ttl_seconds*.

    Requests that find the cache stale recompute under an in-process lock, so
    concurrent callers in one process share one run (the dashboard polls and must
    never wait on the worker ping repeatedly). A result in which Redis is down is
    returned but not stored, so recovery shows up on the next request.

    Args:
        db_session: DB session used if a recompute is needed.
        ttl_seconds: Maximum age of a served cached result.

    Returns:
        The (possibly cached) services mapping and its ``checked_at``.
    """
    global _cache

    def fresh_entry() -> CachedHealth | None:
        entry = _cache
        if entry is not None and (_now() - entry.checked_at).total_seconds() < ttl_seconds:
            return entry
        return None

    if (hit := fresh_entry()) is not None:
        return hit
    async with _lock:
        if (hit := fresh_entry()) is not None:
            return hit
        services = await run_internal_checks(db_session, skip_worker_ping_if_redis_down=True)
        result = CachedHealth(services=services, checked_at=_now())
        if services.get("redis", {}).get("ok"):
            _cache = result
        return result
