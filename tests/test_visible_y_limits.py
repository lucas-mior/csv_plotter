"""Headless checks for time-domain Y limits after navigation."""

import ast
import unittest
from pathlib import Path
from types import SimpleNamespace

import matplotlib
import numpy as np
import pandas as pd

matplotlib.use("Agg")
from matplotlib.axes import Axes
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from matplotlib.lines import Line2D


def load_rescale_visible_y():
    source_path = Path(__file__).resolve().parents[1] / "csv_plotter.py"
    source = source_path.read_text()
    module = ast.parse(source)
    node = next(node for node in module.body
                if isinstance(node, ast.FunctionDef)
                and node.name == "rescale_visible_y")
    namespace = {"Axes": Axes, "Line2D": Line2D, "np": np}
    exec(compile(ast.Module(body=[node], type_ignores=[]),
                 str(source_path), "exec"), namespace)
    return namespace["rescale_visible_y"]


rescale_visible_y = load_rescale_visible_y()


class VisibleYLimitsTests(unittest.TestCase):
    def setUp(self):
        figure = Figure()
        self.left = figure.add_subplot(111)
        self.right = self.left.twinx()
        self.left.set_ymargin(0.02)
        self.right.set_ymargin(0.2)

    def test_each_axis_uses_only_values_in_visible_x_range(self):
        self.left.plot([0, 1, 2, 3, 4], [-1000, 10, 12, 11, 1000])
        self.right.plot([0, 1, 2, 3, 4], [-5000, 100, 120, 110, 5000])

        rescale_visible_y((self.left, self.right), (1, 3))

        left_min, left_max = self.left.get_ylim()
        right_min, right_max = self.right.get_ylim()
        self.assertLess(left_min, 10)
        self.assertGreater(left_max, 12)
        self.assertGreater(left_min, 0)
        self.assertLess(left_max, 20)
        self.assertLess(right_min, 100)
        self.assertGreater(right_max, 120)
        self.assertGreater(right_min, 50)
        self.assertLess(right_max, 150)

    def test_nonfinite_and_hidden_values_do_not_affect_limits(self):
        self.left.plot([0, 1, 2, 3], [np.nan, 4, 6, np.inf])
        hidden, = self.left.plot([1, 2], [-1000, 1000])
        hidden.set_visible(False)

        rescale_visible_y((self.left,), (0, 3))

        y_min, y_max = self.left.get_ylim()
        self.assertGreater(y_min, 0)
        self.assertLess(y_max, 10)

    def test_axis_without_samples_in_window_keeps_its_limits(self):
        self.left.plot([0, 1], [10, 20])
        self.left.set_ylim(-2, 2)

        rescale_visible_y((self.left,), (3, 4))

        self.assertEqual(self.left.get_ylim(), (-2, 2))


class ColumnSelectionLimitsTests(unittest.TestCase):
    def setUp(self):
        source_path = Path(__file__).resolve().parents[1] / "csv_plotter.py"
        tree = ast.parse(source_path.read_text())
        names = {"on_y_button_toggled", "on_x_button_toggled", "add_plot",
                 "remove_plot", "clean_plotted_get_list", "rescale_visible_y",
                 "redraw_plots", "custom_ticks"}
        nodes = [node for node in tree.body
                 if isinstance(node, ast.FunctionDef) and node.name in names]
        figure = Figure()
        self.canvas = FigureCanvasAgg(figure)
        self.left = figure.add_subplot(111)
        self.right = self.left.twinx()
        self.frame = pd.DataFrame({
            "time": [0, 1, 2, 3, 4],
            "a": [-1000, 10, 12, 11, 1000],
            "b": [-5000, 100, 120, 110, 5000],
            "other_x": [10, 20, 30, 40, 50],
        })
        self.state = {
            "Axes": Axes, "Line2D": Line2D, "FigureCanvas": FigureCanvasAgg,
            "np": np, "pd": pd, "axes_left": self.left,
            "axes_right": self.right, "canvas": self.canvas,
            "data_frame": self.frame, "x_data": self.frame.time,
            "styles": {}, "colors": {"a": "blue", "b": "red"},
            "named_value_by_display_name": {}, "plot_notebook": None,
            "FONTSIZE": 22, "metadata_name": lambda name: False,
            "get_button_name": lambda button: button.name,
            "Gtk": SimpleNamespace(CheckButton=SimpleNamespace(
                get_active=lambda button: button.active)),
            "configure_y_axis_labels_and_ticks": lambda: None,
            "put_legends": lambda: None,
        }
        exec(compile(ast.Module(body=nodes, type_ignores=[]),
                     str(source_path), "exec"), self.state)

    def toggle(self, name, axes, active=True):
        button = SimpleNamespace(name=name, axes=axes, active=active)
        self.state["on_y_button_toggled"](button)

    def assert_x_limits(self, expected):
        self.assertEqual(self.left.get_xlim(), expected)
        self.assertEqual(self.right.get_xlim(), expected)

    def test_first_selection_fits_all_samples(self):
        self.toggle("a", self.left)
        x_min, x_max = self.left.get_xlim()
        self.assertLessEqual(x_min, 0)
        self.assertGreaterEqual(x_max, 4)
        y_min, y_max = self.left.get_ylim()
        self.assertLessEqual(y_min, -1000)
        self.assertGreaterEqual(y_max, 1000)

    def test_switch_columns_keeps_zoom_even_without_any_selected_signal(self):
        self.toggle("a", self.left)
        self.left.set_xlim(1, 3)
        self.toggle("a", self.left, active=False)
        self.assert_x_limits((1, 3))
        self.toggle("b", self.right)
        self.assert_x_limits((1, 3))
        y_min, y_max = self.right.get_ylim()
        self.assertTrue(50 < y_min < 100)
        self.assertTrue(120 < y_max < 150)

    def test_selection_locks_both_axes_even_if_one_requests_autoscaling(self):
        self.toggle("a", self.left)
        self.left.set_xlim(1, 3)
        self.right.set_autoscalex_on(True)
        self.toggle("b", self.right)
        self.assert_x_limits((1, 3))
        self.assertFalse(self.left.get_autoscalex_on())
        self.assertFalse(self.right.get_autoscalex_on())
        left_min, left_max = self.left.get_ylim()
        right_min, right_max = self.right.get_ylim()
        self.assertTrue(0 < left_min < 10 < 12 < left_max < 20)
        self.assertTrue(50 < right_min < 100 < 120 < right_max < 150)

    def test_decreasing_x_with_duplicates_and_inverted_view(self):
        self.state["x_data"] = pd.Series([4, 3, 2, 2, 0])
        self.toggle("a", self.left)
        self.left.set_xlim(3, 2)
        self.toggle("b", self.left)
        self.toggle("a", self.left, active=False)
        self.assert_x_limits((3, 2))
        y_min, y_max = self.left.get_ylim()
        self.assertTrue(50 < y_min < 100 < 120 < y_max < 150)

    def test_nonmonotonic_x_resets_both_ranges(self):
        self.state["x_data"] = pd.Series([0, 3, 1, 2, 4])
        self.toggle("a", self.left)
        self.left.set_xlim(1, 3)
        self.toggle("a", self.left, active=False)
        self.toggle("b", self.left)
        x_min, x_max = self.left.get_xlim()
        y_min, y_max = self.left.get_ylim()
        self.assertLessEqual(x_min, 0)
        self.assertGreaterEqual(x_max, 4)
        self.assertLessEqual(y_min, -5000)
        self.assertGreaterEqual(y_max, 5000)

    def test_changing_x_column_resets_view(self):
        self.toggle("a", self.left)
        self.left.set_xlim(1, 3)
        button = SimpleNamespace(name="other_x", active=True)
        self.state["on_x_button_toggled"](button)
        x_min, x_max = self.left.get_xlim()
        self.assertLessEqual(x_min, 10)
        self.assertGreaterEqual(x_max, 50)
        self.assertTrue(self.left.get_autoscalex_on())


if __name__ == "__main__":
    unittest.main()
