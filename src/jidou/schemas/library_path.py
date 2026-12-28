"""Request field types for a show's folder."""

from typing import Annotated

from pydantic import AfterValidator

from jidou.config import settings
from jidou.services.media_boundary import MediaBoundary


def _require_library_path(value: str) -> str:
    """Reject a show folder that is not inside a configured library."""
    if not MediaBoundary.from_settings(settings).in_library(value):
        raise ValueError("local_path must be inside a configured library folder")
    return value


def _require_folder_name(value: str) -> str:
    """Reject a ``sys_name`` that would change which folder it names."""
    if value in {".", ".."} or "/" in value or "\\" in value:
        raise ValueError("sys_name must be a single folder name")
    return value


LibraryPath = Annotated[str, AfterValidator(_require_library_path)]
FolderName = Annotated[str, AfterValidator(_require_folder_name)]
