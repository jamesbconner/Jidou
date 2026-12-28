"""The folders Jidou is allowed to read and write media in."""

from dataclasses import dataclass
from pathlib import Path
from typing import Self

from jidou.config import Settings
from jidou.services.path_containment import is_within_directory


@dataclass(frozen=True)
class MediaBoundary:
    """Confine media filesystem access to the configured folders.

    Every check resolves ``..`` segments and symlinks first, so a link that
    leads out of the configured folders is outside them.

    Args:
        library_roots: The TV, anime and movie library folders.
        staging_root: Where downloads wait before being routed to a library.
    """

    library_roots: tuple[str, ...]
    staging_root: str

    @classmethod
    def from_settings(cls, settings: Settings) -> Self:
        """Build the boundary from application settings.

        Args:
            settings: Application settings holding the four media folders.

        Returns:
            The configured boundary.
        """
        return cls(
            library_roots=(
                settings.local_tv_path,
                settings.local_anime_path,
                settings.local_movie_path,
            ),
            staging_root=settings.local_staging_path,
        )

    def in_library(self, path: str) -> bool:
        """Return whether *path* is inside a library folder.

        Args:
            path: Filesystem path, already decoded.

        Returns:
            ``True`` if it is a library folder or a descendant of one.
        """
        # A blank root would resolve to the working directory, so skip it.
        return any(root and is_within_directory(path, root) for root in self.library_roots)

    def in_library_path(self, path: Path) -> bool:
        """:meth:`in_library` for a :class:`~pathlib.Path`.

        Args:
            path: Filesystem path.

        Returns:
            ``True`` if it is inside a library folder.
        """
        return self.in_library(str(path))

    def in_media(self, path: str) -> bool:
        """Return whether *path* is inside a library or the staging folder.

        Args:
            path: Filesystem path, already decoded.

        Returns:
            ``True`` if media may be read from *path*.
        """
        if self.in_library(path):
            return True
        return bool(self.staging_root) and is_within_directory(path, self.staging_root)
