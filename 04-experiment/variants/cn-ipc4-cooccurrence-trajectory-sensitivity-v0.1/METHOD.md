# CN IPC4 co-occurrence trajectory sensitivity v0.1

## 1. Research role

This is a **Pezzoni-inspired sensitivity variant** for constructing larger,
classification-defined candidate sets for later domain-adaptation experiments.
It borrows only the bounded idea of a first observed classification pair and
subsequent reuse of that pair. It is not a reproduction of Pezzoni, Veugelers,
and Visentin (2022), because the jurisdiction, observation unit,
classification granularity, application folding, observation window, and
thresholds differ, and because this run uses a final-snapshot IPC assignment
rather than historical as-of IPC observations.

This variant is also not a COM implementation. It observes one administrative
classification system, IPC, rather than an inverted comparison between two
independent classification systems. An IPC subclass pair is an auditable
classification-set boundary, not a natural technology ontology. Therefore the
screen may report co-occurrence timing, reuse trajectories, member scale,
recency, support mode, and semantic heterogeneity. It may not call a selected
pair an emerging technology domain, a natural technology domain, a COM domain,
a global technology origin, or a target domain already proven to improve
domain adaptation.

The literature connection is limited to method positioning. The Pezzoni paper
used for that positioning is <https://doi.org/10.1016/j.respol.2021.104454>.

## 2. Bound external input and observation unit

The scientific row inputs are only these two Parquet artifacts from the
external, code-bound `global-bound-v2` runtime:

- `canonical-grants.parquet`;
- `patent-ipc.parquet`.

`global-build-summary.json` and the sibling `global-bound-v2.receipt.json` are
read only as provenance evidence. The screen validates the upstream receipt,
artifact identities, row counts, schemas, code binding, and input digest before
reading the two scientific inputs. It does not reopen, extract, copy, or stream
the 1985--2025.11 RAR. An incompatible or incomplete global contract fails
closed; rebuilding the upstream global runtime is a separate operation and a
new result identity.
The resolved runtime, global directory, staging directory, and result directory
must stay outside every Git worktree. A symlink that escapes the declared
external runtime fails closed.

The counting unit is one distinct Chinese invention application represented by
at least one retained canonical grant whose WIPO kind matches
`^[BC][0-9]?$` (for example `B`, `B1`, `B2`, or `C`). Publication-year partitions
and grant dates are not the origin clock. The application filing date is
eligible only when every retained grant for the application supplies the same,
non-null filing date. Missing or conflicting application identity/date evidence
is excluded to `application-holds.parquet`.

All reported member, origin, follow-on, recent, annual, and component-history
counts are deduplicated at `(application_id, pair_id)` or the corresponding
application/component key. Multiple grants for one application never increase
those counts.

## 3. Structured IPC4 normalization

`patent-ipc.parquet` contains canonical IPC **main-group** values such as
`G06N20`. Each value must be parsed into the structured tuple
`(section, class, subclass_letter, main_group)` before the IPC subclass is
formed. The valid structure is:

- `section`: one letter `A`--`H`;
- `class`: a two-digit integer `01`--`99`;
- `subclass_letter`: one letter `A`--`Z`;
- `main_group`: an integer `1`--`9999` with no leading-zero ambiguity.

For example, `G06N20` becomes `(G, 06, N, 20)` and then subclass `G06N`.
Blind slicing such as `value[:4]`, accepting an already truncated `G06N`, or
truncating a subgroup token such as `G06N20/00` is forbidden. Unexpected main
groups are retained in the schema-valid `ipc-parse-holds.parquet`, even when
the real run has zero such rows.

The full-IPC role flags `has_inventive` and `has_additional` in the bound global
artifact are all `NULL`. This run neither infers nor imputes roles. It therefore
uses the term **classification-set co-occurrence**, never inventive/main IPC
co-occurrence. Upstream-invalid raw IPC tokens are not reconstructable from
these two Parquet inputs; their aggregate upstream audit remains bound as a
coverage limitation.

## 4. Application union, unordered pairs, and support audit

For each eligible application, the pipeline first builds each retained grant's
distinct set of valid IPC subclasses and then takes the union of those sets
across all retained grants. From the application union it constructs every
lexicographically ordered, unordered pair of two distinct subclasses. Self
pairs are not constructed. Duplicate source tokens, multiple main groups that
collapse to the same subclass, and repeated grants cannot duplicate an
application member.

Pair membership is deliberately broader than same-grant co-occurrence. Each
application-pair member receives one of two mutually exclusive support modes:

- `SAME_GRANT`: at least one retained grant contains both subclasses;
- `CROSS_GRANT_UNION_ONLY`: the application union contains both subclasses,
  but no single retained grant contains both.

Both support modes enter the primary application-level trajectory. The pair
level `pair-support-audit.parquet` separately reports their application counts
and shares. Cross-grant-union-only support is visible counterevidence about the
boundary, not a silently dropped member and not a post-data reason to redefine
the strict result.

An application with fewer than two distinct valid subclasses creates no pair.
It is retained in `application-holds.parquet` with disposition
`NO_PAIR_AFTER_IPC4_DEDUP`, separately from metadata disposition
`APPLICATION_HOLD`. Its reason and any missing grant-level IPC coverage are
reported rather than converted to a false zero or an invented role assignment.
An application that still forms a pair but has another retained grant without
valid IPC receives the non-excluding disposition `IPC_COVERAGE_LIMIT`. It stays
in the trajectory, while the incomplete application union is counted as a
limitation separately from holds and no-pair dispositions.

## 5. Observed origin and annual reuse trajectory

For each pair, `origin_date` is the earliest eligible, unconflicted filing date
among its application members. All applications on that exact date form the
origin cohort. A follow-on application has `filing_date > origin_date`; an
additional application filed on the same origin date is not a follow-on.

The annual trajectory groups distinct application members by filing calendar
year and reports annual and cumulative application counts, with separate
same-grant and cross-grant-union-only counts. The peak follow-on year is the
calendar year with the largest count among members whose exact filing date is
later than the origin date; same-calendar-year follow-ons are eligible. Ties resolve
to the earliest year.

This is a retrospective trajectory in the final data snapshot. `origin_date`
means first observable application under the retained final-snapshot
classification set. It is not the world's first invention date, the global
origin of a technology, an as-of historical IPC state, or proof that the two
administrative subclasses define one coherent technology.

## 6. Pre-data strict gates

The following thresholds were frozen before inspection of the real B result.

### Origin and component history

The primary origin window is 2020-01-01 through 2024-12-31, inclusive. Before
the pair origin, each component subclass must independently have:

1. at least three completed calendar years of observable history, implemented
   as `component_first_observed_date + 3 years <= origin_date` with leap-day
   handling; and
2. at least 30 distinct prior applications with `filing_date < origin_date`.

Component history is calculated from all eligible applications containing that
subclass, not only from applications that contain the pair.

### Recent cohort

The primary recent cohort is applications filed from 2020-01-01 through
2024-12-31, inclusive. A selected pair needs a recent-member share of at least
0.50. Applications filed in 2025 remain visible in total, follow-on, annual,
and support counts, but they do not enter the primary recent numerator because
the 2025.11 snapshot is right-censored.

### Application-scale tiers

All three counts must pass within a tier:

| Tier | Total applications | Follow-on applications | Recent applications |
| --- | ---: | ---: | ---: |
| A | >= 1,000 | >= 500 | >= 500 |
| B | >= 500 | >= 250 | >= 250 |
| Watchlist | >= 200 | >= 100 | >= 100 |

The highest satisfied tier is assigned. A pair originating in the primary
window becomes `IPC4_TRAJECTORY_CANDIDATE_A`,
`IPC4_TRAJECTORY_CANDIDATE_B`, or `IPC4_TRAJECTORY_WATCHLIST` only when its
component-history and recent-share gates also pass.

Pairs that first appear before 2020 and meet at least the strict watchlist
scale and recent-share boundary may only be published as
`EARLY_LARGE_TRAJECTORY_REFERENCE`. Their history evidence remains reported,
but they cannot be relabelled as recent candidates. Pairs first observed in
2025 are `IPC4_TRAJECTORY_RIGHT_CENSORED_HOLD`, regardless of their apparent
scale.

These tiers are operational capacity screens for later DA experiments, not
domain-validity thresholds and not evidence of DA benefit.

## 7. Engineering capacity preflight

Before materialising pairs, the screen measures the distinct IPC4 subclass
count `k` for every eligible application and retained grant. It calculates both
application-level and grant-level `sum(k * (k - 1) / 2)`. It fails before
either expansion when an application has more than 64 subclasses, estimated
application-pair memberships exceed 50,000,000, or estimated grant-pair
memberships exceed 50,000,000. These are engineering safety ceilings, not
research-selection gates.

The one-row `capacity-preflight.parquet` records eligible applications,
application/grant subclass memberships, their `k` quantiles and maxima, both
pair estimates, no-pair applications, available disk bytes, the three ceilings,
and the execution resource contract. Defaults are six DuckDB threads, an 8 GB memory limit, and
an 80 GB temp-directory ceiling; available disk must be at least the configured
temp ceiling. Overrides are bound into the result identity and receipt.

## 8. Semantic heterogeneity sampling

Every A, B, watchlist, and early-reference pair receives a deterministic,
reviewable member sample with at most five applications from each stratum:

1. `ORIGIN`: applications on the exact origin date;
2. `PEAK_FOLLOW_ON_YEAR`: later applications in the peak follow-on year;
3. `RECENT`: 2020--2024 applications not already selected for the first two
   strata.

Within a stratum, rows are ordered by SHA-256 of the fixed seed, pair ID,
stratum, and application ID, with application ID as the final tie-breaker. No
replacement is used; shortages are reported. Each row includes a deterministic
representative grant and title. Optional human-review fields distinguish
coherent, mixed, apparently unrelated, and insufficient-text judgments with a
rationale. Preparing or reviewing this sample assesses semantic heterogeneity;
it does not validate a natural domain and does not change the pre-data gates.

## 9. Outputs, provenance, and completed-result revalidation

All real-data outputs, DuckDB spill, source metadata, and receipts stay outside
Git. The external result contains:

- `capacity-preflight.parquet`;
- `pair-stats.parquet` and `pair-gate-ledger.parquet`;
- `annual-trajectory.parquet`;
- `selected-pairs-a.parquet`, `selected-pairs-b.parquet`, and
  `selected-pairs-watchlist.parquet`;
- `early-large-trajectory-reference.parquet`;
- `application-members.parquet`;
- `pair-support-audit.parquet`;
- `semantic-review-sample.parquet`;
- `application-holds.parquet` and `ipc-parse-holds.parquet`;
- `run-summary.json` and the sibling result receipt.

`application-members.parquet` contains A, B, and watchlist application members
only. The annual trajectory and deterministic semantic-review sample may also
include `EARLY_LARGE_TRAJECTORY_REFERENCE` rows as explicitly labelled
comparators; early-reference applications are not added to the candidate-member
table.

The run summary binds the normalized absolute path, byte size, SHA-256, row
count, and exact schema of every Parquet artifact. Its input binding includes
the upstream global summary and receipt, the two input Parquet descriptors, the
strict threshold configuration, `METHOD.md`, `screening-spec.json`, all variant
runtime modules, upstream contract code, `pyproject.toml`, and `uv.lock`. The
receipt binds the summary path/bytes/hash and the artifact-descriptor digest.
Resume succeeds only when input, configuration, code, lock, summary, artifact
metadata, and recomputed counts agree; it never silently overwrites a result.
The authoritative receipt is written inside the staged result and published
with one directory rename; the sibling receipt is a no-replace hard link that
`--resume` may recover only after full validation. Immediately before
publication, the run revalidates global inputs, code, method, spec, and lock to
reject in-run drift. `--resume` revalidates a completed result; it does not
resume an interrupted DuckDB aggregation. Handled failures remove only the
owned UUID staging path, while stale staging blocks a new run for inspection.

Any threshold override must use a separate result directory and a distinct
result identity. The run summary must mark it `POST_HOC_OVERRIDE`, list every
changed field and reason, and point to the preserved strict identity. Strict
and post-hoc results must be reported side by side; a post-hoc run cannot
replace the pre-data result.

## 10. Comparison boundaries

| Version | Counting unit | IPC field/granularity | Membership logic |
| --- | --- | --- | --- |
| Original IPC6/main-group pair | canonical grant publication | full IPC main groups | unordered pair within the same grant; grant members |
| D1 primary main-group pools | distinct application | one structured `IPC主分类号` main group | one mutually exclusive application pool |
| This B sensitivity | distinct application | full-IPC structured subclass (`IPC4`) | unordered pair after cross-grant application union; non-exclusive pair membership |

The comparison simultaneously changes classification granularity, source
field, counting unit, pair construction, cross-grant handling, and membership
exclusivity. Differences in scale or composition therefore cannot be causally
attributed to IPC4 granularity, co-occurrence trajectories, or any single
design choice.

## 11. Permitted interpretation

A selected status means only that a final-snapshot IPC subclass co-occurrence
set has the specified observed origin, application-level reuse, scale,
recency, and audited support composition. The report must present the full
candidate/reference tables, support audit, representative members, semantic
heterogeneity evidence, and limitations.

The result cannot establish a new or emerging technology domain, a natural
technology boundary, a COM domain, a global technology origin, Pezzoni-method
replication, historical IPC stability, family-level invention counts, or an
improvement in domain adaptation. DA value requires a separate downstream
experiment with source-target relatedness, label support, held-out performance,
and negative-transfer checks.
