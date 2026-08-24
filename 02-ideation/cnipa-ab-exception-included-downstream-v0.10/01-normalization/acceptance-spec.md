# v0.10 M1 acceptance specification

## Bounded goal

只对 v0.9 exception manifest 精确列出的四个 A 包按 observed nested XML inventory 执行 normalization-with-exception，生成四份新 receipts，并与父 105 个 COMPLETE 合成一个 109 包、可由 M2 消费的 composite lineage。M1 不执行 A/B mapping、citation、screening 或 candidate claim。

## Required inputs

1. v0.9 exception task 的 fresh closed PASS receipt。
2. exception manifest、release audit、四份 exception receipts 及所有绑定证据的固定 SHA-256。
3. 父 normalization membership/run/audit 与 105 个 COMPLETE receipts/checkpoints/fragments 的固定证据。
4. 四个 source bundle identity 保持不变、无活动写句柄，并继续标记 final ZIP remote identity 为 `INHERITED_LOCAL_ONLY`。
5. canonical provenance schema：`provenance-schema.json`，schema version `cnipa-ab-exception-included-downstream-v0.10/provenance-envelope-1`，SHA-256 `b5aa4ffa7e79258c1ab8f44c237f67342b77775e4ab9788866f737018543cd07`。

## RED-first test groups

- 精确四包 membership、日期和 observed XML count；
- lineage ID、父 receipt、exception receipt 与 evidence digest 漂移；
- source inode/size/hash 漂移与活动写句柄；
- outer/nested/inner archive integrity、unsafe/duplicate/path traversal；
- typed hard-block reason codes，禁止通过错误文本子串猜 gate；
- planned XML 与 record-status 一一守恒；
- fragment schema/rows/bytes/SHA 与 receipt/run-manifest 绑定；
- exception provenance 字段或 sidecar 关联缺失；
- 父 105 COMPLETE 被重写、父四份 HOLD 被覆盖或生成第二结果线；
- mapping/citation/screening/claim 字段越权变为 true；
- no-replace、resume collision 与部分失败恢复。

## Machine PASS criteria

- 输入恰好是 `A/20240816`、`A/20250418`、`A/20251003`、`A/20251128`。
- 四包 observed XML 精确为 `23,674 / 20,820 / 21,347 / 25,954`，合计 `91,795`。
- 每包：`planned_xml_count = parse_pass + record_hold + explicit_policy_exclusion`。
- 每条 planned XML 恰有一条 record-status；所有输出行可回溯至 `source_record_id`。
- 四份新 receipt 状态均为 `EXCEPTION_INCLUDED_COMPLETE`；package hard block 为 0。
- 父 105 个 COMPLETE 只读复验且 receipts/checkpoints/fragments SHA 不变；父四份 HOLD receipts 不覆盖。
- composite manifest 精确为 `104 A + 5 B = 109` 包与 `2,510,684` planned XML。
- documents、IPC、citation observations、record status 的 fragment path、rows、bytes、schema digest、SHA-256、package 外键与唯一性均通过。
- 所有 exception-derived 记录保留完整 provenance；正常包明确 `source_exception_included=false`，不以 null 混淆。
- input/run/composite manifest、逐包 receipt 与 validator 绑定上述 provenance schema SHA-256；每条 row 满足 schema 的 row-level 字段，并至多一跳解析 dictionary-resolved 字段。
- `lineage_id == exception_lineage_id == cnipa-ab-exception-included-fb839fdd1acbe3be`；`source_package_id == source_product + '/' + source_release_date`。
- v0.9 继承值只进入 `upstream_exception_claim_status`；M1 `stage_claim_status=NOT_EVALUATED`，且禁止出现 `candidate_claim_status`。
- 每个项目外 fragment/checkpoint 经 `resolve(strict=True)` 后位于精确批准 root；任一路径组件不得为 symlink，目标必须为 regular file，并绑定 root/file device+inode、relative path、rows、bytes、schema digest 与 SHA-256。
- release audit 必须包含：

  ```text
  normalization_complete=true
  mapping_input_ready=true
  accepted_for_mapping=false
  exception_included=true
  coverage_unknown=true
  source_release_accepted=false
  a_b_mapping_performed=false
  citation_resolution_complete=false
  restricted_observed_screening_executed=false
  screening_authorized=false
  restricted_candidate_claim_emitted=false
  candidate_domain_claimed=false
  verified_target_domain=false
  historical_universe_complete=false
  family_resolution_complete=false
  production_authorized=false
  ```

## Hard-block conditions

- source identity 或上游 digest 漂移；
- 外层/嵌套/inner archive 安全或完整性失败；
- XML inventory/name digest 不一致；
- archive/member 无法安全读取、容器级不可读、输入集合无法可靠界定，或内容安全错误无法隔离；
- 守恒、fragment identity 或 provenance 外键失败；
- 任一父只读 artifact 被修改；
- 任一越权下游 flag/claim 出现。

member identity 已可靠冻结且失败可安全隔离时，单条 malformed XML、缺必填字段、unsupported type 或字段契约失败进入类型化 `RECORD_HOLD`，保留 member path/hash 并参与守恒，不触发 package hard block。Publisher index/count/CRC metadata mismatch 本身也不 hard-block，但必须保持 `HOLD / DECLARED_OBSERVED_MISMATCH / LIMITED` 并传播全部 exception flags。

## Required artifacts

- `06-runtime/.../01-normalization/input-manifest.json`
- `06-runtime/.../01-normalization/normalization-run-manifest.json`
- `06-runtime/.../01-normalization/composite-lineage-manifest.json`
- `06-runtime/.../01-normalization/receipts/A/{20240816,20250418,20251003,20251128}.json`
- `04-experiment/output/.../01-normalization/normalization-release-audit.json`
- `02-ideation/.../01-normalization/evidence-manifest.json`
- `02-ideation/.../01-normalization/provenance-schema.json`

## Contract verification commands

```bash
PYTHONDONTWRITEBYTECODE=1 uv run python -m unittest discover \
  -s 04-experiment/variants/cnipa-ab-exception-included-downstream-v0.10/01-normalization/test -v

PYTHONDONTWRITEBYTECODE=1 uv run python \
  04-experiment/variants/cnipa-ab-exception-included-downstream-v0.10/01-normalization/code/main.py \
  validate-normalization-release --project-root .
```

M1 自动门全部通过后仍需 human review；人审只决定是否允许进入新的 M2 task，不把数据缺口批准成完整覆盖。
