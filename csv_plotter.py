#!/usr/bin/python

import os
import sys
import keyword
import re
import pandas as pd
import numpy as np
try:
    import h5py
except ImportError:
    h5py = None
from itertools import cycle

from pandas import DataFrame
from csv_plotter_fft import (
    amplitude_spectrum, limit_spectrum_frequencies, select_time_interval,
    spectrum_decibels
)
from csv_plotter_layout import (
    DEFAULT_MINIMUM_RELATIVE_AMPLITUDE, DEFAULT_SAME_UNIT_SLACK,
    calculate_signal_ranges, group_signals
)
from csv_plotter_metadata import (
    metadata_views, normalize_metadata_rows, read_hdf5_metadata, read_hdf5_strings,
    read_result_tsv, write_result_tsv, TSV_RUN_KEY_ORDER, SCALAR_NAMESPACES,
    DOCUMENTATION_FIELDS, apply_column_documentation, column_metadata_rows
)
from csv_plotter_units import (
    ColumnRegistry, read_csv, read_tsv, split_tsv_header, write_csv,
    write_tsv
)

import gi
gi.require_version('Gtk', '4.0')
from gi.repository import Gtk
from gi.repository import Gio
from gi.repository import GLib

import matplotlib
from matplotlib.backends.backend_gtk4 \
    import NavigationToolbar2GTK4

from matplotlib.backends.backend_gtk4agg \
    import FigureCanvasGTK4Agg as FigureCanvas
from matplotlib.figure import Figure
from matplotlib.axes import Axes
from matplotlib.lines import Line2D
import matplotlib.colors as mcolors

FONTSIZE = 22
matplotlib.rcParams.update({'font.size': FONTSIZE})

base_colors = {
    k: v for k, v in mcolors.BASE_COLORS.items() if k != 'w' and k != 'y'
}
base_colors = list(dict.keys(base_colors))
tableau_colors = list(dict.keys(mcolors.TABLEAU_COLORS))

colors_cycle = cycle(tableau_colors + base_colors)
styles_cycle = cycle(["solid", "dashdot", "dotted", "dashed"])

styles = {}
colors = {}

pre_plots = []
# Ordered selections are independent of the Matplotlib artists. A signal
# may be selected on both sides in manual mode.
manual_selection = {"left": [], "right": []}
# Each pair is (left axis, optional right axis). None means manual layout;
# an explicit list of scale groups selects a grouped layout.
plot_subplots = []
plot_groups = None
# Automatic selection is unique and ordered. Keep manual assignments as
# preferences while automatic mode is active.
automatic_layout = True
automatic_selection = []
layout_settings = {
    "minimum_relative_amplitude": DEFAULT_MINIMUM_RELATIVE_AMPLITUDE,
    "same_unit_slack": DEFAULT_SAME_UNIT_SLACK,
}
layout_selector_rows = {}
layout_controls = {}
updating_layout_selector = False
custom_labels = {
    "left": None,
    "right": None,
}

file_type = None
tsv_variant = None
has_timeseries = False
metadata_rows = []
column_registry = ColumnRegistry()
named_values = []
named_value_by_display_name = {}
simulation_metadata = []
fit_metadata = []
fit_inputs = []
HDF5_EXTENSIONS = (".h5", ".hdf5")

plot_notebook = None
spectrum_page_index = None
spectrum_subplots = []
spectrum_settings = {
    "window": "hann",
    "detrend": "mean",
    "scale": "linear",
    "time_range": "full",
    "frequency_min": 0.0,
    "frequency_max": None,
}


class PlotNavigationToolbar(NavigationToolbar2GTK4):
    def press_pan(self, event):
        self._pan_start_xlim = Axes.get_xlim(axes_left)
        super().press_pan(event)

    def release_zoom(self, event):
        self._navigation_start_xlim = Axes.get_xlim(axes_left)
        try:
            super().release_zoom(event)
        finally:
            self._navigation_start_xlim = None

    def release_pan(self, event):
        self._navigation_start_xlim = getattr(self, "_pan_start_xlim", None)
        try:
            super().release_pan(event)
        finally:
            self._navigation_start_xlim = None
            self._pan_start_xlim = None

    def _selection_signature(self):
        return tuple(tuple(names) for _, _, names in plot_axis_assignments())

    def push_current(self):
        # Matplotlib calls this at the end of a successful zoom/pan.
        # Fit Y before saving the new view, not after recording history.
        previous = getattr(self, "_navigation_start_xlim", None)
        if previous is not None and Axes.get_xlim(axes_left) != previous:
            rescale_visible_y()
            self.canvas.draw_idle()
        super().push_current()
        # A history entry can outlive a selection change with the same axes.
        # Remember its assignments so old Y limits are not applied to new data.
        self._nav_stack().csv_plotter_selection = self._selection_signature()

    def _update_view(self):
        previous = Axes.get_xlim(axes_left)
        super()._update_view()
        entry = self._nav_stack()
        if entry is not None and (
                Axes.get_xlim(axes_left) != previous
                or getattr(entry, "csv_plotter_selection", None)
                != self._selection_signature()):
            rescale_visible_y()
            self.canvas.draw_idle()


def on_application_activation(application):
    global window, filename, pre_plots

    window = Gtk.ApplicationWindow(application=application)
    Gtk.ApplicationWindow.set_default_size(window, 1400, 900)

    argc = len(sys.argv)

    if argc < 2:
        dialog = Gtk.FileDialog(title=f"{program} - Choose a CSV, TSV or HDF5 file")
        Gtk.FileDialog.open(dialog, window, None, on_have_filename_ready, None)
    else:
        filename = sys.argv[1]
        if argc > 2:
            pre_plots = str.split(sys.argv[2], ",")
        on_have_filename_ready(None, None, None)
    return


def on_have_filename_ready(dialog, async_result, data):
    global axes_left, axes_right, canvas, filebase, filename
    global plot_notebook, spectrum_page_index, spectrum_canvas
    global spectrum_status
    global spectrum_min_entry, spectrum_max_entry

    if dialog is not None:
        gfile = Gtk.FileDialog.open_finish(dialog, result=async_result)
        if gfile is None:
            print("Error getting file", file=sys.stderr)
            sys.exit(1)
        filename = Gio.File.get_path(gfile)

    reload_file_contents()
    filebase = os.path.basename(filename)
    Gtk.ApplicationWindow.set_title(window, f"{program} - {filebase}")

    figure = Figure(layout="constrained")
    canvas = FigureCanvas(figure)
    toolbar = PlotNavigationToolbar(canvas)

    FigureCanvas.set_hexpand(canvas, True)
    FigureCanvas.set_vexpand(canvas, True)

    rebuild_plot_subplots(figure, (True,))

    plot_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
    config_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)

    search_entry = Gtk.SearchEntry()
    Gtk.SearchEntry.set_placeholder_text(search_entry, "Search variables...")
    Gtk.Widget.set_hexpand(search_entry, True)
    Gtk.SearchEntry.connect(search_entry, "changed",
                            on_selector_search_changed)
    search_entry.search_timeout_id = 0

    buttons_header = Gtk.Label(label="Select x axis and columns to plot")

    Gtk.Box.append(config_box, search_entry)
    Gtk.Box.append(config_box, buttons_header)
    add_layout_controls(config_box)

    selection_scroll = Gtk.ScrolledWindow()
    search_entry.selection_scroll = selection_scroll
    selection_scroll.search_entry = search_entry
    metadata_scroll = Gtk.ScrolledWindow()

    custom_left_label_entry = Gtk.Entry()
    custom_right_label_entry = Gtk.Entry()

    Gtk.Entry.set_placeholder_text(custom_left_label_entry, "custom left label")
    Gtk.Entry.set_placeholder_text(custom_right_label_entry, "custom right label")
    Gtk.Entry.connect(custom_left_label_entry, "activate",
                      on_custom_label_activate)
    Gtk.Entry.connect(custom_right_label_entry, "activate",
                      on_custom_label_activate)

    custom_left_label_entry.side = "left"
    custom_right_label_entry.side = "right"
    layout_controls["custom_labels"] = (custom_left_label_entry,
                                         custom_right_label_entry)
    refresh_layout_selector()

    reload_button = Gtk.Button.new_from_icon_name("document-revert")
    save_button = Gtk.Button.new_from_icon_name("document-save")
    save_range_button = Gtk.Button(label="Save visible X range")
    title_button = Gtk.CheckButton(active=False, label="Show title")
    math_button = Gtk.CheckButton(active=column_registry.math_labels,
                                 label="Math labels")

    Gtk.Button.set_tooltip_text(reload_button, "Reload file contents")
    Gtk.Button.set_tooltip_text(save_button, "Save file changes on new file")
    Gtk.Button.set_tooltip_text(
        save_range_button, "Save all columns in the visible Plot X range as CSV "
        "(requires a monotonic numeric X axis)")
    Gtk.CheckButton.set_tooltip_text(title_button, "Toggle filename display")

    Gtk.Button.connect(reload_button, "clicked", on_reload_button_clicked)
    Gtk.Button.connect(save_button, "clicked", on_save_button_clicked)
    Gtk.Button.connect(save_range_button, "clicked",
                       on_save_range_button_clicked)
    Gtk.CheckButton.connect(title_button, "toggled", on_title_button_clicked)
    Gtk.CheckButton.connect(math_button, "toggled", on_math_labels_toggled)

    reload_button.selection_scroll = selection_scroll
    reload_button.metadata_scroll = metadata_scroll
    save_button.selection_scroll = selection_scroll

    toolbar_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
    Gtk.Box.append(toolbar_box, toolbar)
    Gtk.Box.append(toolbar_box, custom_left_label_entry)
    Gtk.Box.append(toolbar_box, custom_right_label_entry)
    Gtk.Box.append(toolbar_box, title_button)
    Gtk.Box.append(toolbar_box, math_button)

    Gtk.Box.append(plot_box, toolbar_box)
    Gtk.Box.append(plot_box, canvas)

    reconfigure_plots_and_buttons(selection_scroll)
    reconfigure_metadata_tab(metadata_scroll)

    Gtk.ScrolledWindow.set_vexpand(selection_scroll, True)
    Gtk.ScrolledWindow.set_policy(selection_scroll,
                                  hscrollbar_policy=Gtk.PolicyType.NEVER,
                                  vscrollbar_policy=Gtk.PolicyType.AUTOMATIC)
    Gtk.ScrolledWindow.set_vexpand(metadata_scroll, True)
    Gtk.ScrolledWindow.set_policy(metadata_scroll,
                                  hscrollbar_policy=Gtk.PolicyType.AUTOMATIC,
                                  vscrollbar_policy=Gtk.PolicyType.AUTOMATIC)

    new_data_entry = Gtk.Entry()
    Gtk.Entry.set_placeholder_text(new_data_entry, "add a plot...")
    Gtk.Entry.connect(new_data_entry, "activate", on_entry_activate)
    new_data_entry.selection_scroll = selection_scroll

    Gtk.Box.append(config_box, selection_scroll)
    Gtk.Box.append(config_box, new_data_entry)

    window_pane = Gtk.Paned.new(Gtk.Orientation.HORIZONTAL)
    Gtk.Paned.set_wide_handle(window_pane, True)
    Gtk.Paned.set_position(window_pane, 1100)

    Gtk.Paned.set_start_child(window_pane, plot_box)
    Gtk.Paned.set_end_child(window_pane, config_box)

    Gtk.Paned.set_shrink_start_child(window_pane, False)
    Gtk.Paned.set_shrink_end_child(window_pane, False)

    spectrum_figure = Figure(layout="constrained")
    spectrum_canvas = FigureCanvas(spectrum_figure)
    spectrum_toolbar = NavigationToolbar2GTK4(spectrum_canvas)
    FigureCanvas.set_hexpand(spectrum_canvas, True)
    FigureCanvas.set_vexpand(spectrum_canvas, True)
    rebuild_spectrum_subplots(spectrum_figure, (True,))
    spectrum_status = Gtk.Label(label="Select signals in the Plot tab")
    Gtk.Label.set_xalign(spectrum_status, 0.0)
    Gtk.Label.set_wrap(spectrum_status, True)
    Gtk.Label.set_selectable(spectrum_status, True)

    spectrum_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
    spectrum_controls = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL,
                                spacing=12)
    add_spectrum_dropdown(spectrum_controls, "Window", "window",
                          ("Hann", "Rectangular"), ("hann", "rectangular"))
    add_spectrum_dropdown(spectrum_controls, "Detrend", "detrend",
                          ("Remove mean", "None"), ("mean", "none"))
    add_spectrum_dropdown(spectrum_controls, "Amplitude", "scale",
                          ("Linear", "dB (relative to peak)"),
                          ("linear", "db"))
    add_spectrum_dropdown(spectrum_controls, "Time range", "time_range",
                          ("All samples", "Visible Plot range"),
                          ("full", "visible"))
    Gtk.Box.append(spectrum_box, spectrum_controls)

    frequency_controls = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL,
                                 spacing=12)
    Gtk.Box.append(frequency_controls, Gtk.Label(label="Frequency [Hz]:"))
    Gtk.Box.append(frequency_controls, Gtk.Label(label="Min"))
    spectrum_min_entry = Gtk.Entry()
    Gtk.Entry.set_width_chars(spectrum_min_entry, 9)
    Gtk.Entry.set_text(spectrum_min_entry, "0")
    Gtk.Entry.connect(spectrum_min_entry, "activate",
                      on_spectrum_frequency_apply)
    Gtk.Box.append(frequency_controls, spectrum_min_entry)
    Gtk.Box.append(frequency_controls, Gtk.Label(label="Max"))
    spectrum_max_entry = Gtk.Entry()
    Gtk.Entry.set_width_chars(spectrum_max_entry, 9)
    Gtk.Entry.set_placeholder_text(spectrum_max_entry, "Nyquist")
    Gtk.Entry.connect(spectrum_max_entry, "activate",
                      on_spectrum_frequency_apply)
    Gtk.Box.append(frequency_controls, spectrum_max_entry)
    frequency_button = Gtk.Button(label="Apply Hz")
    Gtk.Button.connect(frequency_button, "clicked",
                       on_spectrum_frequency_apply)
    Gtk.Box.append(frequency_controls, frequency_button)
    Gtk.Box.append(spectrum_box, frequency_controls)

    Gtk.Box.append(spectrum_box, spectrum_toolbar)
    Gtk.Box.append(spectrum_box, spectrum_canvas)
    Gtk.Box.append(spectrum_box, spectrum_status)

    plot_notebook = Gtk.Notebook()
    Gtk.Notebook.set_tab_pos(plot_notebook, Gtk.PositionType.TOP)
    Gtk.Notebook.append_page(plot_notebook, window_pane,
                             Gtk.Label(label="Plot"))
    spectrum_page_index = Gtk.Notebook.append_page(
        plot_notebook, spectrum_box, Gtk.Label(label="Spectrum"))
    Gtk.Notebook.append_page(plot_notebook, metadata_scroll,
                             Gtk.Label(label="Metadata"))
    Gtk.Notebook.connect(plot_notebook, "switch-page",
                         on_notebook_switch_page)

    # Keep file operations available even when there is no plot axis.
    file_controls = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
    Gtk.Box.append(file_controls, reload_button)
    Gtk.Box.append(file_controls, save_button)
    Gtk.Box.append(file_controls, save_range_button)
    root_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
    Gtk.Box.append(root_box, file_controls)
    Gtk.Widget.set_vexpand(plot_notebook, True)
    Gtk.Box.append(root_box, plot_notebook)
    update_plot_availability()
    Gtk.ApplicationWindow.set_child(window, root_box)
    Gtk.ApplicationWindow.set_visible(window, True)
    return


def update_plot_availability():
    if plot_notebook is None:
        return
    enabled = not data_frame.empty
    for index in (0, spectrum_page_index):
        page = Gtk.Notebook.get_nth_page(plot_notebook, index)
        Gtk.Widget.set_sensitive(page, enabled)
    if not enabled:
        Gtk.Notebook.set_current_page(plot_notebook, 2)


def on_notebook_switch_page(notebook, page, page_number):
    if page_number == spectrum_page_index and not data_frame.empty:
        redraw_spectrum()
    return


def add_spectrum_dropdown(parent, label, setting, labels, values):
    """Create a setting selector without modifying the time-domain controls."""
    Gtk.Box.append(parent, Gtk.Label(label=label))
    dropdown = Gtk.DropDown.new_from_strings(list(labels))
    dropdown.spectrum_setting = setting
    dropdown.spectrum_values = values
    Gtk.DropDown.set_selected(dropdown,
                              values.index(spectrum_settings[setting]))
    Gtk.DropDown.connect(dropdown, "notify::selected",
                         on_spectrum_setting_changed)
    Gtk.Box.append(parent, dropdown)
    return


def on_spectrum_setting_changed(dropdown, property_spec=None):
    setting = dropdown.spectrum_setting
    selected = Gtk.DropDown.get_selected(dropdown)
    spectrum_settings[setting] = dropdown.spectrum_values[selected]
    if (plot_notebook is not None
            and not data_frame.empty
            and Gtk.Notebook.get_current_page(plot_notebook)
            == spectrum_page_index):
        redraw_spectrum()
    return


def on_spectrum_frequency_apply(widget):
    """Apply the frequency limits together, retaining prior valid settings."""
    try:
        low_text = Gtk.Entry.get_text(spectrum_min_entry).strip()
        high_text = Gtk.Entry.get_text(spectrum_max_entry).strip()
        low = float(low_text) if low_text else 0.0
        high = float(high_text) if high_text else None
        if not np.isfinite(low) or low < 0:
            raise ValueError("minimum frequency must be nonnegative")
        if high is not None and (not np.isfinite(high) or high <= low):
            raise ValueError("maximum frequency must exceed minimum")
    except ValueError as exception:
        Gtk.Label.set_text(spectrum_status, f"Invalid frequency range: {exception}")
        return
    spectrum_settings["frequency_min"] = low
    spectrum_settings["frequency_max"] = high
    if (plot_notebook is not None
            and not data_frame.empty
            and Gtk.Notebook.get_current_page(plot_notebook)
            == spectrum_page_index):
        redraw_spectrum()
    return


def spectrum_signal_values(name):
    if name in named_value_by_display_name:
        value = named_value_by_display_name[name]["value"]
        return np.full(len(data_frame.index), value, dtype=np.float64)
    return data_frame[name].to_numpy()


def spectrum_axis_label(names):
    if spectrum_settings["scale"] == "db":
        return "Relative amplitude [dB re peak]"
    units = []
    for name in names:
        unit = str(selector_unit(name)).strip()
        if unit and unit not in units:
            units.append(unit)
    if not units:
        return "Amplitude"
    return "Amplitude " + ", ".join(
        unit if unit.startswith("[") and unit.endswith("]")
        else f"[{unit}]" for unit in units)


def rebuild_spectrum_subplots(figure, right_axes):
    """Mirror the Plot layout with an independent, shared frequency axis."""
    global spectrum_subplots

    for left, right in spectrum_subplots:
        for axes in (right, left):
            if axes is not None and axes in figure.axes:
                figure.delaxes(axes)
    spectrum_subplots = []
    for index, has_right in enumerate(right_axes):
        first = spectrum_subplots[0][0] if spectrum_subplots else None
        left = figure.add_subplot(len(right_axes), 1, index + 1, sharex=first)
        right = left.twinx() if has_right else None
        spectrum_subplots.append((left, right))


def redraw_spectrum():
    """Mirror the selected time-domain groups without modifying input data."""
    if plot_groups is None:
        groups = [manual_selection["left"], manual_selection["right"]]
    else:
        groups = plot_groups or [[]]
    right_axes = tuple(index + 1 < len(groups)
                       for index in range(0, len(groups), 2))
    current = tuple(right is not None for left, right in spectrum_subplots)
    if current != right_axes:
        rebuild_spectrum_subplots(spectrum_canvas.figure, right_axes)

    targets = []
    for index, (left, right) in enumerate(spectrum_subplots):
        # Clear both sides before adding data: clearing a shared axis can
        # reset its common limits and tick formatter.
        Axes.clear(left)
        if right is not None:
            Axes.clear(right)
        targets.append((left, "left", groups[2 * index], []))
        if right is not None:
            targets.append((right, "right", groups[2 * index + 1], []))

    fontsize = max(9, round(FONTSIZE / np.sqrt(max(1, len(spectrum_subplots)))))
    for index, (left, right) in enumerate(spectrum_subplots):
        Axes.tick_params(left, labelsize=fontsize)
        bottom = index == len(spectrum_subplots) - 1
        Axes.grid(left, True)
        Axes.tick_params(left, axis="x", labelbottom=bottom)
        Axes.set_xlabel(left, "Frequency [Hz]" if bottom else "",
                        fontsize=fontsize)
        Axes.set_xmargin(left, 0.01)
        if right is not None:
            Axes.tick_params(right, axis="x", labelbottom=False)
            Axes.tick_params(right, labelsize=fontsize)
            Axes.set_xmargin(right, 0.01)

    times = x_data.to_numpy()
    problems = []
    resampled_names = []
    filled_names = []
    selected = sum(len(names) for names in groups)
    time_unit = str(selector_unit(x_data.name)).strip().lower()
    if time_unit.startswith("[") and time_unit.endswith("]"):
        time_unit = time_unit[1:-1].strip()

    if time_unit and time_unit not in ("s", "sec", "second", "seconds"):
        problems.append(f"X axis '{x_data.name}' uses '{time_unit}'; "
                        "select time in seconds for an FFT in Hz")
    elif selected == 0:
        problems.append("Select one or more Y signals in the Plot tab")
    else:
        for target, side, selection, names in targets:
            for name in selection:
                try:
                    samples = spectrum_signal_values(name)
                    sample_times = times
                    if spectrum_settings["time_range"] == "visible":
                        sample_times, samples = select_time_interval(
                            times, samples, Axes.get_xlim(axes_left))
                    frequencies, amplitudes, sample_info = amplitude_spectrum(
                        sample_times, samples,
                        window=spectrum_settings["window"],
                        detrend=spectrum_settings["detrend"],
                        sampling="interpolate", missing="interpolate",
                        return_info=True)
                    if spectrum_settings["scale"] == "db":
                        amplitudes = spectrum_decibels(amplitudes)
                    frequencies, amplitudes = limit_spectrum_frequencies(
                        frequencies, amplitudes,
                        spectrum_settings["frequency_min"],
                        spectrum_settings["frequency_max"])
                except (ValueError, TypeError, KeyError) as exception:
                    problems.append(f"{name}: {exception}")
                    continue
                if sample_info["resampled"]:
                    resampled_names.append(name)
                if sample_info["interpolated_missing"]:
                    filled_names.append(name)
                Axes.plot(target, frequencies, amplitudes,
                          label=column_registry.plot_label(name, named_value_by_display_name),
                          linestyle=styles[name], color=colors[name],
                          alpha=0.9, linewidth=2)
                names.append(name)

    for axes, side, selection, names in targets:
        Axes.set_ylabel(axes, spectrum_axis_label(names) if names else "",
                        fontsize=fontsize)
        show_left = bool(names) and side == "left"
        show_right = bool(names) and side == "right"
        Axes.tick_params(axes, axis="y", left=show_left,
                         labelleft=show_left, right=show_right,
                         labelright=show_right)
        if names:
            legend = Axes.legend(axes, fontsize=max(8, fontsize // 2),
                                 loc="upper left" if side == "left"
                                 else "upper right")
            if column_registry.math_labels:
                for text in legend.get_texts():
                    text.set_usetex(False)

    if problems:
        message = " | ".join(problems[:3])
        if len(problems) > 3:
            message += f" | ... and {len(problems) - 3} more errors"
    else:
        window_label = spectrum_settings["window"].capitalize()
        trend_label = ("mean removed" if spectrum_settings["detrend"] == "mean"
                       else "mean retained")
        message = f"One-sided spectrum · {window_label} window · {trend_label}"
        if spectrum_settings["scale"] == "db":
            message += " · dB relative to each signal's peak (floor -120 dB)"
        if spectrum_settings["time_range"] == "visible":
            message += " · Plot visible time interval"
        if resampled_names:
            message += " · Resampled time gaps: " + ", ".join(resampled_names)
        if filled_names:
            message += " · Interpolated missing values: " + ", ".join(filled_names)
        if not time_unit:
            message += " · X axis assumed to be in seconds"
    Gtk.Label.set_text(spectrum_status, message)
    # Refreshes refit frequency and amplitude limits, so old history
    # entries must not restore stale limits or reference removed axes.
    if spectrum_canvas.toolbar is not None:
        spectrum_canvas.toolbar.update()
    FigureCanvas.draw(spectrum_canvas)
    return



def filename_has_hdf5_extension(path):
    extension = os.path.splitext(path)[1]
    return extension.lower() in HDF5_EXTENSIONS


def fixed_hdf5_strings(strings):
    strings = [str(s) for s in strings]
    width = 1
    for string in strings:
        width = max(width, len(string.encode("utf-8")) + 1)

    values = []
    for string in strings:
        value = string.encode("utf-8")[:width - 1]
        values.append(value)

    return np.array(values, dtype=h5py.string_dtype("utf-8", width))


def configure_metadata(rows, column_names=()):
    global metadata_rows, named_values, named_value_by_display_name
    global simulation_metadata, fit_metadata, fit_inputs

    metadata_rows = normalize_metadata_rows(rows)
    named_values, simulation_metadata, fit_metadata, fit_inputs = \
        metadata_views(metadata_rows, column_names)
    named_value_by_display_name = {
        value["display_name"]: value for value in named_values
    }


def reload_file_contents():
    global data_frame, x_data, file_type, column_registry
    global tsv_variant, has_timeseries

    math_labels = getattr(globals().get("column_registry"), "math_labels", False)
    data_frame = None
    x_data = None
    file_type = None
    tsv_variant = None
    has_timeseries = False
    column_registry = ColumnRegistry()
    configure_metadata([])
    try:
        if h5py is None:
            is_hdf5 = filename_has_hdf5_extension(filename)
        else:
            try:
                is_hdf5 = h5py.is_hdf5(filename)
            except Exception:
                is_hdf5 = filename_has_hdf5_extension(filename)

        if is_hdf5:
            if h5py is None:
                raise ImportError("h5py is required to read HDF5 files")

            with h5py.File(filename, "r") as hdf5_file:
                rows = read_hdf5_metadata(hdf5_file)
                has_timeseries = "data" in hdf5_file
                if not has_timeseries:
                    if any(key in hdf5_file for key in ("names", "units", "colors")):
                        raise ValueError("HDF5 file has incomplete time-series datasets")
                    if not rows and len(hdf5_file) and "symbol_names" not in hdf5_file:
                        raise ValueError("HDF5 file has neither data nor recognized metadata")
                    data_frame = pd.DataFrame()
                else:
                    if "names" not in hdf5_file:
                        raise ValueError("HDF5 file does not have a /names dataset")
                    data = np.array(hdf5_file["data"], dtype=np.float64)
                    if data.ndim != 2:
                        raise ValueError("HDF5 /data dataset must have 2 dimensions")
                    ncolumns = data.shape[1]
                    names = read_hdf5_strings(hdf5_file, "names", ncolumns)
                    if "units" in hdf5_file:
                        units = read_hdf5_strings(hdf5_file, "units", ncolumns)
                    else:
                        units = [""]*ncolumns
                    if "colors" in hdf5_file:
                        column_colors = read_hdf5_strings(hdf5_file, "colors", ncolumns)
                    else:
                        column_colors = [""]*ncolumns
                    column_registry = ColumnRegistry.from_columns(
                        names, units, column_colors)
                    apply_column_documentation(rows, column_registry)
                    data_frame = pd.DataFrame(data, columns=column_registry.names())
            configure_metadata(rows, data_frame.columns)
            file_type = "hdf5"
        else:
            file_type = "tsv" if filename.lower().endswith(".tsv") else "csv"
            if file_type == "tsv":
                tsv_variant, rows, data_frame, column_registry = read_result_tsv(filename)
                has_timeseries = tsv_variant != "metadata_only"
                configure_metadata(rows, data_frame.columns)
            else:
                data_frame, column_registry = read_csv(filename)
                has_timeseries = True
    except Exception as exception:
        print(f"Error reading {filename}: {exception}", file=sys.stderr)
        sys.exit(1)
    if data_frame is None:
        print(f"Error reading {filename}", file=sys.stderr)
        sys.exit(1)

    column_registry.math_labels = math_labels
    if not has_timeseries:
        return
    if "time" not in data_frame.columns:
        try:
            rows = DataFrame.reset_index(data_frame).index
            DataFrame.insert(data_frame, 0, 'Row', rows)
            column_registry.add("Row")
        except Exception:
            pass
    column_registry.find_aliases(data_frame)
    if len(data_frame.columns):
        x_data = data_frame.iloc[:, 0]
    return


def run_metadata_display_name(name, kind):
    display_names = {
        "started_at": "Started at (UTC)",
        "ended_at": "Ended at (UTC)",
        "elapsed_seconds": "Elapsed wall time (s)",
        "converged": "Converged",
        "pre_initialized": "Pre-initialized via cy_system_init",
        "commit_on_success": "Commit fitted values on success",
        "parameters_committed": "Fitted values committed",
        "params_committed": "Fitted values committed",
        "integration_method": "Integration method",
        "input_file": "Input / experimental data file",
        "minimization_method": "Minimization method",
        "simulation_count": "Simulation runs",
    }
    if name == "simulation_date":
        return "Simulation date (UTC)"
    if name == "fit_date":
        return "Fitting date (UTC)"
    return display_names.get(name, name.replace("_", " ").title())


def simulation_metadata_display_name(name):
    return run_metadata_display_name(name, "simulation")


def fit_metadata_display_name(name):
    return run_metadata_display_name(name, "fit")


def metadata_values_for_kind(kind):
    values = []
    for named_value in named_values:
        if named_value["kind"] == kind:
            values.append(named_value)
    return values


def append_metadata_text_section(lines, title, headers, rows):
    if len(rows) == 0:
        return

    if len(lines) > 0:
        lines.append("")
    lines.append(title)

    text_rows = []
    for row in rows:
        text_row = []
        for cell in row:
            if cell is None:
                text_row.append("—")
            elif isinstance(cell, str):
                text_row.append(cell.replace("\\", "\\\\")
                                .replace("\t", "\\t").replace("\n", "\\n")
                                .replace("\r", "\\r"))
            elif np.isfinite(cell):
                text_row.append(str(cell) if isinstance(cell, (int, np.integer))
                                else repr(float(cell)))
            else:
                text_row.append(str(cell))
        text_rows.append(text_row)

    widths = []
    for index, header in enumerate(headers):
        width = len(header)
        for row in text_rows:
            width = max(width, len(row[index]))
        widths.append(width)

    table_lines = []
    cells = []
    for index, header in enumerate(headers):
        if index == len(headers) - 1:
            cells.append(header)
        else:
            cells.append(f"{header:<{widths[index]}}")
    table_lines.append("  ".join(cells))

    for row in text_rows:
        cells = []
        for index, cell in enumerate(row):
            if index == len(row) - 1:
                cells.append(cell)
            else:
                cells.append(f"{cell:<{widths[index]}}")
        table_lines.append("  ".join(cells))
    lines.append("\n".join(table_lines))
    return


def run_metadata_rows(metadata, display_name):
    rows = []
    for value in metadata:
        metadata_value = value["value"]
        if value["name"] == "elapsed_seconds":
            try:
                seconds = float(metadata_value)
                valid_duration = seconds >= 0 and np.isfinite(seconds * 1000.0)
            except (ValueError, TypeError, OverflowError):
                valid_duration = False
            if valid_duration:
                total_milliseconds = int(round(seconds*1000.0))
                whole_seconds, milliseconds = divmod(total_milliseconds, 1000)
                raw_seconds = f"{whole_seconds}.{milliseconds:03d}s"

                if seconds <= 60.0:
                    metadata_value = raw_seconds
                elif seconds <= 3600.0:
                    minutes, remaining_seconds = divmod(whole_seconds, 60)
                    metadata_value = (
                        f"{minutes}min{remaining_seconds}s ({raw_seconds})")
                elif seconds <= 3600.0*60.0:
                    hours, remainder = divmod(whole_seconds, 3600)
                    minutes = remainder//60
                    metadata_value = f"{hours}h{minutes}min ({raw_seconds})"
                else:
                    days, remainder = divmod(whole_seconds, 24*3600)
                    hours, remainder = divmod(remainder, 3600)
                    minutes = remainder//60
                    metadata_value = (
                        f"{days}d{hours}h{minutes}min ({raw_seconds})")
        rows.append([
            display_name(value["name"]),
            metadata_value,
        ])
    return rows


def metadata_rows_for_kind(kind, fields=("name", "value", "unit", "display_name")):
    """Use canonical rows, including those without a plottable value."""
    plot_names = {value["name"]: value["display_name"]
                  for value in metadata_values_for_kind(kind)}
    rows = sorted((row for row in metadata_rows if row["kind"] == kind),
                  key=lambda row: row["name"])
    result = []
    for row in rows:
        cells = []
        for field in fields:
            if field == "display_name":
                cell = plot_names.get(row["name"])
            else:
                cell = row[field]
                if field == "optimized" and cell is not None:
                    cell = "Yes" if cell else "No"
            cells.append(cell)
        result.append(cells)
    return result


def metadata_pane_text():
    """Render equivalent HDF5 and TSV metadata in the same order."""
    lines = ["Metadata"]
    append_metadata_text_section(lines, "File", ["Name", "Value"], [
        ["Filename", filename],
    ])

    if not metadata_rows:
        lines.extend(["", "This file does not contain recognized metadata."])
        return "\n".join(lines) + "\n"

    for kind, title, values, display_name in (
            ("simulation", "Simulation", simulation_metadata,
             simulation_metadata_display_name),
            ("fit", "Fitting", fit_metadata, fit_metadata_display_name)):
        order = {name: i for i, name in enumerate(TSV_RUN_KEY_ORDER[kind])}
        values = sorted(values, key=lambda row: (
            order.get(row["name"], len(order)), row["name"]))
        append_metadata_text_section(lines, title, ["Name", "Value"],
                                     run_metadata_rows(values, display_name))

    sections = [
        ("fit_input", "Optimized inputs", ["Name", "Knot interval (s)"],
         ("name", "value")),
        ("parameter", "Parameters", ["Name", "Value", "Default", "Lower", "Upper", "Unit", "Plot name"],
         ("name", "value", "default_value", "lower_bound", "upper_bound", "unit", "display_name")),
        ("initial_state", "Initial states", ["Name", "Effective", "Original", "Unit", "Plot name"],
         ("name", "value", "initial_value", "unit", "display_name")),
    ]
    for kind, title in (("fit_parameter", "Fitted parameters"),
                        ("fit_initial_state", "Fitted initial states")):
        sections.append((kind, title,
                         ["Name", "Fitted", "Initial", "Original initial", "Lower", "Upper",
                          "Optimized", "Unit", "Plot name"],
                         ("name", "value", "initial_value", "original_initial_value",
                          "lower_bound", "upper_bound", "optimized", "unit", "display_name")))
    for kind, title in (("tf_parameter", "TF identification"), ("constant", "Constants")):
        sections.append((kind, title, ["Name", "Value", "Unit", "Plot name"],
                         ("name", "value", "unit", "display_name")))
    for kind in ("state", "input", "output"):
        sections.append((kind, kind.capitalize() + " bounds",
                         ["Name", "Lower", "Upper", "Unit"],
                         ("name", "lower_bound", "upper_bound", "unit")))
    sections.append(("symbol", "Documentation-only symbols", ["Name", "Unit"],
                     ("name", "unit")))
    for kind, title, headers, fields in sections:
        append_metadata_text_section(lines, title, headers,
                                     metadata_rows_for_kind(kind, fields))

    known = {"simulation", "fit", "column"} | {section[0] for section in sections}
    for kind in sorted({row["kind"] for row in metadata_rows} - known):
        append_metadata_text_section(
            lines, f"Other metadata ({kind})",
            ["Name", "Value", "Unit", "Default", "Initial", "Original initial",
             "Lower", "Upper", "Optimized"],
            metadata_rows_for_kind(kind, (
                "name", "value", "unit", "default_value", "initial_value",
                "original_initial_value", "lower_bound", "upper_bound", "optimized")))
    documented = [row for row in metadata_rows if row["kind"] != "column"
                  and any(row.get(field) is not None for field in
                          ("description", "tex", "tex_hidden", "unit_tex"))]
    documented.sort(key=lambda row: (row["kind"], row["name"]))
    if has_timeseries:
        documented += column_metadata_rows(data_frame, column_registry)
    append_metadata_text_section(
        lines, "Documentation", ["Kind", "Name", "Column name", "Description",
                                "LaTeX", "Hidden", "LaTeX unit"],
        [[row["kind"], row["name"], row["value"] if row["kind"] == "column" else None,
          row.get("description"), row.get("tex"), row.get("tex_hidden"), row.get("unit_tex")]
         for row in documented])
    return "\n".join(lines) + "\n"


def reconfigure_metadata_tab(metadata_scroll):
    text = metadata_pane_text()
    buffer = Gtk.TextBuffer()
    Gtk.TextBuffer.set_text(buffer, text, -1)

    text_view = Gtk.TextView.new_with_buffer(buffer)
    Gtk.TextView.set_editable(text_view, False)
    Gtk.TextView.set_cursor_visible(text_view, False)
    Gtk.TextView.set_monospace(text_view, True)
    Gtk.TextView.set_wrap_mode(text_view, Gtk.WrapMode.NONE)
    Gtk.TextView.set_left_margin(text_view, 12)
    Gtk.TextView.set_right_margin(text_view, 12)
    Gtk.TextView.set_top_margin(text_view, 12)
    Gtk.TextView.set_bottom_margin(text_view, 12)
    Gtk.Widget.set_hexpand(text_view, True)
    Gtk.Widget.set_vexpand(text_view, True)
    Gtk.ScrolledWindow.set_child(metadata_scroll, text_view)
    return


def metadata_name(name):
    return (name in named_value_by_display_name
            and name not in data_frame.columns)


def selector_unit(name):
    info = column_registry.get(name)
    if info is not None:
        return info.unit
    metadata = named_value_by_display_name.get(name)
    if metadata is not None:
        return metadata["unit"]
    return ""


def display_unit(unit):
    unit = str(unit).strip()
    if not unit:
        return ""
    if unit.startswith("[") and unit.endswith("]"):
        return f" {unit}"
    return f" [{unit}]"


def selector_parent_box(buttons_box, name, namespace_boxes=None):
    """Use expanders only for names containing a dot."""
    if "." not in name:
        return buttons_box

    namespace = name.split(".", 1)[0]
    if namespace_boxes is not None and namespace in namespace_boxes:
        return namespace_boxes[namespace]

    if namespace_boxes is None:
        child = Gtk.Widget.get_first_child(buttons_box)
        while child is not None:
            if isinstance(child, Gtk.Expander):
                if Gtk.Expander.get_label(child) == namespace:
                    return Gtk.Expander.get_child(child)
            child = Gtk.Widget.get_next_sibling(child)

    expander = Gtk.Expander(label=namespace)
    ns_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
    Gtk.Expander.set_expanded(expander, True)
    Gtk.Expander.set_child(expander, ns_box)
    Gtk.Box.append(buttons_box, expander)
    if namespace_boxes is not None:
        namespace_boxes[namespace] = ns_box
    return ns_box


def configured_plot_color(name, fallback):
    """Use a valid explicit column color, otherwise retain auto-coloring."""
    info = column_registry.get(name)
    if info is not None and info.color and mcolors.is_color_like(info.color):
        return info.color
    return fallback


def filter_selector_items(selection_scroll, query):
    query = query.casefold()
    buttons_box = selection_scroll.buttons_box
    child = Gtk.Widget.get_first_child(buttons_box)

    while child is not None:
        if isinstance(child, Gtk.Expander):
            namespace_box = Gtk.Expander.get_child(child)
            item = Gtk.Widget.get_first_child(namespace_box)
            namespace_visible = False
            while item is not None:
                visible = query in item.name.casefold()
                Gtk.Widget.set_visible(item, visible)
                namespace_visible = namespace_visible or visible
                item = Gtk.Widget.get_next_sibling(item)
            Gtk.Widget.set_visible(child, namespace_visible)
        else:
            Gtk.Widget.set_visible(child, query in child.name.casefold())
        child = Gtk.Widget.get_next_sibling(child)
    return


def on_selector_search_timeout(search_entry):
    search_entry.search_timeout_id = 0
    query = Gtk.Editable.get_text(search_entry)
    filter_selector_items(search_entry.selection_scroll, query)
    return False


def on_selector_search_changed(search_entry):
    if search_entry.search_timeout_id != 0:
        GLib.source_remove(search_entry.search_timeout_id)
    search_entry.search_timeout_id = GLib.timeout_add(
        100, on_selector_search_timeout, search_entry)
    return


def add_layout_controls(parent):
    mode_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
    Gtk.Box.append(mode_row, Gtk.Label(label="Plot layout"))
    mode = Gtk.DropDown.new_from_strings(["Manual", "Automatic"])
    Gtk.DropDown.set_selected(mode, int(automatic_layout))
    Gtk.Box.append(mode_row, mode)
    Gtk.Box.append(parent, mode_row)
    layout_controls["mode"] = mode

    options = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
    for key, label, minimum, maximum, step, factor in (
            ("minimum_relative_amplitude", "Min. amplitude (%)",
             1, 100, 1, 100),
            ("same_unit_slack", "Same-unit slack factor", 1, 10, 0.25, 1)):
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        Gtk.Box.append(row, Gtk.Label(label=label))
        spin = Gtk.SpinButton.new_with_range(minimum, maximum, step)
        Gtk.SpinButton.set_digits(spin, 0 if factor == 100 else 2)
        Gtk.SpinButton.set_numeric(spin, True)
        Gtk.SpinButton.set_value(spin, layout_settings[key] * factor)
        spin.layout_key = key
        spin.layout_factor = factor
        Gtk.SpinButton.connect(spin, "value-changed", on_layout_setting_changed)
        Gtk.Box.append(row, spin)
        Gtk.Box.append(options, row)
    effective = Gtk.Label()
    Gtk.Box.append(options, effective)
    regroup = Gtk.Button(label="Regroup axes")
    Gtk.Button.set_tooltip_text(regroup, "Recalculate groups for the visible X range")
    Gtk.Button.connect(regroup, "clicked", on_regroup_axes_clicked)
    Gtk.Box.append(options, regroup)
    Gtk.Box.append(parent, options)
    layout_controls["options"] = options
    layout_controls["effective"] = effective
    Gtk.DropDown.connect(mode, "notify::selected", on_layout_mode_changed)
    refresh_layout_selector()


def refresh_layout_selector():
    """Synchronize widgets without treating programmatic updates as input."""
    global updating_layout_selector
    updating_layout_selector = True
    try:
        assignments = {name: f"{index // 2 + 1} · {'L' if index % 2 == 0 else 'R'}"
                       for index, group in enumerate(plot_groups or [])
                       for representative in group
                       for name in column_registry.aliases(representative)}
        selected = {side: {alias for name in names
                           for alias in column_registry.aliases(name)}
                    for side, names in manual_selection.items()}
        selected["automatic"] = {alias for name in automatic_selection
                                 for alias in column_registry.aliases(name)}
        for name, item in layout_selector_rows.items():
            for side, button in (("left", item.y_button_left),
                                 ("right", item.y_button_right)):
                Gtk.Widget.set_visible(button, not automatic_layout)
                Gtk.CheckButton.set_active(button, name in selected[side])
            Gtk.Widget.set_visible(item.y_button_auto, automatic_layout)
            Gtk.CheckButton.set_active(item.y_button_auto,
                                       name in selected["automatic"])
            Gtk.Widget.set_visible(item.assignment_label, automatic_layout)
            Gtk.Label.set_text(item.assignment_label, assignments.get(name, "—"))
        if "mode" in layout_controls:
            Gtk.DropDown.set_selected(layout_controls["mode"], int(automatic_layout))
            Gtk.Widget.set_visible(layout_controls["options"], automatic_layout)
            effective = (100 * layout_settings["minimum_relative_amplitude"]
                         / layout_settings["same_unit_slack"])
            Gtk.Label.set_text(layout_controls["effective"],
                               f"Same-unit minimum: {effective:.3g}%")
        for entry in layout_controls.get("custom_labels", ()):
            Gtk.Widget.set_sensitive(entry, not automatic_layout)
    finally:
        updating_layout_selector = False


def regroup_automatic_layout(*, preserve_x=True):
    """Assign selected signals using the current viewport, then redraw."""
    valid = set(data_frame.columns) | set(named_value_by_display_name)
    automatic_selection[:] = column_registry.unique_selection(
        name for name in automatic_selection if name in valid)
    if x_data is None or data_frame.empty:
        groups = []
    else:
        signals = {name: (named_value_by_display_name[name]["value"]
                          if name in named_value_by_display_name else data_frame[name])
                   for name in automatic_selection}
        units = {name: selector_unit(name) for name in signals}
        ranges = calculate_signal_ranges(
            x_data, signals, units,
            x_limits=selection_x_limits() if preserve_x else None)
        groups = group_signals(ranges, previous_groups=plot_groups or [],
                               **layout_settings)
    set_plot_groups(groups, preserve_x=preserve_x)
    refresh_layout_selector()


def set_automatic_layout(enabled):
    global automatic_layout
    if enabled == automatic_layout:
        return
    automatic_layout = enabled
    if enabled:
        automatic_selection[:] = column_registry.unique_selection(
            manual_selection["left"] + manual_selection["right"])
        regroup_automatic_layout()
    else:
        # Restore prior sides for signals still selected (including both
        # sides), and put newly selected signals on the manual left axis.
        for names in manual_selection.values():
            names[:] = [name for name in names
                        if column_registry.selected_alias(
                            name, automatic_selection) is not None]
        assigned = set(manual_selection["left"] + manual_selection["right"])
        manual_selection["left"].extend(name for name in automatic_selection
                                         if column_registry.selected_alias(
                                             name, assigned) is None)
        set_plot_groups(None)
        refresh_layout_selector()


def on_layout_mode_changed(dropdown, property_spec=None):
    if not updating_layout_selector:
        set_automatic_layout(Gtk.DropDown.get_selected(dropdown) == 1)


def on_layout_setting_changed(spin):
    layout_settings[spin.layout_key] = (Gtk.SpinButton.get_value(spin)
                                        / spin.layout_factor)
    if automatic_layout:
        regroup_automatic_layout()
    else:
        refresh_layout_selector()


def on_regroup_axes_clicked(button):
    if automatic_layout:
        regroup_automatic_layout()


def reconfigure_plots_and_buttons(selection_scroll):
    global x_button_group, data_frame, pre_plots

    buttons_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
    namespace_boxes = {}
    ns_colors = {}

    clear_plot_artists()
    layout_selector_rows.clear()
    previous_selection = {side: set(names)
                          for side, names in manual_selection.items()}
    for names in manual_selection.values():
        names.clear()

    if data_frame.empty:
        x_button_group = None
        pre_plots = []
        automatic_selection.clear()
        if automatic_layout:
            regroup_automatic_layout(preserve_x=False)
        Axes.set_xlabel(axes_left, "", fontsize=FONTSIZE)
        configure_y_axis_labels_and_ticks()
        put_legends()
        selection_scroll.buttons_box = buttons_box
        Gtk.ScrolledWindow.set_child(selection_scroll, buttons_box)
        return

    names = [str(name) for name in data_frame.columns]
    names.extend(sorted(named_value_by_display_name))
    automatic_selection[:] = column_registry.unique_selection(
        name for name in automatic_selection if name in names)
    x_button_group = None

    for name in names:
        ns = str.split(name, ".")[0]
        is_ref = any(p.startswith("ref_") or p.startswith("reference") for p in str.split(name, "."))

        if automatic_layout and name in colors and name in styles:
            ns_colors.setdefault(ns, colors[name])
        elif is_ref:
            colors[name] = "black"
            styles[name] = "dotted"
        else:
            if ns not in ns_colors:
                ns_colors[ns] = next(colors_cycle)
            colors[name] = ns_colors[ns]
            styles[name] = "solid"

        colors[name] = configured_plot_color(name, colors[name])

        if automatic_layout:
            for side in manual_selection:
                if name in previous_selection[side]:
                    set_manual_selection(name, side, True)
            if (name in pre_plots and column_registry.selected_alias(
                    name, automatic_selection) is None):
                automatic_selection.append(name)
        elif name in pre_plots:
            if not is_ref:
                styles[name] = "solid"
            if set_manual_selection(name, "left", True):
                add_plot(name, axes_left)
        elif len(pre_plots) == 0:
            if name in previous_selection["left"]:
                if not is_ref:
                    styles[name] = "solid"
                if set_manual_selection(name, "left", True):
                    add_plot(name, axes_left)
            if name in previous_selection["right"]:
                if not is_ref:
                    styles[name] = "dashed"
                if set_manual_selection(name, "right", True):
                    add_plot(name, axes_right)

        parent_box = selector_parent_box(buttons_box, name, namespace_boxes)
        add_buttons(name, parent_box)

    pre_plots = []
    if automatic_layout:
        regroup_automatic_layout(preserve_x=False)
    else:
        Axes.set_xlabel(axes_left, x_data.name, fontsize=FONTSIZE)
        refresh_layout_selector()
    configure_y_axis_labels_and_ticks()
    put_legends()

    selection_scroll.buttons_box = buttons_box
    Gtk.ScrolledWindow.set_child(selection_scroll, buttons_box)
    if hasattr(selection_scroll, "search_entry"):
        query = Gtk.Editable.get_text(selection_scroll.search_entry)
        filter_selector_items(selection_scroll, query)
    return


def set_manual_selection(name, side, active):
    """Update selection without creating or removing any plot artists."""
    names = manual_selection[side]
    selected = column_registry.selected_alias(name, names)
    if active:
        if selected is not None:
            return False
        names.append(name)
    else:
        if selected is None:
            return False
        names.remove(selected)
    return True


def rebuild_plot_subplots(figure, right_axes):
    """Replace the time-domain axes, sharing X across every subplot."""
    global axes_left, axes_right, plot_subplots

    for left, right in plot_subplots:
        for axes in (right, left):
            if axes is not None and axes in figure.axes:
                figure.delaxes(axes)

    plot_subplots = []
    for index, has_right in enumerate(right_axes):
        first = plot_subplots[0][0] if plot_subplots else None
        left = figure.add_subplot(len(right_axes), 1, index + 1,
                                  sharex=first)
        left.grid(True)
        right = left.twinx() if has_right else None
        plot_subplots.append((left, right))
    axes_left, axes_right = plot_subplots[0]
    # Navigation entries refer to specific Axes instances. Discard them
    # whenever those instances are replaced.
    toolbar = figure.canvas.toolbar
    if toolbar is not None:
        toolbar.update()


def plot_axis_assignments():
    """Yield (axis, side, selected names) for every time-domain axis."""
    for index, (left, right) in enumerate(plot_subplots):
        if plot_groups is None:
            left_names = manual_selection["left"]
            right_names = manual_selection["right"]
        else:
            left_names = plot_groups[2 * index] if plot_groups else []
            right_names = (plot_groups[2 * index + 1]
                           if 2 * index + 1 < len(plot_groups) else [])
        yield left, "left", left_names
        if right is not None:
            yield right, "right", right_names


def selection_x_limits():
    """Capture the current viewport only for finite monotonic numeric X.

    With no previous selection or explicitly set limits, the first plot
    should autoscale to the data instead of preserving an empty viewport.
    """
    if (not plot_subplots or x_data is None or x_data.empty
            or not pd.api.types.is_numeric_dtype(x_data.dtype)
            or pd.api.types.is_complex_dtype(x_data.dtype)
            or not (x_data.is_monotonic_increasing
                    or x_data.is_monotonic_decreasing)
            or not np.all(np.isfinite(x_data.to_numpy(dtype=np.float64,
                                                       na_value=np.nan)))):
        return None
    assignments = list(plot_axis_assignments())
    if (any(not Axes.get_autoscalex_on(axes) for axes, _, _ in assignments)
            or any(names and axes.has_data() for axes, _, names in assignments)):
        return Axes.get_xlim(axes_left)
    return None


def set_plot_groups(groups, *, preserve_x=True):
    """Render ordered scale groups, or restore manual layout with None.

    Grouped selection does not overwrite manual assignments.
    Each nonempty group occupies one Y axis, with two groups per subplot.
    Set preserve_x=False when the X data has changed and needs a full fit.
    """
    global plot_groups

    if groups is not None:
        groups = [list(names) for names in groups]
        seen = set()
        for names in groups:
            if not names:
                raise ValueError("Scale groups must not be empty")
            for name in names:
                if name in seen:
                    raise ValueError(f"Duplicate grouped signal: {name}")
                if (name not in data_frame.columns
                        and name not in named_value_by_display_name):
                    raise ValueError(f"Unknown grouped signal: {name}")
                seen.add(name)

    if groups is None:
        right_axes = (True,)
    else:
        right_axes = tuple(index + 1 < len(groups)
                           for index in range(0, len(groups), 2)) or (False,)
    current = tuple(right is not None for left, right in plot_subplots)
    x_limits = selection_x_limits() if preserve_x else None
    rebuilt = current != right_axes
    previously_empty = not any(names for _, _, names in plot_axis_assignments())
    plot_groups = groups
    if rebuilt:
        rebuild_plot_subplots(canvas.figure, right_axes)
    else:
        clear_plot_artists()

    for axes, side, names in plot_axis_assignments():
        for name in names:
            add_plot(name, axes)
    # A rebuilt layout needs a full-range baseline for Home. When the
    # empty layout is populated again, its old full-range entry is invalid.
    has_signals = any(names for _, _, names in plot_axis_assignments())
    reset_history = (rebuilt or not preserve_x
                     or (previously_empty and has_signals and x_limits is not None))
    if reset_history and not rebuilt and canvas.toolbar is not None:
        canvas.toolbar.update()
    redraw_plots(full=reset_history or x_limits is None,
                 autoscale_y=x_limits is not None, x_limits=x_limits,
                 seed_history=reset_history and has_signals)


def clear_plot_artists():
    for axes, side, names in plot_axis_assignments():
        for line in list(Axes.get_lines(axes)):
            Line2D.remove(line)


def get_axes_label_from_units(names):
    labels = []
    seen = set()

    for name in names:
        unit = selector_unit(name)
        unit = str(unit).strip()
        if unit == "":
            label = None
        elif unit.startswith("[") and unit.endswith("]"):
            label = unit
        else:
            label = f"[{unit}]"
        if label is not None and label not in seen:
            labels.append(label)
            seen.add(label)

    if len(labels) > 0:
        return ", ".join(labels)

    return "".join(f" {name} " for name in names)


def configure_y_axis_labels_and_ticks(new_custom_label=None, side=None):
    if new_custom_label is not None:
        custom_labels[side] = new_custom_label

    fontsize = max(9, round(FONTSIZE / np.sqrt(max(1, len(plot_subplots)))))
    for axes, axis_side, names in plot_axis_assignments():
        active = bool(names)
        Axes.tick_params(axes, labelsize=fontsize)
        if axis_side == "left":
            Axes.tick_params(axes, axis="y", left=active, labelleft=active)
        else:
            Axes.tick_params(axes, axis="y", right=active, labelright=active)
        # Categorical axes do not have a ScalarFormatter.
        for axis in (axes.xaxis, axes.yaxis):
            formatter = axis.get_major_formatter()
            if hasattr(formatter, "set_useOffset"):
                formatter.set_useOffset(False)
        label = get_axes_label_from_units(names)
        if plot_groups is None and custom_labels[axis_side] is not None:
            label = custom_labels[axis_side]
        Axes.set_ylabel(axes, label, fontsize=fontsize)


def configure_plot_x_labels():
    """Show the common X label and tick labels on the bottom subplot."""
    fontsize = max(9, round(FONTSIZE / np.sqrt(max(1, len(plot_subplots)))))
    for index, (left, right) in enumerate(plot_subplots):
        bottom = index == len(plot_subplots) - 1
        left.tick_params(axis="x", labelbottom=bottom)
        label = x_data.name if bottom and x_data is not None else ""
        left.set_xlabel(label, fontsize=fontsize)


def add_buttons(name, buttons_box):
    global x_button_group

    def _set_margins(button):
        Gtk.Button.set_margin_end(button, 2)
        Gtk.Button.set_margin_start(button, 2)

    x_button = Gtk.CheckButton(group=x_button_group)
    y_button_left = Gtk.CheckButton(active=column_registry.selected_alias(
        name, manual_selection["left"]) is not None)
    y_button_right = Gtk.CheckButton(active=column_registry.selected_alias(
        name, manual_selection["right"]) is not None)
    y_button_auto = Gtk.CheckButton(label="Y", active=column_registry.selected_alias(
        name, automatic_selection) is not None)
    assignment_label = Gtk.Label(label="—")
    named_value = named_value_by_display_name.get(name)
    info = column_registry.get(name)
    if info is not None:
        item_label = Gtk.EditableLabel.new(info.source_name)
    elif named_value is not None:
        item_label = Gtk.Label(label=name.split(".", 1)[1])
    else:
        item_label = Gtk.EditableLabel.new(name)
    unit_label = Gtk.Label(label=display_unit(selector_unit(name)))
    Gtk.Widget.set_tooltip_text(item_label, f"Expression name: {name}")
    style_button = Gtk.Button.new_from_icon_name("system-run-symbolic")
    color_button = Gtk.Button.new_from_icon_name("preferences-color-symbolic")
    delete_button = Gtk.Button.new_from_icon_name("edit-delete")

    Gtk.Button.set_tooltip_text(x_button, "Set as x axis")
    Gtk.Button.set_tooltip_text(y_button_left, "Plot on left axis")
    Gtk.Button.set_tooltip_text(y_button_right, "Plot on right axis")
    Gtk.Button.set_tooltip_text(y_button_auto, "Plot with automatic axis assignment")
    Gtk.Widget.set_tooltip_text(assignment_label, "Assigned subplot and Y axis")
    Gtk.Button.set_tooltip_text(style_button, "Change line style")
    Gtk.Button.set_tooltip_text(color_button, "Change line color")
    Gtk.Button.set_tooltip_text(delete_button, "Delete from data")

    if metadata_name(name):
        Gtk.Button.set_sensitive(x_button, False)
        Gtk.Button.set_sensitive(delete_button, False)
        Gtk.Button.set_tooltip_text(x_button,
                                    "Scalar metadata cannot be x axis")
        Gtk.Button.set_tooltip_text(delete_button,
                                    "Metadata is saved separately")

    y_button_left.side = "left"
    y_button_right.side = "right"
    y_button_auto.side = "automatic"

    _set_margins(x_button)
    _set_margins(y_button_left)
    _set_margins(y_button_right)
    _set_margins(y_button_auto)

    if x_button_group is None:
        x_button_group = x_button
        Gtk.CheckButton.set_active(x_button, True)

    Gtk.CheckButton.connect(x_button, "toggled", on_x_button_toggled)
    Gtk.CheckButton.connect(y_button_left, "toggled", on_y_button_toggled)
    Gtk.CheckButton.connect(y_button_right, "toggled", on_y_button_toggled)
    Gtk.CheckButton.connect(y_button_auto, "toggled", on_y_button_toggled)
    if named_value is None:
        Gtk.EditableLabel.connect(item_label, "notify::editing", on_item_label_notify_editing)
    Gtk.Button.connect(style_button, "clicked", on_style_button_click)
    Gtk.Button.connect(color_button, "clicked", on_color_button_click)
    Gtk.Button.connect(delete_button, "clicked", on_delete_button_click)

    item = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
    item.name = name
    item.y_button_left = y_button_left
    item.y_button_right = y_button_right
    item.y_button_auto = y_button_auto
    item.assignment_label = assignment_label
    layout_selector_rows[name] = item
    item.unit_label = unit_label

    Gtk.Box.append(item, x_button)
    Gtk.Box.append(item, y_button_left)
    Gtk.Box.append(item, y_button_right)
    Gtk.Box.append(item, y_button_auto)
    Gtk.Box.append(item, item_label)
    Gtk.Box.append(item, unit_label)
    Gtk.Box.append(item, assignment_label)
    Gtk.Widget.set_visible(y_button_left, not automatic_layout)
    Gtk.Widget.set_visible(y_button_right, not automatic_layout)
    Gtk.Widget.set_visible(y_button_auto, automatic_layout)
    Gtk.Widget.set_visible(assignment_label, automatic_layout)
    Gtk.Box.append(item, style_button)
    Gtk.Box.append(item, color_button)
    Gtk.Box.append(item, delete_button)

    Gtk.Button.set_hexpand(style_button, True)
    Gtk.Button.set_hexpand(color_button, False)
    Gtk.Button.set_hexpand(delete_button, False)

    Gtk.Button.set_halign(style_button, Gtk.Align.END)
    Gtk.Button.set_halign(color_button, Gtk.Align.END)
    Gtk.Button.set_halign(delete_button, Gtk.Align.END)

    Gtk.Box.append(buttons_box, item)
    return


def on_reload_button_clicked(reload_button):
    reload_file_contents()
    reconfigure_plots_and_buttons(reload_button.selection_scroll)
    reconfigure_metadata_tab(reload_button.metadata_scroll)
    update_plot_availability()
    redraw_plots(full=True)
    return


def on_save_button_clicked(save_button):
    root = str.rsplit(filename, '.', maxsplit=1)[0]
    if file_type == "hdf5":
        newfile = root + "_new.h5"
    else:
        newfile = root + "_new.tsv"

    try:
        if file_type == "hdf5":
            if h5py is None:
                raise ImportError("h5py is required to save HDF5 files")

            table_datasets = {}
            if has_timeseries:
                names = column_registry.source_names(data_frame.columns)
                units = [column_registry.get(name).unit for name in data_frame.columns]
                column_colors = column_registry.colors(data_frame.columns)
                table_datasets = {
                    "data": data_frame.to_numpy(dtype=np.float64),
                    "names": fixed_hdf5_strings(names),
                    "units": fixed_hdf5_strings(units),
                    "colors": fixed_hdf5_strings(column_colors),
                }
                docs = [column_registry.get(name) for name in data_frame.columns]
                for field, dataset in zip(DOCUMENTATION_FIELDS,
                                          ("descriptions", "tex", "tex_hidden", "units_tex")):
                    values = [getattr(info, field) for info in docs]
                    # Omit all-absent vectors; keep the symbol pair together.
                    if field in ("tex", "tex_hidden"):
                        present = any(info.tex for info in docs)
                    else:
                        present = any(value is not None for value in values)
                    if present:
                        if field == "tex_hidden":
                            table_datasets[dataset] = np.array(
                                [-1 if value is None else value for value in values], dtype=np.int32)
                        else:
                            table_datasets[dataset] = fixed_hdf5_strings(
                                [value or "" for value in values])

            # Preserve unrelated HDF5 contents, including unknown metadata
            # groups, datasets and file attributes. Only the plotted table is
            # replaced when the user saves edited columns.
            with h5py.File(filename, "r") as source, \
                    h5py.File(newfile, "w") as hdf5_file:
                for name in source:
                    source.copy(name, hdf5_file)
                for name, value in source.attrs.items():
                    hdf5_file.attrs[name] = value
                if has_timeseries:
                    for name in ("descriptions", "tex", "tex_hidden", "units_tex"):
                        if name in hdf5_file and name not in table_datasets:
                            del hdf5_file[name]
                for name, values in table_datasets.items():
                    if name not in hdf5_file:
                        hdf5_file.create_dataset(name, data=values)
                        continue
                    dataset = hdf5_file[name]
                    if dataset.shape == values.shape:
                        if h5py.check_string_dtype(dataset.dtype) is not None:
                            # NumPy's safe cast ignores HDF5 charset and padding.
                            # Preserve unchanged vectors, but recreate edited ones.
                            if np.array_equal(dataset[:], values):
                                continue
                        elif np.can_cast(values.dtype, dataset.dtype, casting="safe"):
                            # Keep the layout of compatible numerical datasets.
                            dataset[...] = values
                            continue
                    attributes = dict(dataset.attrs.items())
                    del hdf5_file[name]
                    dataset = hdf5_file.create_dataset(name, data=values)
                    for attr_name, attr_value in attributes.items():
                        dataset.attrs[attr_name] = attr_value
        elif file_type == "tsv":
            write_result_tsv(newfile, tsv_variant, metadata_rows,
                             data_frame, column_registry)
        else:
            write_tsv(newfile, data_frame, column_registry)
    except Exception as exception:
        print(f"Error saving {newfile}: {exception}", file=sys.stderr)
    return


def visible_x_rows(frame, x_axis, x_limits):
    """Select original rows inside the Plot limits without changing their order."""
    if frame.empty or x_axis is None:
        raise ValueError("No time-series samples are available")
    if (not pd.api.types.is_numeric_dtype(x_axis.dtype)
            or pd.api.types.is_complex_dtype(x_axis.dtype)):
        raise ValueError("The selected X axis must be numeric")

    x_values = x_axis.to_numpy(dtype=np.float64, na_value=np.nan)
    if not np.all(np.isfinite(x_values)):
        raise ValueError("The selected X axis contains missing or infinite values")
    if not (x_axis.is_monotonic_increasing or x_axis.is_monotonic_decreasing):
        raise ValueError("The selected X axis must be monotonic")

    x_min, x_max = sorted(x_limits)
    if not np.all(np.isfinite((x_min, x_max))):
        raise ValueError("The visible X limits must be finite")
    visible = (x_values >= x_min) & (x_values <= x_max)
    if not np.any(visible):
        raise ValueError("No samples fall inside the visible X range")
    return frame.loc[visible]


def on_save_range_button_clicked(save_range_button):
    root = os.path.splitext(filename)[0]
    newfile = root + "_range.csv"
    try:
        frame = visible_x_rows(data_frame, x_data, Axes.get_xlim(axes_left))
        write_csv(newfile, frame, column_registry)
        title = "Visible X range saved"
        detail = f"Saved {len(frame.index)} rows to {newfile}"
    except Exception as exception:
        title = "Error saving visible X range"
        detail = str(exception)
        print(f"Error saving {newfile}: {exception}", file=sys.stderr)

    dialog = Gtk.MessageDialog(transient_for=window, modal=True,
                               buttons=Gtk.ButtonsType.CLOSE, text=title,
                               secondary_text=detail)
    dialog.connect("response", lambda dialog, response: dialog.destroy())
    dialog.present()
    return


def on_title_button_clicked(title_button):
    active = Gtk.CheckButton.get_active(title_button)
    # The title belongs to the entire figure, not to any replaceable axis.
    canvas.figure.suptitle(filebase).set_visible(active)
    redraw_plots()
    return


def on_math_labels_toggled(button):
    column_registry.math_labels = Gtk.CheckButton.get_active(button)
    redraw_plots()
    return


def on_custom_label_activate(entry):
    buffer = Gtk.Entry.get_buffer(entry)
    text = Gtk.EntryBuffer.get_text(buffer)

    configure_y_axis_labels_and_ticks(text, entry.side)
    redraw_plots()
    return


def reserved_metadata_names():
    """Protect current and preferred scalar names during column editing."""
    return set(named_value_by_display_name) | {
        f"{SCALAR_NAMESPACES[row['kind']]}.{row['name']}"
        for row in named_values
    }


def on_item_label_notify_editing(editable_label, editing):
    global x_data
    if Gtk.EditableLabel.get_editing(editable_label):
        return

    item = Gtk.Button.get_parent(editable_label)
    old_name = item.name
    if metadata_name(old_name):
        return

    info = column_registry.get(old_name)
    if info is None:
        return
    label_text = Gtk.EditableLabel.get_text(editable_label).strip()
    new_source_name, parsed_unit = split_tsv_header(label_text)
    new_unit = parsed_unit if new_source_name != label_text else info.unit
    if new_source_name == info.source_name and new_unit == info.unit:
        return
    if not new_source_name:
        Gtk.EditableLabel.set_text(editable_label, info.source_name)
        return

    # Resolve collisions before touching the DataFrame so a rename never
    # overwrites another column, including one with a different unit.
    try:
        new_info = column_registry.rename(old_name, new_source_name, new_unit,
                                          reserved_names=reserved_metadata_names())
    except ValueError as exception:
        Gtk.EditableLabel.set_text(editable_label, info.source_name)
        Gtk.Widget.set_tooltip_text(editable_label, str(exception))
        return
    new_name = new_info.internal_name
    DataFrame.rename(data_frame, columns={old_name: new_name}, inplace=True)
    styles[new_name] = styles.pop(old_name)
    colors[new_name] = colors.pop(old_name)

    if x_data.name == old_name:
        x_data = data_frame[new_name]
        Axes.set_xlabel(axes_left, x_data.name, fontsize=FONTSIZE)

    if automatic_layout:
        for names in (*manual_selection.values(), automatic_selection,
                      *(plot_groups or [])):
            names[:] = [new_name if name == old_name else name for name in names]
    else:
        for side, axes in (("left", axes_left), ("right", axes_right)):
            if old_name in manual_selection[side]:
                set_manual_selection(old_name, side, False)
                set_manual_selection(new_name, side, True)
                remove_plot(old_name, axes)
                add_plot(new_name, axes)

    old_box = Gtk.Widget.get_parent(item)
    old_expander = Gtk.Widget.get_parent(old_box)
    if isinstance(old_expander, Gtk.Expander):
        buttons_box = Gtk.Widget.get_parent(old_expander)
    else:
        old_expander = None
        buttons_box = old_box

    parent_box = selector_parent_box(buttons_box, new_name)
    if parent_box is not old_box:
        Gtk.Box.remove(old_box, item)
        Gtk.Box.append(parent_box, item)
        if old_expander is not None:
            if Gtk.Widget.get_first_child(old_box) is None:
                Gtk.Box.remove(buttons_box, old_expander)

    item.name = new_name
    if old_name in layout_selector_rows:
        layout_selector_rows[new_name] = layout_selector_rows.pop(old_name)
    if label_text != new_info.source_name:
        Gtk.EditableLabel.set_text(editable_label, new_info.source_name)
    if hasattr(item, "unit_label"):
        Gtk.Label.set_text(item.unit_label, display_unit(new_info.unit))
    Gtk.Widget.set_tooltip_text(editable_label,
                                f"Expression name: {new_name}")
    if automatic_layout and column_registry.selected_alias(
            new_name, automatic_selection) is not None:
        regroup_automatic_layout()
    else:
        refresh_layout_selector()
        redraw_plots()
    return


def plot_style_names(name):
    if len(column_registry.aliases(name)) == 1:
        return [name]
    selections = ((automatic_selection,) if automatic_layout
                  else manual_selection.values())
    representatives = [column_registry.selected_alias(name, names)
                       for names in selections]
    return (list(dict.fromkeys(rep for rep in representatives
                               if rep is not None)) or [name])


def on_style_button_click(style_button):
    name = get_button_name(style_button)

    style = next(styles_cycle)
    for name in plot_style_names(name):
        styles[name] = style
        reset_plot(name)
    return


def on_color_button_click(color_button):
    item = Gtk.Button.get_parent(color_button)
    name = item.name

    color = next(colors_cycle)
    for name in plot_style_names(name):
        colors[name] = color
        info = column_registry.get(name)
        if info is not None:
            info.color = color
        reset_plot(name)
    return


def on_delete_button_click(delete_button):
    global data_frame

    item = Gtk.Button.get_parent(delete_button)
    name = item.name

    if metadata_name(name):
        return

    if name != x_data.name:
        aliases = tuple(alias for alias in column_registry.aliases(name)
                        if alias != name)
        was_selected = column_registry.selected_alias(
            name, automatic_selection) is not None
        DataFrame.drop(data_frame, name, axis=1, inplace=True)

        del colors[name]
        del styles[name]
        column_registry.remove(name)

        layout_selector_rows.pop(name, None)
        if automatic_layout:
            for names in (*manual_selection.values(), automatic_selection):
                if name in names:
                    index = names.index(name)
                    names[index:index + 1] = aliases[:1]
            if was_selected:
                regroup_automatic_layout()
            else:
                refresh_layout_selector()
        else:
            for side, axes in (("left", axes_left), ("right", axes_right)):
                if name in manual_selection[side]:
                    set_manual_selection(name, side, False)
                    remove_plot(name, axes)
                    if aliases:
                        set_manual_selection(aliases[0], side, True)
                        add_plot(aliases[0], axes)
            refresh_layout_selector()
            redraw_plots(autoscale_y=True)

        parent_box = Gtk.Widget.get_parent(item)
        parent_expander = Gtk.Widget.get_parent(parent_box)
        Gtk.Box.remove(parent_box, item)
        if isinstance(parent_expander, Gtk.Expander):
            if Gtk.Widget.get_first_child(parent_box) is None:
                buttons_box = Gtk.Widget.get_parent(parent_expander)
                Gtk.Box.remove(buttons_box, parent_expander)
    return


def get_button_name(button):
    item = Gtk.Button.get_parent(button)
    return item.name


def on_x_button_toggled(x_button):
    global x_data

    name = get_button_name(x_button)
    active = Gtk.CheckButton.get_active(x_button)

    if not active:
        return

    if metadata_name(name):
        return

    x_data = data_frame[name]

    if automatic_layout:
        regroup_automatic_layout(preserve_x=False)
        return

    clear_plot_artists()
    for axes, side, names in plot_axis_assignments():
        for name in names:
            add_plot(name, axes)

    # Previous history entries use coordinates of a different X column.
    if canvas.toolbar is not None:
        canvas.toolbar.update()
    redraw_plots(full=True)
    return


def on_y_button_toggled(y_button):
    if updating_layout_selector:
        return
    name = get_button_name(y_button)

    side = y_button.side
    if side == "automatic":
        if not automatic_layout:
            return
        active = Gtk.CheckButton.get_active(y_button)
        selected = column_registry.selected_alias(name, automatic_selection)
        if active and selected is None:
            automatic_selection.append(name)
        elif not active and selected is not None:
            automatic_selection.remove(selected)
        else:
            return
        regroup_automatic_layout()
        return
    if automatic_layout:
        return
    axes = axes_left if side == "left" else axes_right
    active = Gtk.CheckButton.get_active(y_button)
    is_ref = any(p.startswith("ref_") or p.startswith("reference") for p in str.split(name, "."))

    x_limits = selection_x_limits()

    selected = column_registry.selected_alias(name, manual_selection[side])
    if not set_manual_selection(name, side, active):
        return

    if active:
        if is_ref:
            styles[name] = "dotted"
        else:
            if side == "left":
                styles[name] = "solid"
            else:
                styles[name] = "dashed"
        add_plot(name, axes)
    else:
        remove_plot(selected, axes)

    refresh_layout_selector()
    redraw_plots(full=x_limits is None, autoscale_y=x_limits is not None,
                 x_limits=x_limits)
    return


def add_expression_name(local_dict, name, value, prefix=""):
    if str(name).isidentifier() and not keyword.iskeyword(str(name)):
        if name not in local_dict:
            local_dict[name] = value

    safe_name = re.sub(r"\W", "_", str(name))
    if safe_name == "" or safe_name[0].isdigit():
        safe_name = f"_{safe_name}"
    if keyword.iskeyword(safe_name):
        safe_name = f"{safe_name}_"
    if prefix != "":
        safe_name = f"{prefix}_{safe_name}"
    if safe_name not in local_dict:
        local_dict[safe_name] = value
    return


def on_entry_activate(entry):
    global data_frame

    buffer = Gtk.Entry.get_buffer(entry)
    text = Gtk.EntryBuffer.get_text(buffer)

    try:
        if text in data_frame.columns:
            raise ValueError(f"Column {text!r} already exists")
        local_dict = DataFrame.to_dict(data_frame, orient='series')

        for name in data_frame.columns:
            add_expression_name(local_dict, name, data_frame[name])

        # Register aliases only if a single scalar owns the alias. Columns
        # take precedence; exact names in backticks are always available.
        aliases = {}
        for named_value in named_values:
            value = named_value["value"]
            name = named_value["name"]
            display_name = named_value["display_name"]
            candidates = {}
            add_expression_name(candidates, name, value)
            add_expression_name(candidates, display_name, value)
            add_expression_name(candidates, name, value, named_value["kind"])
            for alias in candidates:
                aliases.setdefault(alias, []).append(value)
        for alias, values in aliases.items():
            if len(values) == 1:
                local_dict.setdefault(alias, values[0])

        replacements = {}

        def replace_match(match):
            name = match.group(1)
            if name not in replacements:
                placeholder = f"__csv_plotter_name_{len(replacements)}"
                if name in data_frame.columns:
                    local_dict[placeholder] = data_frame[name]
                elif name in named_value_by_display_name:
                    local_dict[placeholder] = (
                        named_value_by_display_name[name]["value"])
                else:
                    resolved = column_registry.resolve_reference(name)
                    if resolved is not None:
                        local_dict[placeholder] = data_frame[resolved]
                    else:
                        matches = [row for row in named_values if row["name"] == name]
                        if len(matches) > 1:
                            raise ValueError(f"Ambiguous scalar {name!r}; use its plot name")
                        if not matches:
                            raise KeyError(name)
                        local_dict[placeholder] = matches[0]["value"]
                replacements[name] = placeholder
            return replacements[name]

        expression = re.sub(r"`([^`]+)`", replace_match, text)
        value = pd.eval(expression, local_dict=local_dict)

        if np.isscalar(value):
            value = np.full(len(data_frame.index), value, dtype=np.float64)
        if isinstance(value, np.ndarray):
            value = pd.Series(value, index=data_frame.index)
        if not isinstance(value, pd.Series):
            value = pd.Series(value, index=data_frame.index)
        if len(value) != len(data_frame.index):
            raise ValueError(
                f"Expression produced {len(value)} rows, "
                f"expected {len(data_frame.index)}")
        info = column_registry.add(text, reserved_names=reserved_metadata_names())
        data_frame[info.internal_name] = value
    except Exception as exception:
        title = Gtk.Label(label="Error evaluating expression")
        message = Gtk.Label(label=str(exception))

        Gtk.Widget.set_margin_start(message, 50)
        Gtk.Widget.set_margin_end(message, 50)
        Gtk.Widget.set_margin_bottom(message, 30)
        Gtk.Widget.set_margin_top(message, 30)

        header_bar = Gtk.HeaderBar()
        Gtk.HeaderBar.set_title_widget(header_bar, title)

        message_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        Gtk.Box.append(message_box, header_bar)
        Gtk.Box.append(message_box, message)

        new_window = Gtk.Window(transient_for=window)
        Gtk.Window.set_child(new_window, message_box)
        Gtk.Window.set_visible(new_window, True)
        return

    Gtk.Entry.set_text(entry, "")

    viewport = Gtk.ScrolledWindow.get_child(entry.selection_scroll)
    buttons_box = Gtk.Viewport.get_child(viewport)

    column_registry.find_aliases(data_frame)
    name = data_frame.columns[-1]
    ns = str.split(name, ".")[0]

    is_ref = any(p.startswith("ref_") or p.startswith("reference") for p in str.split(name, "."))

    if is_ref:
        colors[name] = "black"
        styles[name] = "dotted"
    else:
        color_assigned = False
        for col in data_frame.columns[:-1]:
            if str.split(col, ".")[0] == ns:
                col_is_ref = any(p.startswith("ref_") or p.startswith("reference") for p in str.split(col, "."))
                if not col_is_ref:
                    colors[name] = colors[col]
                    color_assigned = True
                    break

        if not color_assigned:
            colors[name] = next(colors_cycle)

        styles[name] = "dashed"

    parent_box = selector_parent_box(buttons_box, name)
    if automatic_layout:
        if column_registry.selected_alias(name, automatic_selection) is None:
            automatic_selection.append(name)
        add_buttons(name, parent_box)
        regroup_automatic_layout()
    else:
        if set_manual_selection(name, "right", True):
            add_plot(name, axes_right)
        add_buttons(name, parent_box)
        refresh_layout_selector()
        redraw_plots(autoscale_y=True)
    return


def reset_plot(name):
    for axes, side, names in plot_axis_assignments():
        if name not in names:
            continue
        if plot_groups is not None:
            # Reuse the artist and its data without disturbing group order.
            for line in Axes.get_lines(axes):
                if Line2D.get_label(line) == name:
                    Line2D.set_color(line, colors[name])
                    if x_data.is_monotonic_increasing:
                        Line2D.set_linestyle(line, styles[name])
                    break
            else:
                add_plot(name, axes)
        else:
            remove_plot(name, axes)
            add_plot(name, axes)
            # Preserve the manual mode's historical rendering order.
            set_manual_selection(name, side, False)
            set_manual_selection(name, side, True)

    redraw_plots()
    return


def remove_plot(name, axes):
    for line in Axes.get_lines(axes):
        if Line2D.get_label(line) == name:
            Line2D.remove(line)
            break
    return


def put_legends():
    fontsize = max(9, round(FONTSIZE / np.sqrt(max(1, len(plot_subplots)))))
    for axes, side, names in plot_axis_assignments():
        plotted = list(Axes.get_lines(axes))
        if plotted:
            labels = [column_registry.plot_label(Line2D.get_label(line),
                                                named_value_by_display_name)
                      for line in plotted]
            left = side == "left"
            legend = Axes.legend(axes, plotted, labels, fontsize=fontsize,
                                 loc="upper left" if left else "upper right",
                                 bbox_to_anchor=(0.0 if left else 1.0, -0.1))
            if column_registry.math_labels:
                for text in legend.get_texts():
                    text.set_usetex(False)
        else:
            legend = Axes.get_legend(axes)
            if legend is not None:
                legend.remove()


def custom_ticks(axes):
    Axes.locator_params(axes, axis="y", tight=True, nbins=4)
    Axes.locator_params(axes, axis="x", tight=True, nbins=5)
    return


def rescale_visible_y(plot_axes=None, x_limits=None):
    aligned = plot_axes is None
    if aligned:
        plot_axes = [axes for axes, side, names in plot_axis_assignments()]
    if x_limits is None:
        x_limits = Axes.get_xlim(axes_left)

    x_min, x_max = sorted(x_limits)
    visible_slice = None
    # Application-owned lines use the same X column in positional order.
    # Search once rather than masking each full line. Explicitly supplied
    # axes may contain unrelated X arrays; keep their per-line masking path.
    if (aligned and x_data is not None and not x_data.empty
            and pd.api.types.is_numeric_dtype(x_data.dtype)
            and not pd.api.types.is_complex_dtype(x_data.dtype)
            and (x_data.is_monotonic_increasing or x_data.is_monotonic_decreasing)):
        common_x = x_data.to_numpy(dtype=np.float64, na_value=np.nan)
        if np.isfinite(common_x[[0, -1]]).all():
            if x_data.is_monotonic_increasing:
                start = np.searchsorted(common_x, x_min, side="left")
                stop = np.searchsorted(common_x, x_max, side="right")
                visible_slice = slice(start, stop)
            else:
                start = np.searchsorted(common_x[::-1], x_min, side="left")
                stop = np.searchsorted(common_x[::-1], x_max, side="right")
                visible_slice = slice(len(common_x) - stop, len(common_x) - start)
    for axes in plot_axes:
        y_min = None
        y_max = None
        for line in Axes.get_lines(axes):
            if not Line2D.get_visible(line):
                continue
            x_values = np.asarray(Line2D.get_xdata(line, orig=False))
            y_values = np.asarray(Line2D.get_ydata(line, orig=False))
            if x_values.size != y_values.size:
                continue
            if visible_slice is not None and x_values.size == len(common_x):
                y_values = y_values[visible_slice]
                visible = np.isfinite(y_values)
            else:
                visible = ((x_values >= x_min) & (x_values <= x_max)
                           & np.isfinite(x_values) & np.isfinite(y_values))
            if not np.any(visible):
                continue
            finite_y = y_values[visible]
            line_y_min = np.min(finite_y)
            line_y_max = np.max(finite_y)
            y_min = line_y_min if y_min is None else min(y_min, line_y_min)
            y_max = line_y_max if y_max is None else max(y_max, line_y_max)

        if y_min is None:
            continue
        y_min, y_max = axes.yaxis.get_major_locator().nonsingular(
            y_min, y_max)
        margin = Axes.margins(axes)[1]
        padding = (y_max - y_min) * margin
        Axes.set_ylim(axes, y_min - padding, y_max + padding)
    return


def redraw_plots(full=False, autoscale_y=False, x_limits=None,
                 seed_history=False):
    configure_y_axis_labels_and_ticks()
    configure_plot_x_labels()

    for axes, side, names in plot_axis_assignments():
        Axes.set_xmargin(axes, 0.01)
        Axes.set_ymargin(axes, 0.02 if side == "left" else 0.2)
        if full:
            Axes.relim(axes)
            Axes.autoscale(axes)

    for axes, side, names in plot_axis_assignments():
        custom_ticks(axes)
    put_legends()

    toolbar = canvas.toolbar
    if seed_history and toolbar is not None:
        # Store the full-range view as Home in the reset navigation stack
        # before applying the saved zoom.
        toolbar.push_current()

    if autoscale_y and (not full or x_limits is not None):
        if x_limits is not None:
            Axes.set_xlim(axes_left, x_limits, auto=False)
            for axes, side, names in plot_axis_assignments():
                Axes.set_autoscalex_on(axes, False)
        rescale_visible_y(x_limits=x_limits)

    FigureCanvas.draw(canvas)
    if seed_history and toolbar is not None and x_limits is not None:
        toolbar.push_current()
    if (plot_notebook is not None
            and not data_frame.empty
            and Gtk.Notebook.get_current_page(plot_notebook)
            == spectrum_page_index):
        redraw_spectrum()
    return


def add_plot(name, axes):
    global styles

    if name in named_value_by_display_name:
        named_value = named_value_by_display_name[name]
        values = np.full(len(data_frame.index), named_value["value"],
                         dtype=np.float64)
        y = pd.Series(values, index=data_frame.index, name=name)
    else:
        y = data_frame[name]

    linestyle = styles[name]
    color = colors[name]

    if x_data.is_monotonic_increasing:
        Axes.plot(axes, x_data, y, label=name,
                  linestyle=linestyle, color=color, alpha=0.9, linewidth=2)
    else:
        Axes.plot(axes, x_data, y, 'o', label=name,
                  markersize=1.5, color=color)
    return


if __name__ == "__main__":
    program = os.path.basename(sys.argv[0])
    application = Gtk.Application(application_id="com.example.plotter")
    Gtk.Application.connect(application, 'activate', on_application_activation)
    Gtk.Application.run(application, None)

    sys.exit(0)
