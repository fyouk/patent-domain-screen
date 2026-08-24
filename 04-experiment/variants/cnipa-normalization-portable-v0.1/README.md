# CNIPA normalization portable contracts v0.1

This is the contract-only public refactor of the v0.9 A/B multipart normalization boundary.

It contains:

- `adapter.py`: bind local A/B companion and final-volume identities below an explicit source root without hardcoded FTP roots;
- `manifest.py`: bind layout/publish payloads, exact A/B membership counts, capacity headroom, and false downstream-authority flags;
- `audit.py`: aggregate synthetic terminal receipts and preserve `PASS_WITH_LIMITATIONS` without turning a hold into release acceptance.

The public API consumes dictionaries and temporary/local paths supplied by the caller. It does not read the external Data runtime by default, and it does not include real layout manifests, publish evidence, receipts, ZIP/XML packages, Parquet outputs, or DuckDB files.

## Explicit non-goals

- XML-to-Parquet normalization;
- real multipart archive conversion;
- publisher index repair exceptions;
- A/B mapping;
- citation resolution;
- family/priority concordance;
- screening or candidate-domain claims;
- credentials, FTP sessions, or download orchestration.

The package is a portable contract layer for the next normalization implementation. A `PASS_WITH_LIMITATIONS` audit is intentionally not a successful release.
