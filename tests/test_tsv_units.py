"""Tests for column identity, unit metadata, and CSV/TSV round trips."""

import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

from csv_plotter_units import (
    ColumnRegistry, read_csv, read_tsv, split_tsv_header, unit_suffix,
    write_csv, write_tsv,
)


class TsvUnitTests(unittest.TestCase):
    def test_alias_detection_uses_exact_values_and_matching_missing_samples(self):
        frame = pd.DataFrame({
            "a": [0., 2., np.nan, 4.],
            "b": [-0., 2., np.nan, 4.],
            "near": [0., 2., np.nan, np.nextafter(4., 5.)],
            "missing": [0., np.nan, 2., 4.],
            "integer": [0, 1, 2, 3],
            "float": [0., 1., 2., 3.],
            "large_integer": [2**53 + 1] * 4,
            "large_float": [float(2**53)] * 4,
        })
        registry = ColumnRegistry.from_columns(
            frame.columns, [""] * len(frame.columns))
        registry.find_aliases(frame)
        self.assertEqual(registry.aliases("a"), ("a", "b"))
        self.assertEqual(registry.aliases("near"), ("near",))
        self.assertEqual(registry.aliases("missing"), ("missing",))
        self.assertEqual(registry.aliases("float"), ("integer", "float"))
        self.assertEqual(registry.aliases("large_float"), ("large_float",))
        registry.rename("b", "renamed")
        self.assertEqual(registry.alias_label("a"), "a == renamed")
        registry.remove("a")
        self.assertEqual(registry.alias_label("renamed"), "renamed")

    def test_optional_mathematical_plot_labels(self):
        registry = ColumnRegistry.from_columns(["qf"], ["kg/s"])
        info = registry.get("qf")
        info.tex = r"q_{\mathrm{f}}"
        info.unit_tex = "kg/s"
        info.tex_hidden = 1
        self.assertEqual(registry.plot_label("qf", {}), "qf")
        registry.math_labels = True
        self.assertEqual(registry.plot_label("qf", {}),
                         r"$q_{\mathrm{f}}$ [$\mathrm{kg/s}$]")
        self.assertEqual(registry.plot_label("parameters.gain", {
            "parameters.gain": {"tex": "K", "unit": "m^3", "unit_tex": "m^{3}"}}),
            r"$K$ [$\mathrm{m^{3}}$]")
        info.tex = r"\unsupportedCommand"
        self.assertEqual(registry.plot_label("qf", {}), r"qf [$\mathrm{kg/s}$]")
        info.unit_tex = r"\unsupportedCommand"
        self.assertEqual(registry.plot_label("qf", {}), "qf")
        self.assertEqual(registry.names(), ["qf"])

    def test_split_cystemas_headers(self):
        examples = {
            "time[s]": ("time", "s"),
            "Q [kg/s]": ("Q", "kg/s"),
            "boiler.temperature [ K ] ": ("boiler.temperature", "K"),
            "ref.Q[m^3/s]": ("ref.Q", "m^3/s"),
            "x[old][m]": ("x[old]", "m"),
            "p": ("p", ""),
            "pressure [not closed": ("pressure [not closed", ""),
            "A [ ]": ("A", ""),
        }
        for raw, expected in examples.items():
            with self.subTest(header=raw):
                self.assertEqual(split_tsv_header(raw), expected)

    def test_load_and_save_preserve_units_after_edits(self):
        with tempfile.TemporaryDirectory() as directory:
            original = Path(directory) / "original.tsv"
            saved = Path(directory) / "saved.tsv"
            original.write_text(
                "time[s]\tQ [kg/s]\tboiler.temperature [K]\tpressure\n"
                "0\t1.5\t320\t100\n"
                "1\t2.5\t321\t101\n", encoding="utf-8")

            frame, registry = read_tsv(original)
            self.assertEqual(list(frame.columns),
                             ["time", "Q", "boiler.temperature", "pressure"])
            self.assertEqual(registry.units(), {
                "time": "s", "Q": "kg/s", "boiler.temperature": "K",
                "pressure": "",
            })

            info = registry.rename("Q", "flow")
            frame.rename(columns={"Q": info.internal_name}, inplace=True)
            info = registry.add("calculated")
            frame[info.internal_name] = frame["flow"] * 2
            write_tsv(saved, frame, registry)

            self.assertEqual(saved.read_text(encoding="utf-8").splitlines()[0],
                             "time [s]\tflow [kg/s]\tboiler.temperature [K]"
                             "\tpressure\tcalculated")
            reloaded, new_registry = read_tsv(saved)
            pd.testing.assert_frame_equal(reloaded, frame)
            self.assertEqual(new_registry.units(), registry.units())

    def test_duplicate_names_with_different_units_are_resolved(self):
        with tempfile.TemporaryDirectory() as directory:
            original = Path(directory) / "original.tsv"
            saved = Path(directory) / "saved.tsv"
            original.write_text(
                "time[s]\tpressure[bar]\tpressure[Pa]\tplant.p[m^3]"
                "\tplant.p[kg/s]\n0\t1\t2\t3\t4\n",
                encoding="utf-8")

            frame, registry = read_tsv(original)
            self.assertEqual(list(frame.columns), [
                "time", "pressure_bar", "pressure_pa", "plant.p_m3",
                "plant.p_kg_s",
            ])
            self.assertEqual(registry.get("pressure_bar").display_label,
                             "pressure [bar]")
            self.assertEqual(registry.get("pressure_pa").display_label,
                             "pressure [Pa]")
            write_tsv(saved, frame, registry)
            self.assertEqual(saved.read_text(),
                             "time [s]\tpressure [bar]\tpressure [Pa]"
                             "\tplant.p [m^3]\tplant.p [kg/s]\n"
                             "0\t1\t2\t3\t4\n")
            round_trip, new_registry = read_tsv(saved)
            pd.testing.assert_frame_equal(round_trip, frame)
            self.assertEqual(new_registry.units(), registry.units())

    def test_existing_suffixed_name_is_never_overwritten(self):
        registry = ColumnRegistry.from_columns(
            ["pressure", "pressure", "pressure_bar", "pressure"],
            ["bar", "Pa", "", "Pa"])
        self.assertEqual(registry.names(), [
            "pressure_bar_2", "pressure_pa", "pressure_bar", "pressure_pa_2"
        ])
        self.assertEqual(registry.get("pressure_pa_2").source_name,
                         "pressure")
        with self.assertRaisesRegex(ValueError, "Ambiguous variable"):
            registry.resolve_reference("pressure")
        self.assertEqual(registry.resolve_reference("pressure [bar]"),
                         "pressure_bar_2")
        self.assertEqual(registry.resolve_reference("pressure_pa"),
                         "pressure_pa")

    def test_collision_resolution_independent_of_distinct_unit_order(self):
        first = ColumnRegistry.from_columns(["p", "p"], ["Pa", "bar"])
        second = ColumnRegistry.from_columns(["p", "p"], ["bar", "Pa"])
        self.assertEqual(set(first.names()), set(second.names()))
        self.assertEqual(set(first.names()), {"p_bar", "p_pa"})

    def test_sanitize_units(self):
        self.assertEqual(unit_suffix("kg/s"), "kg_s")
        self.assertEqual(unit_suffix("m^3"), "m3")
        self.assertEqual(unit_suffix("%"), "percent")
        self.assertEqual(unit_suffix("°C"), "degc")
        self.assertEqual(unit_suffix("Pa"), "pa")
        self.assertEqual(unit_suffix(""), "unit")

    def test_interactive_column_add_and_rename_reject_reserved_names(self):
        registry = ColumnRegistry.from_columns(["time", "parameters.a", "flow"], ["s", "m", "m"])
        original_names = registry.names()
        original_units = registry.units()
        for name in ("parameters.a", "parameters.a_2"):
            with self.assertRaisesRegex(ValueError, "reserved for scalar metadata"):
                registry.add(name, reserved_names={name})
            with self.assertRaisesRegex(ValueError, "reserved for scalar metadata"):
                registry.rename("flow", name, reserved_names={name})
            self.assertEqual(registry.names(), original_names)
            self.assertEqual(registry.units(), original_units)
        # The generated internal name may collide even when the source name does not.
        with self.assertRaisesRegex(ValueError, "reserved for scalar metadata"):
            registry.add("parameters.a", "kg", reserved_names={"parameters.a_kg"})
        with self.assertRaisesRegex(ValueError, "reserved for scalar metadata"):
            registry.rename("flow", "parameters.a", "kg", reserved_names={"parameters.a_kg"})
        self.assertEqual(registry.names(), original_names)
        # A unit edit on an existing trajectory name is permitted.
        self.assertEqual(registry.rename("parameters.a", "parameters.a", "kg",
                                        reserved_names={"parameters.a"}).unit, "kg")

    def test_rename_to_existing_name_does_not_overwrite(self):
        registry = ColumnRegistry.from_columns(["p", "q"], ["Pa", "bar"])
        result = registry.rename("q", "p")
        self.assertEqual(result.internal_name, "p_bar")
        self.assertEqual(result.source_name, "p")
        self.assertEqual(registry.get("p").unit, "Pa")
        self.assertEqual(registry.get("p_bar").unit, "bar")
        registry.remove("p_bar")
        self.assertIsNone(registry.get("p_bar"))

    def test_edit_unit_of_duplicated_name_stays_disambiguated(self):
        registry = ColumnRegistry.from_columns(
            ["pressure", "pressure"], ["bar", "Pa"])
        renamed = registry.rename("pressure_bar", "pressure", "kPa")
        self.assertEqual(renamed.internal_name, "pressure_kpa")
        self.assertEqual(renamed.unit, "kPa")
        self.assertEqual(registry.get("pressure_pa").unit, "Pa")

    def test_csv_units_and_duplicate_names_round_trip(self):
        with tempfile.TemporaryDirectory() as directory:
            original = Path(directory) / "data.csv"
            saved = Path(directory) / "saved.csv"
            original.write_text(
                "time [s],pressure [bar],pressure [Pa]\n0,2,200000\n",
                encoding="utf-8")
            frame, registry = read_csv(original)
            self.assertEqual(list(frame.columns),
                             ["time", "pressure_bar", "pressure_pa"])
            write_csv(saved, frame, registry)
            self.assertEqual(saved.read_text(),
                             "time [s],pressure [bar],pressure [Pa]\n"
                             "0,2,200000\n")
            reloaded, second = read_csv(saved)
            pd.testing.assert_frame_equal(reloaded, frame)
            self.assertEqual(second.units(), registry.units())

    def test_header_spacing_is_normalized_for_csv_and_tsv(self):
        for suffix, read, write, delimiter in (
                ("csv", read_csv, write_csv, ","),
                ("tsv", read_tsv, write_tsv, "\t")):
            with self.subTest(format=suffix):
                with tempfile.TemporaryDirectory() as directory:
                    original = Path(directory) / f"original.{suffix}"
                    saved = Path(directory) / f"saved.{suffix}"
                    original.write_text(
                        delimiter.join(("time[s]", "flow   [kg/s]",
                                        "pressure\t[Pa]" if suffix == "csv"
                                        else "pressure  [Pa]", "no_unit"))
                        + "\n" + delimiter.join(("0", "1", "2", "3"))
                        + "\n", encoding="utf-8")

                    frame, registry = read(original)
                    self.assertEqual(list(frame.columns),
                                     ["time", "flow", "pressure", "no_unit"])
                    self.assertEqual(registry.units(), {
                        "time": "s", "flow": "kg/s", "pressure": "Pa",
                        "no_unit": "",
                    })
                    write(saved, frame, registry)
                    self.assertEqual(saved.read_text().splitlines()[0],
                                     delimiter.join(("time [s]", "flow [kg/s]",
                                                     "pressure [Pa]", "no_unit")))

    def test_space_padded_nan_remains_a_numeric_column(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "data.tsv"
            path.write_text(
                "time [s]\texp.Q [MW]\n"
                "0\t               nan\n"
                "1\t1.5\n", encoding="utf-8")

            frame, _ = read_tsv(path)

            self.assertTrue(pd.api.types.is_float_dtype(frame["exp.Q"]))
            self.assertTrue(pd.isna(frame.loc[0, "exp.Q"]))
            self.assertEqual(frame.loc[1, "exp.Q"], 1.5)

    def test_already_bracketed_unit_has_only_one_bracket_pair(self):
        registry = ColumnRegistry.from_columns(["pressure"], ["[bar]"])
        self.assertEqual(registry.headers(["pressure"]), ["pressure [bar]"])

    def test_empty_column_name_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "empty.tsv"
            path.write_text("time[s]\t[K]\n1\t2\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "empty column name"):
                read_tsv(path)


if __name__ == "__main__":
    unittest.main()
