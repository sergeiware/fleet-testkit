"""Blame a broken output capture on the test that broke it, and repair it.

Inside a test ``sys.stdout.fileno()`` is the file pytest records output in. A test that
closes or replaces that descriptor breaks every later test of the same process: each one
fails with "Bad file descriptor" and says nothing about itself.
"""

from __future__ import annotations

import contextlib
import os
from typing import Any

import pytest
from _pytest.capture import MultiCapture

try:
    import fcntl
except ImportError:  # pragma: no cover - Windows
    fcntl = None  # type: ignore[assignment]

STREAMS = ("in_", "out", "err")
_BACKUP_FD_FLOOR = 200
_BACKUP_FDS: dict[str, tuple[int, tuple[int, int]]] = {}


class CaptureBroken(Exception):
    """The running test closed or replaced a descriptor of pytest's output capture."""


def _identity(fd: Any) -> tuple[int, int] | None:
    try:
        status = os.fstat(fd() if callable(fd) else fd)
    except (OSError, ValueError):
        return None
    return status.st_dev, status.st_ino


def _streams(manager: Any) -> list[tuple[str, Any]]:
    """The descriptor captures pytest keeps for the whole run; none under ``-s``."""
    capture = getattr(manager, "_global_capturing", None)
    found = ((name, getattr(capture, name, None)) for name in STREAMS)
    return [(name, one) for name, one in found if hasattr(one, "targetfd_save")]


def _state(manager: Any) -> dict[str, tuple]:
    return {
        name: (_identity(one.targetfd_save), _identity(one.tmpfile.fileno))
        for name, one in _streams(manager)
    }


def _dup_high(fd: int) -> int | None:
    if fcntl is not None and hasattr(fcntl, "F_DUPFD_CLOEXEC"):
        with contextlib.suppress(OSError, ValueError):
            return int(fcntl.fcntl(fd, fcntl.F_DUPFD_CLOEXEC, _BACKUP_FD_FLOOR))
    with contextlib.suppress(OSError, ValueError):
        return os.dup(fd)
    return None


def _ensure_backups(manager: Any) -> None:
    """Keep a high-FD CLOEXEC copy of each saved capture descriptor for recovery."""
    for name, stream in _streams(manager):
        save_id = _identity(stream.targetfd_save)
        if save_id is None:
            continue
        existing = _BACKUP_FDS.get(name)
        if existing is not None and _identity(existing[0]) == save_id:
            continue
        if existing is not None:
            if _identity(existing[0]) == existing[1]:
                with contextlib.suppress(OSError):
                    os.close(existing[0])
            _BACKUP_FDS.pop(name, None)
        copied = _dup_high(stream.targetfd_save)
        if copied is not None:
            _BACKUP_FDS[name] = (copied, save_id)


def _close_backups() -> None:
    for fd, expected_id in list(_BACKUP_FDS.values()):
        if _identity(fd) == expected_id:
            with contextlib.suppress(OSError):
                os.close(fd)
    _BACKUP_FDS.clear()


def _ensure_std_fds_open() -> None:
    """Plug any closed standard descriptor (0/1/2) with os.devnull so later opens do not steal it."""
    for fd, flags in ((0, os.O_RDONLY), (1, os.O_WRONLY), (2, os.O_WRONLY)):
        if _identity(fd) is not None:
            continue
        with contextlib.suppress(OSError):
            devnull = os.open(os.devnull, flags)
            try:
                if devnull != fd:
                    os.dup2(devnull, fd)
            finally:
                if devnull != fd:
                    os.close(devnull)


def _teardown_stream(
    name: str, stream: Any, *, expected_save: tuple[int, int] | None
) -> bool:
    """Tear down one FD capture; return True when targetfd was restored to the original stream."""
    save_intact = (
        expected_save is not None and _identity(stream.targetfd_save) == expected_save
    )
    restored = False
    if save_intact:
        with contextlib.suppress(OSError, ValueError, AttributeError):
            stream.done()
        restored = _identity(stream.targetfd) == expected_save
    if not restored and expected_save is not None:
        backup = _BACKUP_FDS.get(name)
        if backup is not None and _identity(backup[0]) == expected_save:
            with contextlib.suppress(OSError, ValueError):
                os.dup2(backup[0], stream.targetfd)
                restored = _identity(stream.targetfd) == expected_save
    syscapture = getattr(stream, "syscapture", None)
    if syscapture is not None and getattr(syscapture, "_state", None) != "done":
        if hasattr(syscapture, "_old"):
            with contextlib.suppress(OSError, ValueError, AttributeError):
                syscapture.done()
        else:
            with contextlib.suppress(AttributeError):
                syscapture._state = "done"
    tmpfile = getattr(stream, "tmpfile", None)
    if tmpfile is not None:
        with contextlib.suppress(OSError, ValueError):
            tmpfile.close()
    with contextlib.suppress(AttributeError):
        stream._state = "done"
    return restored


def _rebuild(manager: Any, before: dict[str, tuple]) -> bool:
    """Replace the run's capture when original output FDs are restored; return True if rebuilt."""
    outputs_restored = True
    for name, stream in _streams(manager):
        expected_save = before.get(name, (None, None))[0]
        restored = _teardown_stream(name, stream, expected_save=expected_save)
        if name in ("out", "err") and not restored:
            outputs_restored = False
    manager._global_capturing = None
    if not outputs_restored:
        _ensure_std_fds_open()
        noop = MultiCapture(in_=None, out=None, err=None)
        noop.start_capturing()
        noop.suspend_capturing(in_=False)
        manager._global_capturing = noop
        return False
    manager.start_global_capturing()
    manager.suspend_global_capture(in_=False)
    _ensure_backups(manager)
    return True


def _guarded(item: pytest.Item):
    manager = item.config.pluginmanager.getplugin("capturemanager")
    _ensure_backups(manager)
    before = _state(manager)
    try:
        return (yield)
    finally:
        after = _state(manager)
        if after != before:
            names = [
                name.strip("_") for name in before if after.get(name) != before[name]
            ]
            rebuilt = _rebuild(manager, before)
            status = (
                "The capture was rebuilt, so later tests are not affected."
                if rebuilt
                else "The saved output descriptor was closed or replaced and could not be restored, so capture was disabled for the rest of this process."
            )
            raise CaptureBroken(
                f"{item.nodeid} closed or replaced a descriptor of pytest's capture of "
                f"std{', std'.join(names)}. {status} Do not call os.dup2 or close on "
                "sys.stdout.fileno() in a test process: run that code in a subprocess."
            )


def pytest_unconfigure() -> None:
    _close_backups()


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_setup(item: pytest.Item):
    return (yield from _guarded(item))


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_call(item: pytest.Item):
    return (yield from _guarded(item))


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_teardown(item: pytest.Item):
    return (yield from _guarded(item))
