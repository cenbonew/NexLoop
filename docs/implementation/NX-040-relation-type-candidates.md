# NX-040｜关系类型候选实施设计

依据 [ADR-050 草案](../../adr/ADR-050-relation-type-candidates.md)，关联 NX-044/045/046、AT-024、AT-048、AT-068、AT-070。

## 实施顺序

- 0472 扩展 0070 的 kind、0072/0074 的审核队列及别名、0082 的真人决定和 0471 的搜索。保留 0101、0103、0104 的对象与实例路径。关系候选只能进入人工审核，合并后不回流为对象写入。
- 扩展 0252/0253 的提案约束、演进范围和冻结校验。用 candidate_definition_ids 绑定一个已审候选，candidate_id 仍指向独立演进候选。0257 消费许可并记账，保留 0449 外层门槛。独立分支写 relation_type_versions，禁止进入对象版本、后继 Action、批迁移逻辑。复用受治理入口和原 ACL，内部助手撤销 PUBLIC。
- candidate-definition、schema-proposal 及示例同步生成。claim_matching 识别关系，candidate_merge 保留不确定项，review_actions 和工作台展示有向端点、基数、反向名及审核结果。schema_compat 与 schema_publication 构建受限定义，SQL 重算。
- 验证契约、兼容判断和工作台，PG 验证缺端点、未知基数、跨租户、42501、合并、擦除、无许可与一次性发布。运行迁移、权限、擦除、路由与既有候选回归。真实评估和生产发布不属于本地测试。

## 数据流与验收边界

1. NX-020 的匹配器从 Claim、原文证据和授权召回中提议有向关系。关系分支独占本次决定。未召回端点降为 null，四种基数之外的模型输出按非法决定处理。提议名称和反向名各限 64 个字符。两个端点可为同一类型。
2. NX-045 按租户、世界和五个结构字段去重。仅比较最新的同向同基数定义及其别名。四项分数只作排序依据，服务端禁用自动合并、近似覆盖和对象回流。0471 搜索与决定入口复核同一匹配条件。并入只产生别名，依赖 Claim 不转成对象写入。
3. NX-044 的 approve 在原决定表记 approved，定义仍在 pending_review，详情以 relation_approved 表示已送审资格。失败返回 publication_failed 和门槛代码。当前版本仍可被真人拒绝或并入，发布必须重新核对状态。系统目录首批部分反向名重复，保留系统之间的原规则。0472 预留 FIRST_BATCH 的正反向名，后续系统目录扩展须同步检查预留项。
4. 有实际诊断与独立设计、验证样本后，演进写方调用 CandidateStore.freeze_relation，传入 CandidateDraft、受权读取的审核依据、父目录和权限证明摘要。范围限定单个关系引用，补丁以排序紧凑 JSON 的 SHA-256 绑定四个变更字段，提案以 candidate_definition_ids 绑定审核候选。重放使用确定性 ID。未接入自动调度，审核请求不会代替写方创建诊断。
5. 评估方沿用 freeze_bundle、evaluate_schema、conclude、permit_issue。评估输入为 op、type_name、change，父目录 types 必须含两个类型。发布方走既有 Schema check/publish。SQL 锁定提案、许可和候选，按租户串行校验名称。只接受重算的完整版本 1 定义和空 actions，沿用 0449 的发布检查、权限指纹、版本记账和观察。提交后候选转 published，不创建 Link、不授予编辑权。
6. 擦除沿用 Claim.value 的 erased 标记。0472 清除关联候选的提议内容、删除其别名并递增版本，使旧批准失效。已发布的结构名称按非个人元数据保留。测试使用合成候选和真实数据库入口，结果以实际执行记录为准。
