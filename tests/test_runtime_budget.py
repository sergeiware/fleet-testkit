"""Tests for per-test and per-shard runtime budget reporting."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from fleet_testkit import runtime_budget, settings


def test_given_setup_call_teardown_reports_when_collected_then_durations_sum_and_sort() -> (
    None
):
    stats = {
        "passed": [
            SimpleNamespace(nodeid="t.py::test_fast", duration=0.1),
            SimpleNamespace(nodeid="t.py::test_slow", duration=0.4),
            SimpleNamespace(nodeid="t.py::test_slow", duration=1.8),
            SimpleNamespace(nodeid="t.py::test_slow", duration=0.3),
        ],
        "failed": [
            SimpleNamespace(nodeid="t.py::test_mid", duration=1.0),
        ],
    }
    durations = runtime_budget.collect_test_durations(stats)
    assert [nodeid for nodeid, _ in durations] == [
        "t.py::test_slow",
        "t.py::test_mid",
        "t.py::test_fast",
    ]
    assert durations[0][1] == pytest.approx(2.5)


def test_given_budget_exceeded_when_formatted_then_flags_over_budget_tests_and_shard() -> (
    None
):
    budget = runtime_budget.RuntimeBudget(
        per_test_seconds=1.0,
        per_shard_seconds=2.0,
        report_top_n=2,
    )
    durations = [
        ("t.py::test_a", 1.5),
        ("t.py::test_b", 0.4),
        ("t.py::test_c", 0.1),
    ]
    report = runtime_budget.evaluate_budget(durations, shard_seconds=2.5, budget=budget)
    assert report.shard_over_budget is True
    assert report.over_test_budget == (("t.py::test_a", 1.5),)
    assert len(report.slowest) == 2
    text = "\n".join(runtime_budget.format_report(report, budget))
    assert "OVER BUDGET" in text
    assert "1 test(s) over budget" in text
    assert "t.py::test_a [OVER]" in text
    assert "t.py::test_c" not in text


@pytest.mark.parametrize(
    "bad_block",
    [
        "per_test_seconds = 0\n",
        "per_shard_seconds = -5\n",
        "report_top_n = -1\n",
        "unknown_key = 1\n",
    ],
)
def test_given_invalid_runtime_budget_table_when_loaded_then_raises_settings_error(
    tmp_path, bad_block: str
) -> None:
    (tmp_path / "pyproject.toml").write_text(
        f"[tool.fleet-testkit.runtime_budget]\n{bad_block}",
        encoding="utf-8",
    )
    with pytest.raises(settings.SettingsError):
        settings.load(tmp_path)


def test_given_configured_runtime_budget_when_pytest_runs_then_summary_names_slowest_tests(
    nested,
) -> None:
    nested.ini(testkit_lint="off")
    (nested.root / "pyproject.toml").write_text(
        "[tool.fleet-testkit.runtime_budget]\n"
        "per_test_seconds = 0.05\n"
        "per_shard_seconds = 60.0\n"
        "report_top_n = 2\n",
        encoding="utf-8",
    )
    nested.write(
        "test_budget_demo.py",
        "import time\n\n"
        "def test_fast():\n    assert True\n\n"
        "def test_over():\n    time.sleep(0.08)\n",
    )
    done = nested.run()
    assert done.returncode == 0, done.stdout + done.stderr
    assert "fleet-testkit: runtime budget" in done.stdout
    assert "test_budget_demo.py::test_over [OVER]" in done.stdout
    assert "1 test(s) over budget" in done.stdout


def test_given_no_runtime_budget_configured_when_pytest_runs_then_no_budget_section_prints(
    nested,
) -> None:
    nested.ini(testkit_lint="off")
    (nested.root / "pyproject.toml").write_text(
        '[project]\nname = "sample"\nversion = "0"\n',
        encoding="utf-8",
    )
    nested.write("test_plain.py", "def test_ok():\n    assert True\n")
    done = nested.run()
    assert done.returncode == 0, done.stdout + done.stderr
    assert "fleet-testkit: runtime budget" not in done.stdout


def test_given_slow_fixture_setup_when_pytest_runs_then_budget_includes_setup_duration(
    nested,
) -> None:
    nested.ini(testkit_lint="off")
    (nested.root / "pyproject.toml").write_text(
        "[tool.fleet-testkit.runtime_budget]\n"
        "per_test_seconds = 0.05\n"
        "per_shard_seconds = 60.0\n"
        "report_top_n = 2\n",
        encoding="utf-8",
    )
    nested.write(
        "test_fixture_budget.py",
        "import time\n"
        "import pytest\n\n"
        "@pytest.fixture\n"
        "def slow_setup():\n"
        "    time.sleep(0.08)\n"
        "    return 1\n\n"
        "def test_with_slow_setup(slow_setup):\n"
        "    assert slow_setup == 1\n\n"
        "@pytest.mark.skip(reason='skipped test must not count')\n"
        "def test_skipped():\n"
        "    assert True\n",
    )
    done = nested.run()
    assert done.returncode == 0, done.stdout + done.stderr
    assert "test_fixture_budget.py::test_with_slow_setup [OVER]" in done.stdout
    assert "1 test(s) over budget" in done.stdout
    assert "(within budget; 1 test(s))" in done.stdout


def test_given_pytest_session_when_summary_runs_then_shard_duration_uses_wall_clock(
    nested,
) -> None:
    nested.ini(testkit_lint="off")
    (nested.root / "pyproject.toml").write_text(
        "[tool.fleet-testkit.runtime_budget]\n"
        "per_shard_seconds = 0.05\n"
        "report_top_n = 1\n",
        encoding="utf-8",
    )
    nested.write(
        "test_wall_clock.py",
        "import time\n\ntime.sleep(0.08)\n\ndef test_instant():\n    assert True\n",
    )
    done = nested.run()
    assert done.returncode == 0, done.stdout + done.stderr
    assert "OVER BUDGET" in done.stdout
