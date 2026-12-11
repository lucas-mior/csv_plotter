# Cystemas result TSV format and HDF5 documentation metadata

This specification defines ordinary and Cystemas extended TSV result files
for Cystemas, csv_plotter and the LaTeX setup, including their HDF5 metadata
interchange contract. It applies to result exports, not arbitrary CSV files.
The authoritative copy is `cystemas/tsv-format.md`; csv_plotter must carry a
byte-identical copy and the same shared fixtures under `tests/fixtures/tsv/`.

## File types, variants and detection

There are exactly two TSV file types: ordinary and Cystemas extended.
Metadata-only and combined files are variants of the extended type.

| Type / variant | First physical line | Following sections |
| --- | --- | --- |
| Ordinary | Existing table header | Existing rows |
| Extended, metadata only | `# cystemas-tsv` | Metadata marker, header, rows |
| Extended, combined | `# cystemas-tsv` | Metadata marker, header, rows, time-series marker, header, rows |

The separate decisions TSV is also an ordinary unmarked table, not an
extended metadata file or necessarily a time series. Do not change its
format or infer a new format from its column names.

For a TSV input, all consumers shall use the following classification:

1. Read the first physical line. Remove one UTF-8 BOM (bytes EF BB BF) at the
   beginning of the file, if present, and its LF or CRLF line ending. Do not
   trim other whitespace or search subsequent lines for the signature.
2. If the resulting line does not start with the exact ASCII prefix
   `# cystemas-tsv`, dispatch to the ordinary reader. Preserve its original
   behavior (including BOM handling). Empty files are ordinary candidates,
   not valid extended files.
3. If the prefix is present but the entire line is not exactly
   `# cystemas-tsv`, reject it as an invalid extended signature. The entire
   prefix is reserved. This includes numbered signatures, any other suffix,
   and trailing spaces or tabs. Never fall back to ordinary parsing. The C
   implementation returns `-EBADMSG`.
4. Require the next line to be exactly `# metadata`, followed by the metadata
   header defined below. Parse metadata rows until EOF or the exact line
   `# timeseries`. EOF means metadata-only; the marker means combined and
   must be followed by a time-series header. Zero metadata rows are allowed.
5. There are no additional sections. A second section marker or signature in
   an extended file is an error. Missing headers, malformed metadata rows
   and invalid encodings are errors, not reasons to retry the ordinary reader.

The classification is based only on the signature and section structure, not
on the number of columns, presence of a time column, numeric values, or empty
lines. Marker comparison is case-sensitive and byte-exact after line-ending
removal. A leading blank line or space before the signature is not recognized.
Report errors with the original physical line number where applicable.

Writers use UTF-8 without BOM, LF endings, and one final newline. Extended
readers accept LF, CRLF (including mixed endings), and an unterminated last
nonempty line. Bare CR, NUL, invalid UTF-8, blank physical lines in metadata,
comments, and extra sections are not allowed in extended files. A final line
ending is not an extra blank line. Ordinary files retain their existing rules.
A reader may record byte offsets to stream or seek to either section; it need
not load the time-series data when only metadata is requested. Section and
metadata validation must not depend on whether HDF5 support is available.
The C metadata loader reads the entire file buffer, validates extended
encoding, section boundaries and individual metadata rows, and does not
parse numeric trajectory samples. Checkpoint loading and complete HDF5
conversion additionally validate checkpoint-specific cross-row constraints.

All extended writers emit the exact signature and the full metadata schema,
including when no documentation is available. Format-preserving saves retain
the extended variant. Ordinary time-series and separate decisions exports
remain unmarked and cannot carry extended metadata.

## Metadata table

The exact header, with literal tabs between the fourteen field names, is:

```text
kind	name	value	unit	default_value	initial_value	original_initial_value	lower_bound	upper_bound	optimized	description	tex	tex_hidden	unit_tex
```

Each row has exactly fourteen cells (thirteen tab separators), including
trailing empty cells. No CSV quoting, inline comments, or multiline physical
records. Double quotes are ordinary characters. Escape textual cells using the following
single-pass mapping before joining with tabs:

| Character | On disk |
| --- | --- |
| Backslash | `\\` |
| Tab | `\t` |
| LF | `\n` |
| CR | `\r` |

On reading, split on literal tabs first, then decode text cells left to right.
Any other escape or trailing backslash is invalid. Literal NUL and other ASCII
control characters (DEL included) are invalid in metadata; tab, LF and CR are
only allowed in decoded text via the escapes above. Do not trim names, units,
or text values, perform Unicode normalization, apply CSV quoting, or interpret
strings such as `NA`, `null` or `nan` as missing text. Empty textual values are
allowed for run metadata; absence of the row means the key was not supplied.

`kind` is a nonempty ASCII identifier matching `[a-z][a-z0-9_]*`. `name` is
nonempty decoded text. The pair `(kind, name)` is unique, compared exactly
(case-sensitive UTF-8); the same name in different kinds is allowed. `unit`
is the declared physical unit, or empty if unknown or unspecified. The other
fields have these meanings:

| Field | Meaning |
| --- | --- |
| `value` | Main scalar, text or empty, depending on kind |
| `default_value` | Declared parameter default |
| `initial_value` | Effective decision initial value, or original all-state initial condition (see below) |
| `original_initial_value` | Prepared scalar decision before recovery, warm starts or refinement |
| `lower_bound`, `upper_bound` | Effective bounds for the run, in the native `unit` of the quantity |
| `optimized` | `1` if active in at least one launched optimizer, otherwise `0` |

Numeric cells are locale-independent IEEE binary64 decimals. Accepted finite
syntax is `[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?`;
only ASCII digits, no surrounding spaces, hexadecimal or thousands separators.
The exact special tokens are `nan`, `inf`, `-inf`. Overflow of a finite token
is an error, not an implicit infinity; rounding to binary64 (including
subnormals and underflow to signed zero) is allowed. Writers use round-trip
precision (shortest round-tripping decimal or equivalent), preserve signed
zero and emit the canonical special tokens. NaN payloads are not preserved.
An empty optional numeric cell is missing, distinct from zero, NaN and
infinity. `optimized` is empty (unknown), `0` or `1`, never a float or boolean
word. Numeric values are not text-escaped. The parser checks representation,
not optimization feasibility (e.g. a nonconverged result may be exported).

The text escaping rules apply to `description`, `tex`, `unit_tex` and the
textual `value` of a `column` row as well as the other textual cells. For
example, the decoded expression `q_{\mathrm{f}}` is stored as
`q_{\\mathrm{f}}`, and the decoded unit `J/(kg\,K)` as `J/(kg\\,K)`.
`tex_hidden` is an empty cell, `0` or `1` only; `-1`, `true`, `false` and
floating-point spellings are invalid. Unknown columns are not allowed.

### Documentation fields

Model documentation consists of the existing `description`, `tex` and
`tex_hidden` declaration metadata and the derived `unit_tex` field.
`description` is plain UTF-8 text; `tex` is a math-mode LaTeX expression
without surrounding math delimiters.
Store the decoded declaration string, not its C literal spelling or a
formatted glossary command. Do not escape LaTeX itself except as required
by the storage format. No LaTeX syntax validation or execution is required
for reading and writing result files.

| Field | Normalized value | Meaning |
| --- | --- | --- |
| `description` | Nonempty text or absent | Existing model description |
| `tex` | Nonempty text or absent | Mathematical representation |
| `tex_hidden` | Absent, `0`, or `1` | No symbol LaTeX metadata, visible symbol, or hidden symbol |
| `unit_tex` | Nonempty text or absent | LaTeX representation of the stored physical unit |

Empty description and tex strings normalize to absence; there is no
separate empty-but-present state. A description can exist independently of
LaTeX metadata. A nonempty `tex` requires a known visibility flag (`0` or
`1`); absent `tex` requires an absent flag. When exporting a declaration
with `tex` and no explicit `.tex_hidden`, the default is `0`. A declaration
without `tex` exports no visibility flag, regardless of its runtime boolean
value. An invalid combination in a result file is an error. A description
is not required to read a symbol from a file; a glossary generator may
impose its own nonempty-description requirement.

`tex_hidden` concerns only inclusion in a printed glossary. It must not hide
numerical columns, parameters, constants or selectors. Do not generate
`NAMEmin` or `NAMEmax` rows, translate descriptions or infer LaTeX from
names. Units retain their existing native or exported meaning. Optimization
bounds in a result need not equal declaration bounds. This format does not
promise reconstruction of a complete source-level glossary.

#### LaTeX unit representation

`unit_tex` is a decoded math-mode LaTeX expression, without surrounding
math delimiters or an outer `\mathrm{...}` wrapper. Consumers may apply
`\mathrm{...}` when rendering. The ordinary `unit` remains authoritative
for numerical interpretation and conversion; `unit_tex` is presentation
metadata only and must not be used for unit matching or dimensional analysis.

For new exports of the applicable categories below, derive `unit_tex`
using `cy_unit_to_tex()` from the actual serialized unit, independently of the presence of `description`, `tex` or
`tex_hidden`. Do not introduce a separate declaration option or duplicate
unit LaTeX storage in system definitions. In particular, use the native
unit for scalar metadata and the exported unit for time-series columns.
Preserve prefixes, products, quotients, parentheses and powers rather than
reconstructing the unit from its dimensional exponents.

| `unit` | Decoded `unit_tex` |
| --- | --- |
| `kg/s` | `kg/s` |
| `m^3` | `m^{3}` |
| `kg/m³` | `kg/m^{3}` |
| `J/(kg*K)` | `J/(kg\,K)` |
| `degC` | `{}^\circ C` |
| `uA` | `\mu A` |
| `kΩ` | `k\Omega` |
| `%` | `\%` |
| `s/s` | `s/s` |
| `1` | `1` |
| Empty or unspecified | Absent |

An empty `unit_tex` normalizes to absence. An empty `unit` requires absent
`unit_tex`; a nonempty `unit` may have absent `unit_tex`, for example in a
HDF5 file or an imported table with an unsupported unit spelling. Do not
reject otherwise valid numerical data because an imported unit cannot be
formatted; retain the original unit and omit `unit_tex`. Other failures
(such as allocation or I/O errors) must not be silently swallowed.

Readers do not need a unit parser or LaTeX validator for this field and
must not regenerate it or compare it against the local formatter. Preserve
nonempty decoded strings exactly, including on complete format conversions.
Preserve absence on format-preserving saves and complete interchange; a new
model export or an explicit metadata enrichment operation may generate it.
When an operation changes a unit, regenerate its `unit_tex` from the new
unit, or clear the field if no representation is available. Never retain
stale LaTeX for a changed unit. These rules also apply when copying,
selecting, reordering or merging documented columns and scalar quantities.

### Categories and field applicability

`value` is required and numeric for known numeric categories. Run values and
column names are text on disk, including numeric-looking values. Symbols and signal metadata (`state`, `input`, `output`)
have no value. Only the listed auxiliary fields and applicable documentation
fields (see below) may be nonempty for a known category. Optional fields may be absent
when an older HDF5 file or result lacks them. Writers populate every applicable
field for which the source has information, including fixed/inactive choices.

| Kind | Meaning of `value` | Applicable auxiliary fields |
| --- | --- | --- |
| `simulation` | Run metadata text | none |
| `fit` | Run metadata text | none |
| `parameter` | Configured parameter value | `unit`, `default_value`, `lower_bound`, `upper_bound` |
| `state`, `input`, `output` | Empty; signal definition and effective bounds | `unit`, `lower_bound`, `upper_bound` |
| `constant` | Model constant | `unit` |
| `initial_state` | Effective initial condition used for simulation/replay | `unit`, `initial_value` (original all-state condition in a fit) |
| `fit_parameter` | Fitted scalar parameter | `unit`, `initial_value`, `original_initial_value`, `lower_bound`, `upper_bound`, `optimized` |
| `fit_initial_state` | Fitted selected initial state | same as `fit_parameter` |
| `fit_target` | Per-target metric (see below) | `unit` |
| `fit_input` | Knot interval (seconds), not a fitted input value | `unit` (exactly `s`) |
| `fit_input_knot` | Exact retained knot value in the model's native input unit (cancelled fits) | `initial_value` (knot time in seconds); `unit` empty |
| `fit_prefix_boundary` | Committed boundary state of a recovered temporal prefix | `unit` |
| `tf_parameter` | Scalar TF identification metadata | `unit` |
| `comparison_metric` | Scalar simulation comparison metric | `unit` |
| `symbol` | Empty | `unit` |
| `column` | Physical column name (text) | `unit` |

### Effective model and fit bounds

Export one `state`, `input` or `output` row per named runtime signal of the
exported system, independently of trajectory recording and column selection.
Use its runtime name, native unit and documentation, with an empty `value`.
Separate kinds permit a state and output to have the same name. These rows
are valid in both extended TSV variants and remain independent of physical
`column` rows. The latter can refer to experimental data, use alternative
units or be removed/reordered without changing the stored model bounds.

For standalone simulation results, serialize configured parameter and signal
bounds. For fitting results, serialize the effective optimization bounds
(including fixed selections) for selected parameters, initial states and
fitted inputs, and configured model bounds for other quantities. Selected
parameter bounds are also recorded on their `fit_parameter` rows and selected
state bounds on their `fit_initial_state` rows. Fitted input bounds are stored
on `input` rows, not `fit_input` rows (whose `unit` is seconds). Use `-inf`
and `inf` for unbounded ends, including the runtime signal sentinel values
`-DBL_MAX` and `DBL_MAX`. Zero is a real bound. Older files without these
fields or signal rows remain valid; absent fields are not inferred.

For `\tsvglossary`, documented parameters and signals also provide hidden
`NAMEmin` and `NAMEmax` symbols. Append `^{\mathrm{min}}` and
`^{\mathrm{max}}` to the mathematical expression (group expressions with
an existing top-level superscript or prime), inherit the original units,
and prefix descriptions with `Limite inferior de: ` and `Limite superior de: `.
This does not require a finite bound or a numerical value. Legacy documented
column rows and initial-state/fit-parameter rows can also supply the base
symbol. Do not generate derivatives for constants or standalone symbols.

`tf_parameter` is defined for interchange and future export support, not a
requirement to add a TF result-saving API. Unknown kinds and unknown run
keys must not break parsing; retain their decoded data
and re-emit it on a format-preserving save. For unknown kinds, `value` is
opaque text and all other non-key fields may be present (numeric auxiliary
fields and `optimized` retain their syntax). Do not infer plotting or model
application semantics for unknown kinds.

### Documentation applicability

The following categories may populate all four documentation fields:

| Kind | Documentation source |
| --- | --- |
| `parameter` | Configured parameter definition |
| `constant` | Constant definition |
| `initial_state` | State definition |
| `state`, `input`, `output` | Runtime signal definition |
| `fit_parameter` | Original selected parameter definition |
| `fit_initial_state` | Original selected state definition |
| `fit_prefix_boundary` | State definition |
| `tf_parameter` | TF parameter definition, if available |
| `column` | Physical time-series column |
| `symbol` | Documentation-only symbol definition |

All other known kinds (`simulation`, `fit`, `fit_target`, `fit_input`,
`fit_input_knot`, `comparison_metric`) require the four documentation fields
to be empty. In particular, the `fit_input` value is a knot interval, not the
input signal itself, and `fit_target` values are metrics, not model signals.
Do not attach the underlying signal's LaTeX expression to these numbers.
Unknown kinds may carry documentation fields, subject to their syntax,
visibility and unit consistency rules, but receive no inferred numerical
or plotting semantics. Retain them on format-preserving saves.

### Time-series column documentation

The `column` kind describes a column of the serialized time-series
section, not a scalar. Its fields are:

| Field | Meaning |
| --- | --- |
| `kind` | `column` |
| `name` | Zero-based physical column index, canonical unsigned decimal |
| `value` | Exact decoded column name (text, nonempty) |
| `unit` | Exact unit from the time-series header, or empty |
| `description`, `tex`, `tex_hidden`, `unit_tex` | Documentation of that column |

All six numeric/flag auxiliary fields from `default_value` through
`optimized` must be empty. The index includes every serialized column,
including time and elapsed columns, and has no leading zeros except `0`.
It refers to the parsed name and unit of the physical header column, not
its color suffix or the entire header cell. A row is invalid if the index
is out of range, duplicated, or its name or unit disagrees with the header.
A `column` row is invalid in a metadata-only file. Validate these references
after reading the header, even when loading only the metadata; no numeric
samples need to be parsed. Duplicate signal names remain legal because
identity is the physical index, not the name.

Rows are sparse: no row means no column documentation. Writers emit a row
for each column with a nonempty description, tex or unit_tex; readers must
also accept an otherwise valid row with all documentation absent. A
redundant empty row is equivalent to absence of the row. Do not invent
descriptions or symbol LaTeX for time, elapsed or other synthetic columns
merely to fill the table. Their unit_tex may be populated independently
from their actual serialized units, like any other column.

When loading a normalized C time series, attach documentation to the
corresponding surviving column before removing clock and elapsed columns.
When selecting, reordering or merging columns, carry the documentation with
the column and regenerate its index and name on export. Unit conversion
updates the column unit and regenerates or clears unit_tex without changing
the symbol or description. Complete format conversion uses the raw table,
including clock columns and their documentation; it must not reconstruct it from a
normalized table that has discarded these columns.

### Documentation-only symbols

The `symbol` kind stores `CY_SYMBOL_DECL` metadata. `name` is the
existing runtime identifier (fully qualified for subsystem instances where
applicable), `unit` is the declared unit or empty, and the documentation
fields follow the common rules above. `value` and every field from
`default_value` through `optimized` must be empty. There is no numerical
value, signal slot or scalar selector. Symbols may occur in both extended
variants, independently of any time series. Preserve distinct qualified
identifiers and do not deduplicate by LaTeX representation.

### Ordering and example

Order has no semantic significance. For deterministic export, group by
`simulation`, `fit`, `fit_target`, `fit_input`, `fit_input_knot`,
`fit_prefix_boundary`, `parameter`, `initial_state`,
`fit_parameter`, `fit_initial_state`, `tf_parameter`, `constant`,
`comparison_metric`, `symbol`, `column` (unknown kinds last in encounter
order). Within a group preserve model/result order, or run-key order below. Order symbols by model order and column rows by
increasing physical index. Readers must accept any order. The pane must use
identical ordering for equivalent inputs (e.g. sort names within a section
by decoded UTF-8 bytes, and use the specified order for known run keys).

The following complete example uses literal tabs, including the empty cells:

```text
# cystemas-tsv
# metadata
kind	name	value	unit	default_value	initial_value	original_initial_value	lower_bound	upper_bound	optimized	description	tex	tex_hidden	unit_tex
parameter	V0sd	0.3	m^3	0.3						Volume de vapor sem condensação	V_{\\mathrm{sd}}^0	0	m^{3}
symbol	Vwd		m^3							Volume de água no tambor	V_{\\mathrm{wd}}	0	m^{3}
column	0	time	s										s
column	1	qf	kg/s							Vazão mássica de água de alimentação	q_{\\mathrm{f}}	0	kg/s
column	2	qfref	kg/s							Referência de vazão mássica	q_{\\mathrm{f}}^{\\mathrm{ref}}	1	kg/s
# timeseries
time [s]	qf [kg/s]	qfref [kg/s]
0	0.5	0.6
1	0.6	0.6
```

### Simulation comparison metrics

Merged simulation TSV exports may contain `comparison_metric` rows with a
finite numeric value and an optional unit. Each name has the form
`<source prefix>:<metric name>`, where the prefix is nonempty and contains no
colon. The name identifies the same metric across sources (for example,
`PID:pressure.RMSE` and `NMPC:pressure.RMSE`). Values are calculated before
resampling; like-named metrics should use the same unit. A merged TSV with
metrics uses the combined layout.

The metric name after the first colon must also be nonempty; it may contain
additional colons. Both the C metadata reader and the simulation merge writer
enforce these requirements. The reader reports malformed comparison rows with
`-EBADMSG` and the physical line number, including during format detection.
There is no HDF5 mapping for `comparison_metric`; complete TSV-to-HDF5
conversion rejects it with `-ENOTSUP`.

### Run keys

Use the existing HDF5 keys, without renaming:

- `simulation`: `simulation_date`, `started_at`, `ended_at`,
  `elapsed_seconds`, `converged`, `pre_initialized`, `integration_method`,
  `input_file` (if present).
- `fit`: `fit_date`, `started_at`, `ended_at`, `elapsed_seconds`,
  `converged`, `commit_on_success`, `params_committed`,
  `integration_method`, `input_file`, `minimization_method`,
  `simulation_count`, `cost_sse`, `cost_rmse`, `measurement_sse`,
  `measurement_rmse`, `normalized_measurement_sse`,
  `normalized_measurement_rmse`, `nresiduals`, `nmeasure_residuals`,
  `nsamples`.

The cost metrics include measurement and regularization residuals; the
measurement metrics exclude regularization. Raw measurement SSE and RMSE
combine native model units, while normalized metrics use the fit residual
scaling. Counts refer to the final result, not the number of solver trials.
The metric keys are independent of run timing metadata.

Each fitted target contributes five `fit_target` rows with names
`<signal-kind>.<signal-name>.<metric>`, where the kind is `state` or `output`,
the signal name is the original fully qualified name, and the metric is
`nsamples`, `sse`, `rmse`, `normalized_sse` or `normalized_rmse`. Split at
the first and last dots to recover kind, name and metric. The raw values
are in native model units (SSE in squared units); normalized metrics use
the configured residual scaling. Writers leave the unit cell empty rather
than inventing a squared unit or implying a common unit. No decision
fields apply. Older files may omit any metric. The ordinary time-series
and decisions-only exports are unchanged.

Writers use `YYYY-MM-DD` and UTC `YYYY-MM-DDTHH:MM:SS.ffffffZ`, following
`cy_wall_time_format()`, canonical decimal seconds and decimal integer count,
existing method aliases and `true`/`false` strings. Preserve existing HDF5 run
strings as text rather than parsing/reformatting them (including empty values
and any older spellings). A fit need not fabricate a separate `simulation`
run section. Omit unavailable metadata rather than synthesizing a date, method
or elapsed time. `unit` remains empty for run keys; the units of
`elapsed_seconds` and timestamp fields are implied by the key.

## Time-series table

After `# timeseries`, write exactly the conventional TSV header and numeric
rows that the corresponding time-series-only export would write. Existing
column names, bracketed units, optional `{color="..."}` suffixes, numeric
precision policy, duplicate-name handling and unquoted-cell conventions
remain unchanged. Metadata-cell escaping does not apply to this section.
A nonempty header is mandatory; a header with zero samples is structurally
valid but `cy_time_series_load()` and `cy_tsv_load_complete()` reject it
with `-ENODATA`. No extra marker or signature may occur in this section.
The detector does not impose a time column on ordinary or extended files.
A metadata-only input to a time-series loader returns `-ENODATA`, not an
empty trajectory. Plain time-series exports have no added signature or marker.

The C time-series loaders require a case-insensitive `time`, `t`, or `tempo`
column and at least one signal column. They prefer a clock with the exact unit
`s` (rejecting multiple such clocks), otherwise the first recognized clock.
They convert its values to seconds, require finite strictly increasing times,
and remove all clock and `elapsed` columns from the returned signal table.
Signal names, units, colors and duplicate names remain distinct table columns;
`cy_time_series_col_index()` returns the first exact name match. The external
csv_plotter contract permits selecting another X column without imposing this
C-specific time normalization.

## Semantics, units and HDF5 mapping

The normalized scalar schema is shared between the two formats. Dataset
prefixes below refer to root datasets. Vectors are aligned by index within
one group; `names`, `units`, `values` are required together when the group
exists (run groups require only names and text values, and the fitted-input
interval group requires names and knot intervals; the signal and symbol
groups require names and units without a values vector). Optional vectors missing
in older HDF5 files produce empty TSV cells;
inconsistent vector lengths are errors. Absent groups produce no rows.

| TSV kind | HDF5 datasets / mapping |
| --- | --- |
| `simulation` | `/simulation_metadata_names`, `/simulation_metadata_values` |
| `fit` | `/fit_metadata_names`, `/fit_metadata_values` |
| `parameter` | `/param_names`, `/param_units`, `/param_values`, `/param_default_values`, `/param_lower_bounds`, `/param_upper_bounds` |
| `state`, `input`, `output` | `/<kind>_names`, `/<kind>_units`, `/<kind>_lower_bounds`, `/<kind>_upper_bounds`; no values vector |
| `constant` | `/constant_names`, `/constant_units`, `/constant_values` |
| `initial_state` | `/initial_state_names`, `/initial_state_units`, `/initial_state_values`, `/initial_state_fitted_values` |
| `fit_parameter` | `/fit_param_names`, `/fit_param_units`, `/fit_param_values`, `/fit_param_initial_values`, `/fit_param_original_initial_values`, `/fit_param_lower_bounds`, `/fit_param_upper_bounds`, `/fit_param_optimized` |
| `fit_initial_state` | `/fit_initial_state_names`, `/fit_initial_state_units`, `/fit_initial_state_values`, `/fit_initial_state_initial_values`, `/fit_initial_state_original_initial_values`, `/fit_initial_state_lower_bounds`, `/fit_initial_state_upper_bounds`, `/fit_initial_state_optimized` |
| `fit_target` | `/fit_target_names`, `/fit_target_units`, `/fit_target_values` |
| `fit_input` | `/fit_input_names`, `/fit_input_knot_intervals` |
| `tf_parameter` | `/tf_param_names`, `/tf_param_units`, `/tf_param_values` |

The canonical cystemas dataset prefixes are `param`, `fit_param` and
`tf_param`; older csv_plotter releases used `parameter`, `fit_parameter`
and `tf_parameter`. Both readers recognize both spellings where applicable,
including associated optional vectors. Use the
cystemas prefixes for new HDF5 output. Resolve aliases per group, not per
field: if both groups are present, require equivalent normalized values
(including optional fields), otherwise report ambiguous metadata. Do not
silently merge inconsistent vectors. Existing HDF5 saves preserve the source
layout rather than rewriting unrelated datasets.

For the all-state group in a fit, HDF5 `/initial_state_values` contains the
original conditions and `/initial_state_fitted_values` the effective
`result->simulation.X0`. Map the former to `initial_value` and the latter to
`value`. For a simulation, map `/initial_state_values` to `value` and leave
`initial_value` empty. Ordinary simulation HDF5 exports include the recorded
initial-state snapshot when available. If reading an older fit with only the
original all-state vector, do not claim that it is the effective replay state:
retain the original for display and report incomplete metadata for any
conversion requiring the effective value. This case cannot be faithfully
serialized as an `initial_state` row without the effective value.
Do not derive all-state conditions from selected decisions or time-series
samples. Selected state rows are distinct from all-state rows, including when
the same name occurs in both.

Keep fully qualified subsystem names as emitted by existing metadata writers.
`parameter` is configured/model metadata, not necessarily the fitted value
(e.g. `commit_on_success` is false); `fit_parameter` is the result snapshot.
Do not overwrite one with the other. All decision fields have the semantics
of `CyFitValueResult`; `initial_value` can change during refinement, and
`original_initial_value` and `optimized` refer to the entire run.

Use the same native declared units and scalar values as HDF5 metadata, not
converted time-series display units. This matters for nonlinear absolute
state units, where the existing separate decisions TSV can apply a different
conversion. All values, defaults and bounds in a row share its unit. Any
conversion for display or application must convert the values and units
consistently in both readers. Do not convert infinite bounds to finite ones.
Simulation export currently reads configured parameters at save time; exact
run snapshots require a later implementation change. Do not silently label
live parameters as a snapshot of a previous run.

The fitted input knot interval is included for metadata-pane parity. Ordinary
fit TSV exports continue to contain intervals only. Cancelled fit checkpoints
add `fit_input_knot` rows with names `<zero-based knot index>:<input name>`;
the index is canonical decimal, and the remaining text is the exact input
name. Row order is immaterial. Every retained input must have contiguous
indices beginning at zero, finite values and strictly increasing finite
knot times. The value uses the model's native input units. HDF5 retains
`/fit_input_knot_counts`, `/fit_input_knot_times` and `/fit_input_knot_values`.
Cancelled checkpoint conversions preserve these knots unless omission is
explicitly requested. Sampled input trajectories must not be used to
reconstruct optimizer knots implicitly.

Cancelled fits additionally emit the run keys `solver_status` (`cancelled`),
`decisions_only` (0/1), `replay_status` (integer), `planned_stages`,
`completed_stages`, `recovered_stage`, `planned_windows`, `completed_windows`,
`temporal_prefix` (0/1), `validated_until` (seconds), `prefix_boundary_valid`
(0/1), and `prefix_boundary_count`. `converged` and `params_committed` are
false. `fit_prefix_boundary` stores the named committed boundary state,
separately from the initial conditions; HDF5 uses the corresponding
`/fit_prefix_boundary_names`, `/fit_prefix_boundary_units` and
`/fit_prefix_boundary_values` datasets. A decisions-only checkpoint has no
time-series section and stores only explicitly selected initial-state
conditions, not inferred dependent states. Unknown combined-prefix cost
metrics are `nan`. Older checkpoints lacking cancellation keys retain their
existing interpretation. Unrecognized HDF5 datasets and attributes are
outside the interchange guarantee.

C complete conversion accepts ordinary HDF5 fitted-input knot datasets only
with explicit omission (`discard_input_knots=true`); without omission it
returns `-ENOTSUP` unless the fit is a cancelled checkpoint. The scalar
intervals are preserved regardless. The inverse conversion rejects unknown
kinds and mixed optional-field presence within a mapped vector group with
`-ENOTSUP`. Missing required original/effective fit state vectors return
`-ENODATA`. These restrictions are not reasons to discard unknown metadata
in a format-preserving TSV save.

## HDF5 documentation metadata

Documentation datasets are optional additions to the HDF5 layout described
above. Readers must accept HDF5 files without documentation datasets.
A reader ignoring them cannot claim documentation-preserving round trips.
All names below are root dataset paths, not nested groups.

### Dataset types, alignment and absence

Documentation text datasets are rank-one HDF5 string vectors containing decoded UTF-8
text, without TSV or C escaping. Writers use fixed-width, NUL-terminated
strings sized in bytes (including the terminator), with UTF-8 character-set
metadata. Readers accept these and variable-length UTF-8 strings. Empty
strings mean absence. The logical text excludes HDF5 padding/terminators;
all other bytes follow the same decoded text rules as TSV, including the
prohibition on NUL and unsupported control characters. Do not strip
meaningful whitespace or apply Unicode normalization.

Visibility datasets are rank-one signed integer vectors; writers use
signed 32-bit integers. Readers accept signed integer types containing
only `-1`, `0` and `1`. `-1` represents an absent flag and maps to an empty
TSV cell. Each vector has exactly the length of the associated names vector
(or the number of physical columns of `/data` for column documentation).
Mixed absent and present entries are supported for these documentation vectors, not
for optional numeric vectors that cannot be represented in complete interchange.

A missing description vector means all descriptions are absent. A missing
units_tex vector means all formatted units are absent. The latter is
independent of the symbol tex/visibility pair; it follows the common
unit consistency rules against the associated units (an absent units
vector, where allowed by the scalar mapping above, means all units are empty). Writers
may omit units_tex if all entries are absent. The tex and visibility
vectors must either both be present or both absent; if absent, all symbol
LaTeX metadata is absent (formatted units may still be present). When both are present, an empty tex
string requires `-1`, and a nonempty string requires `0` or `1`. Writers may
omit the pair if all entries lack LaTeX metadata, and omit the description
vector if all descriptions are absent. These omissions are equivalent to
explicit all-absent vectors. Documentation vectors without their owning base group,
wrong rank or type, inconsistent lengths, invalid text and inconsistent
visibility flags or unit/units_tex combinations are malformed metadata,
not reasons to discard a field.

### Column documentation datasets

| Dataset | Meaning |
| --- | --- |
| `/descriptions` | Column descriptions |
| `/tex` | Column mathematical expressions |
| `/tex_hidden` | Column visibility flags |
| `/units_tex` | Column LaTeX unit expressions |

They are aligned with the existing `/names` vector and the physical columns
of `/data`, including clock columns. The existing `/units` and `/colors`
rules are unchanged. No column documentation datasets are permitted when
there is no time-series table. Conversion to TSV uses the column index,
name and unit from that table and emits sparse `column` rows as above.

### Scalar documentation datasets

The following optional vectors belong to the scalar dataset groups:

| TSV kind | HDF5 documentation datasets |
| --- | --- |
| `parameter` | `/param_descriptions`, `/param_tex`, `/param_tex_hidden`, `/param_units_tex` |
| `state`, `input`, `output` | `/<kind>_descriptions`, `/<kind>_tex`, `/<kind>_tex_hidden`, `/<kind>_units_tex` |
| `constant` | `/constant_descriptions`, `/constant_tex`, `/constant_tex_hidden`, `/constant_units_tex` |
| `initial_state` | `/initial_state_descriptions`, `/initial_state_tex`, `/initial_state_tex_hidden`, `/initial_state_units_tex` |
| `fit_parameter` | `/fit_param_descriptions`, `/fit_param_tex`, `/fit_param_tex_hidden`, `/fit_param_units_tex` |
| `fit_initial_state` | `/fit_initial_state_descriptions`, `/fit_initial_state_tex`, `/fit_initial_state_tex_hidden`, `/fit_initial_state_units_tex` |
| `fit_prefix_boundary` | `/fit_prefix_boundary_descriptions`, `/fit_prefix_boundary_tex`, `/fit_prefix_boundary_tex_hidden`, `/fit_prefix_boundary_units_tex` |
| `tf_parameter` | `/tf_param_descriptions`, `/tf_param_tex`, `/tf_param_tex_hidden`, `/tf_param_units_tex` |

The aliases (`parameter`, `fit_parameter`, `tf_parameter`) apply
also to the documentation suffixes. Alias resolution remains group-wise: normalize
absent vectors and entries, then compare all fields including documentation.
A conflicting canonical/alias pair is malformed; do not fill missing fields
of one alias from the other. The configured and fitted parameter groups,
and the all-state and selected-state groups, remain independent snapshots.
Do not copy numerical values or infer documentation across groups on read.

### Documentation-only symbol datasets

| Dataset | Presence |
| --- | --- |
| `/symbol_names` | Required when the symbol group exists |
| `/symbol_units` | Required, aligned with names (empty unit allowed) |
| `/symbol_descriptions` | Optional |
| `/symbol_tex` | Optional, paired with `/symbol_tex_hidden` |
| `/symbol_tex_hidden` | Optional, paired with `/symbol_tex` |
| `/symbol_units_tex` | Optional, independent of the symbol tex/visibility pair |

Symbol names are nonempty, unique decoded UTF-8 strings, with the same
identity and order as TSV `symbol` rows. Apply the common text and visibility
rules. An absent symbol group means no symbols; an empty valid group is
also allowed. There is no `/symbol_values` dataset. A symbol group can
exist in a metadata-only HDF5 file without trajectory datasets.

## Reader, API and display contract

The existing `cy_save_tsv_path()` and `cy_fit_save_tsv_path()` (and suffix
variants) write time-series-only TSV. The corresponding metadata-only and
complete saving APIs are `cy_save_metadata_tsv_path()`,
`cy_save_complete_tsv_path()`, `cy_fit_save_metadata_tsv_path()` and
`cy_fit_save_complete_tsv_path()`. Separate decisions saving remains unchanged.
`cy_tsv_metadata_load()` reads the metadata independently; `cy_tsv_load_complete()`
requires both sections and a nonempty, valid normalized trajectory. Their
outputs must initially be empty and are released with `cy_tsv_metadata_clear()`
and `cy_time_series_clear()`, respectively. The ordinary time-series reader
validates the combined file's metadata and section boundaries, then reads the
trajectory with column documentation attached, without retaining unrelated
scalar and symbol rows. Metadata loading must never apply parameters or
initial states automatically. Conversion/checkpoint APIs
must explicitly handle data that cannot be preserved, particularly input knots.

The Cystemas browser is a simulation client, not the csv_plotter metadata
viewer. Its TSV downloads are time-series-only; uploaded bytes pass unchanged
through the worker to the C input reader. Its JavaScript preview recognizes
the exact extended signature prefix (including one optional UTF-8 BOM),
checks the exact signature and section structure, and reads the actual
time-series header for combined files. Metadata-only files have no simulation trajectory.
If the metadata and complete header do not fit in the first 64 KiB, the
preview reports its limit instead of guessing. The preview does not validate
all metadata values or samples; the C reader remains authoritative.
See [browser input configuration](web/README.md#simulation-configuration).

The following display and preservation rules apply to csv_plotter.

Both csv_plotter loaders normalize to the same metadata categories, units,
values, optional fields and run-key strings. Use a single metadata pane
renderer, with the same section titles, order, labels and numeric formatting
for equivalent HDF5 and TSV contents, excluding file identity. Preserve the
existing Parameters, Fitted parameters, Constants, Simulation, Fitting,
Optimized inputs and TF identification sections; include Initial states and
Fitted initial states and expose defaults, original decisions and flags.
Show configured parameter bounds and the state, input and output bounds in
the metadata pane. The valueless signal rows are not scalar plot selectors.
Missing optional fields appear blank in both formats. Unknown categories
may be shown as generic metadata but must not become numerical signals by
inference. Input knot sequences are not part of the shared scalar pane.

Preserve the existing scalar selector namespaces `parameters.<name>`,
`fit_parameters.<name>`, `constants.<name>` and `tf_parameters.<name>`.
Use `initial_states.<name>` and `fit_initial_states.<name>` for the state
categories. Plot the main `value`, not bounds/defaults/history, using the
same collision policy and units for both formats. A scalar is stored once
and broadcast over the selected X values only when plotting or evaluating
an expression; do not insert repeated columns into the loaded data table.
Metadata-only files open the metadata pane without inventing a time axis.
On reload clear old metadata, and on format-preserving saves retain the
metadata and the original file variant (including unknown rows). Editing
trajectories does not implicitly change stored scalar metadata.

Extended detection and metadata loading validate the exact header, row syntax
and column references. Malformed extended content returns `-EBADMSG` with
the physical line number for TSV where applicable. Existing no-trajectory
and checkpoint error rules apply.

Complete TSV/HDF5 conversion preserves all representable fields and
categories, including mixed absent/present documentation and the raw
trajectory column order. HDF5-to-complete-TSV conversion emits the extended
format.
The existing unsupported-kind, comparison-metric, numeric-vector and knot
conversion restrictions still apply; report failure rather than discarding
metadata. Unrecognized HDF5 datasets and attributes remain outside the
interchange guarantee. Existing explicitly time-series-only converters and
plain TSV exports remain lossy by contract. A tool preserving a complete
file must retain documentation or report that its destination cannot
represent it; a tool exporting only a numerical table must document that
plain TSV cannot retain documentation metadata. For HDF5 numerical-table
outputs, preserve documentation of retained columns even when scalar metadata is
intentionally omitted.

csv_plotter must expose descriptions and symbols without adding numerical
selectors for documentation-only metadata, and use existing names as selector
identities. Plotting may optionally use `tex` and `unit_tex` for presentation,
but missing or unsupported expressions must not prevent numerical plotting.
Consumers can fall back to the existing name and unit without implementing
Cystemas unit formatting. `tex_hidden` does not affect plot visibility.

The LaTeX backend recognizes the same signature and metadata schema and
validates extended sections without falling back to ordinary parsing on
malformed extended files. Its existing ordinary table, metadata table and
plot interfaces remain unchanged.

## Reference fixtures and acceptance

Both repositories must carry identical shared fixture bytes under
`tests/fixtures/tsv/`. The `manifest.json` lists classifications, expected
errors and comparison pairs. `expected_metadata.json` records decoded rows
with null for unavailable auxiliary numeric fields and string tokens for
nonfinite numbers. The synthetic HDF5 pairs use the root datasets described
above; they are reference inputs, not output from a real simulation or fit.
The paired simulation HDF5 fixture must include initial-state metadata.
An ordinary fixture tests routing only unless otherwise specified; a
malformed extended fixture must fail as extended, never be reinterpreted
as ordinary.

Include at least:

- Ordinary tables, empty and nonempty metadata sections, BOM and CRLF
  handling, malformed escapes, duplicate metadata keys, invalid numbers,
  missing headers, invalid encoding and unexpected section markers.
- Invalid signatures (including numbered signatures and trailing whitespace)
  and metadata headers that do not match the fourteen-field schema.
- Metadata-only and combined files with Portuguese descriptions, literal
  LaTeX backslashes, hidden and visible entries, and missing documentation.
- Formatted units with powers, compound expressions, Unicode aliases and
  reserved characters, including `unit_tex` without symbol LaTeX, empty
  units, unsupported imported units, and missing formatted units. Check
  TSV escaping and HDF5 decoded UTF-8 strings, preservation through
  complete interchange, and regeneration or clearing after unit conversion.
- Duplicate column names with distinct metadata, clocks, elapsed columns,
  and reordered or selected signal columns.
- Documentation-only symbols, fitted scalars, and metadata in canonical
  and equivalent/conflicting alias HDF5 groups.
- Mixed presence of documentation in aligned vectors, omitted vectors,
  wrong lengths/ranks/types, invalid visibility flags, inconsistent tex
  and flag pairs, nonempty units_tex entries for empty units, orphan
  datasets and invalid UTF-8.
- Invalid TSV column indices, header name/unit mismatches, column rows in
  metadata-only files, nonempty numeric symbol fields, invalid flags,
  escape errors (including unit_tex) and unit_tex with empty unit.
- Complete bidirectional conversion, and explicit rejection or documented
  omission of unrepresentable data.

Compare scalar and symbol metadata by `(kind, name)` and columns by physical
index, name, unit, color, samples and documentation (including unit_tex).
Treat empty optional strings and absent vectors as equivalent; compare
nonempty decoded strings exactly. Preserve the existing numerical comparison rules, including NaN
and signed zero. Validate actual simulation and fit exports in addition to
synthetic fixtures. The C I/O suite and the csv_plotter metadata suite
exercise these shared fixtures.

The opt-in cross-project integration test generates actual simulation and
fitting results with the Cystemas fit test executable, compares normalized
HDF5 and TSV content and presentation, saves both extended TSV variants in
Python, and reloads the saved files in C. See the
[Cystemas test instructions](README.md#extended-tsv-regression-tests) and the
csv_plotter README for invocation. Neither runtime should import the other
project's implementation. The LaTeX backend should accept the valid extended
fixtures, reject malformed ones, and produce tables and plots from actual
result exports.

## Support and modifications
We only support traditional tsv files (header line with column names, followed
by numbers) and cystemas tsv files (`# cystemas-tsv`). Never introduce
"versions" of this format . If modifications for the tsv cystemas format are
needed, try to keep it backwards compatible, but, if not possible, we need to
update existing tsv files accordingly.
