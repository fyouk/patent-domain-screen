# IPC4 共现放大了成熟交叉集合，但没有形成更大的严格近期候选集

日期：2026-09-01

版本：`cn-ipc4-cooccurrence-trajectory-sensitivity-v0.1`

权威严格运行：`ipc4-cooccurrence-trajectory-strict-v0.2`
状态：`NO_IPC4_TARGET_POOL_PASSES`

## 1. 直接结论

备选方案 B 的严格结果是否定的：**IPC4×IPC4 同申请共现轨迹没有形成比
原 main-group pair 或 D1 更大的“近期起源” domain-adaptation 候选目标集。**

- A 级候选：0；
- B 级候选：0；
- watchlist：0；
- 严格候选成员：0；
- 2020--2024 年首次可观察的 pair 共 14,702 个，但规模最大的 pair 只有
  109 个不重复申请，低于冻结 watchlist 的 200 个总申请门槛；
- 2020 年前首次可观察、同时具有较大规模和较高近期占比的
  `EARLY_LARGE_TRAJECTORY_REFERENCE` 有 1,695 个。它们是成熟分类交叉集合，
  不是近期候选。

因此，IPC4 粗化确实把很多 pair 的成员规模放大到数百、数千乃至数万件，
但同时把首次可观察时点大幅推早。它解决了“太小”的一半，却失去了本方案
保留的“近期首次共现轨迹”条件。这个结果只能解释为分类共现轨迹的负向
敏感性证据，不能解释为没有新兴技术，也不能把 1,695 个早期参考改称候选。

本轮没有运行数据驱动的 post-hoc 宽松版。若把规模门槛降到
`100/50/50`（总申请/后续申请/近期申请），只会新增 1 个 109 件的 pair；降到
`50/25/25` 也只新增 8 个 52--109 件的 pair。它们仍小于 D1 watchlist 的
200 件下限，不能回答“是否形成更大的目标集”，所以没有用较低门槛制造一个
非空结论。

## 2. 方法定位与不可越过的解释边界

本版本是 **Pezzoni-inspired sensitivity variant**。它只借用了“首次观察到
一个分类组合，后续专利复用该组合形成轨迹”的有限思想。Pezzoni、Veugelers
和 Visentin（2022）把新组合的首次使用定义为轨迹起点，并追踪后续复用；
本版本改变了法域、分类粒度、计数单位、时间窗、申请折叠和门槛，因此不是
原方法复现。论文信息见
[How fast is this novel technology going to be a hit?](https://doi.org/10.1016/j.respol.2021.104454)。

IPC 的层级是 section、class、subclass、main group 和 subgroup。这里的 IPC4
指结构化 subclass，例如 `G06N`；它由合规 main group（例如 `G06N20`）解析
得到，不是字符串盲截断。WIPO 对 IPC 层级的说明见
[International Patent Classification FAQ](https://www.wipo.int/en/web/classification-ipc/faq)。

本版本也不是 COM：数据只有一个行政分类体系，没有用两个独立分类体系做
inverted COM。所有 full-IPC role 字段在输入中均为 `NULL`，所以输出只称为
**classification-set co-occurrence**，不称为 inventive/main IPC 共现。

允许报告的内容只有：

- 分类 pair 的首次可观察申请时点；
- 按申请日年份计算的复用轨迹；
- 申请级去重后的成员规模和 2020--2024 近期规模/占比；
- same-grant 与 cross-grant-union-only 支持构成；
- 固定、可复核样本中的语义异质性。

不得把结果称为新兴技术域、自然技术域、COM domain、全球技术起源、历史
as-of IPC 状态、独立发明/专利族数量或已证明能提升 DA 的目标域。

## 3. 观察单位、pair 和冻结门槛

输入只使用外部 code-bound `global-bound-v2` 的：

- `canonical-grants.parquet`；
- `patent-ipc.parquet`。

没有重新读取、解压或复制 1985--2025.11 RAR。每个申请的 retained
`B/B1/B2/C...` 授权文献必须具有唯一、无冲突的申请日。每个授权先形成有效
IPC subclass 集合，再在申请内跨 retained grants 求 union，最后构造
`code_a < code_b` 的无序 pair。同一申请在同一 pair 中只计一次。

若至少一个 retained grant 同时含两项 subclass，成员标为 `SAME_GRANT`；只有
跨 grant 的申请 union 才含两项时标为 `CROSS_GRANT_UNION_ONLY`。真实严格结果
中后者为 0，因此本次 5,649,902 条 pair-membership 没有被跨 grant union
额外放大。

严格门槛在查看 B 真实结果前冻结：

| 门 | 冻结条件 |
| --- | --- |
| 起源 | 首次可观察申请日为 2020-01-01 至 2024-12-31 |
| 组件历史 | 两项 subclass 在 pair 起源前均至少有 3 个完整日历年和 30 个不重复申请 |
| 近期 cohort | 2020-01-01 至 2024-12-31，近期成员占比至少 50% |
| A | 总申请 >=1,000；follow-on >=500；近期申请 >=500 |
| B | 总申请 >=500；follow-on >=250；近期申请 >=250 |
| Watchlist | 总申请 >=200；follow-on >=100；近期申请 >=100 |

2025 年成员进入总量、follow-on 和年度轨迹，但不进入主要近期 numerator；
2025 年首次出现的 pair 进入 right-censored hold。

## 4. 真实数据链与工程守恒

最终运行使用 6,879,963 个 eligible canonical grant applications 和
10,830,766 条 application-subclass memberships，形成 70,908 个不同 IPC4
pair、5,649,902 条申请级 pair memberships。

| 检查 | 真实结果 |
| --- | ---: |
| Eligible applications | 6,879,963 |
| Applications with at least one valid IPC subclass | 6,867,658 |
| Application-subclass memberships | 10,830,766 |
| 每申请最大 subclass 数 | 48 |
| 预估申请级 pair memberships | 5,649,902 |
| 实际申请级 pair memberships | 5,649,902 |
| 预估 grant-level pair rows | 5,649,902 |
| 实际 grant-level pair rows | 5,649,902 |
| 申请/授权 pair 容量上限 | 各 50,000,000 |
| Capacity status | `PASS` |
| 无 pair 的 eligible applications | 4,113,049 |
| Metadata holds | 0 |
| Paired application IPC coverage limitations | 0 |
| Cross-grant-union-only memberships | 0 |
| IPC4 parse holds | 2 |

两条 parse hold 均来自同一申请的 `C00C5` / `C00C15`。class `00` 不符合
结构化 IPC class `01--99`，因此被保留为 hold，没有截成伪 subclass。

工程 preflight 同时冻结每申请最多 64 项 subclass、申请 pair 与 grant pair
各最多 50,000,000 行、DuckDB 6 threads/8 GB memory/80 GB temp ceiling，并在
pair materialization 前检查可用磁盘。最终实际值远低于上限；运行后重新核验
了输入 Parquet、global summary/receipt、代码、方法、spec、`pyproject.toml`
和 `uv.lock`，随后才发布结果。

最终 13 个 Parquet、run summary、内部 receipt 和 sibling receipt 均保留在
Git 外。内部与 sibling receipt 为同一 hard link；第二次 `--resume` 对所有
artifact rows/schema/bytes/hash 和摘要计数完成了重算验证。

## 5. 严格起源窗的漏斗与 near-miss

| 状态 | Pair 数 |
| --- | ---: |
| `IPC4_TRAJECTORY_SCALE_INSUFFICIENT` | 37,501 |
| `IPC4_TRAJECTORY_MEMBER_RECENCY_FAIL` | 31,144 |
| `EARLY_LARGE_TRAJECTORY_REFERENCE` | 1,695 |
| `IPC4_TRAJECTORY_RIGHT_CENSORED_HOLD` | 568 |
| A/B/Watchlist | 0 |

2020--2024 严格起源窗共有 14,702 个 pair。其中 14,671 个通过 component
history，14,673 个通过 recent-share，14,642 个同时通过这两门；**通过规模门
的 pair 为 0**。严格起源 pair 的总申请数中位数为 1，P90 为 4，P95 为 6，
P99 为 14。

规模最大的 8 个 strict-origin near-miss 为：

| Pair | 首次可观察 | 总申请 | Follow-on | 近期申请 | 近期占比 | 失败原因 |
| --- | --- | ---: | ---: | ---: | ---: | --- |
| `H01B × H10F` | 2020-10-22 | 109 | 108 | 87 | 79.82% | 规模不足 |
| `B82Y × H10F` | 2020-03-19 | 73 | 72 | 57 | 78.08% | 规模不足 |
| `A61L × G06V` | 2020-04-15 | 69 | 68 | 63 | 91.30% | 规模不足 |
| `G01M × G16C` | 2020-01-22 | 68 | 67 | 45 | 66.18% | 规模不足 |
| `C02F × G06V` | 2020-09-29 | 67 | 66 | 55 | 82.09% | 规模不足 |
| `A01G × G16Y` | 2020-01-03 | 59 | 58 | 56 | 94.92% | 规模不足 |
| `G08B × G16C` | 2020-05-29 | 58 | 57 | 45 | 77.59% | 规模不足 |
| `B01D × H04Q` | 2020-03-25 | 52 | 51 | 52 | 100.00% | 规模不足 |

最接近 watchlist 的 `H01B × H10F` 仍缺 91 个总申请和 13 个近期申请。降低
门槛到 `100/50/50` 只会得到这一项；降低到 `50/25/25` 才得到上述 8 项。
这些集合没有比 D1 更大，因此没有另跑 post-hoc 结果。

## 6. 早期大规模轨迹参考

1,695 个 early references 按同一规模 tiers 分布如下。`pair memberships` 是
跨 pair 的成员行总和；同一申请可以属于多个 pair，不能解释成唯一申请并集。

| Tier | Pair 数 | Pair memberships 合计 | 单 pair 最大规模 |
| --- | ---: | ---: | ---: |
| A | 348 | 1,318,465 | 92,865 |
| B | 365 | 256,559 | 997 |
| Watchlist | 982 | 306,464 | 499 |
| 合计 | 1,695 | 1,881,488 | 92,865 |

规模最大的 12 项为：

| Pair | 首次可观察 | 总申请 | 近期申请 | 近期占比 |
| --- | --- | ---: | ---: | ---: |
| `G06F × G06N` | 1999-12-03 | 92,865 | 71,373 | 76.86% |
| `G06F × G06Q` | 1997-08-15 | 87,452 | 61,369 | 70.17% |
| `G06N × G06V` | 2011-01-31 | 62,158 | 52,057 | 83.75% |
| `G06T × G06V` | 1994-08-04 | 45,015 | 36,569 | 81.24% |
| `G06N × G06T` | 2002-11-08 | 36,847 | 29,386 | 79.75% |
| `G06N × G06Q` | 2005-09-20 | 32,551 | 24,579 | 75.51% |
| `G06F × G06T` | 1987-07-13 | 29,840 | 19,888 | 66.65% |
| `G06F × G06V` | 1985-04-01 | 20,998 | 16,565 | 78.89% |
| `G06K × G06N` | 2000-01-13 | 15,739 | 9,309 | 59.15% |
| `B29C × B29L` | 1986-03-12 | 14,700 | 7,477 | 50.86% |
| `G06Q × H02J` | 2005-09-13 | 10,346 | 7,580 | 73.27% |
| `G06Q × G06V` | 2005-09-13 | 10,027 | 8,064 | 80.42% |

这些规模说明 IPC4 能形成大集合，但它们的首次可观察时点均早于 2020 年。
“成员近期很多”与“pair 近期首次出现”是不同命题，不能互相替代。

## 7. 代表成员与语义异质性

机器输出为全部 1,695 个 early-reference pair 生成了 18,735 条固定、分层、
无放回语义复核样本：`ORIGIN` 1,785 条、`PEAK_FOLLOW_ON_YEAR` 8,475 条、
`RECENT` 8,475 条。样本包含申请日、support mode、代表授权号和标题，并以
固定 seed 的 SHA-256 排序。

对规模最大的 12 个 pair 做标题级人工复核，共 132 条（每 pair 为
origin 1 + peak 5 + recent 5），得到：

- `MIXED_OR_MULTIPLE_THEMES`：7；
- `COHERENT_WITHIN_PAIR_THEME`：5；
- `APPARENTLY_UNRELATED`：0；
- `TEXT_INSUFFICIENT_HOLD`：0。

| Pair | 判断 | 代表性样本与异质性说明 |
| --- | --- | --- |
| `G06F × G06N` | Mixed | 从神经网络训练延伸到多组学、机床优化、歌词生成和 LLM 问答，方法共同但应用跨度大。 |
| `G06F × G06Q` | Mixed | 同时出现供应链/客户分析、泥沙估算、农业根系和能源设备诊断。 |
| `G06N × G06V` | Coherent | 主要是机器学习驱动的视觉、影像、遥感和识别；应用场景仍较宽。 |
| `G06T × G06V` | Coherent | 从图像平滑延续到检测、分割、跟踪和质量评价。 |
| `G06N × G06T` | Coherent | 主要是 AI 图像处理、检测、成像和生成。 |
| `G06N × G06Q` | Mixed | 运输、环保、采矿、农业、能源和知识图谱仅由“智能预测/决策”弱连接。 |
| `G06F × G06T` | Mixed | 图形/影像计算与一般科学计算、工程设计混合。 |
| `G06F × G06V` | Mixed | 视觉识别与泛信息处理、场景设计、IoT 控制混合。 |
| `G06K × G06N` | Mixed | 模式识别、任务预测、工业监测和传感检测并存。 |
| `B29C × B29L` | Coherent | 10/11 条围绕塑料/复合材料成型；origin 的热力除氧标题明显偏离。 |
| `G06Q × H02J` | Coherent | 电力/能源系统监控、调度、预测和容量配置较一致。 |
| `G06Q × G06V` | Mixed | 视觉管理与供应链、订单、保险、火灾、洪涝、农业监测混合。 |

这个人工审计是对 top-12 固定样本的边界复核，不是对全部 1,695 个 pair 的
异质性发生率估计。即使判断为 coherent，也只表示样本在方法族或应用主题上
相对一致，不证明自然技术域。`B29C × B29L` 的异常 origin 还提示：最终快照
IPC 可能把后来分类结构投射到早期申请，first observable 不能当作真实历史起源。

## 8. 与原 pair 和 D1 的分开比较

| 版本 | 单位与边界 | 严格近期结果 | 大规模非严格/operational 结果 | 证据边界 |
| --- | --- | ---: | --- | --- |
| 原 full-IPC main-group pair | canonical grant；同一 grant 内 main-group 无序 pair | young=0；watchlist=0 | `EARLY_DOMAIN_NOW_MATURE`=2,291；6,626,450 个可重叠 pair-grant positions | 本轮用同一 `global-bound-v2` 真实 rerun；旧 summary 无 code/lock binding、无 rows/schema descriptor、无独立 receipt，证据强度低于 B/D1 |
| D1 strict | distinct application；一个 `IPC主分类号` main group | A/B/watchlist=0 | 无 | WIPO warning blocking、pre-code 上限 10%；summary/receipt 完整绑定 |
| D1 approved operational | distinct application；一个主 main group，池之间互斥 | 不使用 pair 起源 | A=16、B=3、watchlist=3；22 池、40,214 个不重复申请、27,564 个近期申请 | post-hoc operational，warning 改为 lineage HOLD、pre-code 上限 15%；不能称新兴技术域 |
| B strict | distinct application；full IPC 的结构化 subclass pair；池可重叠 | A/B/watchlist=0 | early references=1,695；跨 pair memberships 合计 1,881,488 | 最终快照 retrospective trajectory；严格 receipt/13 artifacts/重算 resume 完整绑定 |

原 main-group pair 和 B 都得到“近期大 pair 为 0、早期大 pair 很多”的形态。
D1 是当前唯一得到非空、足够大 target-pool 集合的版本，但它通过改变边界为
单一主 main group 获得规模，不保留 pair 首次共现轨迹。三者同时改变了粒度、
IPC 字段、文献/申请单位、跨 grant 处理和成员排他性，所以差异不能因果归于
“只把 IPC6 改成 IPC4”。

## 9. 完整候选集合与代表性输出

严格候选集合为：

```text
A = ∅
B = ∅
WATCHLIST = ∅
```

对应的 `selected-pairs-a.parquet`、`selected-pairs-b.parquet`、
`selected-pairs-watchlist.parquet` 和 `application-members.parquet` 均为
schema-valid 0-row artifacts。代表性成员与语义复核材料来自明确标记为
`EARLY_LARGE_TRAJECTORY_REFERENCE` 的 comparator，不得移入候选清单。

## 10. Artifact 与 receipt 证据

最终 B run summary：

- SHA-256：`7f7e993616a826a2b648440528f932e91dbad7021ec8086e5a57d0cdf6625fd4`；
- input digest：`55c9ea3e38a3db4186e40d19ad0036ac84697474beacb849b32402af7735b353`；
- artifacts digest：`9b7bf199357fd2f4c783c8f7574b114880d7491dbe6124ff19a0aa7111a404f2`；
- internal/sibling receipt SHA-256：
  `2c822c75746e215585bab137106480ee206a109fc3adf963d361fb7ff5a04be9`。

| Artifact | Rows | Bytes | SHA-256 |
| --- | ---: | ---: | --- |
| `capacity-preflight.parquet` | 1 | 4,138 | `ac1ca99aa4680ab990dbb249e83e1fa2db363714fdeafd0dd34ec6629715fc33` |
| `pair-stats.parquet` | 70,908 | 895,125 | `7bc4743b5e05a8c0070e34109ac633ed22e35dcdf318bbacfc1d3c80db912e4c` |
| `pair-gate-ledger.parquet` | 70,908 | 1,112,807 | `6a7e08657125baf3febcdc98b270a824f8f8bcdd041554a185c7ee53efcb02f2` |
| `annual-trajectory.parquet` | 35,754 | 145,116 | `62a7d676fda9f6506f7d95909437981c70f0eb3944c84ae40acaf753f7ae3fbf` |
| `selected-pairs-a.parquet` | 0 | 870 | `026ad2d5123ec73ab10c3351632d6363fed92756db6b34c5ac4a520dccb4dd00` |
| `selected-pairs-b.parquet` | 0 | 870 | `026ad2d5123ec73ab10c3351632d6363fed92756db6b34c5ac4a520dccb4dd00` |
| `selected-pairs-watchlist.parquet` | 0 | 870 | `026ad2d5123ec73ab10c3351632d6363fed92756db6b34c5ac4a520dccb4dd00` |
| `early-large-trajectory-reference.parquet` | 1,695 | 51,334 | `a473314b150a4cd3acacdf302cb69118a473f931fa8bdfd9364d9d688737a0e4` |
| `application-members.parquet` | 0 | 539 | `6d400f26a0db005ee84380daad984f9cc0e3082f63cc72138fb75f30e7cd190e` |
| `pair-support-audit.parquet` | 1,695 | 15,230 | `eb48babd40246f03c93804cfd537271fd5794935476704dcaab4fcff14db4c02` |
| `semantic-review-sample.parquet` | 18,735 | 1,308,716 | `2450239919f8df07a646029aec35dd972a33fcd592ca749aea56f67d89ebb329` |
| `application-holds.parquet` | 4,113,049 | 139,530,054 | `b3e43b3cc28db96c43d33e45a72e63525bad1d1b1f81609df5ad0a59da0ac484` |
| `ipc-parse-holds.parquet` | 2 | 876 | `0d48cabb0144e3b8031dd3fde33714a302feb990d29f07472d06387268b51b28` |

Run summary 绑定了上述每个 artifact 的规范化路径、bytes、SHA-256、rows 和
完整 Arrow schema。表中只为可读性重复 rows/bytes/hash；schema 以 machine
summary 为准。

Comparator 关键身份：

- D1 approved-v5 summary：
  `029cb7190e9558932bfa2c30e224a92bf62ccc804677355d15ce1fd7153a5a19`；
  receipt：`dc4d928058f61f968782a092d4456ae83e0f38d7d115747c440c50de8349a06d`；
- D1 strict-v5 summary：
  `691d50e535379fe41c5306290417157c2fff910c8c43e379e60219c5eb4862a2`；
  receipt：`264562926f5971d512182ff7648bccd1d0b6ec840cea71a1bab2438d0ac6ae2f`；
- 原 main-group pair comparator summary：
  `a90bf583d59369bfc90d5337357733d72a5da8954d536bcab878370c07019354`。

## 11. 完整限制

1. 数据是 final snapshot，不是历史 as-of IPC assignment；后来重分类可能投射
   到早期申请。
2. 1985 左截断使早期 origin 只能解释为“当前数据中的首次可观察”，不是全球
   或真实技术起源。
3. 2025.11 快照与授权滞后造成右删失，近期申请规模尤其可能被低估。
4. full-IPC role 为空，不能区分 inventive/additional，也不能把分类共现称为
   主发明构成。
5. 同一申请可能属于多个 IPC4 pair；early membership 合计不可当作唯一申请数。
6. 没有 family/priority 折叠、历史 IPC concordance、稳定申请人 identity 或
   event-level citation edge。
7. 语义人工判断只覆盖 top-12 固定标题样本；标题不能替代全文边界验证。
8. 结构化 pair 规模和近期性不是自然域、emergence 或模型适配性的验证。
9. 本轮没有运行 DA 模型，没有检验 source-target 相关性、标签支持、负迁移或
   held-out 性能。
10. 原 main-group pair comparator 的旧运行链没有 B/D1 同等级的 code/lock、
    rows/schema 和独立 receipt 绑定，只能作为较弱的结构对照。

## 12. 建议

当前不应把 B 版本升级为 DA target-pool 来源。更稳妥的处理是：

- 继续把 D1 approved operational 的 22 个单一主 main-group 池作为后续 DA
  实验候选；
- 把 B strict 保留为负向敏感性和方法稳健性证据；
- 把 1,695 个 early references 用作成熟分类交叉、语义异质性或负迁移对照，
  不把它们写进“近期候选”清单；
- 若未来研究问题改为“寻找当前规模大且近期活跃的 pair pools”，应另建一个
  预注册版本，明确放弃“近期首次共现”构念，而不是在本 strict 结果后继续
  下调门槛。
