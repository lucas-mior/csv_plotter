"""Namespace selector tests that do not require a graphical GTK session."""

import ast
import itertools
import matplotlib.colors as mcolors
import keyword
from pathlib import Path
import re
import unittest

import numpy as np
import pandas as pd
from csv_plotter_units import ColumnRegistry, split_tsv_header
from csv_plotter_metadata import SCALAR_NAMESPACES


class Widget:
    @staticmethod
    def set_tooltip_text(widget, text):
        widget.tooltip = text

    def __init__(self):
        self.parent = None
        self.children = []
        self.visible = True

    @staticmethod
    def get_parent(widget):
        return widget.parent

    @staticmethod
    def get_first_child(widget):
        return widget.children[0] if widget.children else None

    @staticmethod
    def get_next_sibling(widget):
        siblings = widget.parent.children
        index = siblings.index(widget) + 1
        return siblings[index] if index < len(siblings) else None

    @staticmethod
    def set_visible(widget, visible):
        widget.visible = visible


class Box(Widget):
    def __init__(self, orientation=None):
        super().__init__()

    @staticmethod
    def append(parent, child):
        assert child.parent is None
        parent.children.append(child)
        child.parent = parent

    @staticmethod
    def remove(parent, child):
        parent.children.remove(child)
        child.parent = None


class Expander(Widget):
    def __init__(self, label):
        super().__init__()
        self.label = label

    @staticmethod
    def set_expanded(expander, expanded):
        expander.expanded = expanded

    @staticmethod
    def set_child(expander, child):
        Box.append(expander, child)

    @staticmethod
    def get_label(expander):
        return expander.label

    @staticmethod
    def get_child(expander):
        return expander.children[0]


class ScrolledWindow:
    @staticmethod
    def set_child(scroll, child):
        scroll.child = child

    @staticmethod
    def get_child(scroll):
        return scroll.child


class Viewport:
    @staticmethod
    def get_child(viewport):
        return viewport.child


class EditableLabel:
    @staticmethod
    def set_text(label, text):
        label.text = text

    @staticmethod
    def get_editing(label):
        return False

    @staticmethod
    def get_text(label):
        return label.text


class Entry:
    @staticmethod
    def get_buffer(entry):
        return entry

    @staticmethod
    def set_text(entry, text):
        entry.text = text


class EntryBuffer:
    @staticmethod
    def get_text(buffer):
        return buffer.text


class Editable:
    @staticmethod
    def get_text(editable):
        return editable.text


class CheckButton:
    @staticmethod
    def get_active(button):
        return button.active


class Axes:
    @staticmethod
    def set_xlabel(axes, label, fontsize):
        axes.xlabel = label


class Gtk:
    Box = Box
    Widget = Widget
    Expander = Expander
    ScrolledWindow = ScrolledWindow
    Viewport = Viewport
    EditableLabel = EditableLabel
    Entry = Entry
    EntryBuffer = EntryBuffer
    Editable = Editable
    CheckButton = CheckButton
    Button = Widget
    Orientation = type('Orientation', (), {'VERTICAL': 'vertical'})


class Item(Widget):
    def __init__(self, name):
        super().__init__()
        self.name = name
        self.y_button_left = type('Button', (), {'active': False})()
        self.y_button_right = type('Button', (), {'active': False})()


def load_selector_functions():
    source = Path(__file__).resolve().parents[1] / 'csv_plotter.py'
    tree = ast.parse(source.read_text(encoding='utf-8'))
    functions = {
        'selector_parent_box', 'reconfigure_plots_and_buttons',
        'on_entry_activate', 'on_item_label_notify_editing',
        'on_delete_button_click', 'add_expression_name',
        'configured_plot_color', 'filter_selector_items',
        'on_selector_search_timeout', 'on_selector_search_changed',
        'reserved_metadata_names', 'set_manual_selection',
    }
    nodes = [node for node in tree.body
             if isinstance(node, ast.FunctionDef) and node.name in functions]
    module = ast.fix_missing_locations(ast.Module(body=nodes, type_ignores=[]))
    code = compile(module, str(source), 'exec')
    return code


SELECTOR_FUNCTIONS = load_selector_functions()


class SelectorNamespaceTests(unittest.TestCase):
    def setUp(self):
        self.axes_left = type('Axis', (), {})()
        self.axes_right = type('Axis', (), {})()
        self.state = {
            'Gtk': Gtk,
            'Axes': Axes,
            'pd': pd,
            'np': np,
            'mcolors': mcolors,
            're': re,
            'keyword': keyword,
            'DataFrame': pd.DataFrame,
            'FONTSIZE': 22,
            'colors_cycle': itertools.cycle(['red', 'blue', 'green']),
            'styles': {},
            'colors': {},
            'column_registry': ColumnRegistry(),
            'split_tsv_header': split_tsv_header,
            'display_unit': lambda unit: f' [{unit}]' if unit else '',
            'pre_plots': [],
            'SCALAR_NAMESPACES': SCALAR_NAMESPACES,
            'named_values': [],
            'named_value_by_display_name': {},
            'axes_left': self.axes_left,
            'axes_right': self.axes_right,
            'metadata_name': lambda name: False,
            'clear_plot_artists': lambda: None,
            'refresh_layout_selector': lambda: None,
            "automatic_layout": False, "automatic_selection": [],
            "layout_selector_rows": {}, "layout_controls": {},
            "updating_layout_selector": False, "plot_groups": None,
            'manual_selection': {'left': [], 'right': []},
            'configure_y_axis_labels_and_ticks': lambda: None,
            'put_legends': lambda: None,
            'add_plot': lambda name, axis: None,
            'remove_plot': lambda name, axis: None,
            'redraw_plots': lambda **kwargs: None,
            'GLib': type('GLib', (), {
                'source_remove': staticmethod(lambda source_id: None),
                'timeout_add': staticmethod(
                    lambda milliseconds, callback, argument: 1),
            }),
        }
        exec(SELECTOR_FUNCTIONS, self.state)

        def add_buttons(name, parent):
            item = Item(name)
            item.y_button_left.active = name in self.state['manual_selection']['left']
            item.y_button_right.active = name in self.state['manual_selection']['right']
            Box.append(parent, item)
            return item

        self.state['add_buttons'] = add_buttons

    def configure(self, names):
        self.state['data_frame'] = pd.DataFrame({
            name: [1.0, 2.0] for name in names
        })
        self.state['x_data'] = self.state['data_frame'].iloc[:, 0]
        self.state['column_registry'] = ColumnRegistry.from_columns(
            names, [''] * len(names))
        scroll = type('Scroll', (), {})()
        self.state['reconfigure_plots_and_buttons'](scroll)
        return scroll.child

    def test_initial_selection_and_reload_follow_state_not_artists(self):
        self.state['pre_plots'] = ['a', 'missing']
        root = self.configure(['time', 'a', 'b'])
        self.assertEqual(self.state['manual_selection'],
                         {'left': ['a'], 'right': []})
        self.assertTrue(root.children[1].y_button_left.active)
        self.state['set_manual_selection']('a', 'right', True)
        self.state['set_manual_selection']('b', 'right', True)
        calls = []
        self.state['add_plot'] = lambda name, axis: calls.append((name, axis))
        root = self.configure(['time', 'a', 'c'])
        self.assertEqual(self.state['manual_selection'],
                         {'left': ['a'], 'right': ['a']})
        self.assertEqual(calls, [('a', self.axes_left), ('a', self.axes_right)])
        self.assertTrue(root.children[1].y_button_left.active)
        self.assertTrue(root.children[1].y_button_right.active)
        self.assertFalse(root.children[2].y_button_right.active)

    def test_rename_and_delete_follow_selection_not_checkbox_state(self):
        root = self.configure(['time', 'a', 'b'])
        self.state['set_manual_selection']('a', 'left', True)
        self.state['set_manual_selection']('a', 'right', True)
        item = root.children[1]
        # Deliberately leave the mocked widgets unchecked.
        added = []
        removed = []
        self.state['add_plot'] = lambda name, axis: added.append((name, axis))
        self.state['remove_plot'] = lambda name, axis: removed.append((name, axis))
        label = type('Label', (), {'parent': item, 'text': 'renamed[bar]'})()
        self.state['on_item_label_notify_editing'](label, False)
        self.assertEqual(self.state['manual_selection'],
                         {'left': ['renamed'], 'right': ['renamed']})
        self.assertEqual(added, [('renamed', self.axes_left),
                                 ('renamed', self.axes_right)])
        self.assertEqual(removed, [('a', self.axes_left), ('a', self.axes_right)])
        button = type('DeleteButton', (), {'parent': item})()
        self.state['on_delete_button_click'](button)
        self.assertEqual(self.state['manual_selection'],
                         {'left': [], 'right': []})
        self.assertEqual(removed[-2:], [('renamed', self.axes_left),
                                       ('renamed', self.axes_right)])

    def test_automatic_reload_prunes_missing_names_and_regroups(self):
        from unittest.mock import Mock
        self.configure(['time', 'a', 'b'])
        self.state['automatic_layout'] = True
        self.state['automatic_selection'] = ['a', 'b']
        self.state['manual_selection']['right'] = ['a', 'b']
        self.state['styles']['a'] = 'dashdot'
        self.state['regroup_automatic_layout'] = Mock()
        self.configure(['time', 'a', 'c'])
        self.assertEqual(self.state['automatic_selection'], ['a'])
        self.assertEqual(self.state['manual_selection']['right'], ['a'])
        self.assertEqual(self.state['styles']['a'], 'dashdot')
        self.state['regroup_automatic_layout'].assert_called_once_with(preserve_x=False)

    def test_automatic_initial_selection_uses_command_line_names(self):
        from unittest.mock import Mock
        self.state['automatic_layout'] = True
        self.state['pre_plots'] = ['b', 'missing', 'a']
        self.state['regroup_automatic_layout'] = Mock()
        self.configure(['time', 'a', 'b', 'c'])
        self.assertEqual(self.state['automatic_selection'], ['a', 'b'])
        self.assertEqual(self.state['pre_plots'], [])
        self.state['regroup_automatic_layout'].assert_called_once_with(preserve_x=False)

    def test_automatic_rename_unit_edit_and_delete_update_selection(self):
        from unittest.mock import Mock
        root = self.configure(['time', 'a', 'b'])
        item = root.children[1]
        self.state['automatic_layout'] = True
        self.state['automatic_selection'] = ['a', 'b']
        self.state['manual_selection']['right'] = ['a']
        self.state['plot_groups'] = [['a', 'b']]
        self.state['layout_selector_rows']['a'] = item
        regroup = Mock()
        self.state['regroup_automatic_layout'] = regroup
        label = type('Label', (), {'parent': item, 'text': 'renamed[bar]'})()
        self.state['on_item_label_notify_editing'](label, False)
        self.assertEqual(self.state['automatic_selection'], ['renamed', 'b'])
        self.assertEqual(self.state['manual_selection']['right'], ['renamed'])
        self.assertEqual(self.state['plot_groups'], [['renamed', 'b']])
        self.assertIs(self.state['layout_selector_rows']['renamed'], item)
        self.assertEqual(self.state['column_registry'].get('renamed').unit, 'bar')
        regroup.assert_called_once_with()
        label.text = 'renamed[Pa]'
        self.state['on_item_label_notify_editing'](label, False)
        self.assertEqual(self.state['column_registry'].get('renamed').unit, 'Pa')
        self.assertEqual(regroup.call_count, 2)
        button = type('DeleteButton', (), {'parent': item})()
        self.state['on_delete_button_click'](button)
        self.assertEqual(self.state['automatic_selection'], ['b'])
        self.assertEqual(self.state['manual_selection']['right'], [])
        self.assertNotIn('renamed', self.state['layout_selector_rows'])
        self.assertEqual(regroup.call_count, 3)

    def test_automatic_expression_is_selected_without_manual_assignment(self):
        from unittest.mock import Mock
        root = self.configure(['time', 'a'])
        self.state['automatic_layout'] = True
        self.state['automatic_selection'] = ['a']
        self.state['regroup_automatic_layout'] = Mock()
        entry = type('EntryObject', (), {})()
        entry.selection_scroll = type('Scroll', (), {})()
        entry.selection_scroll.child = type('ViewportObject', (), {'child': root})()
        entry.text = 'a + 1'
        self.state['on_entry_activate'](entry)
        name = self.state['data_frame'].columns[-1]
        self.assertEqual(self.state['automatic_selection'], ['a', name])
        self.assertEqual(self.state['manual_selection'], {'left': [], 'right': []})
        self.state['regroup_automatic_layout'].assert_called_once_with()

    def test_explicit_column_colors_override_namespace_defaults(self):
        root = self.configure(['time', 'plant.flow', 'plant.pressure',
                               'plant.temperature', 'ref_plant.flow'])
        registry = ColumnRegistry.from_columns(
            ['time', 'plant.flow', 'plant.pressure',
             'plant.temperature', 'ref_plant.flow'],
            ['s', '', '', '', ''],
            ['#123456', 'blue', '', 'not-a-color', 'red'])
        self.state['column_registry'] = registry
        scroll = type('Scroll', (), {})()
        self.state['reconfigure_plots_and_buttons'](scroll)
        colors = self.state['colors']
        self.assertEqual(colors['time'], '#123456')
        self.assertEqual(colors['plant.flow'], 'blue')
        self.assertEqual(colors['plant.pressure'], colors['plant.temperature'])
        self.assertNotEqual(colors['plant.pressure'], 'not-a-color')
        # Even reference lines must honor an explicitly specified color.
        self.assertEqual(colors['ref_plant.flow'], 'red')
        self.assertEqual(self.state['styles']['ref_plant.flow'], 'dotted')

    def test_plain_tsv_headers_are_flat(self):
        from csv_plotter_units import split_tsv_header

        headers = ('time[s] Vwt[m^3] p[bar] ar Vsd[m^3] Q[W] '
                   'qf[kg/s] qs[kg/s] tf[K] pressure[bar] level[m] '
                   'level_percent[%] q_blower[kg/s] qw[kg/s]').split()
        names = [split_tsv_header(header)[0] for header in headers]
        root = self.configure(names)
        self.assertEqual([child.name for child in root.children], names)
        self.assertFalse(any(isinstance(child, Expander)
                             for child in root.children))

    def test_mixed_names_only_group_dotted_columns(self):
        root = self.configure(['plant.pressure', 'time', 'plant.flow',
                               'pressure', 'controller.input.value'])
        self.assertEqual([child.label if isinstance(child, Expander)
                          else child.name for child in root.children],
                         ['plant', 'time', 'pressure', 'controller'])
        self.assertEqual([item.name for item in root.children[0].children[0].children],
                         ['plant.pressure', 'plant.flow'])
        self.assertEqual([item.name for item in root.children[3].children[0].children],
                         ['controller.input.value'])

    def test_search_is_case_insensitive_and_empty_search_restores_all(self):
        root = self.configure(['time', 'plant.flow', 'plant.pressure',
                               'controller.input'])
        scroll = type('Scroll', (), {'buttons_box': root})()

        self.state['filter_selector_items'](scroll, 'FLOW')
        self.assertFalse(root.children[0].visible)
        self.assertTrue(root.children[1].visible)
        self.assertEqual(
            [item.visible for item in root.children[1].children[0].children],
            [True, False])
        self.assertFalse(root.children[2].visible)

        self.state['filter_selector_items'](scroll, '')
        self.assertTrue(all(child.visible for child in root.children))
        self.assertTrue(all(item.visible
                            for child in root.children
                            if isinstance(child, Expander)
                            for item in child.children[0].children))

    def test_automatic_search_does_not_change_selection_or_assignments(self):
        root = self.configure(['time', 'plant.flow', 'plant.pressure',
                               'controller.input'])
        self.state['automatic_layout'] = True
        self.state['automatic_selection'] = ['plant.flow', 'plant.pressure',
                                             'controller.input']
        self.state['plot_groups'] = [['plant.flow'], ['plant.pressure'],
                                     ['controller.input']]
        scroll = type('Scroll', (), {'buttons_box': root})()
        for query in ('FLOW', 'controller', 'no matches', ''):
            self.state['filter_selector_items'](scroll, query)
            self.assertEqual(self.state['automatic_selection'],
                             ['plant.flow', 'plant.pressure', 'controller.input'])
            self.assertEqual(self.state['plot_groups'],
                             [['plant.flow'], ['plant.pressure'], ['controller.input']])

    def test_search_change_uses_100_millisecond_holdout(self):
        calls = []
        removed = []
        self.state['GLib'] = type('GLib', (), {
            'source_remove': staticmethod(removed.append),
            'timeout_add': staticmethod(
                lambda milliseconds, callback, argument:
                calls.append((milliseconds, callback, argument)) or 12),
        })
        entry = type('SearchEntry', (), {'search_timeout_id': 7})()

        self.state['on_selector_search_changed'](entry)

        self.assertEqual(removed, [7])
        self.assertEqual(calls[0][0], 100)
        self.assertEqual(entry.search_timeout_id, 12)

    def test_expressions_reuse_groups_and_plain_expressions_remain_flat(self):
        root = self.configure(['time', 'plant.flow'])
        entry = type('EntryObject', (), {})()
        entry.text = 'time * 2'
        entry.selection_scroll = type('Scroll', (), {})()
        entry.selection_scroll.child = type('ViewportObject', (), {'child': root})()
        self.state['on_entry_activate'](entry)
        self.assertEqual(root.children[-1].name, 'time * 2')
        self.assertEqual(self.state['manual_selection'],
                         {'left': [], 'right': ['time * 2']})
        self.assertTrue(root.children[-1].y_button_right.active)
        self.assertEqual(entry.text, '')

        self.state['add_buttons']('plant.new',
            self.state['selector_parent_box'](root, 'plant.new'))
        self.assertEqual([child.name for child in root.children[1].children[0].children],
                         ['plant.flow', 'plant.new'])
        self.assertEqual(len([child for child in root.children
                              if isinstance(child, Expander)]), 1)

    def test_expression_evaluates_unit_disambiguated_names(self):
        names = ['time', 'pressure_bar', 'pressure_pa']
        root = self.configure(names)
        self.state['column_registry'] = ColumnRegistry.from_columns(
            ['time', 'pressure', 'pressure'], ['s', 'bar', 'Pa'])
        entry = type('EntryObject', (), {})()
        entry.text = 'pressure_bar + pressure_pa'
        entry.selection_scroll = type('Scroll', (), {})()
        entry.selection_scroll.child = type('ViewportObject', (),
                                              {'child': root})()
        self.state['on_entry_activate'](entry)
        self.assertEqual(list(self.state['data_frame'][
            'pressure_bar + pressure_pa']), [2.0, 4.0])

        entry.text = '`pressure [bar]` * 2 + `pressure [Pa]`'
        self.state['on_entry_activate'](entry)
        self.assertEqual(list(self.state['data_frame'][
            '`pressure [bar]` * 2 + `pressure [Pa]`']), [3.0, 6.0])

    def test_expression_uses_normalized_scalar_metadata(self):
        from csv_plotter_metadata import metadata_views, normalize_metadata_rows

        root = self.configure(['time', 'plant.flow'])
        rows = normalize_metadata_rows([
            {"kind": "parameter", "name": "plant.k", "value": 3.},
            {"kind": "fit_parameter", "name": "plant.k", "value": 4.},
        ])
        named, *_ = metadata_views(rows, self.state['data_frame'].columns)
        self.state['named_values'] = named
        self.state['named_value_by_display_name'] = {
            row['display_name']: row for row in named}
        entry = type('EntryObject', (), {})()
        entry.selection_scroll = type('Scroll', (), {})()
        entry.selection_scroll.child = type('ViewportObject', (), {'child': root})()
        expression = '`plant.flow` * `parameters.plant.k` + `fit_parameters.plant.k`'
        entry.text = expression
        self.state['on_entry_activate'](entry)
        self.assertEqual(list(self.state['data_frame'][expression]), [7., 10.])
        self.assertEqual(len(self.state['data_frame'].columns), 3)

    def configure_scalar_rows(self, rows):
        from csv_plotter_metadata import metadata_views, normalize_metadata_rows

        named, *_ = metadata_views(normalize_metadata_rows(rows), self.state['data_frame'].columns)
        self.state['named_values'] = named
        self.state['named_value_by_display_name'] = {
            row['display_name']: row for row in named}

    def test_initial_state_expression_names(self):
        root = self.configure(['time', 'plant.flow'])
        self.configure_scalar_rows([
            {"kind": "initial_state", "name": "plant.x", "value": 3.},
            {"kind": "fit_initial_state", "name": "plant.x", "value": 4.},
        ])
        entry = type('EntryObject', (), {})()
        entry.selection_scroll = type('Scroll', (), {})()
        entry.selection_scroll.child = type('ViewportObject', (), {'child': root})()
        expression = '`plant.flow` * `initial_states.plant.x` + fit_initial_state_plant_x'
        entry.text = expression
        self.state['on_entry_activate'](entry)
        self.assertEqual(list(self.state['data_frame'][expression]), [7., 10.])
        self.assertEqual(len(self.state['data_frame'].columns), 3)

    def test_scalar_names_cannot_be_claimed_by_rename(self):
        root = self.configure(['time', 'parameters.a', 'flow'])
        self.configure_scalar_rows([
            {"kind": "parameter", "name": "a", "value": 2.},
        ])
        item = root.children[-1]
        self.assertEqual(item.name, 'flow')
        for reserved in ('parameters.a', 'parameters.a_2'):
            label = type('Label', (), {'parent': item, 'text': reserved})()
            self.state['on_item_label_notify_editing'](label, False)
            self.assertEqual(label.text, 'flow')
            self.assertIn('reserved for scalar metadata', label.tooltip)
            self.assertEqual(item.name, 'flow')
            self.assertEqual(list(self.state['data_frame'].columns), ['time', 'parameters.a', 'flow'])
            self.assertEqual(self.state['column_registry'].names(), ['time', 'parameters.a', 'flow'])
        self.assertEqual(self.state['named_value_by_display_name']['parameters.a_2']['value'], 2.)

    def test_exact_scalar_expression_name_wins_over_column_source_alias(self):
        root = self.configure(['time', 'parameters.a_m', 'parameters.a_s'])
        self.state['column_registry'] = ColumnRegistry.from_columns(
            ['time', 'parameters.a', 'parameters.a'], ['s', 'm', 's'])
        self.configure_scalar_rows([
            {"kind": "parameter", "name": "a", "value": 8.},
        ])
        entry = type('EntryObject', (), {})()
        entry.selection_scroll = type('Scroll', (), {})()
        entry.selection_scroll.child = type('ViewportObject', (), {'child': root})()
        expression = '`parameters.a` + `parameters.a [m]`'
        entry.text = expression
        self.state['on_entry_activate'](entry)
        self.assertEqual(list(self.state['data_frame'][expression]), [9., 10.])

    def test_rename_moves_items_and_removes_empty_groups(self):
        root = self.configure(['time', 'plant.flow'])
        plant_item = root.children[1].children[0].children[0]
        label = type('Label', (), {'parent': plant_item,
                                   'text': 'flow'})()
        self.state['on_item_label_notify_editing'](label, False)
        self.assertEqual([child.name for child in root.children],
                         ['time', 'flow'])
        self.assertNotIn('plant.flow', self.state['data_frame'].columns)
        self.assertIn('flow', self.state['data_frame'].columns)

        label.text = 'plant.flow'
        self.state['on_item_label_notify_editing'](label, False)
        self.assertEqual([child.label if isinstance(child, Expander)
                          else child.name for child in root.children],
                         ['time', 'plant'])

    def test_editing_display_name_with_unit_updates_metadata(self):
        root = self.configure(['time', 'pressure_bar', 'pressure_pa'])
        self.state['column_registry'] = ColumnRegistry.from_columns(
            ['time', 'pressure', 'pressure'], ['s', 'bar', 'Pa'])
        item = root.children[1]
        label = type('Label', (), {'parent': item, 'text': 'Q[kg/s]'})()
        self.state['on_item_label_notify_editing'](label, False)
        self.assertEqual(item.name, 'Q')
        self.assertEqual(label.text, 'Q')
        self.assertEqual(self.state['column_registry'].get('Q').unit, 'kg/s')
        self.assertIn('Q', self.state['data_frame'].columns)
        self.assertIn('pressure_pa', self.state['data_frame'].columns)
        self.assertNotIn('pressure_bar', self.state['data_frame'].columns)

    def test_delete_last_dotted_column_removes_empty_expander(self):
        root = self.configure(['time', 'plant.flow'])
        item = root.children[1].children[0].children[0]
        button = type('DeleteButton', (), {'parent': item})()
        self.state['on_delete_button_click'](button)
        self.assertEqual([child.name for child in root.children], ['time'])
        self.assertEqual(list(self.state['data_frame'].columns), ['time'])


if __name__ == '__main__':
    unittest.main()
