"""A test that breaks pytest's own output capture is one fault, not one per later test."""

import re
import sys

import pytest


pytestmark = pytest.mark.skipif(
    sys.platform.startswith("win"), reason="POSIX file descriptors only"
)

BREAKS = {
    "write_only": "os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())",
    "read_write": "os.dup2(os.open(os.devnull, os.O_RDWR), sys.stdout.fileno())",
    "closed_fd": "os.close(sys.stderr.fileno())",
    "closed_file": "sys.stdout.close()",
}
LATER = 6


def _sample(body: str) -> str:
    return f"""
import os
import sys

import pytest


@pytest.fixture
def broken():
    {body}


def test_breaks_in_the_call():
    {body}


def test_breaks_in_the_setup(broken):
    pass


@pytest.mark.parametrize("number", range({LATER}))
def test_later(number, capfd):
    print("seen", number)
    assert capfd.readouterr().out == f"seen {{number}}\\n"


def test_later_failure_keeps_its_output():
    print("the later output")
    assert False
"""


@pytest.mark.parametrize("workers", [(), ("-n", "2")], ids=["serial", "xdist"])
@pytest.mark.parametrize("body", BREAKS.values(), ids=BREAKS)
def test_given_a_test_that_breaks_the_capture_when_later_tests_run_then_only_that_test_is_red(
    nested, workers, body
):
    nested.write("test_sample.py", _sample(body))

    result = nested.run(*workers, "-rfE")

    summary = [
        line
        for line in result.output.splitlines()
        if re.match(r"(FAILED|ERROR) ", line)
    ]
    names = sorted(re.sub(r" - .*", "", line) for line in summary)
    assert names == [
        "ERROR test_sample.py::test_breaks_in_the_setup",
        "FAILED test_sample.py::test_breaks_in_the_call",
        "FAILED test_sample.py::test_later_failure_keeps_its_output",
    ], result.output
    assert f"{LATER} passed" in result.output, result.output
    assert "the later output" in result.output, result.output
    for phase in ("call", "setup"):
        blamed = f"CaptureBroken: test_sample.py::test_breaks_in_the_{phase} closed or"
        assert blamed in result.output, result.output


def test_given_a_test_that_redirects_descriptor_1_when_it_ends_then_nothing_is_reported(
    nested,
):
    nested.write(
        "test_sample.py",
        """
import os


def test_redirects():
    os.dup2(os.open(os.devnull, os.O_WRONLY), 1)


def test_later():
    os.write(1, b"kept")
""",
    )

    result = nested.run()

    assert result.returncode == 0, result.output
    assert "2 passed" in result.output, result.output


def test_given_no_capture_when_tests_run_then_the_guard_stays_out(nested):
    nested.write("test_sample.py", "def test_plain():\n    print('direct')\n")

    result = nested.run("-s")

    assert result.returncode == 0, result.output
    assert "direct" in result.output, result.output


def test_given_a_test_that_closes_saved_capture_fd_when_it_ends_then_blames_test_without_corrupting_later_tests(
    nested,
):
    nested.write(
        "test_saved_fd.py",
        """
import os


def test_closes_saved_fd(request):
    manager = request.config.pluginmanager.getplugin("capturemanager")
    os.close(manager._global_capturing.out.targetfd_save)


def test_later_still_runs():
    assert 1 + 1 == 2
""",
    )

    result = nested.run("-rfE")

    assert "CaptureBroken: test_saved_fd.py::test_closes_saved_fd" in result.output, (
        result.output
    )
    assert "1 passed" in result.output, result.output
    assert "1 failed" in result.output, result.output


def test_given_both_saved_and_backup_capture_fds_closed_when_test_ends_then_later_tests_still_pass(
    nested,
):
    marker = nested.root / "later_passed.txt"
    nested.write(
        "test_unrestorable.py",
        f"""
import os
from pathlib import Path
from fleet_testkit import capture_guard


def test_destroys_saved_and_backup_fd(request):
    manager = request.config.pluginmanager.getplugin("capturemanager")
    os.close(manager._global_capturing.out.targetfd_save)
    backup = capture_guard._BACKUP_FDS.get("out")
    if backup is not None:
        os.close(backup[0])


def test_later_still_runs_and_passes():
    Path({str(marker)!r}).write_text("ok", encoding="utf-8")
    assert 2 + 2 == 4
""",
    )

    result = nested.run("-rfE")

    # Even though original stdout pipe was destroyed, pytest finishes cleanly without
    # AssertionError cascades and runs the later test to completion.
    assert result.returncode == 1
    assert marker.read_text(encoding="utf-8") == "ok"
    assert "AssertionError" not in result.output
