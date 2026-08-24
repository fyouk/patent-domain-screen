# CNIPA v0.10 M2 canonical provenance acceptance specification

## Scope

M2 establishes the canonical visible package and fragment universe for later A/B mapping. It does not perform mapping, citation resolution, IPC-origin screening, ranking, semantic domain selection, family resolution, or production authorization.

The exact package universe is:

- B grant product: 229 packages;
- A application-publication product: 224 packages;
- total: 453 packages.

The M1 disposition transition is exact:

- 419 `ADOPTED` → `ADOPTED_COMPLETE`;
- 30 `REPROCESS_REQUIRED` → `REPROCESSED_COMPLETE`;
- 4 `EXCEPTION_RESERVED_FOR_M2` → `EXCEPTION_INCLUDED_COMPLETE`.

The old v0.9 109-package lineage is frozen separately as `REPAIR_SUBLINEAGE_ONLY`. It has `research_universe=false` and `mapping_authorized=false`; it is not the 453-package canonical universe and is not the 34-package M2 processing queue.

## Frozen input and source gates

The immutable M2 input manifest must bind:

- M2 task ID and contract SHA-256;
- the exact M1 PASS receipt and M1 source-admission audit;
- the M1 audit's exact canonical catalog SHA-256;
- 30 ctime-only v0.7 contracts and 4 controlled-exception contracts;
- 68 unique source-volume paths;
- a fresh active-writer result of `PASS`, `writer_paths=[]`, `checked_path_count=68`;
- all mapping, citation, screening, candidate, and production authority flags as false.

Every source and JSON envelope is read with stable identity checks. Expected hashes and parsed JSON bytes must come from the same open non-symlink file descriptor.

## Normalization gates

### Thirty ctime-only packages

- Only `ctime_ns` may differ from the frozen v0.7 source identity.
- SHA-256, size, device, inode, and mtime must remain fixed.
- The final volume must match the canonical raw identity.
- Converter-returned z01/zip identities must equal the M2 input identities after conversion.
- Existing conversion manifests, checkpoints, batches, and fragments are revalidated before resume.
- Terminal conservation is `planned = PARSE_PASS + RECORD_HOLD + EXPLICIT_POLICY_EXCLUSION`.

### Four controlled exceptions

- Publisher index metadata is never promoted to a normal v0.7 reconciliation PASS.
- Plan membership comes from the frozen observed nested inventory.
- Actual XML count is exactly 91,795 across the four packages.
- Expected A/A8/A9 kind comes from a restricted XML-root read and is labeled `XML_ROOT_EXCEPTION`.
- Outer, nested, CRC, malicious-structure, and XML-record content gates remain hard PASS.
- Publisher/index uncertainty is permanently preserved:
  - `exception_included=true`;
  - `publisher_index_consistency=HOLD`;
  - `count_status=DECLARED_OBSERVED_MISMATCH`;
  - `coverage_unknown=true`;
  - `release_accepted=false`;
  - `source_release_accepted=false`.
- Every A citation fragment is schema-valid and has zero rows.
- Completed-source revalidation must reconstruct every combined multipart archive and reproduce the frozen plan SHA/size.

## Canonical fragment and provenance gates

Each package has exactly four canonical tables:

1. `documents`;
2. `ipc_observations`;
3. `citation_observations`;
4. `record_status`.

All A packages have zero total `citation_observations` rows. B citation observations remain observed backward-citation inputs and are not yet resolved forward citations.

Each physical source row has one overlay row containing:

- `source_record_id`;
- `source_fragment_sha256`;
- `source_row_ordinal` within that fragment;
- `provenance_dictionary_id`.

The validator regenerates these four values from the source fragments in physical order and compares them batch by batch. It does not trust overlay row counts or self-reported hashes alone.

Every dictionary entry resolves in one hop to:

- canonical package ID, product, date, owner, and M1 disposition;
- M1 catalog path, SHA, and package selector;
- raw identity;
- complete source evidence, owner receipt/checkpoint/parser bindings, and selected fragment identities;
- exception and release-authority flags.

## Output publication safety

- Large artifacts live only beneath the frozen external M2 root.
- Canonical package IDs are validated before path construction.
- Overlay paths are exactly `<external>/provenance-overlays/{A|B}/YYYYMMDD/{table}.parquet`.
- DeepSeek A zero-row citation paths are exactly `<external>/zero-row-a-citation/A/YYYYMMDD/citation_observations.parquet`.
- Parquet files are written to private staging in a held directory, fsynced, validated, and atomically hard-linked into an absent final name. Existing final names are never truncated or replaced.
- Source and processed-run paths are recomputed from the frozen catalog/contracts; arbitrary manifest paths are rejected.

## DeepSeek cross-evidence

For the four controlled exceptions, DeepSeek and M2 must have exact XML-member and XML-SHA parity over 91,795 records. Parser-status equality is descriptive only. The frozen observed difference is 514 records in `A/20250418`, all DeepSeek `PARSE_PASS` → Codex `RECORD_HOLD` for `PACKAGE_PUBLICATION_DATE_CONFLICT`. DeepSeek output is cross-evidence, not the formal source for these four packages.

## Execution provenance limitation

The 34 package checkpoints recorded parser schema digests, input-contract identity, source identity, fragments, and conservation. They did not record the wrapper file SHA and batch-size parameter before execution. The execution-code manifest therefore states:

```text
execution_code_provenance_status=RECONSTRUCTED_POST_RUN_WITH_EXPLICIT_LIMITATION
runtime_wrapper_hash_recorded_before_execution=false
release_limitation_required=true
```
Current code, environment, all 34 receipts/checkpoints, source identities, exception combined archives, and all output fragments are revalidated. Current hashes must not be described as backdated runtime hashes. M2 can close only as `PASS_WITH_LIMITATIONS` and only after the human limitation gate is explicitly accepted.

## Release result and authority

A valid M2 release has:

- `canonical_universe_ready=true`;
- exact 229 B / 224 A / 453 total package counts;
- exact 419 / 30 / 4 terminal status counts;
- 1,812 exact overlay files;
- all source/overlay row conservation checks passing;
- clean fixed-path evidence and audit hash closure;
- `mapping_ready=false` until the separate M3 task starts.

The following remain false:

```text
historical_universe_complete
family_resolution_complete
verified_target_domain
production_authorized
citation_resolution_complete
screening_authorized
candidate_domain_claimed
```
