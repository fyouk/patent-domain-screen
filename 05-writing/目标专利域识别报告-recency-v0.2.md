# 目标专利域识别报告：recency-v0.2 冻结联合门结果

报告日期：2026-08-09
数据快照：2024-12-31
规格：`recency-v0.2`

## 一、结论

本轮运行的正式结论是 **`NO_RECENT_TARGET_FOUND_UNDER_RECENCY_V0.2`**。在冻结的结构门、固定一年引用数值门、IPC 版本与起源角色门以及语义边界门组成的联合协议下，没有类对完成全部晋级条件；`selected_target` 因而为空，`RECENT_NUMERIC_PASS` 和 `RECENT_BOUNDARY_AUDITED_CANDIDATE` 均为 0。

这个结论只表示：在 2024-12-31 截止的 PatentsView 美国授权专利快照、2020—2024 起源窗和本版预注册门槛下，没有识别出可发布的近期目标专利域。它**不表示“没有近期技术”**，也不表示 2020 年后没有新兴技术活动。最直接的原因是右删失与冻结的相对引用门共同作用：47 个主规模类对中，38 个只有 8—14 个完整一年引用窗成员，尚未达到 15 件成熟样本要求；其余 9 个虽然成熟，且一年引用中位数均为 0、零引用占比均不低于 0.50，却因同年 peer 的中位数全部并列为 0，lower-midrank 均为 0.50，高于冻结上限 0.25。最终没有任何类对进入数值通过队列，语义审计队列自然为空，也没有 selected target。

本规格不会为得到正结果而把起源窗放宽至 2015 年。封存的 `pilot-v0.1` 仍是通过验收、可复现的历史型方法基线，但它回答的是历史型识别问题，不是满足 recency 要求的最终目标域。v0.2 与 v0.1 应并列保留：前者给出近期规格下的否定性结果，后者用于方法复现和历史比较，二者不能相互覆盖。

## 二、研究问题、数据与冻结边界

本研究问的是：在同一 2024-12-31 美国授权专利快照中，能否找到起源于 2020-01-01 至 2024-12-31、具有最低规模和持续复用、仍有近期授权活动、固定窗前向引用较低，并且通过 IPC 版本与语义边界审计的候选目标专利域。

观察单位是美国 utility grant。组合单位是规范化 IPC main-group pair。类对的 `origin_date` 定义为快照内合格美国授权成员中，两码首次可观察共现所对应的最早申请日；它不是全球最早优先权日，更不是技术的客观诞生日。成员关系和引用关系均停留在美国授权层级，本轮没有完成 DOCDB 或 simple family 去重。

原始数据来自 PatentsView 标注为 2024-12-31 final release 的公开归档副本。该副本由 Zenodo 托管；本报告没有把 Zenodo 归档表述为 USPTO 官方托管镜像，而是按归档记录给出的文件名、字节数和 MD5 对本地文件进行核验。运行使用 `g_ipc_at_issue.tsv.zip`、`g_patent.tsv.zip` 和 `g_us_patent_citation.tsv.zip`，其冻结 MD5 分别为 `94e0f0a584595795c9ec28b51064799e`、`f74fbde4b2adbf980b8e4ed5394f16d2` 和 `8adcdfebadad98169faea57c29c9a51f`。引用表共扫描 145,878,465 行，得到 1,668 条候选相关 distinct focal grant edges；没有重复候选边、缺失授权日边或非正时间边。

## 三、冻结联合门

### 3.1 结构门：scale、follow-on 与 recent activity

本报告中的 **scale** 是同一 IPC main-group pair 的 distinct 美国授权成员数。主规格要求 `patent_count >= 30`；`20 <= patent_count < 30` 只作为规模敏感性覆盖层，不能晋级主结果。规模本身不证明这些专利构成同质技术域。

**Follow-on** 是申请日晚于类对起源日的 distinct grant member。主规格要求至少 20 件 follow-on，以排除只有起源共现、没有后续复用轨迹的组合。两个 IPC 组件在组合起源之前还必须分别具有至少五年的可观察历史，并各自在至少 50 件 distinct grants 中出现。

**Recent activity** 不是“起源很晚”的同义词。本版要求至少一件 follow-on 成员的授权日落在 2023-01-01 至 2024-12-31 闭区间内。这样检验的是起源后的持续授权活动，而不是把一件申请很早、授权很晚的起源专利误当成近期 follow-on。

| 维度 | 冻结主规格 |
|---|---:|
| 起源申请日 | `2020-01-01 <= origin_date <= 2024-12-31` |
| 主规模 | 至少 30 件成员 |
| follow-on | 至少 20 件，且 `filing_date > origin_date` |
| 组件既有历史 | 起源前至少 5 年 |
| 组件既有规模 | 两码各自在起源前至少 50 件授权专利中出现 |
| 近期活动 | 至少 1 件 follow-on 在 2023—2024 年授权 |
| 主排序 | `origin_date DESC`；同日起源按代码字典序稳定排列 |

### 3.2 一年固定前向引用窗

对焦点专利授权日 `focal_grant_date`，N 年窗采用左开右闭区间：

```text
focal_grant_date < citing_grant_date <= focal_grant_date + N calendar years
```

只有满足 `focal_grant_date + N years <= 2024-12-31` 的成员，才进入 N 年指标分母。因而“未成熟”不是零引用：窗尚未完整的成员没有可比较的固定窗观测值，必须从分母排除，不能以 0 填充。主结果使用一年窗；两年和三年窗只作敏感性描述，不反向改变一年主状态。

一年数值门要求完整窗成员至少 15 件、中位前向引用不高于 1、零引用占比不低于 0.50，并且在同起源年、主规模且一年窗成熟的 peer set 中，基于一年引用中位数计算的 lower-midrank 不高于 0.25。lower-midrank 包含自身，定义为：

```text
(严格低于本值的 peer 数 + 0.5 × 等于本值的 peer 数) / peer 总数
```

### 3.3 IPC 版本、indexing 与起源 I/N 角色门

版本门使用 WIPO IPC scheme、validity、warnings 与 concordance 证据。候选两码在相应版本中必须是 classifying entry，即 scheme XML 的 `entryType=K`；纯 indexing scheme 的 `entryType=I` 不能晋级。主码龄以 `current_contiguous_classifying_start` 计算，要求在组合起源时已有至少五年连续 classifying 历史。遇到跨 main-group 转移、split/merge、多对多转移、default transfer symbol、reclassification warning 或无法闭合的历史 lineage 时，状态必须保留为 `CONCORDANCE_REQUIRED` 或 `UNRESOLVED`，不能自动推定连续可比。

这里必须区分两个容易混淆的 “I”。WIPO scheme 的 `entryType=I` 表示 indexing scheme；原始 `g_ipc_at_issue` 专利行中的 `classification_value=I/N` 则分别表示 invention information 与 non-invention information。二者属于不同字段、含义相反，不能相互替代。起源角色门逐件检查 origin cohort，并要求至少一件起源专利对两码都具有 invention information。专利行中的 `classification_status=B` 或 `classification_data_source=H` 只能描述授权时分类记录，不能单独证明该码在申请日已经存在；申请时可用性仍由 WIPO 版本证据判断。

语义边界审计只对 `RECENT_NUMERIC_PASS` 开放。协议要求先用官方 IPC 定义和完整 origin cohort 冻结功能标签与纳入/排除规则，再审全部起源专利和等距抽取的 12 件 follow-on 全文；通过标准为至少 10 件 `IN`、至多 2 件 `ADJACENT`、0 件 `OUT`，且所有 origin patents 都必须为 `IN`。本轮数值通过队列为空，因此没有启动语义样本，不能凭 IPC 类对名称宣布一个候选域。

## 四、结果

### 4.1 结构规模、成员重叠与起源时间

结构层保留了 85 个 `patent_count >= 20` 的类对，其中 47 个达到主规模 30，38 个处于 20—29 件敏感性层；2 个达到 50 件，0 个达到 100 件。85 个类对合计产生 2,538 条 pair–patent membership records，覆盖 805 件 distinct patents。这里的 2,538 是可重叠成员关系数，不是独立专利数。

47 个主规模 IPC 类对只形成 17 个 exact member-set fingerprints，且最大的同成员集合簇包含 21 个类对。这表明 IPC 类对数量不能直接解释为技术域数量：多个不同代码组合可以指向完全相同的授权专利集合，若不做集合折叠和语义边界审计，会显著重复计数。

主规模类对中，最晚起源日是 2021-11-29，最早是 2020-01-23；36 对起源于 2021 年，11 对起源于 2020 年。2022—2024 年没有任何类对达到主规模结构门。因此，本轮没有出现“接近快照末端且已经形成至少 30 件规模、20 件 follow-on 和近期授权活动”的类对。这个结果受授权滞后和快照右删失影响，不能解释为 2022—2024 年没有新技术。

47 个主规模类对的近期活动指标同时报告如下：2023—2024 年授权成员数为 12—60，剔除起源 cohort 后的近期 follow-on 授权数为 12—59，近期授权成员占比为 0.40—1.00，最后申请日距 2024-12-31 快照为 161—623 天。这里的区间是描述性结果，不构成额外的事后筛选门。

### 4.2 引用成熟度与数值门

| 主规模结果层 | 类对数 | 一年完整窗成员 | 解释 |
|---|---:|---:|---|
| `RECENT_CITATION_NOT_MATURE` | 38 | 每对 8—14 件 | 未达到 15 件；未成熟成员不计作 0 |
| `RECENT_STRUCTURAL_CANDIDATE` | 9 | 每对 15—38 件 | 指标成熟，但冻结相对分位门失败 |
| `RECENT_NUMERIC_PASS` | 0 | — | 数值通过队列为空 |
| `RECENT_BOUNDARY_AUDITED_CANDIDATE` | 0 | — | 无可进入语义审计的数值通过者 |

9 个成熟类对均起源于 2020 年，并构成同一个 9 对 peer set。它们的一年引用中位数全部为 0，零引用占比为 0.6316—1.0000，均满足“中位数不高于 1、零引用占比不低于 0.50”的绝对门。由于 9 个 peer 的中位数全部并列为 0，每对的 lower-midrank 都是 `(0 + 0.5 × 9) / 9 = 0.50`，高于冻结的 P25 上限 0.25；因此 9 对的唯一数值失败 reason 均为 `CITATION_PERCENTILE_TOO_HIGH`。这说明本轮否定性结论并非来自“引用很多”，而是冻结的相对排序规则在全体并列零中位数时采取了保守拒绝。

两年和三年窗不改变一年主状态，但按冻结设计单独报告。9 对成熟结构类对中，6 对至少有一件完整两年窗成员，仅 3 对有完整三年窗成员。下表单元格依次为“完整窗成员数 / 均值 / 中位数 / P90 / 零引用占比”；`0 / —` 表示该窗口没有成熟成员，不是零引用。

| 成熟结构类对 | 2 年窗 | 3 年窗 |
|---|---|---|
| `G09G5 × H10K50` | 0 / — | 0 / — |
| `G06V10 × H04L12` | 9 / 0.111 / 0 / 1 / 88.9% | 0 / — |
| `E21B43 × H02J13` | 18 / 6.667 / 2 / 14 / 27.8% | 10 / 20.700 / 3 / 32 / 20.0% |
| `F04B17 × H02B5` | 18 / 6.667 / 2 / 14 / 27.8% | 10 / 20.700 / 3 / 32 / 20.0% |
| `F04B17 × H02J13` | 18 / 6.667 / 2 / 14 / 27.8% | 10 / 20.700 / 3 / 32 / 20.0% |
| `G09G5 × H10K59` | 0 / — | 0 / — |
| `H04L51 × H04W48` | 10 / 0.500 / 0 / 1 / 70.0% | 0 / — |
| `G06N3 × G16Y10` | 6 / 0.667 / 0 / 4 / 83.3% | 0 / — |
| `G02B15 × H04N23` | 0 / — | 0 / — |

### 4.3 版本与起源角色审计

47 个主规模类对的版本结果为 45 个 `CONCORDANCE_REQUIRED`、2 个 `FAIL`、0 个 `PASS`。其中两个版本失败包含 `RECENT_CLASSIFYING_CODE`，表示至少一个组件未达到冻结的五年连续 classifying 码龄。起源 I/N 角色审计单独得到 41 个 `PASS`、6 个 `FAIL`。合并版本与起源角色后，40 个为 `CONCORDANCE_REQUIRED`、7 个为 `FAIL`、0 个为自动通过。

本轮不把“自 IPC1 起持续为 K 类型且码龄足够”直接解释为完整版本通过。当前本地 WIPO 束可校验 2024.01 target-edition scheme、validity、warnings 和相邻版本 concordance 文件，但不足以闭合 IPC1→2024.01 的逐版 subgroup-level RCL/DTS lineage。因此，在该历史链未重建和重算前，所有本可能因为“reform-only contiguous K”而自动通过的组件现均以 `HISTORICAL_RCL_NOT_AUDITED` 保留为 `CONCORDANCE_REQUIRED`。这是 fail-closed 证据保留，不是认定 45 个类对无效。由于一年引用数值队列本已为空，这一修正不改变 38 个未成熟、9 个相对分位失败和 0 个 `RECENT_NUMERIC_PASS` 的引用结论，但它防止了把未闭合的版本证据写成自动通过。

## 五、研究解释

第一，recency-v0.2 没有发现满足联合门的近期目标专利域，但确实观察到近期专利活动。所有主规模结构候选都已经满足“至少一件 2023—2024 年授权的 follow-on”这一活动门。问题在于近期活动、引用成熟度、相对低引用位置、版本连续性和语义边界是不同证据层，不能以其中一层代替联合结论。

第二，38 对未成熟类对是待观察对象，不是负例。它们缺少的不是引用次数，而是截至 2024-12-31 尚未走完的一年观察时间。将这些成员计作零引用会系统性偏向更晚授权的专利，制造“越新越低引”的机械结果，因此冻结方法明确禁止这种处理。

第三，9 对成熟类对显示了相对门的具体行为。它们的中位数均为零，绝对低引用条件良好，但 lower-midrank 的并列处理使所有类对都落在 0.50，而非 0.25 以下。报告保留这个预注册结果，不在看到结果后改用均值、改写并列规则、降低 P25 门或使用加权总分挽救候选。

第四，版本审计的 45 个 `CONCORDANCE_REQUIRED` 不能解释为 45 个无效类对。它表示 WIPO 版本、warnings、entry type 或历史 lineage 证据尚不足以自动确认连续可比，需要更完整的 concordance 重建。在这项证据缺口闭合之前，本轮不报告任何 version auto-pass，也不以当前 classification 反向推定申请时的代码连续性。

第五，不回退到 2015 是本版结论可解释性的必要条件。若把历史窗口并入 recency 规格，会把“能否识别年轻域”重新变成“能否复现历史型域”，从而改变研究问题。`pilot-v0.1` 应作为可复现历史型方法基线继续封存，而不是被包装为满足 recency 的最终域。

## 六、限制与后续证据缺口

本结果首先受观察单位限制。PatentsView 快照只覆盖本轮使用的美国授权专利口径，类对起源采用最早申请日，但成员只有在最终获得美国授权后才会进入样本。申请—授权滞后使越靠近 2024-12-31 的起源 cohort 越不完整，尤其削弱 2022—2024 年达到规模门的机会。结论不能外推为全球申请、全球优先权或 2026 年当前全量状态。

其次，本轮没有 family dedup。continuation、divisional、同一发明的多个美国授权以及跨国同族可能重复贡献规模与引用边；distinct US grant edge 不等于 distinct invention-family edge。部分成熟结构组合的两年、三年指标也显示引用会随窗口增长，但这些数值仍是 grant-level 指标，不能直接解释为家族层技术影响。

再次，IPC 是分类坐标而不是天然技术域边界。47 个主规模类对折叠为 17 个 exact member-set fingerprints 已经显示强重叠。由于本轮 numeric-pass 队列为空，语义 precision 审计没有启动；类对种子以外的 recall 也未审计。当前结果既不能确认某个类对集合就是完整技术域，也不能排除某项近期技术主要分布在其他代码、单码、CPC、关键词或未授权申请中。

版本证据同样存在档案缺口。当前 WIPO 下载档案缺少可直接用于 IPC1 到 IPC2 闭合的历史 RCL，部分旧符号 lineage 因而停留在 `CONCORDANCE_REQUIRED`。此外，WIPO scheme entry type、历史 concordance 和专利行 I/N 角色是三个不同层次；把当前 classification、授权时 at-issue 记录或 `B/H` 字段直接回溯为申请时事实，都会高估版本连续性。

最后，固定一年窗虽减少了不同授权年份的暴露期偏差，却不能消除右删失；同起源年 peer 的 lower-midrank 又会受样本规模和并列值影响。本轮在 9 个零中位数 peer 上得到统一 0.50，正是这一预注册定义的结果。任何替代并列规则、不同 peer 分组、family-level 引用窗或更晚快照都应登记为新的 sensitivity specification，而不能静默覆盖本报告。

## 七、复现与核验

以下命令均从项目根目录运行。第一组核验冻结配置、封存基线和现有 v0.2 产物；它们不需要打开 v0.1 旧报告正文。

```bash
PYTHONDONTWRITEBYTECODE=1 uv run python \
  04-experiment/variants/recency-v0.2/code/main.py freeze-check

PYTHONDONTWRITEBYTECODE=1 uv run python \
  04-experiment/variants/recency-v0.2/code/main.py validate-raw-sources

PYTHONDONTWRITEBYTECODE=1 uv run python \
  04-experiment/variants/recency-v0.2/code/main.py validate-structure

PYTHONDONTWRITEBYTECODE=1 uv run python \
  04-experiment/variants/recency-v0.2/code/main.py validate-ipc-detail

PYTHONDONTWRITEBYTECODE=1 uv run python \
  04-experiment/variants/recency-v0.2/code/main.py validate-version-audit

PYTHONDONTWRITEBYTECODE=1 uv run python \
  04-experiment/variants/recency-v0.2/code/main.py validate-grant-clock

PYTHONDONTWRITEBYTECODE=1 uv run python \
  04-experiment/variants/recency-v0.2/code/main.py validate-citation

PYTHONDONTWRITEBYTECODE=1 uv run python \
  04-experiment/variants/recency-v0.2/code/main.py validate-assessment

PYTHONDONTWRITEBYTECODE=1 uv run python \
  04-experiment/variants/recency-v0.2/code/main.py validate-release

PYTHONDONTWRITEBYTECODE=1 uv run python -m unittest discover \
  -s 04-experiment/variants/recency-v0.2/test -v
```

现有 47 对完整主评估可由冻结 SQL 直接重建查询。以下命令只在内存中打开 DuckDB，并打印结果；SQL 按 `origin_date DESC, code_a, code_b` 排序。

```bash
PYTHONDONTWRITEBYTECODE=1 uv run python - <<'PY'
from pathlib import Path
import duckdb

sql = Path(
    "04-experiment/sql/export-selected-target-recency-v0.2.sql"
).read_text(encoding="utf-8")
con = duckdb.connect(":memory:")
result = con.execute(sql)
print("\t".join(item[0] for item in result.description))
for row in result.fetchall():
    print("\t".join("" if value is None else str(value) for value in row))
PY
```

若要从原始输入重建 Parquet，应在独立项目副本中不复制（或先移出）现有 `06-runtime/recency-v0.2` 派生产物和 `04-experiment/output/recency-v0.2`，只保留已校验的 WIPO 2024.01 源束及必要目录，再运行以下命令。构建命令对已存在产物采用 fail-closed 行为，不应以覆盖方式重跑当前封存结果。

```bash
PYTHONDONTWRITEBYTECODE=1 uv run python 04-experiment/variants/recency-v0.2/code/main.py build-structure
PYTHONDONTWRITEBYTECODE=1 uv run python 04-experiment/variants/recency-v0.2/code/main.py extract-ipc-detail
PYTHONDONTWRITEBYTECODE=1 uv run python 04-experiment/variants/recency-v0.2/code/main.py build-version-audit
PYTHONDONTWRITEBYTECODE=1 uv run python 04-experiment/variants/recency-v0.2/code/main.py build-grant-clock
PYTHONDONTWRITEBYTECODE=1 uv run python 04-experiment/variants/recency-v0.2/code/main.py build-citation
PYTHONDONTWRITEBYTECODE=1 uv run python 04-experiment/variants/recency-v0.2/code/main.py build-assessment
PYTHONDONTWRITEBYTECODE=1 uv run python 04-experiment/variants/recency-v0.2/code/main.py publish-release
```

构建后再执行上述 validators，并以 `04-experiment/output/recency-v0.2/run-summary.json` 中 `issues=[]`、`audit_queue_exhausted=true`、`selected_target=null` 和 `run_status=NO_RECENT_TARGET_FOUND_UNDER_RECENCY_V0.2` 作为运行级核验点。`run-manifest.json` 绑定冻结定义、代码树、本查询 SQL、原始和 processed 输入、v0.1 封存输入锚点、WIPO 证据、八项重算回执及 17 个运行产物；`selection-manifest.json` 进一步绑定空选择摘要和本报告。SQL 默认读取发布后的 `04-experiment/output/recency-v0.2` 而非可清理的 runtime。两个 manifest 都采用 exact file allowlist，新增、缺失或内容漂移都会使验收失败。

## 八、公开来源

| 来源 | 用途与链接 |
|---|---|
| USPTO Open Data Portal | [PatentsView transition guide](https://data.uspto.gov/support/transition-guide/patentsview)，说明 PatentsView 数据服务向 USPTO ODP 的迁移 |
| PatentsView | [历史数据下载入口](https://patentsview.org/download/data-download-tables)，当前跳转至 USPTO ODP 迁移说明 |
| PatentsView 2024-12-31 公共归档 | [Final release of PatentsView metadata, pre-grant and granted (12/31/2024)](https://zenodo.org/records/15783125)，本轮实际冻结文件和 MD5 的公共归档来源；托管平台为 Zenodo，不据此声称是 USPTO 官方托管镜像 |
| WIPO IPC | [IPC 2024.01 发布说明](https://www.wipo.int/en/web/classification-ipc/w/news/2023/news_0007) 与 [2024.01 下载档案根目录](https://www.wipo.int/classifications/data/ipc/ITSupport_and_download_area/20240101/)；访问日期 2026-08-09 |
| WIPO IPC master files | [2024.01 MasterFiles](https://www.wipo.int/classifications/data/ipc/ITSupport_and_download_area/20240101/MasterFiles/)；本轮使用 scheme、concordance list 与 warnings；访问日期 2026-08-09 |
| WIPO IPC validity | [2024.01 validity_file](https://www.wipo.int/classifications/data/ipc/ITSupport_and_download_area/20240101/validity_file/)；用于符号有效期和连续 classifying 历史审计；访问日期 2026-08-09 |
| WIPO 文件完整性 | [20240101md5.txt](https://www.wipo.int/classifications/data/ipc/ITSupport_and_download_area/20240101/20240101md5.txt)；本地 WIPO bundle 已按发布 MD5 核验；访问日期 2026-08-09 |

本报告只对上述冻结规格和快照负责。若后续取得更新快照、DOCDB family、完整历史 RCL 或开展语义 recall 审计，应作为新版本发布，并与本报告并列比较，不应覆盖 `recency-v0.2` 的否定性结果。
