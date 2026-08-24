-- Human-readable exports for the selected H02K33 x H04N5 candidate.
-- Run from the project root after the frozen pilot-v0.1 ranking stage.

CREATE OR REPLACE TEMP VIEW candidate_ranking AS
SELECT *
FROM read_parquet(
    '04-experiment/output/pilot-v0.1/candidate_ranking.parquet'
);

CREATE OR REPLACE TEMP VIEW candidate_membership AS
SELECT *
FROM read_parquet(
    '04-experiment/output/pilot-v0.1/candidate_membership_pre_citation.parquet'
);

CREATE OR REPLACE TEMP VIEW member_citations AS
SELECT *
FROM read_parquet(
    '04-experiment/output/pilot-v0.1/candidate_member_citation_metrics.parquet'
);

CREATE OR REPLACE TEMP VIEW patent_ipc AS
SELECT *
FROM read_parquet(
    '03-data/processed/pv-2024-12-31/v1/patent_ipc_main_group.parquet'
);

CREATE OR REPLACE TEMP TABLE selected_members AS
WITH selected AS (
    SELECT *
    FROM candidate_membership
    WHERE code_a = 'H02K33' AND code_b = 'H04N5'
),
ipc_roles AS (
    SELECT
        selected.patent_id,
        bool_or(
            patent_ipc.ipc_main_group = 'H02K33'
            AND patent_ipc.has_inventive
        ) AS h02k33_invention_information,
        bool_or(
            patent_ipc.ipc_main_group = 'H02K33'
            AND patent_ipc.has_additional
        ) AS h02k33_non_invention_information,
        bool_or(
            patent_ipc.ipc_main_group = 'H04N5'
            AND patent_ipc.has_inventive
        ) AS h04n5_invention_information,
        bool_or(
            patent_ipc.ipc_main_group = 'H04N5'
            AND patent_ipc.has_additional
        ) AS h04n5_non_invention_information
    FROM selected
    INNER JOIN patent_ipc USING (patent_id)
    WHERE patent_ipc.ipc_main_group IN ('H02K33', 'H04N5')
    GROUP BY selected.patent_id
)
SELECT
    selected.code_a,
    selected.code_b,
    'Electromagnetic motion actuation in camera and imaging-optics systems'
        AS candidate_domain_label_en,
    '相机与成像光学系统中的电磁运动致动专利集合'
        AS candidate_domain_label_zh,
    selected.patent_id,
    selected.filing_date,
    selected.patent_date AS grant_date,
    selected.patent_title,
    selected.wipo_kind,
    selected.is_origin_patent,
    member_citations.patent_id IS NOT NULL AS has_complete_3y_citation_window,
    member_citations.forward_citations_3y,
    ipc_roles.h02k33_invention_information,
    ipc_roles.h02k33_non_invention_information,
    ipc_roles.h04n5_invention_information,
    ipc_roles.h04n5_non_invention_information,
    CASE
        WHEN selected.patent_id = '11405718' THEN 'TITLE_ANOMALY'
        WHEN selected.patent_id IN (
            '9641731', '10663751', '10162191', '10382685',
            '10712581', '10862384', '11347076'
        ) THEN 'GENERIC_TITLE_TEXT_REVIEWED'
        ELSE 'DIRECT_CAMERA_OR_OPTICS_ACTUATION_TITLE'
    END AS title_screen_status,
    CASE
        WHEN selected.patent_id = '11405718'
            THEN 'FULL_TEXT_ADJACENT_EXCLUDED'
        WHEN selected.patent_id IN (
            '10386651', '9891405', '10578829', '10447931',
            '10382685', '10638031', '10281737', '10862384',
            '11082602', '11187965', '11641515'
        ) THEN 'SYSTEMATIC_SAMPLE_IN'
        WHEN selected.patent_id IN (
            '9641731', '10663751', '10162191',
            '10712581', '11347076'
        ) THEN 'SUPPLEMENTAL_TEXT_IN'
        ELSE 'DIRECT_TITLE_INCLUDED'
    END AS boundary_audit_status,
    selected.patent_id <> '11405718'
        AS included_in_preliminary_audited_core,
    'dd1-ipc-pair-plus-dd3-functional-exclusion-v1'
        AS boundary_rule_version
FROM selected
INNER JOIN ipc_roles USING (patent_id)
LEFT JOIN member_citations USING (code_a, code_b, patent_id)
ORDER BY selected.filing_date, selected.patent_id;

COPY selected_members TO
    '04-experiment/output/pilot-v0.1/selected_target_domain_members.parquet'
    (FORMAT PARQUET, COMPRESSION ZSTD);

COPY selected_members TO
    '04-experiment/output/pilot-v0.1/selected_target_domain_members.csv'
    (FORMAT CSV, HEADER, FORCE_QUOTE *);

COPY (
    SELECT *
    FROM selected_members
    WHERE included_in_preliminary_audited_core
    ORDER BY filing_date, patent_id
) TO '04-experiment/output/pilot-v0.1/selected_target_domain_core.parquet'
    (FORMAT PARQUET, COMPRESSION ZSTD);

COPY (
    SELECT *
    FROM selected_members
    WHERE included_in_preliminary_audited_core
    ORDER BY filing_date, patent_id
) TO '04-experiment/output/pilot-v0.1/selected_target_domain_core.csv'
    (FORMAT CSV, HEADER, FORCE_QUOTE *);

COPY (
    SELECT * FROM candidate_ranking
    ORDER BY
        CASE numeric_status
            WHEN 'NUMERIC_PASS' THEN 0
            WHEN 'NOT_EVALUABLE' THEN 1
            ELSE 2
        END,
        origin_year DESC,
        low_citation_percentile,
        patent_count DESC,
        code_a,
        code_b
) TO '04-experiment/output/pilot-v0.1/candidate_ranking.csv'
    (FORMAT CSV, HEADER, FORCE_QUOTE *);

COPY (
    SELECT *
    FROM candidate_ranking
    WHERE numeric_status = 'NUMERIC_PASS'
    ORDER BY
        origin_year DESC,
        low_citation_percentile,
        patent_count DESC,
        code_a,
        code_b
) TO '04-experiment/output/pilot-v0.1/numeric_shortlist.csv'
    (FORMAT CSV, HEADER, FORCE_QUOTE *);

COPY (
    WITH title_clusters AS (
        SELECT patent_title, count(*) AS n
        FROM selected_members
        GROUP BY patent_title
    ),
    member_summary AS (
        SELECT
            count(*) AS exported_member_count,
            count(DISTINCT patent_title) AS distinct_title_count,
            sum(is_origin_patent::INTEGER) AS exported_origin_patent_count,
            sum(has_complete_3y_citation_window::INTEGER)
                AS exported_complete_window_count,
            sum(h02k33_invention_information::INTEGER)
                AS h02k33_invention_information_count,
            sum(h04n5_invention_information::INTEGER)
                AS h04n5_invention_information_count,
            sum(
                (
                    h02k33_invention_information
                    AND h04n5_invention_information
                )::INTEGER
            ) AS both_codes_invention_information_count,
            sum(included_in_preliminary_audited_core::INTEGER)
                AS preliminary_audited_core_count,
            count(forward_citations_3y) FILTER (
                WHERE included_in_preliminary_audited_core
            ) AS core_complete_window_count,
            avg(forward_citations_3y::DOUBLE) FILTER (
                WHERE included_in_preliminary_audited_core
            ) AS core_mean_forward_citations_3y,
            median(forward_citations_3y) FILTER (
                WHERE included_in_preliminary_audited_core
            )::DOUBLE AS core_median_forward_citations_3y,
            quantile_disc(forward_citations_3y, 0.90) FILTER (
                WHERE included_in_preliminary_audited_core
            ) AS core_p90_forward_citations_3y,
            avg((forward_citations_3y = 0)::INTEGER) FILTER (
                WHERE included_in_preliminary_audited_core
                  AND forward_citations_3y IS NOT NULL
            )::DOUBLE AS core_zero_citation_share_3y
        FROM selected_members
    )
    SELECT
        ranking.*,
        'BOUNDARY_AUDITED_CANDIDATE_TARGET_DOMAIN; US grant-level pilot; family dedup pending'
            AS interpretation_status,
        'H02K33 x H04N5 seed, excluding US11405718 under DD3 because the claimed inventive focus is acoustic noise isolation rather than optical motion actuation'
            AS boundary_decision,
        12 AS systematic_full_text_sample_count,
        11 AS systematic_sample_in_count,
        1 AS systematic_sample_adjacent_count,
        0 AS systematic_sample_out_count,
        member_summary.*,
        (SELECT max(n) FROM title_clusters) AS largest_exact_title_cluster
    FROM candidate_ranking AS ranking
    CROSS JOIN member_summary
    WHERE ranking.code_a = 'H02K33' AND ranking.code_b = 'H04N5'
) TO '04-experiment/output/pilot-v0.1/selected_target_domain_metrics.json'
    (FORMAT JSON, ARRAY TRUE);
