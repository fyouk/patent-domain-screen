-- recency-v0.2 has no selected target under the frozen joint gates.
-- This query exports the complete primary assessment, including the empty
-- numeric-pass queue, without changing any candidate status or ordering.

WITH window_metrics AS (
    SELECT
        code_a,
        code_b,
        max(eligible_patent_count) FILTER (WHERE window_years = 2)
            AS eligible_patent_count_2y,
        max(mean_forward_citations) FILTER (WHERE window_years = 2)
            AS mean_forward_citations_2y,
        max(median_forward_citations) FILTER (WHERE window_years = 2)
            AS median_forward_citations_2y,
        max(p90_forward_citations) FILTER (WHERE window_years = 2)
            AS p90_forward_citations_2y,
        max(zero_citation_share) FILTER (WHERE window_years = 2)
            AS zero_citation_share_2y,
        max(eligible_patent_count) FILTER (WHERE window_years = 3)
            AS eligible_patent_count_3y,
        max(mean_forward_citations) FILTER (WHERE window_years = 3)
            AS mean_forward_citations_3y,
        max(median_forward_citations) FILTER (WHERE window_years = 3)
            AS median_forward_citations_3y,
        max(p90_forward_citations) FILTER (WHERE window_years = 3)
            AS p90_forward_citations_3y,
        max(zero_citation_share) FILTER (WHERE window_years = 3)
            AS zero_citation_share_3y
    FROM read_parquet(
        '04-experiment/output/recency-v0.2/pair_citation_windows.parquet'
    )
    GROUP BY code_a, code_b
)
SELECT
    ranking.*,
    structure.origin_patent_count,
    structure.follow_on_patent_count,
    structure.recent_member_grant_count,
    structure.recent_follow_on_grant_count,
    structure.recent_member_grant_share,
    structure.last_filing_date,
    structure.last_filing_lag_days,
    structure.meets_scale_20,
    structure.meets_primary_scale_30,
    structure.meets_scale_50,
    structure.meets_scale_100,
    version.version_batch_id,
    version.version_disposition,
    version.origin_role_disposition,
    version.audit_disposition,
    version.audit_blockers,
    metrics.* EXCLUDE (code_a, code_b),
    CASE
        WHEN ranking.status = 'RECENT_NUMERIC_PASS'
            THEN 'SEMANTIC_AUDIT_PENDING'
        ELSE 'NOT_APPLICABLE_NO_NUMERIC_PASS'
    END AS semantic_audit_status,
    'FAMILY_DEDUP_PENDING' AS family_dedup_status,
    'RECALL_NOT_AUDITED' AS recall_audit_status
FROM read_parquet(
    '04-experiment/output/recency-v0.2/primary_ranking.parquet'
) AS ranking
INNER JOIN read_parquet(
    '04-experiment/output/recency-v0.2/structural_candidates.parquet'
) AS structure USING (code_a, code_b)
INNER JOIN read_parquet(
    '04-experiment/output/recency-v0.2/version_pair_audit.parquet'
) AS version USING (code_a, code_b)
INNER JOIN window_metrics AS metrics USING (code_a, code_b)
ORDER BY ranking.origin_date DESC, ranking.code_a, ranking.code_b;
