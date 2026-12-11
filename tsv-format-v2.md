# Cystemas result TSV format, version 2, and HDF5 documentation metadata

Status: version 2 result-format contract. Cystemas readers and writers, the
browser preview and csv_plotter support the documentation fields described
here. Shared version-2 fixtures are included in both repositories.

This is a normative extension of [version 1](tsv-format.md). All version-1
rules apply unless explicitly replaced here, including its numerical syntax,
run keys, checkpoint semantics, HDF5 mappings and legacy table behavior.
The version-1 contract and its fixtures remain unchanged. Both repositories
must carry byte-identical copies of both specifications and
the shared version-2 fixtures.

## Documentation fields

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

### LaTeX unit representation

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
legacy file or an imported table with an unsupported unit spelling. Do not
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

## TSV file variants and detection

| Variant | First physical line | Following sections |
| --- | --- | --- |
| Legacy time series / decisions | Existing table header | Existing rows |
| Version-1 metadata only | `# cystemas-tsv:1` | Metadata section |
| Version-1 combined | `# cystemas-tsv:1` | Metadata and time-series sections |
| Version-2 metadata only | `# cystemas-tsv:2` | Metadata section |
| Version-2 combined | `# cystemas-tsv:2` | Metadata and time-series sections |

Replace step 3 of version-1 detection: accept exactly `# cystemas-tsv:1`
and `# cystemas-tsv:2`, selecting the respective metadata header by version.
Every other line beginning with the exact extended prefix remains an
unsupported or malformed version, never a legacy candidate. A version-2
signature with a version-1 header is malformed, not an unsupported version.
Section markers, BOM handling, line endings and encoding rules are unchanged.
The time-series section keeps the existing header and numeric rows verbatim;
no new header suffixes or sections are introduced.

New metadata-only and complete result writers emit version 2, even when
no documentation is available. Format-preserving TSV saves retain the
original version and variant unless an upgrade is explicitly requested.
Legacy time-series-only and separate decisions exports remain unmarked and
cannot carry these new fields. A requested downgrade to version 1 must not
silently discard documentation: reject if any new field or category is
present unless omission was explicitly requested.

## TSV metadata table

Append four fields to the ten version-1 fields. The exact version-2 header
uses literal tabs:

```text
kind	name	value	unit	default_value	initial_value	original_initial_value	lower_bound	upper_bound	optimized	description	tex	tex_hidden	unit_tex
```

Every row has exactly fourteen cells (thirteen tab separators), including
trailing empty cells. Apply the existing single-pass text escaping to
`description`, `tex` and `unit_tex`, and to the textual `value` of a
`column` row. For example, the decoded expression `q_{\mathrm{f}}` is
stored in a TSV cell as `q_{\\mathrm{f}}`, and the decoded unit
`J/(kg\,K)` as `J/(kg\\,K)`. `tex_hidden` is an empty cell, `0` or `1` only;
`-1`, `true`, `false` and floating-point spellings are invalid. Do not trim
or normalize strings. The existing `(kind, name)` uniqueness rule applies.
Unknown columns remain invalid.

### Category applicability

All existing numerical and auxiliary fields retain their version-1
semantics. The following categories may additionally populate all four
new documentation fields:

| Kind | Documentation source |
| --- | --- |
| `parameter` | Configured parameter definition |
| `constant` | Constant definition |
| `initial_state` | State definition |
| `fit_parameter` | Original selected parameter definition |
| `fit_initial_state` | Original selected state definition |
| `fit_prefix_boundary` | State definition |
| `tf_parameter` | TF parameter definition, if available |
| `column` (new) | Physical time-series column |
| `symbol` (new) | Documentation-only symbol definition |

All other known kinds (`simulation`, `fit`, `fit_target`, `fit_input`,
`fit_input_knot`, `comparison_metric`) require the four new fields to be
empty. In particular, the `fit_input` value is a knot interval, not the
input signal itself, and `fit_target` values are metrics, not model signals.
Do not attach the underlying signal's LaTeX expression to these numbers.
Unknown kinds may carry the new fields, subject to their syntax,
visibility and unit consistency rules, but receive no inferred numerical
or plotting semantics. Retain them on format-preserving saves as in version 1.

### Time-series column documentation

The new `column` kind describes a column of the serialized time-series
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

The new `symbol` kind stores `CY_SYMBOL_DECL` metadata. `name` is the
existing runtime identifier (fully qualified for subsystem instances where
applicable), `unit` is the declared unit or empty, and the documentation
fields follow the common rules above. `value` and every field from
`default_value` through `optimized` must be empty. There is no numerical
value, signal slot or scalar selector. Symbols may occur in both extended
variants, independently of any time series. Preserve distinct qualified
identifiers and do not deduplicate by LaTeX representation.

### Ordering and example

Keep the version-1 known-kind order, inserting `symbol` and then `column`
after `comparison_metric` and before unknown kinds. Order symbols by model
order and column rows by increasing physical index. Readers accept any order.
The following complete example uses literal tabs, including the empty cells:

```text
# cystemas-tsv:2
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

## HDF5 extension

This is an additive extension of the existing HDF5 layout. No existing
root dataset changes type or meaning, and no new HDF5 version marker is
required. Readers must accept old files without the new datasets. Older
readers may ignore the new datasets but cannot claim documentation-preserving
round trips. All names below are root dataset paths, not nested groups.

### Dataset types, alignment and absence

New text datasets are rank-one HDF5 string vectors containing decoded UTF-8
text, without TSV or C escaping. Writers use fixed-width, NUL-terminated
strings sized in bytes (including the terminator), with UTF-8 character-set
metadata. Readers accept these and variable-length UTF-8 strings. Empty
strings mean absence. The logical text excludes HDF5 padding/terminators;
all other bytes follow the same decoded text rules as TSV, including the
prohibition on NUL and unsupported control characters. Do not strip
meaningful whitespace or apply Unicode normalization.

New visibility datasets are rank-one signed integer vectors; writers use
signed 32-bit integers. Readers accept signed integer types containing
only `-1`, `0` and `1`. `-1` represents an absent flag and maps to an empty
TSV cell. Each vector has exactly the length of the associated names vector
(or the number of physical columns of `/data` for column documentation).
Mixed absent and present entries are supported for these new vectors, not
for existing optional numeric vectors that version 1 cannot represent.

A missing description vector means all descriptions are absent. A missing
units_tex vector means all formatted units are absent. The latter is
independent of the symbol tex/visibility pair; it follows the common
unit consistency rules against the associated units (an absent units
vector, where allowed by version 1, means all units are empty). Writers
may omit units_tex if all entries are absent. The tex and visibility
vectors must either both be present or both absent; if absent, all symbol
LaTeX metadata is absent (formatted units may still be present). When both are present, an empty tex
string requires `-1`, and a nonempty string requires `0` or `1`. Writers may
omit the pair if all entries lack LaTeX metadata, and omit the description
vector if all descriptions are absent. These omissions are equivalent to
explicit all-absent vectors. New vectors without their owning base group,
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

Add the following optional vectors to the existing scalar dataset groups:

| TSV kind | HDF5 documentation datasets |
| --- | --- |
| `parameter` | `/param_descriptions`, `/param_tex`, `/param_tex_hidden`, `/param_units_tex` |
| `constant` | `/constant_descriptions`, `/constant_tex`, `/constant_tex_hidden`, `/constant_units_tex` |
| `initial_state` | `/initial_state_descriptions`, `/initial_state_tex`, `/initial_state_tex_hidden`, `/initial_state_units_tex` |
| `fit_parameter` | `/fit_param_descriptions`, `/fit_param_tex`, `/fit_param_tex_hidden`, `/fit_param_units_tex` |
| `fit_initial_state` | `/fit_initial_state_descriptions`, `/fit_initial_state_tex`, `/fit_initial_state_tex_hidden`, `/fit_initial_state_units_tex` |
| `fit_prefix_boundary` | `/fit_prefix_boundary_descriptions`, `/fit_prefix_boundary_tex`, `/fit_prefix_boundary_tex_hidden`, `/fit_prefix_boundary_units_tex` |
| `tf_parameter` | `/tf_param_descriptions`, `/tf_param_tex`, `/tf_param_tex_hidden`, `/tf_param_units_tex` |

The version-1 aliases (`parameter`, `fit_parameter`, `tf_parameter`) apply
also to the new suffixes. Alias resolution remains group-wise: normalize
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

## Compatibility and reader behavior

New readers accept legacy tables, version-1 TSV and version-2 TSV; version-1
rows normalize with absent documentation. New HDF5 readers accept the
existing layout and the additive datasets above. A version-1 file's unknown
kinds remain unknown even if a kind name is newly defined in version 2;
an upgrade must not reinterpret such rows without validating them against
the new category contract.

The existing C APIs for metadata-only and complete results retain their
roles. Extended detection and metadata loading validate the version-specific
header, row syntax and the new column references. Ordinary time-series
loading attaches column documentation to the normalized table without
retaining unrelated scalar and symbol rows. Metadata loading never applies
model values automatically. Malformed metadata returns `-EBADMSG` with the
physical line number for TSV where applicable; unsupported versions return
`-ENOTSUP`. Existing no-trajectory and checkpoint error rules are unchanged.

Complete TSV/HDF5 conversion preserves all representable new fields and
categories, including mixed absent/present documentation and the raw
trajectory column order. HDF5-to-complete-TSV conversion emits version 2.
The existing unsupported-kind, comparison-metric, numeric-vector and knot
conversion restrictions still apply; report failure rather than discarding
metadata. Unrecognized HDF5 datasets and attributes remain outside the
interchange guarantee. Existing explicitly time-series-only converters and
plain TSV exports remain lossy by contract. A tool preserving a complete
file must retain documentation or report that its destination cannot
represent it; a tool exporting only a numerical table must document that
plain TSV cannot retain the new fields. For HDF5 numerical-table outputs,
preserve documentation of retained columns even when scalar metadata is
intentionally omitted.

The browser preview accepts both extended signatures and locates the same
section markers. Its existing bounded preview and C-side validation rules
remain unchanged. csv_plotter must preserve both formats' normalized
metadata, expose descriptions and symbols without adding numerical selectors,
and use existing names as selector identities. Plotting may optionally use
`tex` and `unit_tex` for presentation, but missing or unsupported
expressions must not prevent numerical plotting. Consumers can fall back
to the existing name and unit without implementing Cystemas unit formatting. `tex_hidden` does not affect plot visibility.

## Reference fixtures and acceptance

Keep the existing `tests/fixtures/tsv_v1/` bytes and version-1 expectations
for version-1 readers. In particular, its `bad_version.tsv` uses the now
recognized version-2 signature with the old header: the new reader must
reject it as malformed (`-EBADMSG`), not as unsupported (`-ENOTSUP`). Add a
separate unsupported future-version case for the new reader.

Shared fixtures are under `tests/fixtures/tsv_v2/`. Both repositories must
use identical fixture bytes
and compare normalized values, not TSV/HDF5 file bytes. Include at least:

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
  escape errors (including unit_tex), unit_tex with empty unit and wrong
  version-specific headers.
- Legacy and version-1 compatibility, complete bidirectional conversion,
  and explicit rejection or documented omission of unrepresentable data.

Compare scalar and symbol metadata by `(kind, name)` and columns by physical
index, name, unit, color, samples and documentation (including unit_tex).
Treat empty optional strings and absent vectors as equivalent; compare nonempty decoded strings
exactly. Preserve the existing numerical comparison rules, including NaN
and signed zero. Validate actual simulation and fit exports in addition to
synthetic fixtures. The C I/O suite and the csv_plotter metadata suite
exercise these shared fixtures; the opt-in cross-project integration test
exercises actual C simulation and fitting exports.
