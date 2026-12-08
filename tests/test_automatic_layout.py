"""Exercise automatic layout controls with a headless Matplotlib figure."""

import ast
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from csv_plotter_layout import calculate_signal_ranges, group_signals
from csv_plotter_units import ColumnRegistry
import test_dynamic_subplots
import test_interface_units


class Widget(test_interface_units.Widget):
    @staticmethod
    def set_sensitive(widget, active):
        widget.sensitive = active


class CheckButton(test_interface_units.CheckButton):
    @staticmethod
    def connect(widget, signal, callback):
        widget.callback = callback

    @staticmethod
    def get_active(widget):
        return widget.active

    @staticmethod
    def set_active(widget, active):
        changed = active != widget.active
        widget.active = active
        if changed and hasattr(widget, "callback"):
            widget.callback(widget)


class DropDown(Widget):
    @staticmethod
    def new_from_strings(strings):
        return DropDown(strings=strings)

    @staticmethod
    def set_selected(widget, selected):
        changed = getattr(widget, "selected", None) != selected
        widget.selected = selected
        if changed and hasattr(widget, "callback"):
            widget.callback(widget)

    @staticmethod
    def get_selected(widget):
        return widget.selected

    @staticmethod
    def connect(widget, signal, callback):
        widget.callback = callback


class SpinButton(Widget):
    @staticmethod
    def new_with_range(minimum, maximum, step):
        return SpinButton(minimum=minimum, maximum=maximum, step=step)

    @staticmethod
    def set_digits(widget, digits):
        widget.digits = digits

    @staticmethod
    def set_numeric(widget, numeric):
        widget.numeric = numeric

    @staticmethod
    def set_value(widget, value):
        widget.value = value
        if hasattr(widget, "callback"):
            widget.callback(widget)

    @staticmethod
    def get_value(widget):
        return widget.value

    @staticmethod
    def connect(widget, signal, callback):
        widget.callback = callback


class Gtk(test_interface_units.Gtk):
    Widget = Widget
    CheckButton = CheckButton
    DropDown = DropDown
    SpinButton = SpinButton
    Orientation = SimpleNamespace(HORIZONTAL="horizontal", VERTICAL="vertical")


class AutomaticLayoutTests(unittest.TestCase):
    def setUp(self):
        fixture = test_dynamic_subplots.DynamicSubplotTests()
        fixture.setUp()
        self.state = fixture.state
        self.frame = fixture.frame
        self.figure = fixture.figure
        self.units = fixture.units
        self.state.update({
            "Gtk": Gtk, "automatic_selection": [], "automatic_layout": False,
            "layout_selector_rows": {}, "layout_controls": {},
            "updating_layout_selector": False,
            "layout_settings": {"minimum_relative_amplitude": 0.10,
                                "same_unit_slack": 2.0},
            "calculate_signal_ranges": calculate_signal_ranges,
            "group_signals": group_signals,
            "x_button_group": None,
            "column_registry": ColumnRegistry.from_columns(
                list(self.frame.columns), [self.units.get(n, "s")
                                          for n in self.frame.columns]),
            "display_unit": lambda unit: f" [{unit}]" if unit else "",
            "on_item_label_notify_editing": Mock(),
            "on_style_button_click": Mock(), "on_color_button_click": Mock(),
            "on_delete_button_click": Mock(),
        })
        source = Path(__file__).resolve().parents[1] / "csv_plotter.py"
        names = {"add_layout_controls", "refresh_layout_selector",
                 "regroup_automatic_layout", "set_automatic_layout",
                 "on_layout_mode_changed", "on_layout_setting_changed",
                 "on_regroup_axes_clicked", "on_y_button_toggled", "add_buttons"}
        nodes = [node for node in ast.parse(source.read_text()).body
                 if isinstance(node, ast.FunctionDef) and node.name in names]
        exec(compile(ast.Module(body=nodes, type_ignores=[]), str(source), "exec"),
             self.state)
        self.root = Gtk.Box()
        self.state["add_layout_controls"](self.root)
        self.controls = self.state["layout_controls"]
        self.controls["custom_labels"] = (Widget(), Widget())
        self.rows = self.state["layout_selector_rows"]
        for name in fixture.names:
            self.state["add_buttons"](name, self.root)
            for button in (self.rows[name].y_button_left,
                           self.rows[name].y_button_right,
                           self.rows[name].y_button_auto):
                button.name = name
        self.state["refresh_layout_selector"]()

    def mode(self, automatic):
        Gtk.DropDown.set_selected(self.controls["mode"], int(automatic))

    def toggle(self, name, active):
        Gtk.CheckButton.set_active(self.rows[name].y_button_auto, active)

    def zoom(self):
        self.state["axes_left"].set_xlim(1, 3)

    def assert_view(self, expected=(1., 3.)):
        for axes, _, _ in self.state["plot_axis_assignments"]():
            self.assertEqual(axes.get_xlim(), expected)

    def test_controls_defaults_and_manual_visibility(self):
        self.assertEqual(self.controls["mode"].selected, 0)
        self.assertFalse(self.controls["options"].visible)
        self.assertEqual(self.controls["effective"].text, "Same-unit minimum: 5%")
        self.assertTrue(self.rows["a"].y_button_left.active)
        self.assertFalse(self.rows["a"].y_button_auto.visible)
        self.mode(True)
        self.assertTrue(self.controls["options"].visible)
        self.assertFalse(self.rows["a"].y_button_left.visible)
        self.assertTrue(self.rows["a"].y_button_auto.visible)
        self.assertTrue(self.rows["a"].y_button_auto.active)
        self.assertFalse(self.controls["custom_labels"][0].sensitive)
        self.assertEqual(self.rows["a"].assignment_label.text, "1 · L")
        self.assertEqual(self.rows["b"].assignment_label.text, "1 · R")

    def test_identical_columns_share_selection_curve_and_assignment(self):
        self.frame["c"] = self.frame["a"]
        self.frame["d"] = self.frame["a"]
        self.state["column_registry"].find_aliases(self.frame)
        self.state["refresh_layout_selector"]()
        self.assertTrue(self.rows["c"].y_button_left.active)
        self.assertTrue(self.rows["d"].y_button_left.active)
        Gtk.CheckButton.set_active(self.rows["c"].y_button_left, False)
        self.assertFalse(self.rows["a"].y_button_left.active)
        self.assertFalse(self.rows["d"].y_button_left.active)
        self.assertEqual(len(self.state["axes_left"].lines), 0)
        Gtk.CheckButton.set_active(self.rows["d"].y_button_left, True)
        self.assertEqual(self.state["manual_selection"]["left"], ["d"])
        self.assertEqual(len(self.state["axes_left"].lines), 1)
        self.assertEqual(self.state["axes_left"].get_legend().get_texts()[0]
                         .get_text(), "a == c == d")
        self.mode(True)
        self.assertEqual(self.state["automatic_selection"], ["d", "b"])
        for name in ("a", "c", "d"):
            self.assertTrue(self.rows[name].y_button_auto.active)
            self.assertEqual(self.rows[name].assignment_label.text,
                             self.rows["d"].assignment_label.text)
        self.toggle("a", False)
        self.assertEqual(self.state["automatic_selection"], ["b"])
        self.assertFalse(self.rows["c"].y_button_auto.active)
        self.assertFalse(self.rows["d"].y_button_auto.active)

    def test_switch_and_select_third_scale_preserves_view_and_styles(self):
        self.zoom()
        self.state["styles"]["a"] = "dotted"
        self.state["colors"]["a"] = "green"
        self.state["reset_plot"]("a")
        self.mode(True)
        self.toggle("c", True)
        self.assertEqual(self.state["plot_groups"], [["a"], ["b"], ["c"]])
        self.assertEqual(len(self.state["plot_subplots"]), 2)
        self.assertEqual(self.rows["c"].assignment_label.text, "2 · L")
        self.assert_view()
        self.assertEqual(self.state["axes_left"].lines[0].get_color(), "green")
        self.assertEqual(self.state["axes_left"].lines[0].get_linestyle(), ":")
        self.toggle("b", False)
        self.assertEqual(len(self.state["plot_subplots"]), 1)
        self.assertEqual(self.rows["b"].assignment_label.text, "—")
        self.mode(False)
        self.assertEqual(self.state["manual_selection"],
                         {"left": ["a", "c"], "right": []})
        self.assertTrue(self.rows["c"].y_button_left.active)
        self.assertFalse(self.rows["b"].y_button_right.active)
        self.assertTrue(self.controls["custom_labels"][0].sensitive)
        self.assert_view()

    def test_duplicate_manual_membership_restored(self):
        self.state["manual_selection"]["right"].append("a")
        self.mode(True)
        self.assertEqual(self.state["automatic_selection"], ["a", "b"])
        self.mode(False)
        self.assertEqual(self.state["manual_selection"],
                         {"left": ["a"], "right": ["b", "a"]})

    def test_same_unit_slack_setting_regroups(self):
        self.frame["b"] = self.frame["a"] * 0.07
        self.units["b"] = self.units["a"]
        self.mode(True)
        self.assertEqual(self.state["plot_groups"], [["a", "b"]])
        spin = self.controls["options"].children[1].children[1]
        Gtk.SpinButton.set_value(spin, 1)
        self.assertEqual(self.state["plot_groups"], [["a"], ["b"]])
        self.assertEqual(self.controls["effective"].text, "Same-unit minimum: 10%")
        Gtk.SpinButton.set_value(spin, 2)
        self.assertEqual(self.state["plot_groups"], [["a", "b"]])

    def test_regroup_uses_visible_interval_but_navigation_does_not_regroup(self):
        self.frame["b"] = [0., 1., 2., 3., 10000.]
        self.mode(True)
        self.assertEqual(self.state["plot_groups"], [["a"], ["b"]])
        self.zoom()
        self.assertEqual(self.state["plot_groups"], [["a"], ["b"]])
        self.state["on_regroup_axes_clicked"](None)
        self.assertEqual(self.state["plot_groups"], [["a", "b"]])
        self.assert_view()

    def test_x_change_regroups_using_full_new_range(self):
        self.frame["b"] = [0., 1., 2., 3., 10000.]
        self.zoom()
        self.mode(True)
        self.assertEqual(self.state["plot_groups"], [["a", "b"]])
        self.state["on_x_button_toggled"](SimpleNamespace(name="other_x", active=True))
        self.assertEqual(self.state["plot_groups"], [["a"], ["b"]])
        for axes, _, _ in self.state["plot_axis_assignments"]():
            self.assertLessEqual(axes.get_xlim()[0], 10)
            self.assertGreaterEqual(axes.get_xlim()[1], 50)

    def test_deselect_all_and_reselect(self):
        self.zoom()
        self.mode(True)
        self.toggle("a", False)
        self.toggle("b", False)
        self.assertEqual(self.state["plot_groups"], [])
        self.assert_view()
        self.toggle("e", True)
        self.assertEqual(self.state["plot_groups"], [["e"]])
        self.assert_view()


if __name__ == "__main__":
    unittest.main()
