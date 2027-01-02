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

STREAMS = ("in_", "out", "err")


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


def _rebuild(manager: Any) -> None:
    """Replace the run's capture, and leave it suspended as pytest does between phases."""
    for _, stream in _streams(manager):
        with contextlib.suppress(OSError, ValueError):
            stream.done()
    manager._global_capturing = None
    manager.start_global_capturing()
    manager.suspend_global_capture(in_=False)


def _guarded(item: pytest.Item):
    manager = item.config.pluginmanager.getplugin("capturemanager")
    before = _state(manager)
    try:
        return (yield)
    finally:
        after = _state(manager)
        if after != before:
            names = [name.strip("_") for name in before if after[name] != before[name]]
            _rebuild(manager)
            raise CaptureBroken(
                f"{item.nodeid} closed or replaced a descriptor of pytest's capture of "
                f"std{', std'.join(names)}. The capture was rebuilt, so later tests are "
                "not affected. Do not call os.dup2 or close on sys.stdout.fileno() in a "
                "test process: run that code in a subprocess."
            )


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_setup(item: pytest.Item):
    return (yield from _guarded(item))


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_call(item: pytest.Item):
    return (yield from _guarded(item))


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_teardown(item: pytest.Item):
    return (yield from _guarded(item))
