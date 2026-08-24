# recency-v0.2 冻结方法

冻结日期：2026-08-09
数据快照：2024-12-31
规格状态：在读取任何 v0.2 候选排名前冻结

## 1. 研究问题

`pilot-v0.1` 回答 2015–2019 起源组合能否形成可复现的历史型方法基线；`recency-v0.2` 单独回答：在同一 2024-12-31 美国授权专利快照中，能否找到起源于 2020–2024、并尽可能接近快照的新兴候选专利域。

两版并列保留。v0.2 不否定、删除、改写或覆盖 v0.1。

## 2. 观察单位与起源

- 观察单位仍为 PatentsView 快照中的美国 utility grant，不做 DOCDB family 去重。
- IPC 组合单位为规范化 IPC main-group pair。
- 类对起源日是快照内所有同时含两码的合格美国授权成员中最早的 `filing_date`。
- 起源硬门为闭区间 `2020-01-01 <= origin_date <= 2024-12-31`。
- “起源”只表示本快照和本观察单位中的首次可观察共现，不代表全球技术诞生日。

## 3. 结构门与 recency 顺序

主规格要求：

- 成员总数至少 30 件；
- 起源日之后的 distinct follow-on grants 至少 20 件；
- 两个组件在组合起源前均已有至少五年可观察历史；
- 两个组件在组合起源前均至少出现于 50 件 distinct grants；
- 至少一件 follow-on 成员（`filing_date > origin_date`）的授权日在 `2023-01-01` 至 `2024-12-31` 闭区间内。这样既满足“至少一件近期成员”的要求，也避免仅因起源申请迟至近期才授权而制造伪活动。

为报告规模敏感性，结构计算保留至少 20 件的类对，并同时标记 20、30、50、100 件门。20–29 件只属于敏感性覆盖层，不能在主规格中晋级数值通过。由于 follow-on 门为 20，实际可保留的最小总规模可能高于 20。

主排序键只有 `origin_date DESC`。同日起源类对作为同一 recency cohort；文件内稳定排序使用 `code_a ASC, code_b ASC`，不构成质量优先级。审计批次不得切断同日起源 cohort。没有加权总分。

同时报告：

- 2023-01-01 后（含当日）的授权新增量；
- 该新增量占全部成员的比例；
- 其中属于 follow-on 的近期授权数；
- 最晚 `filing_date` 到快照日的天数。

## 4. IPC 版本、indexing 与起源角色门

版本审计发生在结构 shortlist 之后、引用结论和语义审计之前。每个被审计 main group 都必须保存 WIPO 官方 scheme/revision 证据及访问日期。

晋级条件为：

1. 两码在 filing/action 对应 IPC edition 中都属于 WIPO scheme master 的 classifying entry type `K`，而不是纯 indexing `I`、double-purpose `D`、problematic `Z` 或未知类型；
2. 两码各自 `current_contiguous_classifying_start` 加五个日历年均不晚于 pair origin；不能用专利行的最小 `ipc_version_indicator` 代替；
3. 从 IPC1（1968-09-01，可审计历史左端）到 2024.01 的逐版 RCL、Warnings 和 Default Transfer Symbols 已审计；concordance 状态为 `NOT_REQUIRED` 或全量重建后解决的 `RESOLVED`；
4. 逐件列出 origin cohort 的 I/N 角色，且至少一件 origin patent 对两码都含 invention information。

origin cohort 的证据不能只来自 processed main-group 布尔字段。v0.2 必须针对候选成员从原始 `g_ipc_at_issue` 保留 `subgroup`、I/N、classification level、`classification_status`、`classification_data_source`、sequence、action date 和 IPC version indicator。`B`（basic/original）或 `H`（human）只作为 at-issue 分类审计字段，不能单独证明该代码在 filing date 已存在；filing-time 可用性仍由 WIPO 官方版本证据判断。

版本日期拆分为四个字段，不得压成一个模糊的 code birth：`symbol_first_appearance_date`、`first_classifying_date`、`current_contiguous_classifying_start`、`specific_scope_episode_start`。主码龄门使用第三项。对 IPC1 已存在的符号，只把 1968-09-01 记录为可审计左删失点，不解释为技术诞生日。

纯 indexing 只按目标 edition 的 scheme XML `entryType=I` 判定；不得用 main group 数值、专利行 I/N 或标题启发式猜测。RCL 在完整 subgroup symbol 层逐版组合，最后才 roll up 到 main group。仅在同一 main group 内的 transfer 可自动标为 `ROLLUP_STABLE`；跨 main-group 1:1、split、merge、many-to-many、DTS、warning 或缺失 legacy 行一律 HOLD。任何 predecessor lineage 修复都必须对完整候选宇宙重建 origin、membership、引用 peer 与排序，不能只局部修补受欢迎候选。

`CONCORDANCE_REQUIRED`、`UNRESOLVED`、纯 indexing、码龄不足、起源角色覆盖不完整，或没有任何起源成员两码均为 invention information，不能晋级边界审计候选。若一年数值门本身通过，仍保留 `RECENT_NUMERIC_PASS` 这一客观事实，并另列审计阻断 reason；不得用审计失败抹掉数值结果，也不得把数值通过冒充最终候选。

版本审计按 recency 顺序分批进行，基本批次为 25 对，并纳入跨越批次边界的完整同日起源 cohort。需要 concordance 深审的条目按每批 10 对处理。取得可语义审计条目后可暂停版本队列进入下一层；若当前语义批次没有通过者，则恢复后续版本批次。只有发现首个通过边界门的最年轻 origin cohort，或穷尽全部主结构审计队列，流程才可终止。

## 5. 固定窗前向引用

引用方向固定为 `(citing_patent_id, cited_patent_id)`，按 distinct 美国授权 grant edge 去重。对窗口长度 `N`：

```text
focal_grant_date < citing_grant_date <= focal_grant_date + N calendar years
```

只有 `focal_grant_date + N years <= 2024-12-31` 的成员进入 N 年窗指标分母。未成熟成员不计作零引用。

- 主指标：完整一年窗；
- 敏感性：完整两年窗、完整三年窗，分别使用各自成熟成员集合；
- 主窗最少成熟成员数：15；
- 一年窗中位数上限：1；
- 一年窗零引用占比下限：0.50；
- 同起源年、主规模且一年窗成熟样本足够的 peer set 中，lower midrank 百分位上限：0.25。

lower midrank 定义为：

```text
(严格低于本值的 peer 数 + 0.5 × 等于本值的 peer 数) / peer 总数
```

peer set 包含自身。完整一年窗成员不足 15 时，保留为 `RECENT_CITATION_NOT_MATURE`。同年可比较 peer 少于 2、指标缺失或损坏属于不可评估，状态为 `RECENT_STRUCTURAL_CANDIDATE` 并附 reason，不得混写为“引用未成熟”。两年和三年结果只做敏感性报告，不反向改变一年主规格状态。

## 6. 互斥候选状态

状态按以下证据层级解释：

1. `RECENT_STRUCTURAL_CANDIDATE`：通过全部主结构门，但一年指标成熟后未通过数值门、peer 不可评估或指标缺失；具体项写入 reason codes。20–29 件只进入敏感性诊断表，不赋予主候选状态。
2. `RECENT_CITATION_NOT_MATURE`：已达全部主结构门，但完整一年窗成员不足 15。
3. `RECENT_NUMERIC_PASS`：全部主结构门和一年引用数值门通过；版本、I/N、concordance 或语义审计可以仍在 pending/fail，并以独立 audit blockers 阻止晋级。
4. `RECENT_BOUNDARY_AUDITED_CANDIDATE`：在 `RECENT_NUMERIC_PASS` 基础上通过版本、起源角色、concordance 与冻结语义审计；仍是候选目标域，不是最终全球技术域。

数值成熟但未通过低引用门的类对回到 `RECENT_STRUCTURAL_CANDIDATE`，并保存低引用失败 reason codes。完成并耗尽预注册审计队列后若没有第 4 类候选，运行级结论才可为 `NO_RECENT_TARGET_FOUND_UNDER_RECENCY_V0.2`。

## 7. 语义边界审计

按 recency 顺序每批审计五个 `RECENT_NUMERIC_PASS`，并包含跨越名额边界的完整同日起源 cohort。若本批无通过者则继续下一批；只有耗尽全部待审队列后，才可以发布全局否定性结论。

每对的审计协议：

1. 仅用官方 IPC 定义和完整 origin cohort 起草一个宽功能标签与 inclusion/exclusion rule，并在查看 follow-on 全文样本前冻结。
2. 检查全部成员标题，记录明显的负空间和边界词，不据此修改数值门。
3. 全部 origin patents 进入全文样本；另从按 `filing_date, patent_id` 排序的 follow-ons 中等距抽取 12 件。因此总样本数为全部 origin cohort 加 12 件 follow-on；follow-on 不足 12 时不得通过。
4. 每件判定为 `IN`、`ADJACENT` 或 `OUT`，保存文献链接和一句证据摘要。
5. 通过门为至少 10 件 `IN`、至多 2 件 `ADJACENT`、0 件 `OUT`。全部 origin 必须为 `IN`；follow-on 全文样本不足 12 不得通过。

发现 `OUT` 时，本规格下该 pair seed 不通过；如另行设计 DD3 功能排除规则，必须作为新 sensitivity spec，不能在本轮静默重定义边界。该审计只提供边界 precision 压力测试，不证明 recall。

## 8. 否定性结果与不可外推边界

若 2020–2024 没有候选通过联合门，且预注册版本与语义审计队列已全部耗尽，如实发布 `NO_RECENT_TARGET_FOUND_UNDER_RECENCY_V0.2`。队列尚有 pending batch 时只能报告“已审前缀未发现”，不得发布全局否定状态。不得自动回退到 2015、降低主规模到 20、缩短组件成熟度、把未成熟成员当零引用，或用结果驱动的总分挽救候选。

结果仍受美国授权口径、授权滞后、当前分类回溯、grant-edge 而非 family-edge 引用、未完成全球优先权与 recall 审计等限制。
