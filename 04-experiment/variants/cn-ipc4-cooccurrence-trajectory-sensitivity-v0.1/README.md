# CN IPC4 co-occurrence trajectory sensitivity v0.1

Source-only implementation of the pre-data **Pezzoni-inspired sensitivity
variant**. It screens application-level, structured IPC-subclass co-occurrence
and reuse trajectories as candidate sets for later domain-adaptation tests; it
does not reproduce Pezzoni, implement COM, or identify an emerging or natural
technology domain.

## Bound input

The screen reads only these scientific inputs from an existing external,
code-bound global runtime:

```text
/path/to/external/runtime/global-bound-v2/canonical-grants.parquet
/path/to/external/runtime/global-bound-v2/patent-ipc.parquet
```

It also validates the provenance metadata at:

```text
/path/to/external/runtime/global-bound-v2/global-build-summary.json
/path/to/external/runtime/global-bound-v2.receipt.json
```

Do not point this command at the original 1985--2025.11 RAR. This variant does
not repeat normalization, extraction, or full-archive I/O. If the bound global
contract is missing, incomplete, or incompatible, the screen fails closed.

## Strict screen

Run the frozen, pre-data configuration into a new external result identity:

```bash
uv run python 04-experiment/variants/cn-ipc4-cooccurrence-trajectory-sensitivity-v0.1/code/main.py screen \
  --runtime-root /path/to/external/runtime \
  --global-name global-bound-v2 \
  --result-name ipc4-cooccurrence-trajectory-strict-v0.1
```

The input receipt is resolved automatically from
`<runtime-root>/<global-name>.receipt.json`. Results are written to
`<runtime-root>/<result-name>/`, with the result receipt at
`<runtime-root>/<result-name>.receipt.json`.

## Resume an identical result

Use the same command and add `--resume`:

```bash
uv run python 04-experiment/variants/cn-ipc4-cooccurrence-trajectory-sensitivity-v0.1/code/main.py screen \
  --runtime-root /path/to/external/runtime \
  --global-name global-bound-v2 \
  --result-name ipc4-cooccurrence-trajectory-strict-v0.1 \
  --resume
```

Resume validates the upstream receipt, input paths/bytes/hashes/rows/schemas,
strict thresholds, code, method/spec, `pyproject.toml`, `uv.lock`, output
descriptors, summary, and result receipt. Drift or a partial/inconsistent
publication fails closed; no existing result is silently overwritten.
It revalidates a completed result and can recover a missing sibling receipt
from the validated receipt inside the result directory. It does not resume an
interrupted DuckDB aggregation; stale owned staging must be inspected before a
new run.

## Capacity and resource bounds

The default engineering preflight stops before pair expansion if one
application exceeds 64 distinct IPC subclasses, estimated application-pair
memberships exceed 50,000,000, estimated grant-pair memberships exceed
50,000,000, or available disk is below the 80 GB DuckDB temp ceiling. The bound defaults are:

```text
--max-subclasses-per-application 64
--max-estimated-pair-memberships 50000000
--max-estimated-grant-pair-memberships 50000000
--duckdb-threads 6
--duckdb-memory-limit 8GB
--max-temp-directory-size 80GB
```

Overrides change the result identity and remain visible in the run summary;
they do not change the scientific A/B/watchlist gates.

## Post-hoc threshold sensitivity

The strict result must be run and retained first. Any threshold override must
use an explicit, different `--result-name`; the generated summary must mark the
run `POST_HOC_OVERRIDE`, record changed fields and the reason, and bind the
preserved strict result identity. A post-hoc run is exploratory and cannot
replace or be presented as the pre-data result.

Raw archives, normalized Parquet, upstream/global receipts, DuckDB spill,
application-member tables, semantic-review samples, generated results, and
real data remain outside Git. Only source code, synthetic tests, the method,
the machine-readable specification, and a path-sanitized human-readable report
belong in the repository.

See `METHOD.md` and `screening-spec.json` for the exact application fold,
structured IPC4 parser, support audit, thresholds, deterministic semantic
sample, status vocabulary, provenance contract, and claim restrictions.
