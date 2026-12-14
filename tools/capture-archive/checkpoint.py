"""Publish one local worker's cursor and compute a conservative retention limit."""

import os
from pathlib import Path
import re
import tempfile
from typing import Optional

# Cursor files are ASCII decimal block indices, with an optional final newline.
_MAX = (1 << 63) - 1


def _check(value: int) -> None:
    if type(value) is not int or not 0 <= value <= _MAX:
        raise ValueError("invalid block index")


def publish(path: Path, block: int) -> None:
    """Replace a single writer's progress file in one local rename."""
    _check(block)
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            tmp = Path(stream.name)
            stream.write(str(block).encode("ascii"))
        os.replace(tmp, path)
        tmp = None
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


def read(path: Path) -> Optional[int]:
    """Treat missing, unreadable and malformed state as unavailable."""
    try:
        with path.open("rb") as stream:
            data = stream.read(21)
    except OSError:
        return None
    if not re.fullmatch(rb"(0|[1-9][0-9]{0,18})\n?", data):
        return None
    value = int(data)
    return value if value <= _MAX else None


def retire_before(directory: Path, archived: int) -> Optional[int]:
    """Return an exclusive upper bound, or None to skip this cleanup pass.

    archived is the next block to archive. Both decoders publish the last
    block they finished. Keep 90 archived blocks and guard both two-block
    input windows. The caller must also check each archive before removal.
    """
    _check(archived)
    primary = read(directory / "through")
    secondary = read(directory / "weakthrough")
    if primary is None or secondary is None:
        return None
    # A decoder can be ahead of compression only on already recorded input.
    for block in (primary, secondary):
        if block < archived:
            continue
        try:
            if not (directory / f"{block:09d}.pcm").is_file():
                return None
        except OSError:
            return None
    return max(0, min(archived - 90, primary - 2, secondary - 2))
