# CN IPC main-group target pools v0.1

## 1. Research role

This user-approved D1 variant replaces an unordered pair of IPC main groups
with one structured **primary IPC main group**. Its output is a
classification-defined patent pool for exploratory domain-adaptation work. It
does not claim to discover a natural technology domain, an emerging technology,
or a COM domain.

The distinction is deliberate. Jaffe (1986, *American Economic Review*) and
Miller, Fern, and Cardinal (2007, *Academy of Management Journal*) show that
administrative patent classifications can serve as reproducible technological
coordinates or analytical boundaries. They do not establish that one class is
a natural technology ontology. Singh, Triulzi, and Magee (2021, *Research
Policy*) instead use two classification systems in an inverted COM; the present
CN data contain IPC only, so this variant is not a COM reproduction. Pezzoni,
Veugelers, and Visentin (2022, *Research Policy*) study first IPC6 pairs and
their reuse trajectories; this variant intentionally stops constructing pairs.

Project-audited FT50/RP examples:

- Jaffe (1986): <https://doi.org/10.2307/1806075>
- Miller, Fern, and Cardinal (2007): <https://doi.org/10.5465/amj.2007.24634437>
- Singh, Triulzi, and Magee (2021): <https://doi.org/10.1016/j.respol.2021.104294>
- Pezzoni, Veugelers, and Visentin (2022): <https://doi.org/10.1016/j.respol.2021.104454>

## 2. Observation unit and membership

The source remains the year-partitioned 1985--2025.11 community CN patent RAR.
Its year partitions are public-announcement years, not application-origin
years. The research clock is the unconflicted application filing date.

The pipeline first reconstructs canonical Chinese invention-grant publications
(`B`/`C`) and then folds them to one application. An application advances only
when all retained grant documents agree on one filing date and one primary IPC
main group. The main group is parsed only from `IPC主分类号` at the best available
grant stage. The complete `IPC分类号` list, its first token, or a sequence
heuristic can never fill a missing primary field. Missing, malformed, or
conflicting primary assignments remain in hold ledgers. If one retained grant
document has no valid primary assignment, another grant document for the same
application cannot fill it.

## 3. Administrative code vintage

Code vintage uses the official WIPO IPC 2025.01 scheme, validity, warning, and
concordance source ZIPs. A code-vintage pass requires:

1. current scheme `entryType=K`;
2. validity `entry-type=K` on 2025-01-01;
3. first classifying date on or after 2015-01-01;
4. no break between the first classifying date and the current contiguous
   classifying interval;

Codes first classifying on or after 2020-01-01 receive the descriptive bucket
`VERY_RECENT_2020_PLUS`; codes first classifying in 2015--2019 receive
`RECENT_2015_2019`.

WIPO warnings and the 2025.01 concordance delta are recorded in a separate
lineage gate. A matching warning produces `lineage_status=HOLD`, but does not
block a present-day classification-defined pool: new or reorganised main groups
are precisely the entries most likely to carry a revision warning. The WIPO
2025.01 concordance file is validated as source evidence but remains a single
edition delta, so every output also retains `HISTORICAL_RCL_NOT_AUDITED`. Both
limitations would be blocking for a claim about stable historical technology
identity or true technology origin.

## 4. Member recency and scale

Administrative code vintage and patent-member recency are independent gates.
The primary recent cohort is applications filed from 2020-01-01 through
2024-12-31; 2025 is excluded because the 2025.11 source is incomplete and grant
lag makes that filing cohort right-censored.

A pool passes member recency when at least 50% of its applications are in that
cohort and no more than 15% were filed before the code's first classifying date.
The latter is an explicit retrospective-assignment warning, not proof that a
pre-code filing is invalid.

Scale is an operational DA capacity tier, not a domain-validity threshold:

| Tier | Total applications | Recent applications | Status |
| --- | ---: | ---: | --- |
| A | >= 1,000 | >= 500 | preferred candidate |
| B | >= 500 | >= 250 | candidate |
| Watchlist | >= 200 | >= 100 | smaller exploratory pool |

Thresholds are command-line parameters and are bound into the run manifest.
Changing them creates a different result identity; resume refuses threshold or
input drift. The initial strict sensitivity keeps WIPO warnings blocking and a
10% pre-code filing ceiling. The approved operational configuration moves
warnings to the lineage HOLD and uses a 15% ceiling. Because that adjustment
was made after inspecting the strict funnel, both runs must be reported and the
operational result remains exploratory rather than confirmatory.

The screen manifest binds source/global artifacts, the method specification,
all runtime Python modules, the upstream normalization modules, WIPO ZIP
identities, and `uv.lock`. Resume refuses data, threshold, WIPO, code, or lock
drift.

## 5. Output interpretation

`IPC_MAIN_GROUP_TARGET_POOL_CANDIDATE_A/B` means that the current data provide a
large, recent, classification-defined target pool. It does not mean:

- COM found a technology domain;
- the IPC code is the date the technology was invented;
- the pool is an emerging or low-citation domain;
- domain adaptation will improve prediction;
- historical IPC lineage, family identity, or citation coverage is complete.

Model benefit, source-target relatedness, label support, and negative transfer
must be tested downstream with separate evidence.
