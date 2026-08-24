# CNIPA 官方 A/B 著录数据获取规格 v0.2

## 1. 本里程碑的决定

本里程碑把中国结构试点的主数据路线从社区 CSV 切换为国家知识产权局知识产权数据资源公共服务系统（IPDPS）的官方批量数据。当前只冻结公开目录、手册、样例、网络路径和账号交接；不把公开样例写成生产全库，也不在尚未见到登录后 FTP 目录时虚构历史包、字节数或校验码。

首批生产获取范围只包括：

1. `CN-PA-BIBS-ABSS-10-A`：中国发明专利申请公布标准化著录项目数据；
2. `CN-PA-BIBS-ABSS-10-B`：中国发明专利授权公告标准化著录项目数据。

全文文本 A/B、法律状态、全文图像、实用新型和外观设计暂不进入首批。候选产生后，如标题和摘要不足以做边界审计，再定向补取授权全文文本；需要“当前有效权利”口径时，再建立法律状态敏感性版本。

## 2. 目标快照与观察单位

- 目标账本边界：`2025-12-31`。这是一个待生产目录核验的目标，不表示 FTP 已确认提供该日以前的完整历史。
- 主观察单位：截至目标边界已经授权公告的中国发明专利申请。
- 内部主键：规范化的 `application_id_standard`。
- 展示主键：B 文献的 `grant_publication_id`。
- B 包定义授权观察宇宙；A 包补申请公布阶段、申请—授权连接以及被引 A 文献到申请的映射。
- 同一申请的 A、B、更正文献不能分别计作多件发明。

## 3. 分类和文本

IPC 从 XML 的 `ClassificationIPCR` 结构读取，并保留：

- `IPCVersionDate`
- `Section`
- zero-padded `MainClass`
- `Subclass`
- canonical `MainGroup`
- `Subgroup`
- `GeneratingOffice`
- `ClassificationDataSource`
- 原始 `base:Text`

项目用 `Section + MainClass + Subclass + MainGroup` 构造 IPC main-group，不做固定长度字符串截断。B 阶段值先命名为 `observed_ipc_at_grant`。样例中的 `sequence=1` 不自动解释成“主分类”，也不自动构造 PatentsView 的 I/N invention-information 角色。

首轮语义边界使用 B 著录包的标题与摘要。A/B 文本差异保留，不先跨阶段覆盖。

## 4. 引用边

A/B 手册均列出 `ReferencesCited`，B 官方样例实际包含：

```text
ReferencesCited
└── Citation
    └── ApplicationCitation
        └── PublicationReference
            └── cited country / document number / kind / date
```

因此首轮从 B 文献提取 backward citation edge，以 citing B 的授权公告日作为候选引用事件日，再将边反转得到 focal 申请的前向引用。进入固定三年窗前必须先完成：

- 按年审计 `ReferencesCited` 非空率和结构变化；
- A/B 阶段引用的重复率；
- cited 文献号、kind 与日期缺失率；
- standard/original 双表示去重；
- cited A 文献到申请、再到 B 授权文献的连接率；
- 国内/国外引用分布；
- `srepPhase` 值域和制度含义；
- 引用专利与非专利文献分流。

在这些审计通过前，指标只能叫 `observed_cnipa_bib_citations`，缺失引用不能写成零引用。

固定三年窗的预冻结式为：

```text
focal_grant_date < citing_grant_date <= focal_grant_date + 3 calendar years
```

只有 `focal_grant_date + 3 years <= snapshot_cutoff` 的成员进入完整窗分母；未成熟成员不能当成零。

## 5. 同族和优先权

官方著录结构有 `PriorityDetails`，但没有已证明可用、版本化的 `family_id`。优先权链不等于 DOCDB simple family 或 INPADOC extended family。因此：

- 首轮可以保留优先权明细；
- 不得声称已经同族去重；
- 申请级规模与未来 family-level 规模必须分开报告；
- 若正式分析需要同族口径，另接 PATSTAT、Lens 或经审计的 family 数据并从起源、成员、引用到排名全链重算。

## 6. 网络与账号边界

用户保持 VPN 在线并使用智能路由。本机已对 IPDPS 门户执行 1 字节请求，实际本地地址为 `192.168.1.11`、远端为中国公网地址、系统路由为 `en0`。4 个 FTP 控制端点也从 `en0` 建连并返回 `530 AUTH_REQUIRED`。

这只证明门户和 FTP 控制链路直连，不证明被动 FTP 的生产数据连接直连。登录后对实际远端文件还必须验证：

1. 控制连接和被动数据连接的真实本地/远端地址；
2. 两者的系统路由均为 `en0`；
3. `SIZE`、`MDTM`、被动模式和 `REST` 续传能力；
4. 1 字节或最小文件数据通道预检不会转入 `utun*`；
5. 新远端 IP 未经核验时立即停止。

网页登录状态、Cookie、身份证号、手机号、短信验证码、用户名和密码均不得进入项目文件或命令行。Chrome 只读核验已经确认登录态、A/B 目录项和 4 个 FTP 主机可见；没有读取或导出浏览器认证材料。

## 7. 登录后生产 FTP 的冻结门

必须先枚举、后下载。对 A/B 分别记录：

- 远端服务器、目录和数据编号；
- 是否有全量基线、历史 backfile 和增量目录；
- 最早/最晚可用日期；
- 远端文件名、`SIZE`、`MDTM`、总文件数和总字节数；
- 发布方是否提供 CRC/MD5/SHA-256；
- DTD/XSD 版本与变更说明；
- 远端索引与实体包的对应关系；
- 下载中同名对象是否会变动。

如果没有发布方 checksum，则生产合同必须明确写成“远端 path + SIZE + MDTM + 目录清单冻结，下载后计算本地 SHA-256”，不得把本地哈希冒充发布方哈希。

官方“更新数据”表述不能自动证明提供 1985—2025 全历史。登录后的实际目录跨度是独立 fail-closed gate；若只能取得近期增量，本路线不能单独构造完整历史起源宇宙。

## 8. 完整性和内容验收

生产包下载后，至少执行：

- 远端 `SIZE` 与本地字节数一致；
- 发布方 checksum（如有）和本地 SHA-256；
- 外层/内层 ZIP 中央目录、路径穿越、symlink 和解压膨胀检查；
- 索引声明的路径与实体 XML 一一对应；
- 包日期、根 XML `datePublication`/`dateProduced` 相容；
- 记录数、实体 XML 数、去重文献数勾稽；
- XML 流式解析，不把全库装入内存；
- `xsdVersion` 年度分布；
- A/B 年×kind 数量与 CNIPA 2025-12-31 权威文档对账；
- 申请号合法率、B→A 连接率、IPC/题名/摘要缺失率、引用覆盖率。

只有完整校验通过的生产文件才从 `06-runtime/*.part` 原子 no-replace 发布到新的生产 raw 目录。当前公开手册与样例 raw 目录不是生产数据目录。

## 9. 当前停止条件

本 onboarding 里程碑完成于：公开证据包、字段口径、网络证据、登录态和生产 FTP 验收清单均冻结，并由用户确认本人已完成注册和协议接受。随后建立独立 `cnipa-official-acquisition-v0.3` 任务冻结远端生产清单并下载，不在本任务中提前承诺全量获取成功。
