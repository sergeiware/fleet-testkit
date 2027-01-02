"""Per-test and per-shard runtime budget reporting for pytest runs."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

_REPORT_BUCKETS = ("passed", "failed", "xfailed", "xpassed", "error")


@dataclass(frozen=True)
class RuntimeBudget:
    per_test_seconds: float | None = None
    per_shard_seconds: float | None = None
    report_top_n: int = 0

    @property
    def active(self) -> bool:
        return (
            self.per_test_seconds is not None
            or self.per_shard_seconds is not None
            or self.report_top_n > 0
        )


@dataclass(frozen=True)
class BudgetReport:
    shard_seconds: float
    total_tests: int
    shard_over_budget: bool
    over_test_budget: tuple[tuple[str, float], ...]
    slowest: tuple[tuple[str, float], ...]


def parse_runtime_budget(raw: Mapping[str, object]) -> RuntimeBudget:
    per_test = raw.get("per_test_seconds")
    per_shard = raw.get("per_shard_seconds")
    top_n = raw.get("report_top_n", 0)
    return RuntimeBudget(
        per_test_seconds=float(per_test) if per_test is not None else None,
        per_shard_seconds=float(per_shard) if per_shard is not None else None,
        report_top_n=int(top_n),
    )


def collect_test_durations(stats: Mapping[str, list]) -> list[tuple[str, float]]:
    """Aggregate setup, call, and teardown durations per nodeid, slowest first."""
    totals: dict[str, float] = {}
    seen: set[int] = set()
    for bucket in _REPORT_BUCKETS:
        for report in stats.get(bucket, ()):
            nodeid = getattr(report, "nodeid", None)
            duration = getattr(report, "duration", None)
            if not nodeid or duration is None or id(report) in seen:
                continue
            seen.add(id(report))
            totals[nodeid] = totals.get(nodeid, 0.0) + float(duration)
    # Pytest files passing setup and teardown TestReports under stats[""].
    # Fold them into tests that actually ran (present in _REPORT_BUCKETS) so
    # skipped-only items are not inflated into total_tests.
    for report in stats.get("", ()):
        nodeid = getattr(report, "nodeid", None)
        duration = getattr(report, "duration", None)
        if not nodeid or duration is None or nodeid not in totals or id(report) in seen:
            continue
        seen.add(id(report))
        totals[nodeid] += float(duration)
    return sorted(totals.items(), key=lambda item: (-item[1], item[0]))


def evaluate_budget(
    durations: list[tuple[str, float]],
    shard_seconds: float,
    budget: RuntimeBudget,
) -> BudgetReport:
    over_test = (
        tuple(
            (nodeid, secs)
            for nodeid, secs in durations
            if secs > budget.per_test_seconds
        )
        if budget.per_test_seconds is not None
        else ()
    )
    shard_over = (
        budget.per_shard_seconds is not None
        and shard_seconds > budget.per_shard_seconds
    )
    slowest = tuple(durations[: budget.report_top_n]) if budget.report_top_n > 0 else ()
    return BudgetReport(
        shard_seconds=shard_seconds,
        total_tests=len(durations),
        shard_over_budget=shard_over,
        over_test_budget=over_test,
        slowest=slowest,
    )


def format_report(report: BudgetReport, budget: RuntimeBudget) -> list[str]:
    lines: list[str] = []
    if budget.per_shard_seconds is not None:
        status = "OVER BUDGET" if report.shard_over_budget else "within budget"
        lines.append(
            f"  shard duration: {report.shard_seconds:.2f}s / {budget.per_shard_seconds:g}s "
            f"({status}; {report.total_tests} test(s))"
        )
    else:
        lines.append(
            f"  shard duration: {report.shard_seconds:.2f}s ({report.total_tests} test(s))"
        )
    if budget.per_test_seconds is not None:
        lines.append(
            f"  per-test budget ({budget.per_test_seconds:g}s): "
            f"{len(report.over_test_budget)} test(s) over budget"
        )
    if report.slowest:
        lines.append(f"  slowest {len(report.slowest)} test(s):")
        for nodeid, secs in report.slowest:
            tag = (
                " [OVER]"
                if budget.per_test_seconds is not None
                and secs > budget.per_test_seconds
                else ""
            )
            lines.append(f"    {secs:6.2f}s  {nodeid}{tag}")
    elif report.over_test_budget:
        for nodeid, secs in report.over_test_budget:
            lines.append(f"    {secs:6.2f}s  {nodeid} [OVER]")
    return lines
