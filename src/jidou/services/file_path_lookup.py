"""Find the DownloadedFile rows that stand for a file on disk."""

import os
from collections import defaultdict
from collections.abc import Iterable

from jidou.models.downloaded_file import DownloadedFile
from jidou.services.path_parser import path_comparison_key
from jidou.services.path_transport import decode_path_bytes
from jidou.services.synthetic_file import is_synthetic_remote_path


def _exact_key(path: str) -> str:
    return os.path.normcase(os.path.normpath(decode_path_bytes(path)))


def _tail_key(path: str) -> str:
    return path_comparison_key(decode_path_bytes(path))


class PathIndex:
    """Look up which rows record a given path.

    Stored paths are decoded before comparing, so a name containing ``%``
    matches. A downloaded file's row holds the real on-disk path and must match
    it exactly. A synthetic-import row of this show may hold the path as the
    host sees it (another root, another separator), so it also matches on
    parent folder plus filename.

    Args:
        rows: Candidate rows; those without a ``local_path`` are ignored.
        show_id: The show whose synthetic rows may match by folder and name.
    """

    def __init__(self, rows: Iterable[DownloadedFile], show_id: int) -> None:
        self._exact: defaultdict[str, list[DownloadedFile]] = defaultdict(list)
        self._tail: defaultdict[str, list[DownloadedFile]] = defaultdict(list)
        for row in sorted(rows, key=lambda r: r.id or 0):
            if not row.local_path:
                continue
            self._exact[_exact_key(row.local_path)].append(row)
            if row.show_id == show_id and is_synthetic_remote_path(row.remote_path):
                self._tail[_tail_key(row.local_path)].append(row)

    def matching(self, path: str) -> list[DownloadedFile]:
        """Return the rows that record *path*, lowest id first.

        Args:
            path: A file path, possibly percent-encoded.

        Returns:
            The matching rows, without repeats.
        """
        exact = self._exact.get(_exact_key(path), [])
        tail = self._tail.get(_tail_key(path), [])
        return exact + [row for row in tail if row not in exact]
