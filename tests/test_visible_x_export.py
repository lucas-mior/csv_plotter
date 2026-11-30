"""Headless checks for the visible Plot range CSV export."""

import ast
import io
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import MagicMock

import matplotlib
import numpy as np
import pandas as pd

matplotlib.use("Agg")
from matplotlib.axes import Axes
from matplotlib.figure import Figure

from csv_plotter_units import ColumnRegistry, read_csv, write_csv


SOURCE = Path(__file__).resolve().parents[1] / "csv_plotter.py"


def load_export_functions():
    tree = ast.parse(SOURCE.read_text())
    names = {"visible_x_rows", "on_save_range_button_clicked"}
    nodes = [node for node in tree.body if isinstance(node, ast.FunctionDef)
             and node.name in names]
    state = {"np": np, "pd": pd, "os": os, "sys": sys, "Axes": Axes,
             "write_csv": write_csv, "Gtk": MagicMock(), "window": object()}
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(SOURCE), "exec"),
         state)
    return state


class VisibleXExportTests(unittest.TestCase):
    def setUp(self):
        self.state = load_export_functions()
        self.select = self.state["visible_x_rows"]
        self.frame = pd.DataFrame({"time": [0, 1000, 1500, 2000, 3000],
                                   "signal": [8, 9, 10, 11, 12]})

    def test_inclusive_limits_keep_all_columns_and_original_index(self):
        before = self.frame.copy()
        self.frame["derived"] = self.frame.signal*2
        actual = self.select(self.frame, self.frame.time, (1000, 2000))
        pd.testing.assert_frame_equal(actual, self.frame.iloc[1:4])
        pd.testing.assert_frame_equal(self.frame[before.columns], before)

    def test_decreasing_axis_and_inverted_view_with_repeated_values(self):
        frame = pd.DataFrame({"x": [5, 3, 3, 2, 0], "y": range(5)})
        actual = self.select(frame, frame.x, (3, 2))
        pd.testing.assert_frame_equal(actual, frame.iloc[1:4])

    def test_no_interpolation_or_endpoint_insertion(self):
        actual = self.select(self.frame, self.frame.time, (1200, 1900))
        pd.testing.assert_frame_equal(actual, self.frame.iloc[2:3])

    def test_reject_invalid_axes(self):
        for values in ([0, 2, 1], [0, np.nan, 2], [0, 1, np.inf],
                       ["0", "1", "2"], [0j, 1j, 2j]):
            with self.subTest(values=values):
                frame = pd.DataFrame({"x": values})
                with self.assertRaises(ValueError):
                    self.select(frame, frame.x, (0, 2))

    def test_reject_empty_data_or_window(self):
        for frame, axis, limits in (
                (pd.DataFrame(), None, (0, 1)),
                (self.frame, self.frame.time, (100, 200)),
                (self.frame, self.frame.time, (0, np.inf))):
            with self.subTest(limits=limits), self.assertRaises(ValueError):
                self.select(frame, axis, limits)

    def test_callback_uses_selected_x_axis_and_plot_limits_for_csv(self):
        axes = Figure().add_subplot(111)
        axes.plot(self.frame.signal, self.frame.time)
        axes.set_xlim(9, 11)
        registry = ColumnRegistry.from_columns(["time", "signal"], ["s", "W"])
        self.state.update(data_frame=self.frame, x_data=self.frame.signal,
                          axes_left=axes, column_registry=registry)
        with tempfile.TemporaryDirectory() as directory:
            for extension in ("csv", "tsv", "h5"):
                with self.subTest(extension=extension):
                    source = Path(directory) / f"sample.{extension}"
                    source.write_text("original contents")
                    self.state["filename"] = str(source)
                    self.state["on_save_range_button_clicked"](None)
                    output = Path(directory) / "sample_range.csv"
                    self.assertEqual(output.read_text().splitlines()[0],
                                     "time [s],signal [W]")
                    actual, _ = read_csv(output)
                    pd.testing.assert_frame_equal(
                        actual, self.frame.iloc[1:4].reset_index(drop=True))
                    self.assertEqual(source.read_text(), "original contents")
                    output.unlink()
        self.assertEqual(self.state["Gtk"].MessageDialog.call_args.kwargs["text"],
                         "Visible X range saved")

    def test_invalid_axis_does_not_replace_existing_export(self):
        axes = Figure().add_subplot(111)
        frame = pd.DataFrame({"x": [0, 2, 1]})
        self.state.update(data_frame=frame, x_data=frame.x, axes_left=axes)
        with tempfile.TemporaryDirectory() as directory:
            self.state["filename"] = str(Path(directory) / "sample.tsv")
            output = Path(directory) / "sample_range.csv"
            output.write_text("previous export")
            with redirect_stderr(io.StringIO()):
                self.state["on_save_range_button_clicked"](None)
            self.assertEqual(output.read_text(), "previous export")
        self.assertIn("monotonic", self.state["Gtk"].MessageDialog.call_args.kwargs[
            "secondary_text"])


if __name__ == "__main__":
    unittest.main()
