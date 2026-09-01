# CN IPC4 component-proximity filter v0.2

Source-only implementation of an **IPC hierarchy-based component-proximity
sensitivity filter** over the completed B strict result. It removes exact
same-IPC-class subclass pairs while preserving the complete parent ledger,
retained pairs, excluded pairs, and both sides of the existing semantic-review
sample.

This operation does not rerun or rewrite B. It is not a technological- or
semantic-distance metric, citation screen, Pezzoni reproduction, COM method,
domain identifier, or domain-adaptation evaluation.

## Bound parent

The only accepted parent result is:

```text
ipc4-cooccurrence-trajectory-strict-v0.2
```

Before reading rows, the command validates the pinned parent summary, internal
and sibling receipts, all 13 Parquet artifacts, and their paths, bytes,
SHA-256 hashes, footer row counts, and exact schemas. It then reads only:

```text
pair-gate-ledger.parquet
semantic-review-sample.parquet
```

The raw RAR archives and global normalized Parquet are not read. All real data,
temporary files, generated Parquet, summaries, and receipts stay under the
external runtime rather than the Git worktree.

## Frozen filter

IPC subclasses must match this complete structured form:

```regex
^(?P<section>[A-H])(?P<class>0[1-9]|[1-9][0-9])(?P<subclass_letter>[A-Z])$
```

The decision table is:

| Hierarchy relation | Disposition |
| --- | --- |
| same section and class | `EXCLUDED_SAME_IPC_CLASS` |
| same section, different class | `RETAINED_SEMANTIC_REVIEW_REQUIRED` |
| different section | `RETAINED_CROSS_SECTION` |
| invalid structured subclass | `HOLD_INVALID_STRUCTURED_IPC` |

There is no string slicing, numeric-distance threshold, or letter-distance
threshold. `G06F × G06Q`, `G06N × G06V`, and `B29C × B29L` are excluded;
`G06Q × H02J` is retained. `B29L`'s indexing-scheme role is a separate future
audit question and is not a special case in this filter.

All retained pairs still require downstream semantic audit. Every output row
is explicitly marked:

```text
citation_qualification_status = NOT_EVALUATED_BY_PROXIMITY_FILTER
```

Filtering structurally close components does not establish low citation. That
requires a separate event-level citation, maturity, and coverage gate.

## Run

Run into a new external result identity:

```bash
uv run python 04-experiment/variants/cn-ipc4-component-proximity-filter-v0.2/code/main.py filter \
  --runtime-root /path/to/external/runtime \
  --source-result-name ipc4-cooccurrence-trajectory-strict-v0.2 \
  --result-name ipc4-component-proximity-filter-v0.2
```

The result is written to
`<runtime-root>/ipc4-component-proximity-filter-v0.2/`; the sibling receipt is
`<runtime-root>/ipc4-component-proximity-filter-v0.2.receipt.json`.

## Revalidate a completed result

Use the identical command with `--resume`:

```bash
uv run python 04-experiment/variants/cn-ipc4-component-proximity-filter-v0.2/code/main.py filter \
  --runtime-root /path/to/external/runtime \
  --source-result-name ipc4-cooccurrence-trajectory-strict-v0.2 \
  --result-name ipc4-component-proximity-filter-v0.2 \
  --resume
```

Resume revalidates the parent, code and lock, all nine generated Parquet
artifacts, summary counts and conservation equations, and internal/sibling
receipts. It does not overwrite a result or resume an interrupted aggregation.

## Outputs

The nine Parquet outputs are:

```text
pair-proximity-ledger.parquet
same-class-excluded-pairs.parquet
same-section-review-pairs.parquet
cross-section-retained-pairs.parquet
retained-pairs.parquet
retained-early-references.parquet
retained-strict-origin-pairs.parquet
retained-semantic-review-sample.parquet
excluded-semantic-review-sample.parquet
```

`run-summary.json`, the internal `result-receipt.json`, and its sibling
hard-link receipt accompany them. The summary reports before, excluded, held,
and retained pair counts; early-reference and strict-origin subsets; inherited
application/follow-on/recent member-position sums; and semantic-sample row
counts. Member-position sums overlap across pairs and are not unique
application counts.

See `METHOD.md` and `filtering-spec.json` for exact schemas, parent hashes,
partition rules, conservation checks, provenance binding, and claim limits.
