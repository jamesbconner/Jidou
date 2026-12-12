"""FileRead exposes the folder a file sits in."""

from datetime import UTC, datetime
from unittest.mock import MagicMock, patch

from jidou.models.downloaded_file import FileStatus
from jidou.schemas.file_schema import FileRead


def _dump(remote_path: str, roots: list[str]) -> dict:
    now = datetime(2026, 12, 7, tzinfo=UTC)
    file = FileRead(
        id=1,
        original_filename=remote_path.rsplit("/", 1)[1],
        remote_path=remote_path,
        file_size=1,
        status=FileStatus.UNMATCHED,
        created_at=now,
        updated_at=now,
    )
    with patch("jidou.schemas.file_schema.settings", MagicMock(folder_scan_roots=roots)):
        return file.model_dump()


def test_folder_fields_name_the_folder_the_file_sits_in() -> None:
    dumped = _dump("/r/Show/Season 1/05.mkv", ["/r"])
    assert dumped["folder_name"] == "Show"
    assert dumped["folder_path"] == "/r/Show"


def test_a_file_directly_in_its_root_has_no_folder() -> None:
    dumped = _dump("/r/05.mkv", ["/r"])
    assert dumped["folder_name"] is None
    assert dumped["folder_path"] is None
