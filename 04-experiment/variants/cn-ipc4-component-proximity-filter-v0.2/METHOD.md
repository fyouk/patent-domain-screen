# IPC4 component-proximity filter v0.2

## 1. Research role and frozen boundary

This variant is an **IPC hierarchy-based component-proximity sensitivity
filter** over the completed B result
`ipc4-cooccurrence-trajectory-strict-v0.2`. It answers one narrow question:
how much of the B pair population remains after pairs whose two IPC subclasses
belong to the exact same IPC class are removed?

The filter is frozen before inspecting any result counts produced by this
variant. It consumes and annotates the completed B result; it never rewrites,
re-screens, or replaces B. In particular, it does not recalculate observed
origins, annual reuse trajectories, component histories, recent shares, scale
tiers, support modes, or `pair_status`.

The filter is not a measure of technological distance or semantic distance.
It is not a citation gate, a reproduction of the Pezzoni method, a COM
implementation, a natural-domain or emerging-domain identifier, or evidence
that a retained set improves domain adaptation. A retained pair is only less
proximate under the explicit IPC hierarchy rule defined below.

## 2. Exact parent binding

The only permitted parent result identity is:

```text
ipc4-cooccurrence-trajectory-strict-v0.2
```

The parent is resolved below an external runtime root. The filter validates,
before reading scientific rows:

- the parent `run-summary.json`, including its path, byte size, SHA-256,
  schema version, result name, configuration identity, run status, input
  digest, and artifact digest;
- the authoritative internal `result-receipt.json` and the sibling
  `<source-result-name>.receipt.json`, including their bytes and SHA-256 and
  their no-replace hard-link identity;
- all 13 Parquet descriptors in the parent summary and the corresponding live
  files, using normalized paths, bytes, SHA-256, footer row counts, and exact
  Arrow schemas; and
- the identity and descriptor of each artifact actually read by this filter.

The 13 parent artifacts are validated as a closed set. Only two are scientific
row inputs for this operation:

- `pair-gate-ledger.parquet` supplies the complete parent pair population and
  all inherited scientific statuses and scale fields;
- `semantic-review-sample.parquet` supplies the existing deterministic sample
  rows and any existing human-review fields.

The filter does not read the raw RAR archives, the global normalized Parquet,
or any other B artifact as a substitute row source. The other 11 parent
Parquet files are provenance-validated but not re-aggregated. Missing,
additional, changed, symlink-escaped, or inconsistent parent material fails
closed. Selecting a nearby result name or silently accepting a different B
rerun is forbidden.

All parent data and all generated outputs remain outside Git. Repository files
contain only source, synthetic tests, this method, the README, the
machine-readable specification, and a path-sanitized report.

## 3. Structured IPC subclass parser

Each `code_a` and `code_b` value is parsed as a complete IPC subclass using
this exact anchored pattern:

```regex
^(?P<section>[A-H])(?P<class>0[1-9]|[1-9][0-9])(?P<subclass_letter>[A-Z])$
```

For example, `G06Q` parses as section `G`, class number `06`, subclass letter
`Q`, and class identifier `G06`. The filter does not use blind string slicing,
numeric difference between class numbers, alphabetic distance between
subclass letters, or the visual similarity of two symbols. Lowercase,
whitespace, a missing subclass letter, class `00`, a main-group suffix, and a
subgroup token are invalid.

The parent key must satisfy `code_a < code_b` and be unique. An unordered,
self-paired, duplicated, or null key is a parent-contract violation and fails
the run. A format failure in either otherwise ordered key is retained in the
complete ledger with `HOLD_INVALID_STRUCTURED_IPC`; it is never treated as a
retained pair.

## 4. Frozen hierarchy rule

After both subclasses parse, the relation is determined only by exact equality
of the parsed hierarchy components:

| Condition | `proximity_relation` | `filter_disposition` | `proximity_reason_codes` | Semantic-review flag |
| --- | --- | --- | --- | --- |
| Same section and same two-digit class | `SAME_IPC_CLASS` | `EXCLUDED_SAME_IPC_CLASS` | `SAME_SECTION_AND_CLASS` | `false` |
| Same section, different class | `SAME_IPC_SECTION_DIFFERENT_CLASS` | `RETAINED_SEMANTIC_REVIEW_REQUIRED` | `SAME_SECTION_DIFFERENT_CLASS` | `true` |
| Different section | `CROSS_IPC_SECTION` | `RETAINED_CROSS_SECTION` | `DIFFERENT_SECTION` | `false` |
| Either subclass fails structured parsing | `INVALID_STRUCTURED_IPC_SUBCLASS` | `HOLD_INVALID_STRUCTURED_IPC` | `STRUCTURED_PARSE_FAILED` | `false` |

`proximity_semantic_review_flag` is true only for a valid same-section,
different-class pair. `downstream_semantic_audit_required` is true for every
retained pair. It is also kept true for valid same-class exclusions so that an
excluded pair cannot later be reused as a comparator or domain claim without
its preserved semantic evidence; this audit flag does not reverse the
exclusion. Invalid structured IPC holds have the flag set to false.

Illustrative decisions are frozen as follows:

- `G06F × G06Q` -> `EXCLUDED_SAME_IPC_CLASS` (`G06`);
- `G06N × G06V` -> `EXCLUDED_SAME_IPC_CLASS` (`G06`);
- `B29C × B29L` -> `EXCLUDED_SAME_IPC_CLASS` (`B29`);
- `G06Q × G16H` -> `RETAINED_SEMANTIC_REVIEW_REQUIRED` (section `G`,
  different classes);
- `G06Q × H02J` -> `RETAINED_CROSS_SECTION` (different sections).

`B29L` being an IPC indexing scheme is a separate role and boundary issue for
a future audit. This version neither special-cases indexing schemes nor uses
that fact to alter the same-class result. Consequently `B29C × B29L` is
excluded here solely because both subclasses are in class `B29`.

## 5. Row preservation and scientific non-recalculation

`pair-proximity-ledger.parquet` has exactly one row for every parent
`pair-gate-ledger.parquet` row. Every parent column is copied without semantic
or numeric modification, including:

- `code_a`, `code_b`, and `origin_date`;
- `application_count`, `origin_application_count`,
  `follow_on_application_count`, and `recent_application_count`;
- both component first-observed dates and prior-application counts;
- same-grant and cross-grant-union-only support counts and shares;
- `pair_status`, `scale_tier`, component-history, member-recency, and support
  statuses; and
- the parent's scientific `reason_codes` and `support_reason_codes`.

The proximity decision is appended in separate columns so that it cannot
overwrite the parent's `reason_codes`: parsed section/class columns,
`proximity_relation`, `filter_disposition`, `proximity_excluded`,
`proximity_semantic_review_flag`, `downstream_semantic_audit_required`,
`citation_qualification_status`, and `proximity_reason_codes`.

All pair and sample rows carry:

```text
citation_qualification_status = NOT_EVALUATED_BY_PROXIMITY_FILTER
```

The filter never reads or interprets a forward-citation count. It therefore
cannot guarantee that retained pairs, excluded pairs, or any resulting
classification-defined set has low citation. Such a claim requires a separate,
pre-registered gate over event-level citation edges, fixed mature exposure
windows, complete coverage states, identifier resolution, and any declared
family deduplication.

## 6. Frozen output set

Exactly nine Parquet artifacts are published outside Git:

1. `pair-proximity-ledger.parquet`: the complete, lossless parent pair ledger
   plus the proximity annotation;
2. `same-class-excluded-pairs.parquet`: ledger rows with
   `EXCLUDED_SAME_IPC_CLASS`;
3. `same-section-review-pairs.parquet`: retained rows with
   `RETAINED_SEMANTIC_REVIEW_REQUIRED`;
4. `cross-section-retained-pairs.parquet`: retained rows with
   `RETAINED_CROSS_SECTION`;
5. `retained-pairs.parquet`: the union of the preceding two retained
   partitions, with no deduplication beyond the parent key;
6. `retained-early-references.parquet`: retained rows whose unchanged parent
   `pair_status` is `EARLY_LARGE_TRAJECTORY_REFERENCE`;
7. `retained-strict-origin-pairs.parquet`: retained rows whose unchanged
   parent `origin_date` lies in the inherited inclusive strict origin window
   2020-01-01 through 2024-12-31;
8. `retained-semantic-review-sample.parquet`: all parent sample rows whose
   pair is retained, joined to the pair's proximity annotation; and
9. `excluded-semantic-review-sample.parquet`: all parent sample rows whose
   pair is not retained. `filter_disposition` distinguishes a same-class
   exclusion from an invalid structured hold; a hold is never relabelled as a
   scientific exclusion merely because of this frozen artifact filename.

The external result also contains `run-summary.json`, an authoritative
internal `result-receipt.json`, and the sibling no-replace hard-link receipt.
No tenth Parquet output may silently absorb dropped rows. Invalid rows remain
visible in the complete ledger and in summary hold counts.

The two semantic-sample outputs preserve the parent's sampling stratum, rank,
digest, application identity, dates, support mode, representative grant/title,
population and shortage counts, and human-review label/rationale. This filter
does not redraw, replace, expand, or reinterpret the parent sample. A parent
sample key absent from the parent pair ledger fails closed.

## 7. Counts, conservation, and reporting language

The run summary and human-readable report must show, separately, the before,
same-class-excluded, invalid-held, and retained populations. The retained
population must also be split into same-section/different-class and
cross-section relations. The same breakdown is required for:

- all parent pairs;
- parent early large trajectory references;
- pairs in the inherited strict origin window; and
- parent semantic-review sample rows.

For each pair population, report at least the pair count and the sums of
`application_count`, `follow_on_application_count`, and
`recent_application_count`. These are **overlapping pair-member positions**:
one application may contribute to several pairs. They are not unique patent
applications, patent families, or independent inventions, and the filter may
not rename them as such.

The following exact conservation checks are blocking:

```text
parent pair rows
  = same-class excluded rows + invalid held rows + retained rows

retained rows
  = same-section/different-class retained rows + cross-section retained rows

parent semantic sample rows
  = retained sample rows + non-retained sample rows
```

The same additive checks apply to the inherited application-, follow-on-, and
recent-member-position sums. Output subset rows must match the complete ledger
byte-for-value for all inherited columns. The filter does not claim a unique
application total because neither consumed parent artifact is a complete
application-member crosswalk.

## 8. Interpretation boundary

The permitted conclusion is narrowly descriptive: report how the parent B
classification-pair population and its inherited scale/recency positions
change under an exact same-IPC-class exclusion, while keeping same-section
different-class pairs visible for mandatory semantic review.

The filter may not claim that:

- cross-section pairs are semantically distant or coherent;
- same-class pairs are semantically redundant in every application;
- retained pairs are new, emerging, natural, or COM technology domains;
- the parent B scientific gates have been rerun or improved;
- the retained set has low citations; or
- the retained set improves domain adaptation or avoids negative transfer.

The hierarchy rule is a sensitivity screen, not a validity certificate.
Semantic boundary review remains required for every retained pair, including
cross-section pairs.

## 9. Publication and resume contract

The command writes to a UUID-owned staging directory under the declared
external runtime, validates all input bindings again immediately before
publication, and publishes one new result directory without replacing an
existing result. The run summary binds:

- the parent summary and both parent receipt descriptors;
- all 13 validated parent artifact descriptors and a closed-set digest;
- the two consumed source-artifact descriptors;
- this method, README, filtering specification, all runtime code,
  `pyproject.toml`, and `uv.lock`;
- the frozen classification table and result identity; and
- path, bytes, SHA-256, rows, and exact Arrow schema for all nine output
  Parquet artifacts.

The authoritative receipt is placed inside the staged result before the
directory rename. The sibling receipt is then created as a no-replace hard
link. `--resume` means complete-result revalidation: it rechecks every input,
code/lock, output descriptor, count, partition, conservation equation,
summary, and receipt. It does not continue an interrupted aggregation and it
never turns an inconsistent existing result into a successful resume.
