# 基于单一主 IPC main group 的候选目标专利池识别报告 v0.1

日期：2026-08-31
状态：`EXPLORATORY_CLASSIFICATION_DEFINED_TARGET_POOLS_FOUND`

## 1. 结论

在中国专利社区数据库 1985--2025.11 快照中，使用“一个申请对应一个主
IPC main group”的 D1 边界，得到：

- A 级候选 16 个；
- B 级候选 3 个；
- watchlist 3 个；
- 合计 22 个分类定义的候选目标专利池，覆盖 40,214 个不重复申请；
- 其中 27,564 个申请位于 2020--2024 年近期 cohort。

这些对象可以作为 domain adaptation 的候选 target pools。它们不是 COM
识别出的技术域，不是自然技术本体，也没有被证明是 emerging technology
或一定能带来迁移学习收益。

## 2. 为什么更换边界

旧版本以两个 IPC6/main-group 的首次共现和后续复用定义结构候选，容易得到
规模较小的交叉集合。D1 改为单一主 IPC main group：

1. 只读取供应商字段 `IPC主分类号`；
2. 不使用完整 IPC 列表中的附加分类建立 membership；
3. 不用第一个 IPC token、序号或其他启发式补主分类；
4. 同一申请的全部保留 B/C 授权文献必须具有同一 filing date 和同一有效主
   main group；任一文献缺主分类或出现冲突，整个申请进入 HOLD；
5. 每个申请只计一次。

这种方法属于行政分类边界。它与 Jaffe（1986, *AER*）和 Miller、Fern、
Cardinal（2007, *AMJ*）使用分类坐标/分析边界的角色接近，但不把分类号当作
自然技术 ontology。当前数据没有 UPC/USPC/CPC 第二分类体系，因此不能称为
Singh、Triulzi、Magee（2021, *Research Policy*）意义上的 inverted COM。

## 3. 两个 newness 门

### 3.1 行政代码年份

使用 WIPO IPC 2025.01 scheme、validity、warning 与 concordance 文件：

- 当前 scheme 和 2025-01-01 validity 均须为 classifying entry `K`；
- 首次成为 `K` 不早于 2015-01-01；
- 首次 `K` 与当前连续 `K` 区间的起点必须一致；
- 2020 年后首次 `K` 另标为 `VERY_RECENT_2020_PLUS`。

WIPO warning 不再阻断当前分类池，但会产生 `lineage_status=HOLD`。2025.01
concordance 只是相邻版本 delta，未完成全历史 RCL 闭合，因此全部 22 个候选
均保留 `HISTORICAL_RCL_NOT_AUDITED`。代码年份只表示行政分类 vintage，
不能解释成技术诞生日期。

### 3.2 成员申请年份

- 近期 cohort：2020-01-01 至 2024-12-31；
- 至少 50% 的成员申请属于近期 cohort；
- filing date 早于该 main group 首次 classifying 日期的成员不超过 15%；
- 2025 filing 因数据截至 2025.11 且授权滞后，不进入主近期 cohort，但仍保留
  在成员表中并单独标记。

## 4. 严格敏感性与批准后的 operational 版本

| 版本 | WIPO warning | pre-code 上限 | A | B | Watchlist |
| --- | --- | ---: | ---: | ---: | ---: |
| 初始严格敏感性 | blocking | 10% | 0 | 0 | 0 |
| 批准后的 operational D1 | lineage HOLD，不阻断 | 15% | 16 | 3 | 3 |

严格版本为零的主要原因不是近期成员或规模全部不足，而是新设/重组 IPC main
group 几乎都会携带 WIPO revision warning。把 warning 作为当前分类池的硬失败
会与“优先较新分类号”的目标发生结构冲突。调整后仍保留 warning 和 RCL HOLD，
没有降低 2015 code-vintage、50% 近期成员或 A/B/watchlist 规模要求。

该调整是在观察严格 funnel 后完成，因此 operational 结果必须视为探索性，
不能包装成预注册 confirmatory 发现。

## 5. 候选清单

### 5.1 A 级候选

| IPC | WIPO 2025.01 标题（简写） | 首次 K | 全部申请 | 2020--2024 | 近期占比 | pre-code 占比 |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| `B60W60` | 自动驾驶道路车辆专用控制系统 | 2020 | 1,741 | 1,630 | 93.6% | 2.4% |
| `G16C60` | 计算材料科学 | 2019 | 1,727 | 1,434 | 83.0% | 2.5% |
| `G06N10` | 量子计算 | 2019 | 1,444 | 1,173 | 81.2% | 4.7% |
| `G16C20` | 化学信息学 | 2019 | 3,188 | 2,377 | 74.6% | 8.5% |
| `G06N20` | 机器学习 | 2019 | 2,516 | 1,811 | 72.0% | 10.1% |
| `G16H50` | 医疗诊断、模拟与医疗数据挖掘 ICT | 2018 | 6,628 | 4,557 | 68.8% | 7.9% |
| `B05B16` | 喷涂室 | 2018 | 1,903 | 1,269 | 66.7% | 10.7% |
| `G16H20` | 治疗或健康改善计划 ICT | 2018 | 2,335 | 1,517 | 65.0% | 7.6% |
| `G16H10` | 患者医疗/健康数据处理 ICT | 2018 | 1,698 | 1,099 | 64.7% | 10.7% |
| `G16H40` | 医疗资源、设施或设备管理 ICT | 2018 | 2,536 | 1,637 | 64.6% | 10.7% |
| `G16H30` | 医学图像处理 ICT | 2018 | 1,137 | 677 | 59.5% | 9.9% |
| `A61B34` | 计算机辅助手术及手术机器人 | 2016 | 4,489 | 2,877 | 64.1% | 4.1% |
| `F03D17` | 风力机监测、测试与诊断 | 2016 | 1,388 | 888 | 64.0% | 3.6% |
| `A23P30` | 食品成形或加工过程/设备 | 2016 | 1,222 | 764 | 62.5% | 6.2% |
| `F03D13` | 风力机装配、安装、调试与部件运输 | 2016 | 1,090 | 627 | 57.5% | 6.8% |
| `F03D80` | 其他风力机细节、部件与附件 | 2016 | 1,280 | 643 | 50.2% | 10.2% |

A 级共覆盖 36,322 个申请，其中 24,980 个属于近期 cohort。

### 5.2 B 级候选

| IPC | WIPO 2025.01 标题（简写） | 首次 K | 全部申请 | 2020--2024 | 近期占比 | pre-code 占比 |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| `G16C10` | 计算理论化学 | 2019 | 738 | 543 | 73.6% | 8.4% |
| `G16B40` | 生物统计、生物信息机器学习/数据挖掘 | 2019 | 998 | 716 | 71.7% | 12.0% |
| `A61B50` | 外科/诊断器械专用容器、覆盖件与支承物 | 2016 | 819 | 435 | 53.1% | 7.9% |

B 级共覆盖 2,555 个申请，其中 1,694 个属于近期 cohort。

### 5.3 Watchlist

| IPC | WIPO 2025.01 标题（简写） | 首次 K | 全部申请 | 2020--2024 | 近期占比 | pre-code 占比 |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| `G16H70` | 医疗参考资料处理 ICT | 2018 | 494 | 342 | 69.2% | 7.9% |
| `G16H15` | 医疗报告生成与传输 ICT | 2018 | 351 | 238 | 67.8% | 6.3% |
| `G16H80` | 医务人员/患者通信与协作 ICT | 2018 | 492 | 310 | 63.0% | 14.0% |

Watchlist 共覆盖 1,337 个申请，其中 890 个属于近期 cohort。

## 6. 对 domain adaptation 的使用建议

第一批优先可从 A 级中选择边界名称清楚、近期占比高、规模又足够的池：

1. `B60W60`：自动驾驶车辆控制，近期占比最高；
2. `G06N10`：量子计算；
3. `G16C60`：计算材料科学；
4. `G06N20`：机器学习；
5. `G16H50`：医疗诊断/数据挖掘，样本量最大；
6. `A61B34`：计算机辅助手术与手术机器人。

这只是 target-pool 数据可用性排序。source domain、标签支持、条件分布差异、
负迁移和模型收益仍须在后续实验中独立验证。多个 `G16H*` 池互相接近，适合做
相关目标域之间的稳健性比较，但不能仅凭分类邻近宣称存在知识流或因果迁移。

## 7. 数据链与守恒验证

- 源 RAR：21,248,741,044 bytes；SHA-256
  `d3064c31c9717e3fd01824bdfd7778bca52fc6a77ee2a3dd23281051be748f0f`；
- 41 个年度成员全部处理；
- 源逻辑记录 59,512,029，跳过 2 条嵌入表头，规范化输出 59,512,027；
- canonical 发明授权文献 6,879,963；
- 唯一有效主 IPC 文献 6,789,157；主 IPC HOLD 90,806；
- 进入 D1 ledger 的不同 main groups 7,147；
- 22 个目标池成员表有 40,214 行、40,214 个不同申请号、40,214 个唯一
  `(main_group, application_id)` 键；
- 每个目标池的成员行数均与 ledger 的 `application_count` 一致；
- code-vintage、member-recency、legacy-share 和 scale gate 违规数为 0；
- 使用完全相同的输入和代码执行 `--resume`，结果摘要一致。

关键运行摘要 SHA-256：

| Artifact | SHA-256 |
| --- | --- |
| source manifest | `f24f658d49f28569f84c8737329c195a78da6aabc11dcd5291dae9bddc4bad5d` |
| normalization summary | `823f19ee00f1559f7b8b159156b7ab8cd43b421b783679ba235fad8cadbbc92c` |
| code-bound global summary | `389c9d1ba53d35afd8ccb45772378d853178f501f763c2bb840b2fe3c96117a8` |
| code-bound global parent receipt | `5f4fe3cd4dbea9db4ccb19d07aa604588eeab8e0d5d5e9dda403f74ca3310b2a` |
| approved D1 run summary | `029cb7190e9558932bfa2c30e224a92bf62ccc804677355d15ce1fd7153a5a19` |
| approved D1 parent receipt | `dc4d928058f61f968782a092d4456ae83e0f38d7d115747c440c50de8349a06d` |
| strict sensitivity run summary | `691d50e535379fe41c5306290417157c2fff910c8c43e379e60219c5eb4862a2` |
| strict sensitivity parent receipt | `264562926f5971d512182ff7648bccd1d0b6ec840cea71a1bab2438d0ac6ae2f` |

生成数据、WIPO ZIP、DuckDB 临时文件和成员 Parquet 均保留在 Git 之外。
仓库只公开方法、代码、测试、规格和本报告。

## 8. 不能越过的边界

1. `IPC主分类号` 是供应商字段，缺少官方赋值动作时间和角色元数据；
2. 当前 IPC 可能包含历史重分类，pre-code 比例只能暴露部分后见结构；
3. 全历史 RCL、family/priority、稳定申请人 identity 和逐条 citation edge 未闭合；
4. 行政代码较新不等于技术较新；成员较新不等于 emerging；
5. 本轮没有运行 domain-adaptation 模型，22 个池是可供实验的 target pools，
   不是模型收益结论。
