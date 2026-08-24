# CNIPA preprocess portable contracts v0.1

This is the first public refactor of the A-package preprocess boundary. It extracts three safe, reusable contracts from the local `cnipa-a-current-cutoff-preprocess-v0.7` implementation:

- `source.py`: freeze a regular source file's size, metadata identity, and SHA-256; reject symlinked or non-regular inputs.
- `archive.py`: inspect an outer ZIP and nested ZIP members without extracting them; reject unsafe names, duplicate members, CRC failures, and configured resource limits.
- `multipart.py`: resolve a final `.zip` volume's exact `.z01`, `.z02`, ... companion sequence and reject gaps or non-regular companions.

The CLI is read-only:

```bash
PYTHONDONTWRITEBYTECODE=1 uv run python \
  04-experiment/variants/cnipa-preprocess-portable-v0.1/code/main.py \
  inspect-archive --source /path/to/package.zip

PYTHONDONTWRITEBYTECODE=1 uv run python \
  04-experiment/variants/cnipa-preprocess-portable-v0.1/code/main.py \
  inspect-companions --final-volume /path/to/20231003.zip
```

This batch deliberately does not include FTP access, credentials, real CNIPA packages, XML-to-Parquet normalization, output publishing, or local runtime receipts. Those are separate contracts and will be handled only after this source boundary is stable.

The original v0.7 implementation remains the lineage reference in the local project. This public module does not claim to reproduce a production result; it provides portable input-safety primitives and synthetic tests for the next refactor stage.
