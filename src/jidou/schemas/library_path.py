"""Request field type for a show's folder."""

from typing import Annotated

from pydantic import AfterValidator

from jidou.config import settings
from jidou.services.media_boundary import MediaBoundary


def _require_library_path(value: str) -> str:
    """Reject a show folder that is not inside a configured library."""
    if not MediaBoundary.from_settings(settings).in_library(value):
        raise ValueError("local_path must be inside a configured library folder")
    return value


LibraryPath = Annotated[str, AfterValidator(_require_library_path)]
