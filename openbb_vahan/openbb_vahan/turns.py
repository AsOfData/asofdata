"""Lets only one scheduled run work at a time, because the morning and the evening share one archive."""

from __future__ import annotations

import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import BinaryIO

LOCK = ".running"  # in the data folder, never uploaded
LOOK_AGAIN_SECONDS = 30


def _take(file: BinaryIO) -> bool:
    """Lock the file, unless another run has it. The system lets go of it when a run ends, also after a crash."""
    try:
        if sys.platform == "win32":
            import msvcrt

            file.seek(0)
            msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True


@contextmanager
def only_one(root: Path, sleep: Callable[[float], None] = time.sleep) -> Iterator[None]:
    """Wait for any other run on this archive to end, then work alone."""
    root.mkdir(parents=True, exist_ok=True)
    with (root / LOCK).open("ab") as file:  # closing it lets the next run in
        if not _take(file):
            print("Waiting for the other run to end", flush=True)
            while not _take(file):
                sleep(LOOK_AGAIN_SECONDS)
        yield
