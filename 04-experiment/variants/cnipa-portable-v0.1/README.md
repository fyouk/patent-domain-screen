# CNIPA portable source pipeline v0.1

This variant is the public refactor of the four DeepSeek CNIPA pilot scripts that previously lived under the external Data runtime. It keeps the observable screening stages while making all input and output roots explicit:

```text
universe -> pairs -> observed citations -> gates/ranking
```

The public implementation contains code and synthetic tests only. It does not include CNIPA ZIP/XML/Parquet data, runtime databases, candidate outputs, or the original local runtime tree.

## What changed from the external pilots

- Input, citation, and output roots are supplied through `PipelineConfig` or CLI flags.
- The four versioned top-level scripts are represented by one testable package instead of duplicated import-time scripts.
- The source adapter discovers normalized four-table Parquet batches below `release_date=*/batches/*/*/`.
- The citation join keeps the exact CN key rule and rejects malformed/non-CN references.
- The latest public gate set preserves member scale, follow-on, prior-component, origin-date, different-subclass, median observed citation, and zero-citation-share thresholds.
- Outputs are no-replace: a rerun refuses to overwrite an existing stage output.

The original v0.1–v0.4 scripts remain local lineage material. This refactor does not claim that the public package reproduces any existing DeepSeek candidate result until a real input manifest and an independently rerun output audit are supplied.

## Source lineage

The refactor covers the stage logic from these local-only scripts without copying their external runtime paths or generated outputs:

- v0.1: `01_universe.py`, `02_pairs.py`, `03_citations.py`, `04_gates_rank.py`, `05_audit_material.py`.
- v0.2: `v2_01_universe.py` through `v2_04_gates_rank.py`.
- v0.3: `normalize_a_package.py`, `normalize_b_package.py`, and `v3_01_universe.py` through `v3_04_gates_rank.py`.
- v0.4: `v4_00_gates_rank.py`, which adds the different-IPC-subclass gate.

## CLI example

```bash
PYTHONDONTWRITEBYTECODE=1 uv run python \
  04-experiment/variants/cnipa-portable-v0.1/code/main.py all \
  --input-root /path/to/normalized-cnipa-root \
  --citation-root /path/to/citation-root \
  --output-root /path/to/portable-run
```

The input root must contain normalized `documents.parquet`, `record_status.parquet`, `ipc_observations.parquet`, and, for citation stages, `citation_observations.parquet` files below the declared batch layout. Use a separate output root; never point it at the source tree.

## Public boundary

The observed citation value is a visible lower-bound screen, not a complete fixed-window citation metric. Chinese patent-domain semantic claims, family/priority completion, historical coverage, and candidate-domain authorization remain outside this portable source refactor.
