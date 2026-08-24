# CNIPA 已完成生产包字段迁移试点 v0.4

## 结论

本试点已从 CNIPA IPDPS 的 B 类生产更新包 `20231003.zip` 中完成一个可复核的五分片结构探针。外层包的 13 个成员经安全清单验证后，5 个嵌套 ZIP 分别按规范化成员名排序，并固定抽取字典序第一条 XML。最终迁移得到 5 条授权文献、8 条授权时观察 IPC 和 42 条 B 著录引用边。

这一结果证明：此前美国版流程中的一部分“分析前数据契约”可以迁移到 CNIPA XML，包括申请级观察主键、授权文献时钟、结构化 IPC main-group 规范化，以及带明确未解析状态的原始 backward bibliographic citation edge。

这一结果不证明中国专利目标域已经产生。正式状态保持：

```text
raw_published = false
historical_universe_complete = false
citation_resolution_complete = false
screening_authorized = false
candidate_domain_claimed = false
```

## 已实际跑通的小量数据处理流程

这不是只在测试夹具上验证代码，而是已经对一个自然下载完成的 CNIPA B 生产包执行了以下处理链：

| 阶段 | 真实输入 | 已执行处理 | 实际输出 |
|---|---|---|---|
| 1. 完成包门 | B `20231003.zip`，538,904,464 bytes | 确认无 FileZilla 写句柄，用同一 no-follow 只读 FD 冻结前后身份和完整 SHA-256 | 可处理的单一源包身份；活跃包仍被排除 |
| 2. 外层清单 | 生产 ZIP 中央目录 | 检查 13 个成员的路径、重名、类型、加密、压缩方法、声明大小和压缩比 | 精确识别 5 个嵌套 ZIP；其余 8 项只登记、不展开 |
| 3. 选择性解压 | 5 个嵌套 ZIP member | 逐块读取，核对 CRC、实际 bytes 和 SHA-256，不调用 `extractall()` | 项目外 run 目录中的 5 个 nested ZIP，合计约 516 MB |
| 4. 固定取样 | 每个 nested ZIP 的安全 XML 清单 | 按规范化 POSIX member name 排序，每分片固定取第一条 XML，不根据内容、字段完整度或引用数挑样 | 5 条真实 CN/B 授权 XML |
| 5. 文献映射 | 5 条 `PatentDocumentAndRelated` | 提取标准申请号、授权公告号、申请/公告日、题名、摘要和日期一致性 | `documents.jsonl`，5 行 |
| 6. IPC 规范化 | XML 中的结构化 IPC 节点 | 由 section、两位 class、subclass 和 canonical main group 生成可变长 main-group；保留 version/office/source/raw text，不把 sequence 写成 I/N 角色 | `observed-ipc.jsonl`，8 行 |
| 7. 引用观察 | B XML 中的 `ReferencesCited` | 保留 backward bibliographic edge 和 sourceDB/srepPhase/sequence，不反转为前向引用，不将缺失节点写成 0 | `observed-citation-edges.jsonl`，42 行，全部 `UNRESOLVED` |
| 8. 发布前边界 | 三类 JSONL 与三层 provenance | 固定排序、行数、外键、清单和内容哈希 | 可供后续全包流式处理复用的初步数据契约 |

实际产物位于：

- `04-experiment/output/cnipa-production-migration-pilot-v0.4/documents.jsonl`
- `04-experiment/output/cnipa-production-migration-pilot-v0.4/observed-ipc.jsonl`
- `04-experiment/output/cnipa-production-migration-pilot-v0.4/observed-citation-edges.jsonl`
- `06-runtime/cnipa-production-migration-pilot-v0.4/extraction-receipt.json`
- `06-runtime/cnipa-production-migration-pilot-v0.4/production-sample-audit.json`

这条链的下一步不是继续加测试，而是在另一个已完成 B 包具备逐项远端 `path + SIZE + MDTM` 后，沿用同一完成包门和安全解包器，把“每分片 1 条结构探针”扩大为“分片内 XML 全量流式处理”。在历史 backfile 与 A/B 连接未完成前，仍不进入类对起源和候选域筛选。

## 数据身份与运行边界

- 源产品：`CN-PA-BIBS-ABSS-10-B`，中国发明专利授权公告标准化著录项目数据。
- 远端规范路径：`/CN/CN-PA-BIBS-ABSS-10-B_中国发明专利授权公告标准化著录项目数据/data/20231003/20231003.zip`。
- 冻结远端 SIZE：`538,904,464 bytes`。
- 本地完整文件 SHA-256：`75838671757ef211a5286cb752bce3462c96e5faf3460e17886644236dde0078`。
- 该 SHA-256 是下载后的本地内容身份，不是 CNIPA 发布方 checksum。
- 远端 MDTM 尚未冻结，因此该包仍没有发布到 `03-data/raw/`。
- 读取前后源文件保持设备号 `16777232`、inode `95025121`、大小和时间字段不变；运行时没有写句柄。原始 extraction receipt 保存了 device/inode；代码审查后又以同一 no-follow 单 FD 全哈希门追加 `source-reverification.json`，机器可读地保存前后 stat、父路径 identity 与两次 writer guard `PASS`，没有改写原 receipt。
- FileZilla 的其他 B 包继续在原项目外下载目录传输；本试点没有暂停、重排或接管队列，也没有读取凭据。
- 选择性解压位于项目外独立目录 `external-data/cnipa-production-migration-pilot-v0.4/`，不受 `codex-flow` rollback 管理。

## 确定性抽样

抽样规则为 `LEXICOGRAPHIC_FIRST_XML_PER_SORTED_NESTED_ZIP`：

1. 外层 ZIP 必须恰含 13 个冻结形状成员，其中 5 个是 `20231003-1-001.ZIP` 至 `20231003-5-001.ZIP`。
2. 所有成员先检查重复名、路径、文件类型、加密、压缩方法、声明大小与压缩比；不调用 `extractall()`。
3. 5 个嵌套 ZIP 按分片号处理，逐块写入独立项目外 runtime，并在读到 EOF 后核对 CRC、实际字节数和 SHA-256。
4. 每个嵌套 ZIP 再做同样的安全清单，并按规范化 POSIX 路径排序；固定选择第一条 `.XML`。
5. 不寻找“第一个能通过”“第一个含引用”或“字段最完整”的 XML。任一固定样本不符合 `country=CN`、`kind=B` 或根结构要求时，整次运行应停止。

这种规则使样本不依赖 ZIP 中央目录顺序，也避免为了得到理想结果而内容条件选样。5 件是分片平衡的结构探针，不是随机样本，不能用于估计字段缺失率或技术分布。

## 已迁移字段

### 授权文献

- 内部观察主键：`application_id_standard`。
- 展示文献：`grant_publication_id`。
- 事件日期：标准申请日和授权公告日；根 `datePublication` 与标准 PublicationReference 日期必须一致。
- `applType=10` 映射为 `legal_type=invention`。
- 保留授权时题名、摘要、XSD 版本、XML SHA-256 和三层 ZIP/XML provenance。
- `family_id_status=HOLD`，不把 PriorityDetails 冒充正式 family ID。

### IPC

IPC main-group 沿用美国版的结构化规范语义：

```text
section + zero-padded main class + subclass + canonical main group
```

例如生产记录中的 `H + 04 + N + 007` 规范为 `H04N7`，而不是截取固定六个字符。8 条 IPC 行均保留版本日期、生成机构、分类数据来源、原始文本和 subgroup。`sequence=1` 不被解释为 invention information 或主分类，因此全部保持 `ipc_role_status=UNKNOWN`。

### 引用

42 条结果只表示 5 条抽样 B XML 中实际出现的 backward bibliographic citation edge。它们保留 citing 申请/授权文献、cited country/document/kind/date、`sourceDB`、`srepPhase` 和 sequence，并统一标为：

```text
resolution_status = UNRESOLVED
citation_scope_status = OBSERVED_CNIPA_BIB_ONLY
```

本试点没有把 cited A/B 文献解析到申请，没有反转成正式前向引用，没有按申请对去重，也没有计算固定三年窗或零引用率。若某条 XML 没有 `ReferencesCited` 节点，文献状态应是 `NO_NODE_OBSERVED`，不能写成零引用。

## 五条生产样本的实际结果

| 分片 | 申请观察 ID | 授权公告 | IPC main-group | 观察到的 BIB 引用边 |
|---:|---|---|---|---:|
| 1 | `102015000163325` | `CN104751825B` | `G09G5`, `G07F19` | 8 |
| 2 | `102014000755750` | `CN104458524B` | `G01N15` | 9 |
| 3 | `102015000239946` | `CN104991563B` | `G05D1` | 10 |
| 4 | `102016000024296` | `CN106970895B` | `G06F17`, `G06F9` | 7 |
| 5 | `102014000804140` | `CN104717465B` | `H04N7`, `G06T5` | 8 |

42 条 observed edges 的 cited country 分布为：CN 34、US 3，DE、EP、JP、KR、TW 各 1。这只是 5 条确定性结构样本的描述，不是总体分布估计。

正式 release validator 还要求：源/run/抽样规则与五个 shard 身份精确匹配；正式行数精确为 5 条 documents、8 条 IPC 和 42 条 citation edges；三类行的 XML/nested/outer provenance 与所属 shard 一致；文献—IPC—引用外键一致；输出与 runtime 目录没有未知文件；三份 JSONL 的字节数和 SHA-256 与 receipt/audit 一致。该验证只读取项目内小型证据，不重新打开生产 ZIP。

receipt、audit 和 JSONL 是当前本地工作区内的无签名证据。validator 验证的是冻结标签、行级 provenance、外键、精确清单与内容哈希的自洽性；它不构成第三方防篡改或发布方签名证明，也不在验收时重新哈希项目外生产源。

发布器对正式路径执行 no-overwrite hard link。如果在链接后验证或并发发布阶段失败，它 fail closed 并保留已出现的正式文件，供显式检查或隔离；不在共享正式路径上做“先比较 inode、再按路径删除”的自动回滚，以避免误删并发所有者的文件。

## 不能从本试点推出的结论

- 当前 FTP 可见序列从 2023-10-03 开始，不是 1985—2025 历史底座，不能运行或解释“首次 IPC 类对”“组件成熟度”或年轻域起源。
- 5 条 XML 不是统计代表样本，不能报告字段完整率、年度覆盖率、技术类别比例或引用率。
- IPC `sequence` 不提供 PatentsView 的 I/N 角色；不能调用美国版起源角色门。
- cited publication 尚未解析为申请；不能计算前向引用、固定窗引用或零引用占比。
- 外层索引与全包 XML 的一一勾稽尚未执行，状态为 `index_binding_status=NOT_CHECKED`。
- A/B 阶段连接、family 去重、全包质量统计和正式 raw 发布均不属于本试点。

## 后续最小衔接

若继续，应先为自然完成的生产包补齐逐项远端 `path + SIZE + MDTM` 身份，并建立全包流式内容门。只有在历史 backfile、A/B 文献到申请连接、IPC 版本/角色和引用 resolution 均有独立验收后，才可建立新的中国版结构筛选规格；该规格必须与美国 `pilot-v0.1`、`recency-v0.2` 并列，而不能覆盖它们。
