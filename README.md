# Patent Domain Screen

Auditable screening of patent sets formed from first IPC main-group pairs.

This repository is the source-only public snapshot of a research pilot. It contains the screening and audit code, tests, method specifications, and selected research documentation. Large source datasets, processed tables, local databases, runtime evidence, and lifecycle state are intentionally not included.

## Scope and data boundary

The core pilot uses a frozen USPTO PatentsView final-release snapshot dated 2024-12-31 and treats US granted patents as the observation unit. The results are not a global PATSTAT reproduction and should not be read as a complete technology-domain census.

The repository does not include `03-data/`, `06-runtime/`, or generated result tables. Reproduction on a new machine requires obtaining the relevant public source data independently, placing it outside the Git working tree, and supplying the corresponding project or runtime paths to the commands being used.

The CNIPA acquisition and migration material is retained only as public method/specification context where it is useful for understanding the data contract. It does not grant access to any private account, FTP session, credential, or local data archive.

## Layout

- `00-overview/`: project scope and tool notes.
- `02-ideation/`: method contracts, screening specifications, and data-boundary notes.
- `04-experiment/code/`: reusable screening, citation, IPC, provenance, and validation code.
- `04-experiment/test/`: unit tests and small test fixtures.
- `04-experiment/variants/`: versioned implementation variants and their tests.
- `04-experiment/variants/cnipa-portable-v0.1/`: portable source-only refactor of the external CNIPA visible-sequence pilot scripts.
- `04-experiment/variants/cnipa-preprocess-portable-v0.1/`: read-only source, archive, and multipart safety contracts extracted from the A-package preprocess boundary.
- `04-experiment/variants/cnipa-normalization-portable-v0.1/`: contract-only A/B membership, capacity, and terminal-audit layer extracted from the v0.9 normalization boundary.
- `04-experiment/variants/cn-ipc-main-group-target-pools-v0.1/`: approved D1 screen using one primary IPC main group, WIPO code-vintage evidence, application-level recency, and external-runtime result binding.
- `04-experiment/variants/cn-ipc4-cooccurrence-trajectory-sensitivity-v0.1/`: Pezzoni-inspired sensitivity using structured IPC subclass pairs, application-level reuse trajectories, capacity gates, deterministic semantic samples, and external-runtime receipts.
- `04-experiment/variants/cn-ipc4-component-proximity-filter-v0.2/`: post-B sensitivity filter that excludes exact same-IPC-class subclass pairs, preserves both retained and excluded audit populations, and leaves citation qualification explicitly unevaluated.
- `05-writing/`: selected research reports with local machine paths removed.
- `config/`: frozen screening configuration examples.

## Development

The project requires Python 3.12 or newer and uses `uv` for dependency management.

```bash
uv sync
PYTHONDONTWRITEBYTECODE=1 uv run python -m unittest discover -s 04-experiment/test -v
```

End-to-end runs that require real patent data are deliberately separate from the public source snapshot. Do not place downloaded source packages, processed tables, or runtime databases under version control.

The CNIPA portable variant can be tested without real data using its synthetic Parquet fixture. It accepts explicit input, citation, and output roots; the original external Data runtime is not required for the unit-test path.

The CNIPA preprocess portable variant is also tested entirely with synthetic ZIP fixtures. Its CLI only inspects source archives and companion layouts; it does not download, normalize, or publish real CNIPA data.

The CNIPA normalization portable variant covers source-bound membership, audit contracts, and a synthetic nested ZIP/XML adapter. It does not claim complete coverage of the real CNIPA XML schema or publish a production release.

The IPC main-group target-pool variant reuses the community-RAR streaming layer but changes the analytical boundary from a pair to one primary main group. Its outputs are classification-defined pools for exploratory domain-adaptation tests, not COM domains or emerging-technology claims.

The IPC4 co-occurrence trajectory sensitivity consumes the same code-bound external global tables without reopening the RAR. Its strict real-data result is intentionally reportable even when selected candidate tables are empty: it distinguishes recent-origin scale failures from large pre-2020 trajectory references and does not relabel the latter as target domains.

The IPC4 component-proximity filter consumes only the completed IPC4 sensitivity ledger and fixed semantic sample. It excludes pairs whose two subclasses share an exact IPC class, keeps same-section/different-class and cross-section populations separate for review, and does not treat structural separation as citation, semantic-domain, or domain-adaptation evidence.

## Research boundaries

IPC/CPC symbols are classification coordinates. A set of patents containing an IPC pair is not automatically a validated technology domain; semantic, historical, family, priority, and citation checks remain separate evidence layers. The public code preserves these distinctions and does not turn a numeric screening result into a broader domain claim.

## License

This initial public snapshot does not include a license. Public visibility does not by itself grant permission to reuse or redistribute the code. A license can be added in a later release after the reuse terms are decided.
