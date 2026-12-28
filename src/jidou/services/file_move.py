"""Move a media file, tolerating a share that refuses to delete the original."""

import shutil
from pathlib import Path


def move_file(source: Path, dest: Path) -> OSError | None:
    """Move *source* to *dest*, creating parent directories.

    ``shutil.move`` falls back to copy-then-delete when a rename isn't possible.
    Some NAS accounts are deliberately denied delete permission, so the copy can
    succeed while removing the original fails. That counts as moved: *dest*
    holds a full copy of *source*.

    Args:
        source: The file to move.
        dest: Its new path. The caller makes sure it is not occupied.

    Returns:
        None on a clean move, or the error that left the original behind.

    Raises:
        OSError: The move failed and *dest* does not hold a full copy of *source*.
    """
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        shutil.move(str(source), str(dest))
    except OSError as exc:
        if not (dest.exists() and source.exists() and dest.stat().st_size == source.stat().st_size):
            raise
        return exc
    return None
