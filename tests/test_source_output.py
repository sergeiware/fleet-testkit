"""Output comparisons preserve independent source expectations and case ordering."""

from __future__ import annotations

from collections import Counter
import json

import pytest

from fleet_testkit.source_output import compare_sequences


def test_given_a_changed_source_when_output_is_regenerated_then_the_comparison_tracks_it(
    tmp_path,
):
    source = tmp_path / "source.json"
    artifact = tmp_path / "artifact.txt"

    def render():
        rows = json.loads(source.read_text(encoding="utf-8"))
        artifact.write_text("\n".join(rows), encoding="utf-8")

    def difference():
        expected = json.loads(source.read_text(encoding="utf-8"))
        actual = artifact.read_text(encoding="utf-8").splitlines()
        return compare_sequences(expected, actual)

    source.write_text('["one", "two"]', encoding="utf-8")
    render()
    assert difference().matches
    source.write_text('["one", "three", "two"]', encoding="utf-8")
    assert difference().missing == Counter({"three": 1})
    render()
    assert difference().matches


def test_given_source_edits_when_output_changes_then_the_same_check_accepts_both_versions():
    for source, extracted in [
        ([" alpha ", "Beta"], ["alpha", "Beta"]),
        (["alpha", "Gamma", "Beta"], ["alpha", "Gamma", "Beta"]),
    ]:
        result = compare_sequences(source, extracted, key=str.strip)
        assert result.matches
        assert not result.missing and not result.extra and not result.duplicates
        assert not result.order_differs


@pytest.mark.parametrize(
    ("source", "actual", "missing", "extra", "duplicates", "order_differs"),
    [
        (["a", "b"], ["a"], {"b": 1}, {}, {}, False),
        (["a"], ["a", "stale"], {}, {"stale": 1}, {}, False),
        (["a", "b"], ["a", "a", "b"], {}, {"a": 1}, {"a": 2}, False),
        (["a", "b"], ["b", "a"], {}, {}, {}, True),
    ],
)
def test_given_output_drift_when_compared_then_the_difference_is_reported(
    source, actual, missing, extra, duplicates, order_differs
):
    result = compare_sequences(source, actual, require_unique=True)
    assert not result.matches
    assert result.missing == Counter(missing)
    assert result.extra == Counter(extra)
    assert result.duplicates == Counter(duplicates)
    assert result.order_differs is order_differs


def test_given_unordered_repeated_source_when_duplicates_are_allowed_then_it_matches():
    result = compare_sequences(["a", "a", "b"], ["b", "a", "a"], ordered=False)
    assert result.matches
    assert not result.duplicates
    assert not result.order_differs


def test_given_matching_repeated_entries_when_uniqueness_is_required_then_it_fails():
    result = compare_sequences(["a", "a"], ["a", "a"], require_unique=True)
    assert not result.matches
    assert result.duplicates == Counter({"a": 2})
    assert not result.missing and not result.extra


def test_given_records_when_a_projection_is_supplied_then_only_projected_fields_compare():
    source = [{"name": "A", "metadata": 1}, {"name": "B", "metadata": 2}]
    actual = [{"name": "A"}, {"name": "B"}]
    assert compare_sequences(source, actual, key=lambda row: row["name"]).matches
