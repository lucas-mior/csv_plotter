"""Headless regression tests for unit-aware scale grouping."""

import itertools
import unittest

import numpy as np
import pandas as pd

from csv_plotter_layout import (
    SignalRange, calculate_signal_ranges, group_is_compatible, group_signals,
    normalize_unit,
)


class SignalRangeTests(unittest.TestCase):
    def test_visible_increasing_and_decreasing_with_duplicate_endpoints(self):
        x = np.array([0, 1, 1, 2, 3, 3, 4])
        y = np.array([-1000, 10, 11, 12, 13, 14, 1000])
        for indices in (slice(None), slice(None, None, -1)):
            ranges = calculate_signal_ranges(x[indices], {"a": y[indices]},
                                             {"a": " [Pa] "}, x_limits=(3, 1))
            self.assertEqual(ranges["a"], SignalRange(10, 14, "Pa"))
        self.assertEqual(y[0], -1000)

    def test_monotonic_constant_x(self):
        self.assertEqual(calculate_signal_ranges([2, 2], {"a": [4, 8]},
                                                 x_limits=(2, 2))["a"],
                         SignalRange(4, 8))

    def test_nonmonotonic_x_uses_full_data(self):
        ranges = calculate_signal_ranges([0, 3, 1, 2], {"a": [-9, 9, 2, 4]},
                                         x_limits=(1, 2))
        self.assertEqual(ranges["a"], SignalRange(-9, 9))

    def test_nonnumeric_x_uses_full_data(self):
        self.assertEqual(calculate_signal_ranges(["a", "b"], {"y": [2, 9]},
                                                 x_limits=(0, 0))["y"],
                         SignalRange(2, 9))

    def test_nonfinite_pairs_ignored(self):
        ranges = calculate_signal_ranges([0, 1, np.nan, 3, np.inf, 5],
                                         {"a": [np.nan, 2, 900, 4, -900, np.inf]},
                                         x_limits=(3, 4))
        self.assertEqual(ranges["a"], SignalRange(2, 4))

    def test_nonfinite_y_inside_visible_interval(self):
        ranges = calculate_signal_ranges(np.arange(6),
                                         {"a": [-100, np.nan, 2, np.inf, 4, 100]},
                                         x_limits=(1, 4))
        self.assertEqual(ranges["a"], SignalRange(2, 4))

    def test_empty_interval_does_not_use_offscreen_data(self):
        self.assertEqual(calculate_signal_ranges([0, 1], {"a": [2, 3], "b": 5},
                                                 x_limits=(4, 5)),
                         {"a": SignalRange(), "b": SignalRange()})

    def test_scalar_references_and_nullable_series(self):
        x = pd.Series([0, 1, 2, 3], dtype="Int64", index=[4, 3, 2, 1])
        y = pd.Series([100, pd.NA, 6, -100], dtype="Float64")
        ranges = calculate_signal_ranges(x, {"a": y, "reference": 7},
                                         {"reference": "bar"}, x_limits=(1, 2))
        self.assertEqual(ranges, {"a": SignalRange(6, 6),
                                  "reference": SignalRange(7, 7, "bar")})
        self.assertTrue(pd.isna(y.iloc[1]))

    def test_missing_and_nonnumeric_ranges(self):
        signals = {"nan": [np.nan, np.inf], "text": ["1", "2"],
                   "complex": [1 + 2j, 3 + 4j], "bad_scalar": np.inf}
        ranges = calculate_signal_ranges([0, 1], signals)
        self.assertEqual(ranges, dict.fromkeys(signals, SignalRange()))
        self.assertEqual(calculate_signal_ranges([], {"a": [], "b": 2}),
                         {"a": SignalRange(), "b": SignalRange()})
        self.assertEqual(calculate_signal_ranges([np.nan], {"a": 2})["a"],
                         SignalRange())

    def test_invalid_inputs(self):
        for x, signals in (([[1]], {"a": [1]}), ([1, 2], {"a": [1]}),
                           ([1], {"a": [[1]]})):
            with self.assertRaises(ValueError):
                calculate_signal_ranges(x, signals)
        with self.assertRaises(ValueError):
            calculate_signal_ranges([1], {"a": 1}, x_limits=(0, np.inf))
        for bounds in ((None, 1), (2, 1), (0, np.inf), (np.nan, 0)):
            with self.assertRaises(ValueError):
                SignalRange(*bounds)

    def test_full_large_dataset_and_narrow_window(self):
        x = np.arange(1_000_000)
        y = pd.Series(x * 2)
        self.assertEqual(calculate_signal_ranges(x, {"y": y},
                                                 x_limits=(12345, 12347))["y"],
                         SignalRange(24690, 24694))

    def test_large_multisignal_narrow_window(self):
        x = np.arange(1_000_000, dtype=float)
        signals = {f"s{i}": x * 10. ** i for i in range(12)}
        ranges = calculate_signal_ranges(x, signals, x_limits=(100, 200))
        for i, (name, bounds) in enumerate(ranges.items()):
            self.assertEqual(bounds, SignalRange(100 * 10. ** i, 200 * 10. ** i))
        groups = group_signals(ranges)
        self.assertCountEqual(itertools.chain.from_iterable(groups), signals.keys())
        self.assertTrue(all(group_is_compatible(ranges[n] for n in group)
                            for group in groups))


class ScaleGroupingTests(unittest.TestCase):
    def test_planned_cases(self):
        cases = [((0, 100, "Pa"), (0, 50, "K"), 1),
                 ((0, 100, "Pa"), (0, 7, "K"), 2),
                 ((0, 100, "Pa"), (0, 7, "Pa"), 1),
                 ((0, 100, "Pa"), (0, 1, "Pa"), 2),
                 ((100, 110, "Pa"), (200, 210, "Pa"), 1),
                 ((100, 110, "Pa"), (1000, 1010, "Pa"), 2),
                 ((0, 100, "Pa"), (50, 50, "Pa"), 1),
                 ((0, 100, "Pa"), (10000, 10000, "Pa"), 2),
                 ((0, 100, ""), (0, 7, ""), 2)]
        for a, b, count in cases:
            with self.subTest(a=a, b=b):
                self.assertEqual(len(group_signals({"a": SignalRange(*a),
                                                    "b": SignalRange(*b)})), count)

    def test_unit_normalization_case_and_no_conversion(self):
        self.assertEqual(normalize_unit(" [ Pa ] "), "Pa")
        self.assertEqual(normalize_unit(None), "")
        self.assertEqual(normalize_unit(np.nan), "")
        self.assertEqual(normalize_unit(pd.NA), "")
        for unit, expected in ((" [Pa] ", True), ("pa", False),
                               ("bar", False), ("", False), (None, False),
                               (np.nan, False), (pd.NA, False)):
            self.assertEqual(group_is_compatible([SignalRange(0, 100, "Pa"),
                                                   SignalRange(0, 7, unit)]),
                             expected)

    def test_exact_threshold_and_configurable_slack(self):
        a = SignalRange(0, 100, "Pa")
        self.assertTrue(group_is_compatible([a, SignalRange(0, 5, "Pa")]))
        self.assertTrue(group_is_compatible([a, SignalRange(0, 10, "K")]))
        self.assertFalse(group_is_compatible([a, SignalRange(0, 7, "Pa")],
                                              same_unit_slack=1))
        self.assertTrue(group_is_compatible([a, SignalRange(0, 7, "Pa")],
                                             minimum_relative_amplitude=0.2,
                                             same_unit_slack=3))

    def test_whole_group_checked_after_adding_signal(self):
        ranges = {"a": SignalRange(0, 100, "Pa"),
                  "b": SignalRange(0, 7, "Pa"),
                  "c": SignalRange(0, 80, "K")}
        self.assertEqual(group_signals(ranges), [["a", "b"], ["c"]])
        self.assertFalse(group_is_compatible(ranges.values()))
        # The new signal is visible, but it would flatten an existing signal.
        self.assertFalse(group_is_compatible([SignalRange(0, 10),
                                              SignalRange(0, 101)]))

    def test_prefer_same_unit_compatible_group(self):
        ranges = {"a": SignalRange(0, 100, "K"),
                  "b": SignalRange(90, 110, "Pa"),
                  "c": SignalRange(0, 100, "Pa"),
                  "d": SignalRange(92, 98, "Pa")}
        # a and b initially incompatible if threshold is 25%; c could join
        # a, but b's group has matching units with the slack applied.
        self.assertEqual(group_signals(ranges, minimum_relative_amplitude=0.25),
                         [["a"], ["b", "c"], ["d"]])

    def test_retain_previous_order_and_remove_stale_duplicates(self):
        ranges = {"a": SignalRange(0, 100), "b": SignalRange(0, 2),
                  "c": SignalRange(0, 90)}
        previous = [["stale", "b", "b"], ["c", "a"], ["a"]]
        self.assertEqual(group_signals(ranges, previous_groups=previous),
                         [["b"], ["c", "a"]])
        self.assertEqual(previous[0], ["stale", "b", "b"])

    def test_incompatible_previous_assignment_is_split(self):
        ranges = {"a": SignalRange(0, 100), "b": SignalRange(0, 1),
                  "c": SignalRange(0, 80)}
        self.assertEqual(group_signals(ranges, previous_groups=[["a", "b", "c"]]),
                         [["a", "c"], ["b"]])

    def test_consolidation_after_deselection(self):
        ranges = {"a": SignalRange(0, 100), "b": SignalRange(0, 60)}
        self.assertEqual(group_signals(ranges, previous_groups=[["a", "removed"],
                                                                ["b"], ["gone"]]),
                         [["a", "b"]])

    def test_no_range_keeps_prior_layout_without_evidence(self):
        ranges = {"a": SignalRange(unit="Pa"), "b": SignalRange(unit="K"),
                  "c": SignalRange(unit="K")}
        self.assertEqual(group_signals(ranges, previous_groups=[["a"], ["b"]]),
                         [["a"], ["b", "c"]])
        self.assertEqual(group_signals({}), [])

    def test_constants_and_missing_ranges(self):
        self.assertTrue(group_is_compatible([SignalRange(3, 3), SignalRange(8, 8)]))
        self.assertTrue(group_is_compatible([SignalRange(0, 10), SignalRange()]))
        self.assertFalse(group_is_compatible([SignalRange(0, 100, "Pa"),
                                              SignalRange(0, 7, "Pa"),
                                              SignalRange(unit="")]))

    def test_large_finite_extrema_do_not_overflow_grouping(self):
        self.assertTrue(group_is_compatible([SignalRange(-1e308, 1e308),
                                             SignalRange(-1e308, 0)]))
        self.assertFalse(group_is_compatible([SignalRange(-1e308, 1e308),
                                              SignalRange(0, 1e306)]))

    def test_invalid_parameters(self):
        for threshold, slack in ((0, 2), (1.1, 2), (np.nan, 2),
                                 (0.1, 0.5), (0.1, np.inf)):
            for func, values in ((group_signals, {}), (group_is_compatible, [])):
                with self.assertRaises(ValueError):
                    func(values, minimum_relative_amplitude=threshold,
                         same_unit_slack=slack)

    def test_every_group_compatible_and_every_signal_assigned_once(self):
        rng = np.random.default_rng(41)
        ranges = {}
        for i in range(60):
            amplitude = 10 ** rng.uniform(-4, 4)
            offset = rng.uniform(-2, 2) * amplitude
            ranges[str(i)] = SignalRange(offset, offset + amplitude,
                                         ("Pa", "K", "")[i % 3])
        groups = group_signals(ranges)
        self.assertEqual(groups, group_signals(ranges))
        self.assertCountEqual(itertools.chain.from_iterable(groups), ranges.keys())
        for group in groups:
            self.assertTrue(group_is_compatible(ranges[n] for n in group))
        for first, second in itertools.combinations(groups, 2):
            self.assertFalse(group_is_compatible(ranges[n] for n in first + second))
        self.assertEqual(groups, group_signals(ranges, previous_groups=groups))


if __name__ == "__main__":
    unittest.main()
