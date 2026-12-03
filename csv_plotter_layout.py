"""Unit-aware numerical scale grouping, independent of plotting widgets."""

from dataclasses import dataclass
import math

import numpy as np
import pandas as pd


DEFAULT_MINIMUM_RELATIVE_AMPLITUDE = 0.20
DEFAULT_SAME_UNIT_SLACK = 2.0


def normalize_unit(unit):
    """Compare literal units, ignoring outer whitespace and square brackets."""
    if unit is None or pd.isna(unit):
        return ""
    unit = str(unit).strip()
    if unit.startswith("[") and unit.endswith("]"):
        unit = unit[1:-1].strip()
    return unit


@dataclass(frozen=True)
class SignalRange:
    """Finite real extrema, or two None values if no range is available."""

    minimum: float = None
    maximum: float = None
    unit: str = ""

    def __post_init__(self):
        object.__setattr__(self, "unit", normalize_unit(self.unit))
        if self.minimum is None and self.maximum is None:
            return
        if (self.minimum is None or self.maximum is None
                or not math.isfinite(self.minimum)
                or not math.isfinite(self.maximum)
                or self.minimum > self.maximum):
            raise ValueError("Signal extrema must be finite and ordered")

    @property
    def has_range(self):
        return self.minimum is not None


def _as_vector(values):
    """Keep Series intact so a visible slice precedes numeric conversion."""
    if isinstance(values, pd.Series):
        return values
    return np.asarray(values)


def _real_numeric(values):
    return (pd.api.types.is_numeric_dtype(values.dtype)
            and not pd.api.types.is_complex_dtype(values.dtype))


def _as_float(values):
    if isinstance(values, pd.Series):
        return values.to_numpy(dtype=np.float64, na_value=np.nan)
    return np.asarray(values, dtype=np.float64)


def _visible_slice(x, x_limits):
    """Return a positional slice and an optional finite-X mask.

    Only finite monotonic numeric X uses the visible window. Its ordering is
    checked once, not once per signal. Duplicate endpoints are included.
    For nonmonotonic or nonfinite numeric X, use all finite-X rows instead.
    Nonnumeric X uses all rows.
    """
    if x_limits is not None:
        low, high = sorted(x_limits)
        if not math.isfinite(low) or not math.isfinite(high):
            raise ValueError("X limits must be finite")
    if not _real_numeric(x):
        return slice(None), None
    x = _as_float(x)
    finite = np.isfinite(x)
    if not finite.all():
        return slice(None), finite
    if x_limits is None or not x.size:
        return slice(None), None
    if np.all(x[1:] >= x[:-1]):
        start = np.searchsorted(x, low, side="left")
        stop = np.searchsorted(x, high, side="right")
        return slice(start, stop), None
    if np.all(x[1:] <= x[:-1]):
        ascending = x[::-1]
        start = np.searchsorted(ascending, low, side="left")
        stop = np.searchsorted(ascending, high, side="right")
        return slice(x.size - stop, x.size - start), None
    return slice(None), None


def calculate_signal_ranges(x, signals, units=None, *, x_limits=None):
    """Return name -> SignalRange for selected signals in insertion order.

    Signals are aligned one-dimensional arrays/Series or numeric scalars
    (metadata/reference values). Alignment is positional, not by Series index.
    Nonnumeric/complex Y, empty windows, and wholly nonfinite Y have no range.
    Finite numeric X/Y pairs alone contribute to extrema. No extrapolation,
    interpolation, unit conversion, or fallback to off-screen Y is performed.
    Inputs are not mutated.
    """
    x = _as_vector(x)
    if x.ndim != 1:
        raise ValueError("X must be one-dimensional")
    units = {} if units is None else units
    visible, finite_x = _visible_slice(x, x_limits)
    start, stop, _ = visible.indices(len(x))
    has_rows = start < stop and (finite_x is None or finite_x.any())
    ranges = {}
    for name, values in signals.items():
        unit = units.get(name, "")
        y = _as_vector(values)
        if y.ndim not in (0, 1) or (y.ndim == 1 and len(y) != len(x)):
            raise ValueError(f"Signal {name!r} must be scalar or aligned with X")
        ranges[name] = SignalRange(unit=unit)
        if not has_rows or not _real_numeric(y):
            continue
        if y.ndim == 0:
            value = float(y)
            if math.isfinite(value):
                ranges[name] = SignalRange(value, value, unit)
            continue
        y = y.iloc[visible] if isinstance(y, pd.Series) else y[visible]
        y = _as_float(y)
        finite = np.isfinite(y)
        if finite_x is not None:
            finite &= finite_x[visible]
        if finite.any():
            ranges[name] = SignalRange(float(y[finite].min()),
                                       float(y[finite].max()), unit)
    return ranges


def _validate_settings(minimum_relative_amplitude, same_unit_slack):
    if (not math.isfinite(minimum_relative_amplitude)
            or not 0 < minimum_relative_amplitude <= 1):
        raise ValueError("Minimum relative amplitude must be in (0, 1]")
    if not math.isfinite(same_unit_slack) or same_unit_slack < 1:
        raise ValueError("Same-unit slack must be finite and at least 1")


def _same_unit(ranges):
    units = {signal.unit for signal in ranges}
    return len(units) == 1 and "" not in units


def _compatible(ranges, minimum_relative_amplitude, same_unit_slack):
    threshold = minimum_relative_amplitude
    if _same_unit(ranges):
        threshold /= same_unit_slack
    known = [signal for signal in ranges if signal.has_range]
    if not known:
        return True
    minimum = min(signal.minimum for signal in known)
    maximum = max(signal.maximum for signal in known)
    span = maximum - minimum
    if span == 0:
        return True
    # Avoid overflow when finite extrema straddle the limits of float64.
    scale = max(abs(minimum), abs(maximum)) if not math.isfinite(span) else 1.0
    if scale != 1.0:
        span = maximum / scale - minimum / scale
    for signal in known:
        if signal.minimum == signal.maximum:
            continue
        amplitude = signal.maximum - signal.minimum
        if math.isfinite(amplitude):
            ratio = (amplitude / scale) / span
        else:
            ratio = (signal.maximum / scale - signal.minimum / scale) / span
        if ratio < threshold:
            return False
    return True


def group_is_compatible(ranges, *,
                        minimum_relative_amplitude=DEFAULT_MINIMUM_RELATIVE_AMPLITUDE,
                        same_unit_slack=DEFAULT_SAME_UNIT_SLACK):
    """Whether every varying signal occupies enough of the combined range.

    Constant signals affect the combined range but are exempt themselves.
    Missing ranges do not affect extrema; their units still count when
    deciding whether the entire group qualifies for same-unit slack.
    """
    _validate_settings(minimum_relative_amplitude, same_unit_slack)
    return _compatible(list(ranges), minimum_relative_amplitude, same_unit_slack)


def group_signals(ranges, *, previous_groups=(),
                  minimum_relative_amplitude=DEFAULT_MINIMUM_RELATIVE_AMPLITUDE,
                  same_unit_slack=DEFAULT_SAME_UNIT_SLACK):
    """Return ordered lists of names, one per logical Y axis.

    A deterministic greedy algorithm retains compatible previous assignments,
    then places unassigned signals, preferring identical known units over
    mixed units and earlier groups on ties. Finally, compatible groups are
    merged, favoring identical units. Empty groups are removed. No attempt is
    made to find a globally minimal partition. Duplicate/stale previous names
    are ignored. Each current name occurs exactly once in the output.

    If no selected signal has a range, retain previous groups rather than
    merging them without evidence (new signals can still join a group).
    """
    _validate_settings(minimum_relative_amplitude, same_unit_slack)
    groups = []
    assigned = set()

    def compatible(names):
        return _compatible([ranges[name] for name in names],
                           minimum_relative_amplitude, same_unit_slack)

    def same_unit(names):
        return _same_unit([ranges[name] for name in names])

    # Retain as much of each previous axis as remains compatible. Rejected
    # members get a second chance to join any other axis below.
    for previous in previous_groups:
        group = []
        for name in previous:
            if name not in ranges or name in assigned:
                continue
            if compatible(group + [name]):
                group.append(name)
                assigned.add(name)
        if group:
            groups.append(group)

    for name in ranges:
        if name in assigned:
            continue
        candidates = []
        for index, group in enumerate(groups):
            combined = group + [name]
            if compatible(combined):
                candidates.append((not same_unit(combined), index))
        if candidates:
            _, index = min(candidates)
            groups[index].append(name)
        else:
            groups.append([name])

    if not any(signal.has_range for signal in ranges.values()):
        return groups

    # Consolidate after deselection or a change in the visible statistics.
    # Always retain the earlier axis index and the order within each group.
    while True:
        candidates = []
        for first, group in enumerate(groups):
            for second in range(first + 1, len(groups)):
                combined = group + groups[second]
                if compatible(combined):
                    candidates.append((not same_unit(combined), first, second))
        if not candidates:
            break
        _, first, second = min(candidates)
        groups[first].extend(groups.pop(second))
    return groups
