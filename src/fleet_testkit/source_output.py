"""Compare extracted output to independently obtained source values.

The caller owns both parsers and chooses only normalization that preserves the
contract. This helper does not establish that either parser or source is independent.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Hashable, Iterable
from dataclasses import dataclass
from typing import TypeVar

Item = TypeVar("Item")
Key = TypeVar("Key", bound=Hashable)


@dataclass(frozen=True)
class SequenceDifference:
    """Differences in normalized values; counts preserve repeated entries."""

    missing: Counter
    extra: Counter
    duplicates: Counter
    order_differs: bool

    @property
    def matches(self) -> bool:
        return not (self.missing or self.extra or self.duplicates or self.order_differs)


def compare_sequences(
    expected: Iterable[Item],
    actual: Iterable[Item],
    *,
    key: Callable[[Item], Key] | None = None,
    ordered: bool = True,
    require_unique: bool = False,
) -> SequenceDifference:
    """Compare both sources without calling the output generator.

    ``key`` projects or normalizes each item to a hashable value. Set ``ordered``
    false where order is not a contract, and ``require_unique`` true only where
    duplicates are forbidden. An order difference is reported only after the
    two multisets agree; missing and extra entries otherwise explain the drift.
    """
    project = key if key is not None else lambda item: item
    source_values = [project(item) for item in expected]
    output_values = [project(item) for item in actual]
    source_counts = Counter(source_values)
    output_counts = Counter(output_values)
    return SequenceDifference(
        missing=source_counts - output_counts,
        extra=output_counts - source_counts,
        duplicates=Counter(
            {item: count for item, count in output_counts.items() if count > 1}
        )
        if require_unique
        else Counter(),
        order_differs=ordered
        and source_counts == output_counts
        and source_values != output_values,
    )
