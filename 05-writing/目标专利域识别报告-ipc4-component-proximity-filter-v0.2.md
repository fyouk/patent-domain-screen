# 同 IPC class 过滤只删除 2.79% 的 pair，却移除 35.57% 的成员位置

日期：2026-09-01

版本：`cn-ipc4-component-proximity-filter-v0.2`

权威运行：`ipc4-component-proximity-filter-v0.2`

父结果：`ipc4-cooccurrence-trajectory-strict-v0.2`

状态：`PROXIMITY_FILTER_COMPLETED`

## 1. 直接结论

已对父 B 结果的全部 70,908 个结构化 IPC subclass pair 完成同
IPC class 构件接近度筛选。当前 summary、receipt 与九个 Parquet 已通过
完整 completed-result revalidation；同参数 `--resume` 路径可重复执行这项复核。

- `G06F × G06Q` 同属 IPC class `G06`，现已标记为
  `EXCLUDED_SAME_IPC_CLASS`；
- 同 class 共排除 1,981 个 pair，占全部 pair 的 2.79%；
- 这 1,981 个 pair 却承载 2,009,740 个 application member
  positions，占父总量 5,649,902 的 35.57%；
- 保留 68,927 个 pair，其中同 section 但不同 class 为 13,686 个，
  跨 section 为 55,241 个；
- 父结果 1,695 个 `EARLY_LARGE_TRAJECTORY_REFERENCE` 中排除
  286 个（16.87%），但移除了该群体 41.82% 的 application member
  positions；
- 父结果按规模排序最大的 12 个 early references 中，11 个因同
  IPC class 被排除，只有跨 section 的 `G06Q × H02J` 保留。

这个结果说明：同 class 排除虽然只改变了少量 pair 键，却有针对性
地去掉了高频、大规模的近邻分类组合。但“通过构件接近度门”只表示
两码不属于同一 IPC class，**不表示它们语义上必然足够远，也不表示
对应专利的引用通常较低**。

## 2. 筛选规则与后验定位

本版是在检查完父 B 结果后新增的 **post-B IPC-class component-proximity
sensitivity filter**。它不是父 B 的 pre-data strict gate；但下列规则在
读取本筛选版的真实计数前已冻结，没有按输出数量调门槛。

IPC subclass 必须完整匹配：

```regex
^(?P<section>[A-H])(?P<class>0[1-9]|[1-9][0-9])(?P<subclass_letter>[A-Z])$
```

| 构件关系 | 处置 | 含义 |
| --- | --- | --- |
| 同 section、同两位 class | `EXCLUDED_SAME_IPC_CLASS` | 不符合本版跨 IPC class 构件分离要求 |
| 同 section、不同 class | `RETAINED_SEMANTIC_REVIEW_REQUIRED` | 暂保留，但必须语义复核 |
| 不同 section | `RETAINED_CROSS_SECTION` | 暂保留，仍必须语义复核 |
| 结构解析失败 | `HOLD_INVALID_STRUCTURED_IPC` | 不保留，也不伪装成科学排除 |

本轮结构无效 hold 为 0。规则没有使用字符串盲截断、class 数字差或
subclass 字母距离；它是一个离散、可解释的行政分类层级门，不是连续技术
距离分数。

## 3. 全量、early 与 strict-origin 的 pair 守恒

| 父群体 | 筛选前 | 同 class 排除 | 无效 hold | 保留合计 | 同 section/不同 class 保留 | 跨 section 保留 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 全部 pair | 70,908 | 1,981 | 0 | 68,927 | 13,686 | 55,241 |
| `EARLY_LARGE_TRAJECTORY_REFERENCE` | 1,695 | 286 | 0 | 1,409 | 487 | 922 |
| 2020--2024 strict-origin | 14,702 | 74 | 0 | 14,628 | 2,178 | 12,450 |

三个群体均满足：

```text
筛选前 = 同 class 排除 + 无效 hold + 保留
保留 = 同 section/不同 class + 跨 section
```

同 class 排除对 strict-origin 群体影响很小：74 / 14,702，即 0.50%。
这与父 B 的主要否定结论一致：2020--2024 首次可观察 pair 的主要问题是
规模不足，不是同 class 高频重复。

## 4. 成员位置守恒与集中度

以下合计均是跨 pair 可重叠的 **member positions**。同一申请可以同时进入
多个 pair，因此不能把这些合计改称为唯一申请数、专利数或家族数。

| 群体/指标 | 筛选前 | 同 class 排除 | 排除占比 | 保留 |
| --- | ---: | ---: | ---: | ---: |
| 全部 / application positions | 5,649,902 | 2,009,740 | 35.57% | 3,640,162 |
| 全部 / follow-on positions | 5,575,492 | 2,007,630 | 36.01% | 3,567,862 |
| 全部 / recent positions | 2,811,124 | 983,441 | 34.98% | 1,827,683 |
| early / application positions | 1,881,488 | 786,796 | 41.82% | 1,094,692 |
| early / follow-on positions | 1,879,702 | 786,493 | 41.84% | 1,093,209 |
| early / recent positions | 1,237,157 | 532,770 | 43.06% | 704,387 |
| strict-origin / application positions | 31,422 | 175 | 0.56% | 31,247 |
| strict-origin / follow-on positions | 16,362 | 101 | 0.62% | 16,261 |
| strict-origin / recent positions | 29,526 | 158 | 0.54% | 29,368 |

全部 pair 中只有 2.79% 被排除，但这部分占 35.57% 的 application
positions；early references 中只有 16.87% 被排除，但占 41.82% 的
application positions。这不是守恒异常，而是同 class 大 pair 高度集中的
实证表现。

## 5. `G06F × G06Q` 与高频近邻 pair

`G06F × G06Q` 的完整筛选证据是：

| 字段 | 值 |
| --- | --- |
| 首次可观察申请日 | 1997-08-15 |
| Application positions | 87,452 |
| Follow-on positions | 87,451 |
| Recent positions | 61,369 |
| Recent share | 70.17% |
| 父 `pair_status` | `EARLY_LARGE_TRAJECTORY_REFERENCE` |
| 父 scale tier | `A` |
| 解析 class | `G06 × G06` |
| 关系 | `SAME_IPC_CLASS` |
| 筛选处置 | `EXCLUDED_SAME_IPC_CLASS` |
| 引用资格 | `NOT_EVALUATED_BY_PROXIMITY_FILTER` |

规模最大的 12 个父 early references 中，下列 11 个被排除：

| Pair | Application positions | 处置 |
| --- | ---: | --- |
| `G06F × G06N` | 92,865 | 排除 |
| `G06F × G06Q` | 87,452 | 排除 |
| `G06N × G06V` | 62,158 | 排除 |
| `G06T × G06V` | 45,015 | 排除 |
| `G06N × G06T` | 36,847 | 排除 |
| `G06N × G06Q` | 32,551 | 排除 |
| `G06F × G06T` | 29,840 | 排除 |
| `G06F × G06V` | 20,998 | 排除 |
| `G06K × G06N` | 15,739 | 排除 |
| `B29C × B29L` | 14,700 | 排除 |
| `G06Q × H02J` | 10,346 | 跨 section 保留 |
| `G06Q × G06V` | 10,027 | 排除 |

在所有同 class 排除中，`G06` 只包含 40 个 pair，却承载 488,096 个
application positions，占全部被排除 application positions 的 24.29%。同样高度
集中的还有 `A61`（271,658）、`C08`（194,995）、`H04`（160,572）和
`C12`（144,991）。

这些排除只表明两个 subclass 不满足本版跨 class 要求；不能由此推定它们
语义完全相同、技术距离为零或永远不应被作为比较项。

## 6. 保留集合的两级复核队列

保留结果不是一个直接可用的“专利域”清单，而是两个待复核队列：

1. 同 section、不同 class：13,686 个 pair，其中 487 个 early references。
   这一类显式标记 `RETAINED_SEMANTIC_REVIEW_REQUIRED`，例如
   `G06F × G16H`。
2. 跨 section：55,241 个 pair，其中 922 个 early references。这一类标记
   `RETAINED_CROSS_SECTION`，例如 `G06Q × H02J`。跨 section 也不是语义距离
   合格证，所有这类 pair 仍有 `downstream_semantic_audit_required=true`。

现有 18,735 条父语义复核样本没有重抽、扩样或改标：

| 样本分区 | 行数 | 占比 |
| --- | ---: | ---: |
| 同 class 排除 | 3,163 | 16.88% |
| 无效 hold | 0 | 0.00% |
| 保留合计 | 15,572 | 83.12% |
| 其中：同 section/不同 class | 5,373 | 28.68% |
| 其中：跨 section | 10,199 | 54.44% |

两个样本输出与父样本逐值守恒，排除样本也保留在审计链中，没有因为对
结论不利而消失。

但这里的“语义复核样本”是待复核队列，不是已完成的人工判定。真实产物中
18,735 条样本的 `human_review_label` 和 `human_review_rationale` 目前全部为
`NULL`；`G06F × G06Q` 的 11 条 origin/peak/recent 样本虽已全部分到排除侧，
其人工字段也同样为空。因此本结果可以说样本已完整保留并分区，不能说
retained pair 已经通过人工语义审计。

## 7. 本筛选不改变父科学状态

本版为父 ledger 的每一行追加 proximity 字段，但不改写：

- `pair_status`；
- `scale_tier`；
- origin 日期和组件历史状态；
- application、follow-on 和 recent 计数；
- support 状态；
- 父 `reason_codes` 和 `support_reason_codes`。

父 B strict 的 A/B/watchlist 仍然均为 0。“保留 68,927 个 pair”只表示它们
没有被本 proximity 门排除；其中绝大多数仍是父层的规模不足、成员近期性
失败、early reference 或 right-censored hold，不能改称为候选域。

| 保留行的父 `pair_status` | Pair 数 |
| --- | ---: |
| `IPC4_TRAJECTORY_SCALE_INSUFFICIENT` | 36,962 |
| `IPC4_TRAJECTORY_MEMBER_RECENCY_FAIL` | 29,988 |
| `EARLY_LARGE_TRAJECTORY_REFERENCE` | 1,409 |
| `IPC4_TRAJECTORY_RIGHT_CENSORED_HOLD` | 568 |

上表合计恰为 68,927，且没有任何新增 candidate 状态。

## 8. 为什么现在仍不能保证“整个域引用通常较低”

本筛选只读取 pair ledger 和固定语义样本，不读取任何 forward-citation
edge 或成熟引用窗口字段。九个 Parquet 输出的每一行都显式标记：

```text
citation_qualification_status = NOT_EVALUATED_BY_PROXIMITY_FILTER
```

要把“通常较低”变成可检验条件，应新建独立的 citation-gate 版本，至少在
看真实分布前冻结：

1. **事件级输入**：可解析的 citing--cited edges、文献/申请/家族标识映射和
   coverage 状态；
2. **固定暴露窗口**：只比较已拥有同等完整引用成熟期的成员，不把新近
   专利的未成熟零引用当成真低引用；
3. **预先声明的去重单位**：按文献、申请或专利家族之一计数，不在看结果
   后切换；
4. **同 cohort 基准**：与相同授权/申请年和可比技术分类的专利比较，不用
   原始引用数跨年份直接比；
5. **分布级而非全员级条件**：事先定义中位数、P75/P90、零引用占比和
   同 cohort 分位门。“通常较低”应是整个成员分布的联合约束，不是要求
   每一件专利都低引用；
6. **最小成熟样本与完整性门**：成熟成员数不足、edge 覆盖不全或 ID 无法
   解析时必须 HOLD，不能自动通过。

在上述输入和门槛尚未冻结、未运行之前，本项目只能说“已移除同 IPC
class 的结构近邻 pair”，不能说“已保证保留域的专利引用通常较低”。

## 9. Artifact 与 receipt 证据

最终 proximity run：

- run summary SHA-256：
  `770e7a324ed563e6f456222dab2b55ff38d12b4765c1687282357dfbfa8c20bb`；
- input digest：
  `0c6db83c5ce6ad8397c576753cdf5b57bbbac94f5fe360ab11f4c3b23ade3d7f`；
- artifacts digest：
  `000825d94ba91fdcad15979098978111edd89c97363a1b6086aa21477ba32e4f`；
- internal/sibling receipt SHA-256：
  `aebb302c5620057a80e32fc05b9e1f7d6625fdb70f633d8a86bc322255695eeb`；
- internal 与 sibling receipt 同 device、同 inode，且 hard-link count 为 2。

| Artifact | Rows | Bytes | SHA-256 |
| --- | ---: | ---: | --- |
| `pair-proximity-ledger.parquet` | 70,908 | 1,152,782 | `588f8c34f9dd974643314f9fddc15737fe45ade66d60dd6b615bfe81719575eb` |
| `same-class-excluded-pairs.parquet` | 1,981 | 67,094 | `6e9b7f0fc9b5182a767cb932d79e4984af0f891174f9fdd274820e526d639234` |
| `same-section-review-pairs.parquet` | 13,686 | 254,332 | `bd2103f07f704ff2a5605d2d8d41968e6ae0368592371c6f583ff605ad4fcc23` |
| `cross-section-retained-pairs.parquet` | 55,241 | 870,228 | `4c4282aa78cc336dc87a344a60382a29b3da6bab70b7d73dfe0eff13dde17553` |
| `retained-pairs.parquet` | 68,927 | 1,068,420 | `a8387db9b502cc5b29506bc01189b08558745629e5e393a198acd1ad72973fce` |
| `retained-early-references.parquet` | 1,409 | 57,820 | `4f6357c2d6b39ed7104acf62e80a83613f801be287d97c942598e573f682ffcb` |
| `retained-strict-origin-pairs.parquet` | 14,628 | 214,657 | `e27f197ec4949f343ddfeb3777ab212bc396a6962c62eb0b27d03896c01967a6` |
| `retained-semantic-review-sample.parquet` | 15,572 | 1,229,393 | `c0e30be7a1b40fd34d193ca0374bb1844bee465962bd78330739b01e581f0c29` |
| `excluded-semantic-review-sample.parquet` | 3,163 | 256,363 | `13825c0ec87e49451a922dc19f3789ef202892756c07b2d53d37e0b5be8f318b` |

全部真实 Parquet、summary 和 receipt 保留在 Git 外。公开仓库只保留方法、
代码、合成测试、路径脱敏报告和证据清单。

## 10. 验收与局限

本结果已通过：

- 15 项 proximity 聚焦单元/端到端测试；
- Ruff 静态检查、JSON 语法检查和 `git diff --check`；
- 父 summary、internal/sibling receipt、13 个父 artifact 闭集和两个科学行输入
  的固定身份校验；
- 全量 pair、early、strict-origin 和语义样本的行数与成员位置守恒；
- 当前结果的完整 completed-result revalidation：使用与 `--resume` 相同的校验
  路径重算输入绑定、artifact descriptor、分区和守恒。

`result-receipt.json` 是结果身份与内容锚点，不是 resume 事件日志；它不记录
谁在什么时间执行过 `--resume`。因此本报告只声明当前内容已通过完整再验证且
可重验，不把 receipt 解释成历史执行时间证据。

仍需保留的主要局限是：

1. 这是检查父 B 后新增的结构敏感性层，不能伪装成父 strict 筛选的
   pre-data 组成部分；
2. 同 class 是行政分类近邻，不是语义同义判定；
3. 不同 class 乃至跨 section 都不保证语义边界成立；
4. parent 是 final-snapshot retrospective trajectory，仍受 1985 左截断、
   2025.11 右删失和历史 IPC as-of 缺失影响；
5. member-position 合计可跨 pair 重叠，不是不重复专利或家族数；
6. 没有 event-level citation edge、成熟暴露窗口、family/priority 去重和覆盖完整性
   证据；
7. 机器可读样本的人工标签与理由全部为空，仍是待复核队列；
8. 未运行 DA 模型，未验证目标边界、转移收益或负迁移。

## 11. 决策建议

当前应将本版作为 B 的一个后验结构敏感性层：

- 同 class 排除已有效移除 `G06F × G06Q` 类大规模近邻组合；
- 同 section/不同 class 与跨 section 保留集合应分开处理，不应合并称为
  “技术距离足够大”；
- 保留的 1,409 个 early references 仍只是 comparator/语义审计对象，不能
  升级为 strict candidate target pools；
- 若研究目标是“整个域的专利引用通常较低”，下一步不应继续收紧
  IPC 字符距离，而应单独建立并预注册成熟引用分布门。
