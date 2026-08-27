# Community CN single-pair screen v0.1

Source-only implementation for streaming the year-partitioned 1985--2025.11
community Chinese-patent RAR into an external runtime and screening distinct
single IPC main-group pairs.

```bash
uv run python 04-experiment/variants/cn-community-single-pair-v0.1/code/main.py all \
  --source-archive /path/to/分年份保存数据.rar \
  --runtime-root /path/to/external/run \
  --archive-tool /usr/bin/bsdtar \
  --resume
```

The run does not publish raw CSV, does not merge pair portfolios, and does not
treat blank or immature citation observations as zero.
