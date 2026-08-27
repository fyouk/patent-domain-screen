# CN community single-pair screen v0.1

This exploratory version searches one unordered IPC main-group pair at a time.
It never merges pairs into a portfolio. The research universe is distinct
canonical Chinese invention-grant publications reconstructed from the
1985--2025.11 community CSV.

The primary recent screen requires an earliest observed application date on or
after 2020-01-01, at least three calendar years and 30 distinct prior grants for
each component, and at least 1,000 distinct member grants for the same pair.
Pairs with 500--999 grants form a watchlist.

If no recent four-digit pair exists, every pre-2020 pair with at least 1,000
grants is retained as `EARLY_DOMAIN_NOW_MATURE`. This is the user-approved case
C and is not reported as a no-target result. Component history remains reported
for early pairs but does not erase them at the 1985 left boundary.

Citation maturity is non-blocking. Blank cumulative citation fields remain
unknown; immature members remain in the set. Observed citation tails are
reported as counterevidence but cannot change structural pair status.

The source archive is never extracted into its source directory. Each year is
streamed to a narrow, recoverable Parquet partition in an explicit external
runtime. Large data, DuckDB spill and generated results remain outside Git.
