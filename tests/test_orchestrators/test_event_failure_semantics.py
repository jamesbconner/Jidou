"""Characterization pins for how each orchestrator treats an ``on_event`` failure.

These tests pin one rule (roadmap decision D13): an event-logging failure never
aborts the work. Every orchestrator swallows (and logs) an ``on_event`` failure and
finishes with the same result it would have produced with a healthy callback.

Setups are borrowed from the existing per-orchestrator test modules so the
failing ``on_event`` is the only variable.
"""

from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from jidou.orchestrators.download_orchestrator import DownloadOrchestrator
from jidou.orchestrators.parse_orchestrator import ParseOrchestrator
from jidou.orchestrators.path_import_orchestrator import PathImportOrchestrator
from jidou.orchestrators.route_orchestrator import RouteOrchestrator
from jidou.orchestrators.rss_import_orchestrator import RssImportOrchestrator
from jidou.orchestrators.rss_publish_orchestrator import RssPublishOrchestrator
from jidou.orchestrators.scan_orchestrator import ScanOrchestrator
from jidou.orchestrators.sync_orchestrator import SyncOrchestrator
from jidou.services.media_boundary import MediaBoundary
from tests import test_rss_publish_orchestrator as rss_publish_tests
from tests.test_orchestrators import test_download_orchestrator as download_tests
from tests.test_orchestrators import test_match_orchestrator as match_tests
from tests.test_orchestrators import test_route_orchestrator as route_tests
from tests.test_orchestrators import test_scan_orchestrator as scan_tests
from tests.test_orchestrators import test_sync_orchestrator as sync_tests

# Folders here are temporary or made up; confinement has its own tests.
pytestmark = pytest.mark.usefixtures("any_media_folder")
_BOUNDARY = MediaBoundary(library_roots=(), staging_root="")


def _failing_on_event() -> AsyncMock:
    """Build an ``on_event`` callback whose every invocation raises."""
    return AsyncMock(side_effect=RuntimeError("log down"))


async def test_route_event_failure_is_swallowed() -> None:
    """RouteOrchestrator finishes with the same result when on_event raises."""

    async def _run(on_event: AsyncMock) -> Any:
        file = route_tests._make_file()
        show = route_tests._make_show(local_path=None)
        session = route_tests._make_session([(file, show)])
        return await RouteOrchestrator(session, _BOUNDARY).run(on_event=on_event)

    baseline = await _run(AsyncMock())
    on_event = _failing_on_event()
    result = await _run(on_event)

    assert on_event.await_count >= 1  # the failing callback really was hit
    assert result == baseline


async def test_parse_event_failure_is_swallowed() -> None:
    """ParseOrchestrator finishes with the same result when on_event raises."""

    async def _run(on_event: AsyncMock) -> Any:
        file1 = match_tests._make_file(filename="UnknownFile.S01E01.mkv")
        session = match_tests._make_session(files=[file1])
        return await ParseOrchestrator(session, llm=None).run(on_event=on_event)

    baseline = await _run(AsyncMock())
    on_event = _failing_on_event()
    result = await _run(on_event)

    assert on_event.await_count >= 1
    assert result == baseline


async def test_download_event_failure_is_swallowed() -> None:
    """DownloadOrchestrator returns, with files_downloaded unchanged, when on_event raises."""

    async def _run(on_event: AsyncMock) -> Any:
        file1 = download_tests._make_file(file_id=1, filename="ep1.mkv")
        file2 = download_tests._make_file(file_id=2, filename="ep2.mkv")
        session = download_tests._make_session(files=[file1, file2], dry_run=True)
        orch = DownloadOrchestrator(session, MagicMock(), download_tests._STAGING)
        return await orch.run(dry_run=True, on_event=on_event)

    baseline = await _run(AsyncMock())
    on_event = _failing_on_event()
    result = await _run(on_event)

    assert on_event.await_count >= 1
    assert result.files_downloaded == baseline.files_downloaded


async def test_scan_event_failure_is_swallowed(monkeypatch: pytest.MonkeyPatch) -> None:
    """ScanOrchestrator returns when on_event raises while reporting a listing failure."""
    session = scan_tests._make_session()
    sftp = MagicMock()
    sftp.max_workers = 8
    sftp.list_remote_children = AsyncMock(side_effect=Exception("connection error"))
    sftp.list_remote_files_recursive_batch = AsyncMock(return_value=[])
    scan_tests._patch_existing(monkeypatch)

    on_event = _failing_on_event()
    result = await ScanOrchestrator(session, sftp, ["/bad/path"]).run(on_event=on_event)

    assert on_event.await_count >= 1
    assert result is not None


async def test_sync_event_failure_is_swallowed() -> None:
    """SyncOrchestrator finishes all phases when on_event raises."""
    session = sync_tests._make_session()
    sftp = MagicMock()
    sftp.max_workers = 4
    tmdb = MagicMock()

    with (
        patch("jidou.orchestrators.sync_orchestrator.TMDBOrchestrator") as mock_tmdb_cls,
        patch("jidou.orchestrators.sync_orchestrator.ScanOrchestrator") as mock_scan_cls,
        patch("jidou.orchestrators.sync_orchestrator.DownloadOrchestrator") as mock_dl_cls,
        patch("jidou.orchestrators.sync_orchestrator.ParseOrchestrator") as mock_parse_cls,
        patch("jidou.orchestrators.sync_orchestrator.RouteOrchestrator") as mock_route_cls,
    ):
        mock_tmdb_cls.return_value.sync_all_shows = AsyncMock(
            return_value=sync_tests._make_tmdb_result()
        )
        mock_scan_cls.return_value.run = AsyncMock(return_value=sync_tests._make_scan_result())
        mock_dl_cls.return_value.run = AsyncMock(return_value=sync_tests._make_download_result())
        mock_parse_cls.return_value.run = AsyncMock(return_value=sync_tests._make_parse_result())
        mock_route_cls.return_value.run = AsyncMock(return_value=sync_tests._make_route_result())

        on_event = _failing_on_event()
        orch = SyncOrchestrator(session, sftp, tmdb)
        result = await orch.run(on_event=on_event)

    assert on_event.await_count >= 1  # the failing callback really was hit
    assert result is not None
    # The last phase ran, so no failing summary event cut the run short.
    mock_route_cls.return_value.run.assert_awaited_once()


async def test_path_import_event_failure_is_swallowed() -> None:
    """PathImportOrchestrator finishes when on_event raises."""
    # An empty run still emits the "LLM not configured" notice first, which is
    # enough to hit the callback without any TMDB/DB wiring.
    on_event = _failing_on_event()
    orch = PathImportOrchestrator(AsyncMock(), AsyncMock(), on_event=on_event)

    await orch.run([])

    assert on_event.await_count >= 1


async def test_rss_import_event_failure_is_swallowed() -> None:
    """RssImportOrchestrator still downloads and imports when on_event raises."""
    sftp = MagicMock()
    sftp.download_bytes = AsyncMock(return_value=b"{}")
    on_event = _failing_on_event()
    orch = RssImportOrchestrator(
        MagicMock(), sftp, "/remote/yarss2.conf", dry_run=True, on_event=on_event
    )

    await orch.run()

    # The very first event precedes the download, so a swallowed failure
    # means the remote config was still fetched.
    sftp.download_bytes.assert_awaited_once()
    assert on_event.await_count >= 1


async def test_rss_import_parse_error_event_failure_is_swallowed() -> None:
    """A failing on_event on the error-reporting path still records the parse error."""
    sftp = MagicMock()
    sftp.download_bytes = AsyncMock(return_value=b"not a yarss2 config")
    on_event = AsyncMock(side_effect=[None, RuntimeError("log down")])
    orch = RssImportOrchestrator(
        MagicMock(), sftp, "/remote/yarss2.conf", dry_run=True, on_event=on_event
    )

    result = await orch.run()

    assert on_event.await_count == 2
    assert len(result.errors) == 1
    assert "Failed to parse RSS config" in result.errors[0]


async def test_rss_publish_event_failure_is_swallowed() -> None:
    """RssPublishOrchestrator runs reconciliation and finishes when on_event raises."""
    session = rss_publish_tests._make_session()
    feed = rss_publish_tests._make_feed()
    sub = rss_publish_tests._make_sub(feed=feed)
    session.execute = AsyncMock(
        side_effect=rss_publish_tests._std_execute_sides([feed], ["0"], [sub])
    )
    sftp = MagicMock()
    sftp.upload_bytes = AsyncMock()
    on_event = _failing_on_event()

    with patch("jidou.orchestrators.rss_publish_orchestrator.RssImportOrchestrator") as import_cls:
        import_cls.return_value.run = AsyncMock(return_value=rss_publish_tests._import_result_ok())
        orch = RssPublishOrchestrator(
            session, sftp, "/remote/yarss2.conf", dry_run=True, on_event=on_event
        )
        result = await orch.run()

    assert on_event.await_count >= 1
    import_cls.return_value.run.assert_awaited_once()
    assert not result.errors


async def test_rss_publish_swallow_does_not_hide_work_errors() -> None:
    """Swallowing covers only the event write: an error raised by the work still propagates."""
    session = rss_publish_tests._make_session()
    sftp = MagicMock()

    with patch("jidou.orchestrators.rss_publish_orchestrator.RssImportOrchestrator") as import_cls:
        import_cls.return_value.run = AsyncMock(side_effect=ValueError("sftp exploded"))
        orch = RssPublishOrchestrator(
            session, sftp, "/remote/yarss2.conf", dry_run=True, on_event=_failing_on_event()
        )
        with pytest.raises(ValueError, match="sftp exploded"):
            await orch.run()


async def test_rss_import_swallowed_failure_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    """A swallowed event failure leaves a warning with the exception, not silence."""
    sftp = MagicMock()
    sftp.download_bytes = AsyncMock(return_value=b"{}")
    orch = RssImportOrchestrator(
        MagicMock(), sftp, "/remote/yarss2.conf", dry_run=True, on_event=_failing_on_event()
    )

    with caplog.at_level("WARNING"):
        await orch.run()

    records = [r for r in caplog.records if r.getMessage() == "Event logging failed; continuing"]
    assert records
    assert records[0].exc_info is not None
    assert "log down" in str(records[0].exc_info[1])
