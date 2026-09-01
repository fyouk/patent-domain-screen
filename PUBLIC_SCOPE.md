# Public snapshot scope

This file records what the first public repository snapshot contains and omits.

## Included

- Core screening, citation, IPC, provenance, validation, and streaming code.
- Unit tests and small synthetic or schema-level fixtures.
- Versioned source variants where the source can be read without local credentials or data archives.
- The retained versioned implementations are `recency-v0.2`, `cnipa-portable-v0.1`, `cnipa-preprocess-portable-v0.1`, `cnipa-normalization-portable-v0.1`, `cn-ipc-main-group-target-pools-v0.1`, `cn-ipc4-cooccurrence-trajectory-sensitivity-v0.1`, and `cn-ipc4-component-proximity-filter-v0.2`; the general core pipeline remains under `04-experiment/code/`.
- Method contracts, screening specifications, and selected research reports after local-path redaction.
- Dependency and configuration declarations.

## Excluded

- `03-data/`: raw public data packages and processed tables.
- `06-runtime/`: local databases, downloads, caches, logs, manifests, and execution receipts.
- `04-experiment/output/`: data-derived candidate lists, citation edges, member tables, and generated audits.
- `.codex/`: task state, handoffs, lifecycle contracts, and acceptance receipts.
- Local virtual environments, browser state, caches, private literature copies, and work notes.

The first snapshot intentionally excludes operational acquisition variants and the M7 downstream implementation that are coupled to a local CNIPA archive, M6/M7 runtime manifests, or lifecycle state. This includes the A/B acquisition, onboarding, migration, multipart, visible-sequence, B-expansion, and M7 downstream code variants. The portable `cnipa-portable-v0.1` package, read-only `cnipa-preprocess-portable-v0.1` contracts, and `cnipa-normalization-portable-v0.1` contracts plus synthetic XML adapter are the first refactored exceptions: they contain only configurable source code and synthetic tests, not the original external runtime or any real outputs. The remaining executable variants stay local and may be prepared for later releases after their input roots, runtime roots, and public reproducibility contracts are made portable.

## Reproducibility statement

The absence of large datasets is deliberate. A future rerun must record the public source URL, snapshot date, file identity, schema, and the exact command-line data/runtime roots without committing the source files themselves.

Because the sealed pilot output manifests are also excluded, the public snapshot's `recency-v0.2 freeze-check` is expected to fail closed until a local data-backed baseline is restored. This is an explicit missing-evidence status, not a successful research release.
