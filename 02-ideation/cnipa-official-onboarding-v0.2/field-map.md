# PatentsView → CNIPA A/B 著录字段迁移表

| 美国版语义/字段 | CNIPA A/B 来源 | 中国版规范字段 | 处理状态与注意事项 |
|---|---|---|---|
| `patent_id` | B `PublicationReference` | `grant_publication_id` | 只作授权文献展示 ID；内部观察 ID 改为申请号。 |
| `patent_date` | B `PublicationReference/DocumentID/Date` 或根 `datePublication` | `grant_publication_date` | 作为授权观察时钟，并做两处一致性检查。 |
| `application_id` | A/B `ApplicationReference[dataFormat=standard]/DocumentID/DocNumber` | `application_id_standard` | 中国版内部观察主键；保留 original 和 standard 两种表示。 |
| `filing_date` | A/B `ApplicationReference/DocumentID/Date` | `application_date` | 同一申请跨 A/B 必须一致，否则 HOLD。 |
| 申请公布文献 | A `PublicationReference` | `application_publication_id`, `application_publication_date` | A 阶段不独立计作第二件发明；用于阶段连接和 cited A 文献解析。 |
| `patent_type=utility` | A/B `ApplicationReference@applType=10` | `legal_type=invention` | 美国 utility patent 不能直译为中国实用新型；首轮只纳入发明。 |
| `patent_title` | A/B `InventionTitle` | `title_at_publication`, `title_at_grant` | 保留阶段差异，首轮边界审计优先 B。 |
| 摘要 | A/B `Abstract` | `abstract_at_publication`, `abstract_at_grant` | 手册与样例支持；权利要求不在 BIB 中，候选后再补 TXTS。 |
| 申请人 | `ApplicantDetails` | `applicants[]` | 保存姓名/名称、地址、国别和序列；实体标准化后置。 |
| 发明人 | `InventorDetails` | `inventors[]` | 保存原始结构；不先用作同族或引用自引判断。 |
| 当前权利人 | B `AssigneeDetails`（如有） | `assignees_observed_at_grant[]` | 样例/历史覆盖需生产审计；不能自动视为 2026 当前权利人。 |
| `g_ipc_at_issue` | A/B `ClassificationIPCR` | `observed_ipc_at_publication[]`, `observed_ipc_at_grant[]` | 官方结构有 IPC version 和生成机构；仍不能无证据映射为 PatentsView I/N 角色。 |
| IPC main-group | `Section`, `MainClass`, `Subclass`, `MainGroup` | `ipc_main_group` | 结构化拼接；`MainClass` 两位补零，`MainGroup` canonical，禁止截六字符。 |
| IPC subgroup | `Subgroup` | `ipc_full_symbol` | 与版本日期、生成机构、来源一起保存。 |
| IPC 主/附角色 | 样例 `sequence` | `ipc_role_status=UNKNOWN` | `sequence=1` 不能自动解释为主分类或 invention information。 |
| 引用边 `(citing,cited)` | B `ReferencesCited/Citation/ApplicationCitation/PublicationReference` | `citation_document_edge` | B 是 citing 文献，嵌套 publication 是 cited 文献；全历史覆盖审计前标记 observed。 |
| 引用分类/来源 | `sourceDB`, `srepPhase`, `sequence` | `citation_source_db`, `citation_phase`, `citation_sequence` | 值域和审查员/申请人语义尚未证明，不能硬映射 PatentsView category。 |
| 前向引用 | 反转规范化 backward edge | `citation_application_edge` | cited A/B 文献先映射到申请；按申请对去重后再进入固定窗。 |
| `family_id` | 无 | `family_id_status=HOLD` | `PriorityDetails` 不是 family ID；官方 A/B 单源不能完成同族去重。 |
| 优先权 | `PriorityDetails/Priority` | `priority_claims[]` | 保存国别、号、日；只能作优先权连接输入。 |
| continuation/divisional | 可选 `RelatedDocuments` 或其他关联结构 | `related_application_edges` | 是否存在、覆盖和语义均须生产审计；分案有新申请号。 |
| PCT 国家阶段 | A/B 可选结构，历史覆盖未知 | `pct_link_status=HOLD` | 不从通用 DTD 或全文包推定 BIB 全历史一定含有。 |
| withdrawn/current legal status | 不在 A/B 主观察需求内 | `legal_status=NOT_IN_V0_2` | B 只证明曾发生授权；当前有效状态需 PRSS 后续版本。 |

## 规范化后的最小表

```text
cn_document(
  application_id_standard,
  publication_id,
  document_stage,
  publication_date,
  legal_type,
  title,
  abstract,
  raw_xml_identity,
  package_identity
)

cn_application_observation(
  observation_id,               -- application_id_standard
  application_date,
  grant_publication_id,
  grant_publication_date,
  has_a_document,
  has_b_document,
  stage_consistency_status
)

cn_observed_ipc(
  observation_id,
  source_publication_id,
  document_stage,
  ipc_version_date,
  section,
  main_class,
  subclass,
  main_group,
  subgroup,
  generating_office,
  classification_data_source,
  ipc_role_status
)

cn_bib_citation_edge(
  citing_application_id,
  citing_grant_publication_id,
  citing_grant_publication_date,
  cited_country,
  cited_document_number,
  cited_kind,
  cited_publication_date,
  citation_phase,
  resolution_status
)
```

任何无法唯一连接到申请、IPC 角色不明、引用覆盖不完整或固定窗未成熟的记录必须保留明确的 HOLD 状态，不能变成零或被静默删除。
