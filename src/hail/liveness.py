"""Is that process still alive? A file lock held for as long as it runs answers at once.

The system frees the lock when the process dies, however it dies, so there is no heartbeat to miss while the
computer sleeps and no process id that another program can reuse.
"""

from __future__ import annotations

import errno
import os
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

TAKEN = (errno.EACCES, errno.EAGAIN, errno.EDEADLK, getattr(errno, "EDEADLOCK", errno.EDEADLK))

if sys.platform == "win32":
    import ctypes
    import msvcrt

    def _lock(fd: int) -> None:
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)

    def watch_process(pid: int) -> Callable[[], bool]:
        """A function that says whether ``pid`` has ended. The handle keeps the id from being reused meanwhile."""
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.restype = ctypes.c_void_p
        kernel.WaitForSingleObject.argtypes = (ctypes.c_void_p, ctypes.c_ulong)
        handle = kernel.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
        if not handle:
            return lambda: False  # cannot tell
        return lambda: kernel.WaitForSingleObject(handle, 0) == 0

else:
    import fcntl

    def _lock(fd: int) -> None:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def watch_process(pid: int) -> Callable[[], bool]:
        """A function that says whether ``pid`` has ended."""

        def ended() -> bool:
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                return True
            except OSError:
                return False  # it exists, but is not ours
            return False

        return ended


class AlreadyHeld(Exception):
    """Another live process holds this lock."""


@contextmanager
def hold(path: Path) -> Iterator[None]:
    """Hold ``path`` while the block runs, then remove it.

    Where files cannot be locked the block runs anyway, without a file: ``held`` then says it does not know.
    """
    fd = _take(path)
    try:
        yield
    finally:
        if fd is not None:
            os.close(fd)  # Windows refuses to delete an open file
            _remove(path)


@contextmanager
def turn(path: Path, patience: float) -> Iterator[bool]:
    """Wait until nobody else holds ``path``, then hold it. False when it never came free: nothing is held then.

    The file stays: removing it would let two others each lock their own copy of it.
    """
    until = time.monotonic() + patience
    while True:
        try:
            fd = _take(path)
            break
        except AlreadyHeld:
            if time.monotonic() > until:
                yield False
                return
            time.sleep(0.02)
    try:
        yield True
    finally:
        if fd is not None:
            os.close(fd)


def held(path: Path) -> bool | None:
    """True: its process is alive. False: it died without cleaning up. None: there is no such file."""
    try:
        fd = os.open(path, os.O_RDWR)
    except FileNotFoundError:
        return None
    except OSError:
        return True  # being removed right now, or not ours to open: never call a live process dead
    try:
        _lock(fd)
    except OSError:
        return True
    finally:
        os.close(fd)
    return False


def forget(path: Path) -> None:
    """Remove what a dead process left."""
    _remove(path)


def _take(path: Path) -> int | None:
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
    except OSError:
        return None
    try:
        _lock(fd)
    except OSError as exc:
        os.close(fd)
        if exc.errno in TAKEN:
            raise AlreadyHeld(str(path)) from None
        _remove(path)  # no locks here: a file nobody can hold would look like a dead process
        return None
    return fd


def _remove(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass  # a reader has it open (Windows): it stays, unlocked, for a task that has already ended
