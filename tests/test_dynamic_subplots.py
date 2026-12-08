"""Headless regression checks for the time-domain subplot collection."""

import ast
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

import matplotlib
import numpy as np
import pandas as pd

matplotlib.use("Agg")
from matplotlib.axes import Axes
from matplotlib.backend_bases import MouseEvent, NavigationToolbar2
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from matplotlib.lines import Line2D

from csv_plotter_layout import calculate_signal_ranges, group_signals
from csv_plotter_units import ColumnRegistry


FUNCTIONS = {
    "rebuild_plot_subplots", "plot_axis_assignments", "selection_x_limits", "set_plot_groups",
    "clear_plot_artists", "configure_y_axis_labels_and_ticks",
    "configure_plot_x_labels", "get_axes_label_from_units", "add_plot",
    "remove_plot", "put_legends", "custom_ticks", "rescale_visible_y",
    "redraw_plots", "set_manual_selection", "reset_plot",
    "on_x_button_toggled", "visible_x_rows", "on_title_button_clicked",
}


def load_plot_functions():
    source = Path(__file__).resolve().parents[1] / "csv_plotter.py"
    tree = ast.parse(source.read_text(encoding="utf-8"))
    nodes = [node for node in tree.body if isinstance(node, ast.FunctionDef)
             and node.name in FUNCTIONS]
    nodes.extend(node for node in tree.body if isinstance(node, ast.ClassDef)
                 and node.name == "PlotNavigationToolbar")
    return compile(ast.Module(body=nodes, type_ignores=[]), str(source), "exec")


class DynamicSubplotTests(unittest.TestCase):
    def setUp(self):
        self.figure = Figure(figsize=(14, 9), layout="constrained")
        self.canvas = FigureCanvasAgg(self.figure)
        self.names = ["a", "b", "c", "d", "e"]
        self.units = dict(zip(self.names, ["K", "bar", "kg/s", "m", "Hz"]))
        self.units["reference"] = "bar"
        self.frame = pd.DataFrame({
            "time": np.arange(5.),
            "other_x": np.arange(10., 60., 10.),
            **{name: np.array([0., 1., 2., 3., 100.]) * 100.**index
               for index, name in enumerate(self.names)},
        })
        self.state = {
            "Axes": Axes, "Line2D": Line2D, "FigureCanvas": FigureCanvasAgg,
            "NavigationToolbar2GTK4": NavigationToolbar2,
            "np": np, "pd": pd, "canvas": self.canvas,
            "plot_subplots": [], "plot_groups": None,
            "automatic_layout": False, "automatic_selection": [],
            "layout_selector_rows": {}, "layout_controls": {},
            "updating_layout_selector": False,
            "manual_selection": {"left": ["a"], "right": ["b"]},
            "custom_labels": {"left": None, "right": None},
            "data_frame": self.frame, "x_data": self.frame.time,
            "column_registry": ColumnRegistry(),
            "colors": {name: "blue" for name in [*self.names, "reference"]},
            "styles": {name: "solid" for name in [*self.names, "reference"]},
            "named_value_by_display_name": {"reference": {"value": 50.}},
            "selector_unit": self.units.__getitem__,
            "plot_notebook": None, "FONTSIZE": 22, "filebase": "example.tsv",
            "get_button_name": lambda button: button.name,
            "metadata_name": lambda name: False,
            "Gtk": SimpleNamespace(CheckButton=SimpleNamespace(
                get_active=lambda button: button.active)),
        }
        exec(load_plot_functions(), self.state)
        self.state["rebuild_plot_subplots"](self.figure, (True,))
        self.state["set_plot_groups"](None)

    def apply(self, groups):
        self.state["set_plot_groups"](groups)

    def assignments(self):
        return list(self.state["plot_axis_assignments"]())

    def assert_artists_match(self, groups):
        assignments = self.assignments()
        self.assertEqual([names for _, _, names in assignments], groups)
        self.assertEqual(len(self.figure.axes), len(groups))
        for axes, _, names in assignments:
            self.assertEqual([line.get_label() for line in axes.lines], names)
            if names:
                self.assertEqual([text.get_text() for text in
                                  axes.get_legend().get_texts()], names)
            else:
                self.assertIsNone(axes.get_legend())

    def test_stage2_groups_render_as_five_axes_in_three_subplots(self):
        ranges = calculate_signal_ranges(
            self.frame.time, {name: self.frame[name] for name in self.names},
            self.units)
        groups = group_signals(ranges)
        self.assertEqual(groups, [[name] for name in self.names])
        self.apply(groups)
        self.assert_artists_match(groups)
        pairs = self.state["plot_subplots"]
        self.assertEqual(len(pairs), 3)
        self.assertIsNone(pairs[-1][1])
        self.assertEqual([side for _, side, _ in self.assignments()],
                         ["left", "right", "left", "right", "left"])
        for index, (left, _) in enumerate(pairs):
            self.assertEqual(left.get_subplotspec().rowspan.start, index)
            self.assertEqual(left.get_xlabel(), "time" if index == 2 else "")
            self.assertEqual(any(t.get_visible() for t in left.get_xticklabels()),
                             index == 2)
        for axes, _, names in self.assignments():
            self.assertEqual(axes.get_ylabel(), f"[{self.units[names[0]]}]")
            self.assertTrue(axes.get_shared_x_axes().joined(axes, pairs[0][0]))
            self.assertLessEqual(axes.get_xlim()[0], 0.)
            self.assertGreaterEqual(axes.get_xlim()[1], 4.)
            self.assertGreaterEqual(axes.get_ylim()[1], self.frame[names[0]].max())
        # Shared X navigation and independent Y limits.
        pairs[-1][0].set_xlim(1, 3)
        for axes, _, _ in self.assignments():
            self.assertEqual(axes.get_xlim(), (1., 3.))
        first_y = pairs[0][0].get_ylim()
        pairs[-1][0].set_ylim(1, 2)
        self.assertEqual(pairs[0][0].get_ylim(), first_y)

    def test_shrink_expand_and_restore_manual_without_stale_axes(self):
        self.apply([[name] for name in self.names])
        old_axes = list(self.figure.axes)
        self.state["on_title_button_clicked"](SimpleNamespace(active=True))
        self.apply([["a", "b"], ["c"]])
        self.assert_artists_match([["a", "b"], ["c"]])
        self.assertTrue(all(axes not in self.figure.axes for axes in old_axes))
        self.assertEqual([text.get_text() for text in self.figure.texts],
                         ["example.tsv"])
        self.apply([["d"]])
        self.assert_artists_match([["d"]])
        self.assertIsNone(self.state["axes_right"])
        self.apply([])
        self.assert_artists_match([[]])
        self.assertEqual(self.state["axes_left"].get_ylabel(), "")
        self.assertFalse(self.state["axes_left"].get_yticklabels())
        self.apply(None)
        self.assert_artists_match([["a"], ["b"]])
        self.assertEqual(self.state["manual_selection"],
                         {"left": ["a"], "right": ["b"]})
        self.assertEqual([text.get_text() for text in self.figure.texts],
                         ["example.tsv"])

    def test_figure_title_and_export_include_all_subplots(self):
        self.apply([[name] for name in self.names])
        self.state["on_title_button_clicked"](SimpleNamespace(active=True))
        self.assertEqual(len(self.figure.texts), 1)
        self.assertTrue(self.figure.texts[0].get_visible())
        self.assertTrue(all(not axis.get_title() for axis in self.figure.axes))
        output = BytesIO()
        self.figure.savefig(output, format="svg")
        svg = output.getvalue().decode()
        self.assertEqual(svg.count("<!-- example.tsv -->"), 1)
        for name in self.names:
            self.assertIn(f"<!-- {name} -->", svg)
        self.state["on_title_button_clicked"](SimpleNamespace(active=False))
        self.apply([["a"]])
        self.assertFalse(self.figure.texts[0].get_visible())

    def test_same_topology_reuses_axes_and_redraw_does_not_duplicate_lines(self):
        self.apply([["a"], ["b"], ["c"]])
        axes_before = list(self.figure.axes)
        for _ in range(2):
            self.apply([["e", "d"], ["a"], ["b"]])
            self.state["redraw_plots"]()
            self.assert_artists_match([["e", "d"], ["a"], ["b"]])
            self.assertEqual(self.figure.axes, axes_before)
        self.state["clear_plot_artists"]()
        self.assertTrue(all(not axes.lines for axes in axes_before))
        self.assertEqual(self.state["plot_groups"], [["e", "d"], ["a"], ["b"]])
        self.apply(self.state["plot_groups"])
        self.assert_artists_match([["e", "d"], ["a"], ["b"]])

    def test_grouped_style_change_reuses_artists_and_preserves_view(self):
        self.apply([["a"], ["b"], ["c", "reference"]])
        self.state["axes_left"].set_xlim(1, 3)
        self.state["rescale_visible_y"]()
        axes = [axis for axis, _, _ in self.assignments()]
        lines = [list(axis.lines) for axis in axes]
        limits = [axis.get_ylim() for axis in axes]
        self.state["styles"]["c"] = "dashed"
        self.state["colors"]["c"] = "green"
        self.state["reset_plot"]("c")
        self.assertEqual([axis for axis, _, _ in self.assignments()], axes)
        self.assertEqual([list(axis.lines) for axis in axes], lines)
        self.assertEqual([axis.get_ylim() for axis in axes], limits)
        self.assertEqual(lines[-1][0].get_linestyle(), "--")
        self.assertEqual(lines[-1][0].get_color(), "green")
        self.assertEqual(self.state["plot_groups"], [["a"], ["b"], ["c", "reference"]])
        self.assertEqual(self.state["axes_left"].get_xlim(), (1, 3))

    def test_many_axes_render_with_compact_labels(self):
        self.figure.set_size_inches(11, 8)
        names = []
        for index in range(12):
            name = f"signal_{index}"
            names.append(name)
            self.frame[name] = self.frame.a * 100. ** index
            self.units[name] = "Pa"
            self.state["colors"][name] = "blue"
            self.state["styles"][name] = "solid"
        groups = group_signals(calculate_signal_ranges(
            self.frame.time, {name: self.frame[name] for name in names}, self.units))
        self.assertEqual(len(groups), 12)
        self.apply(groups)
        self.assert_artists_match(groups)
        for left, right in self.state["plot_subplots"]:
            self.assertGreater(left.bbox.height, 40)
            self.assertLess(left.yaxis.label.get_fontsize(), self.state["FONTSIZE"])
            self.assertLess(right.yaxis.label.get_fontsize(), self.state["FONTSIZE"])
        self.apply(None)
        self.assertEqual(self.state["axes_left"].yaxis.label.get_fontsize(),
                         self.state["FONTSIZE"])

    def test_indexed_visible_fit_matches_mask_for_large_multiaxis_data(self):
        self.apply([["a"], ["b"], ["c"], ["d"], ["e"]])
        axes = [axis for axis, _, _ in self.assignments()]
        # Repeat every timestamp so exact interval boundaries exercise both
        # searchsorted sides. Include NaN/inf Y and reverse X and Y together.
        x = np.repeat(np.arange(100_000, dtype=float), 2)
        y = np.sin(x * 0.01)
        y[100_002] = np.nan
        y[100_005] = np.inf
        for timestamps, samples in ((x, y), (x[::-1], y[::-1])):
            self.state["x_data"] = pd.Series(timestamps, name="time")
            for index, axis in enumerate(axes):
                for line in list(axis.lines):
                    line.remove()
                axis.plot(timestamps, samples * 100. ** index)
            for window in ((50_000, 50_020), (50_020, 50_000), (1e6, 1e6+1)):
                with self.subTest(decreasing=timestamps[0] > timestamps[-1],
                                  window=window):
                    for axis in axes:
                        axis.set_ylim(-2, 2)
                    self.state["rescale_visible_y"](axes, window)
                    expected = [axis.get_ylim() for axis in axes]
                    for axis in axes:
                        axis.set_ylim(-2, 2)
                    self.state["rescale_visible_y"](x_limits=window)
                    np.testing.assert_allclose([axis.get_ylim() for axis in axes],
                                               expected)

    def test_custom_manual_labels_are_restored_after_grouped_layout(self):
        self.state["configure_y_axis_labels_and_ticks"]("custom", "left")
        self.apply([["c"], ["d"], ["a"]])
        self.assertEqual(self.state["axes_left"].get_ylabel(), "[kg/s]")
        self.apply(None)
        self.assertEqual(self.state["axes_left"].get_ylabel(), "custom")

    def test_grouped_style_update_and_x_change_reach_last_subplot(self):
        self.apply([["a"], ["b"], ["c", "reference"]])
        self.state["styles"]["reference"] = "dotted"
        self.state["colors"]["reference"] = "red"
        self.state["reset_plot"]("reference")
        last = self.state["plot_subplots"][-1][0]
        line = last.lines[-1]
        self.assertEqual(line.get_label(), "reference")
        self.assertEqual(line.get_linestyle(), ":")
        self.assertEqual(line.get_color(), "red")
        np.testing.assert_array_equal(line.get_ydata(), np.full(5, 50.))
        self.state["on_x_button_toggled"](
            SimpleNamespace(name="other_x", active=True))
        for axes, _, _ in self.assignments():
            for line in axes.lines:
                np.testing.assert_array_equal(line.get_xdata(), self.frame.other_x)
        self.assertEqual(last.get_xlabel(), "other_x")
        self.assertEqual(self.state["axes_left"].get_xlabel(), "")

    def test_navigation_history_is_cleared_only_when_axes_are_replaced(self):
        toolbar = Mock()
        self.canvas.toolbar = toolbar
        # Agg's draw accesses the toolbar's wait-cursor context manager.
        # Use a real null context for that method.
        from contextlib import nullcontext
        toolbar._wait_cursor_for_draw_cm.side_effect = nullcontext
        self.apply([["a"], ["b"]])
        toolbar.update.assert_not_called()
        self.apply([["a"], ["b"], ["c"]])
        toolbar.update.assert_called_once()
        self.apply([["c"], ["b"], ["a"]])
        toolbar.update.assert_called_once()

    def test_invalid_groups_are_rejected_without_changing_layout(self):
        self.apply([["a"], ["b"], ["c"]])
        axes_before = list(self.figure.axes)
        for invalid in ([["a"], []], [["a"], ["a"]], [["missing"]]):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.apply(invalid)
            self.assertEqual(self.figure.axes, axes_before)
            self.assert_artists_match([["a"], ["b"], ["c"]])

    def test_visible_y_fit_reaches_all_subplots(self):
        self.apply([[name] for name in self.names])
        self.state["redraw_plots"](autoscale_y=True, x_limits=(1, 3))
        for axes, _, names in self.assignments():
            visible = self.frame[names[0]].iloc[1:4]
            low, high = axes.get_ylim()
            self.assertLess(low, visible.min())
            self.assertGreater(high, visible.max())
            self.assertLess(high, self.frame[names[0]].max())
            self.assertEqual(axes.get_xlim(), (1., 3.))


    def assert_visible_fit(self, limits):
        low_x, high_x = sorted(limits)
        visible = self.frame.time.between(low_x, high_x)
        for axes, _, names in self.assignments():
            np.testing.assert_allclose(axes.get_xlim(), limits)
            if not names:
                continue
            values = self.frame.loc[visible, names].to_numpy()
            low, high = axes.get_ylim()
            self.assertLess(low, values.min())
            self.assertGreater(high, values.max())
            self.assertLess(high, self.frame[names].to_numpy().max())

    def test_group_changes_keep_visible_x_with_independent_y_fit(self):
        self.state["axes_left"].set_xlim(1, 3)
        self.apply([["a"], ["b"], ["c"]])
        self.assert_visible_fit((1, 3))
        axes_before = list(self.figure.axes)
        self.apply([["d"], ["a"], ["e"]])
        self.assertEqual(self.figure.axes, axes_before)
        self.assert_visible_fit((1, 3))
        self.apply([["c"]])
        self.assert_visible_fit((1, 3))
        self.apply([])
        self.assertEqual(self.state["axes_left"].get_xlim(), (1, 3))
        self.apply([["e"]])
        self.assert_visible_fit((1, 3))
        self.apply(None)
        self.assert_visible_fit((1, 3))

    def test_decreasing_x_with_inverted_limits_survives_rebuild(self):
        self.state["x_data"] = pd.Series([4, 3, 2, 2, 0], name="time")
        self.state["set_plot_groups"](None, preserve_x=False)
        self.state["axes_left"].set_xlim(3, 2)
        self.apply([["a"], ["b"], ["c"]])
        for axes, _, names in self.assignments():
            self.assertEqual(axes.get_xlim(), (3, 2))
            self.assertFalse(axes.get_autoscalex_on())
            values = self.frame[names[0]].iloc[1:4]
            low, high = axes.get_ylim()
            self.assertLess(low, values.min())
            self.assertGreater(high, values.max())
            self.assertLess(high, self.frame[names[0]].max())

    def test_nonmonotonic_x_refits_entire_grouped_layout(self):
        self.state["x_data"] = pd.Series([0, 3, 1, 2, 4], name="time")
        self.state["set_plot_groups"](None, preserve_x=False)
        self.state["axes_left"].set_xlim(1, 3)
        self.apply([["a"], ["b"], ["c"]])
        for axes, _, names in self.assignments():
            self.assertLessEqual(axes.get_xlim()[0], 0)
            self.assertGreaterEqual(axes.get_xlim()[1], 4)
            self.assertGreaterEqual(axes.get_ylim()[1], self.frame[names[0]].max())

    def test_explicit_full_fit_and_x_change_discard_old_view(self):
        toolbar = self.state["PlotNavigationToolbar"](self.canvas)
        self.apply([["a"], ["b"], ["c"]])
        self.state["axes_left"].set_xlim(1, 3)
        toolbar.push_current()
        self.state["set_plot_groups"]([["a"], ["b"], ["d"]], preserve_x=False)
        self.assertLessEqual(self.state["axes_left"].get_xlim()[0], 0)
        self.assertGreaterEqual(self.state["axes_left"].get_xlim()[1], 4)
        toolbar.back()
        self.assertGreaterEqual(self.state["axes_left"].get_xlim()[1], 4)
        self.state["axes_left"].set_xlim(1, 3)
        toolbar.push_current()
        self.state["on_x_button_toggled"](
            SimpleNamespace(name="other_x", active=True))
        toolbar.home()
        for axes, _, _ in self.assignments():
            self.assertLessEqual(axes.get_xlim()[0], 10)
            self.assertGreaterEqual(axes.get_xlim()[1], 50)

    def test_home_and_back_after_reconstruction_use_new_axes(self):
        toolbar = self.state["PlotNavigationToolbar"](self.canvas)
        toolbar.push_current()
        self.state["axes_left"].set_xlim(1, 3)
        toolbar.push_current()
        old_axes = list(self.figure.axes)
        self.apply([["a"], ["b"], ["c"]])
        self.assert_visible_fit((1, 3))
        self.assertTrue(all(axes not in self.figure.axes for axes in old_axes))
        toolbar.home()
        for axes, _, names in self.assignments():
            self.assertLessEqual(axes.get_xlim()[0], 0)
            self.assertGreaterEqual(axes.get_xlim()[1], 4)
            self.assertGreaterEqual(axes.get_ylim()[1], self.frame[names[0]].max())
        # Home appends a full-view entry, so Back returns to the preserved zoom.
        toolbar.back()
        self.assert_visible_fit((1, 3))
        toolbar.forward()
        self.assertGreaterEqual(self.state["axes_left"].get_xlim()[1], 4)

    def test_home_after_empty_layout_is_repopulated(self):
        toolbar = self.state["PlotNavigationToolbar"](self.canvas)
        self.state["axes_left"].set_xlim(1, 3)
        self.apply([["a"], ["b"], ["c"]])
        self.apply([])
        self.apply([["e"]])
        self.assert_visible_fit((1, 3))
        toolbar.home()
        self.assertLessEqual(self.state["axes_left"].get_xlim()[0], 0)
        self.assertGreaterEqual(self.state["axes_left"].get_xlim()[1], 4)

    def test_navigation_in_last_subplot_refits_all_axes_without_regrouping(self):
        toolbar = self.state["PlotNavigationToolbar"](self.canvas)
        groups = [["a"], ["b"], ["c"]]
        self.apply(groups)
        last = self.state["plot_subplots"][-1][0]
        self.canvas.draw()
        center_y = (last.bbox.y0 + last.bbox.y1) / 2
        start_x = last.transData.transform((0.8, 0))[0]
        stop_x = last.transData.transform((3.2, 0))[0]
        toolbar.press_zoom(MouseEvent("button_press_event", self.canvas,
                                      start_x, center_y, button=1, key="x"))
        toolbar.release_zoom(MouseEvent("button_release_event", self.canvas,
                                        stop_x, center_y, button=1, key="x"))
        limits = last.get_xlim()
        self.assertAlmostEqual(limits[0], 0.8, delta=0.02)
        self.assertAlmostEqual(limits[1], 3.2, delta=0.02)
        self.assert_visible_fit(limits)
        self.assertEqual(self.state["plot_groups"], groups)
        rows = self.state["visible_x_rows"](
            self.frame, self.frame.time, self.state["axes_left"].get_xlim())
        pd.testing.assert_frame_equal(rows, self.frame.iloc[1:4])
        self.canvas.draw()
        start_x = (last.bbox.x0 + last.bbox.x1) / 2
        center_y = (last.bbox.y0 + last.bbox.y1) / 2
        # Pan right in data space by dragging left in pixel space.
        stop_x = start_x - last.bbox.width * 0.1
        toolbar.press_pan(MouseEvent("button_press_event", self.canvas,
                                     start_x, center_y, button=1, key="x"))
        toolbar.drag_pan(MouseEvent("motion_notify_event", self.canvas,
                                    stop_x, center_y, buttons={1}, key="x"))
        toolbar.release_pan(MouseEvent("button_release_event", self.canvas,
                                       stop_x, center_y, button=1, key="x"))
        new_limits = last.get_xlim()
        self.assertGreater(new_limits[0], limits[0])
        self.assert_visible_fit(new_limits)
        self.assertEqual(self.state["plot_groups"], groups)
        toolbar.back()
        self.assert_visible_fit(limits)
        toolbar.forward()
        self.assert_visible_fit(new_limits)

    def test_y_only_zoom_keeps_other_axes_and_shared_x_unchanged(self):
        toolbar = self.state["PlotNavigationToolbar"](self.canvas)
        self.apply([["a"], ["b"], ["c"]])
        self.canvas.draw()
        last = self.state["plot_subplots"][-1][0]
        first_y = self.state["axes_left"].get_ylim()
        x_limits = last.get_xlim()
        original_y = last.get_ylim()
        center_x = (last.bbox.x0 + last.bbox.x1) / 2
        start_y = last.bbox.y0 + last.bbox.height * 0.25
        stop_y = last.bbox.y0 + last.bbox.height * 0.75
        toolbar.press_zoom(MouseEvent("button_press_event", self.canvas,
                                      center_x, start_y, button=1, key="y"))
        toolbar.release_zoom(MouseEvent("button_release_event", self.canvas,
                                        center_x, stop_y, button=1, key="y"))
        self.assertEqual(last.get_xlim(), x_limits)
        self.assertEqual(self.state["axes_left"].get_ylim(), first_y)
        self.assertGreater(last.get_ylim()[0], original_y[0])
        self.assertLess(last.get_ylim()[1], original_y[1])
        new_y = last.get_ylim()
        toolbar.back()
        self.assertEqual(last.get_ylim(), original_y)
        toolbar.forward()
        self.assertEqual(last.get_ylim(), new_y)


    def test_history_does_not_restore_y_limits_from_old_assignments(self):
        toolbar = self.state["PlotNavigationToolbar"](self.canvas)
        self.apply([["a"], ["b"], ["c"]])
        self.state["redraw_plots"](autoscale_y=True, x_limits=(1, 3))
        toolbar.push_current()
        self.state["axes_left"].set_ylim(1.5, 2.5)
        toolbar.push_current()
        self.apply([["e"], ["b"], ["c"]])
        self.assert_visible_fit((1, 3))
        toolbar.back()
        self.assert_visible_fit((1, 3))
        toolbar.forward()
        self.assert_visible_fit((1, 3))


if __name__ == "__main__":
    unittest.main()
