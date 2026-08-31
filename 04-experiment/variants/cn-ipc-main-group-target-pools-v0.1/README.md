# CN IPC main-group target pools v0.1

Source-only implementation of the approved D1 boundary: one canonical CN
invention application belongs to at most one primary IPC main-group target
pool.

## Data preparation

Reuse the upstream RAR streamer and global normalization. The modified global
stage adds `patent-primary-ipc.parquet` and a primary-IPC hold ledger; it does
not extract the archive a second time when `--resume` validates the existing
year partitions.

```bash
uv run python 04-experiment/variants/cn-community-single-pair-v0.1/code/main.py normalize \
  --source-archive /path/to/分年份保存数据.rar \
  --runtime-root /path/to/external/runtime \
  --archive-tool /usr/bin/bsdtar \
  --resume

uv run python 04-experiment/variants/cn-community-single-pair-v0.1/code/main.py global \
  --source-archive /path/to/分年份保存数据.rar \
  --runtime-root /path/to/external/runtime \
  --archive-tool /usr/bin/bsdtar \
  --global-name global-bound-v2 \
  --resume
```

## WIPO 2025.01 evidence

Place these official ZIPs outside Git in one directory:

- `ipc_scheme_20250101.zip`
- `ipc_concordancelist_20250101.zip`
- `ipc_warnings_20250101.zip`
- `ipcr_validity_20250101_core_2025.zip`

The CLI checks the exact XML member MD5 values published in WIPO's
`20250101md5.txt` and records each ZIP SHA-256.

```bash
uv run python 04-experiment/variants/cn-ipc-main-group-target-pools-v0.1/code/main.py audit-wipo \
  --runtime-root /path/to/external/runtime \
  --wipo-root /path/to/wipo-2025.01
```

## Screen

```bash
uv run python 04-experiment/variants/cn-ipc-main-group-target-pools-v0.1/code/main.py screen \
  --runtime-root /path/to/external/runtime \
  --wipo-root /path/to/wipo-2025.01 \
  --global-name global-bound-v2 \
  --result-name main-group-results-approved \
  --resume
```

Results are written to `<runtime>/<result-name>/`. Raw archives, WIPO ZIPs,
normalized Parquet, DuckDB spill, and result tables remain outside Git.

To reproduce the strict sensitivity in a separate result directory, add:

```bash
--result-name main-group-results-strict \
--warning-blocking \
--max-legacy-pre-code-share 0.10
```

See `METHOD.md` and `screening-spec.json` for the exact boundary, thresholds,
status vocabulary, and claim restrictions.
