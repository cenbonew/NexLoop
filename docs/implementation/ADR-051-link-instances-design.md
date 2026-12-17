# ADR-051｜从对话提议 Link 实例的实施设计

负责人 2026-12-17 确认（原话“按建议”，2026-12-17T00:54Z），含下文两个参数。依据 [ADR-051](../../adr/ADR-051-link-instance-extraction.md) §2、§4 和 [ADR-050](../../adr/ADR-050-relation-type-candidates.md)，承接 [NX-040](NX-040-design.md) 与[关系类型候选](NX-040-relation-type-candidates.md)。以下 A–F 是依次合入的设计，每片只依赖前片。测试名是拟新增的验收清单，未执行。没有生产授权。

## 基线与交付边界

静态核对 `75092ec4`。下文迁移号指 `packages/eios-core/src/eios/migrations/`，Python 路径相对 `packages/eios-core/src/`。线上绑定、权限、数据量与延迟未核实。

- 0472 的关系发布分支要求空 actions，只写版本 1 的 tenant_review 定义并记账。匹配器的 relation_type 生成定义候选（`nexloop_eios/claim_matching.py:347–359`）。两者都不能代替实例审批。0410 的类型和属性自动写规则保持原样。
- 本基线 `eios/ontology/models.py:578–593` 未声明 origin。读取经 `nexloop_eios/action_definitions.py:66`，签名经 `nexloop_eios/relation_actions.py:25–61`，0016 对比完整 JSON。保留 origin 的修复已随 main `83998a7e` 合入。A 的回归不过就停，禁止删字段迁就比对。
- 0016 绑定键是租户、世界、Action resource_id，允许多个 Action 指向同一关系。0016 和 0319 的 link/unlink 入口均授权 nexloop_api、nexloop_domain_worker、nexloop_action_worker。样例 `tests/test_relation_actions.py:29–37` 直接装绑定，不能作为生产配置证明。必须覆盖不同 Action、旧协议、旧版绑定和底层直写。
- 不回扫历史，不迁移、合并身份或创建对象，不改关系定义、系统 profile、归属或授权路径，不扩自动写白名单、Context/Role pack、模拟或影子能力。首批不支持非空关系属性、自动审批、批量审批、跨段拼证、跨世界转投。

## 每片的合入条件

下文表名和新增函数名统一加 `nexloop_li_` 前缀（如 control.policy 表示 `control.nexloop_li_policy`），明确写出的既有全名除外。B–F 各用 **next free**，由调度员编号。每片同步迁移目录、bootstrap_revision 和校验，保留已发布文件及摘要。B 起 CHECK mode IN ('off','propose','execute')，B–E 无应用角色可变更 mode，可信绑定只能初始化 off。夹具只预置隔离租户的策略状态，不修改约束或 ACL。每片独立跑本片测试、前片回归与下列适用守卫。A–E 不提供任何可开启入口。正例用隔离 PG、合成 real 租户、测试夹具注入前置状态，生产代码无测试开关。F 重新从空库经真实入口验收。

**通用 DDL**。每张表均展开 K=(tenant_id text, world text)，非空，直接 FK tenant_id → control.nexloop_tenants(tenant_id)，CHECK world='real'。下文 PK、UQ、FK、索引均自动前置 K；父子 FK 传齐 K。UUID 用于提议、事件、许可和创建批次，业务引用为 text，版本和计数为正整数，revision/fence 为 bigint，时间为 timestamptz，摘要为小写 SHA-256 hex，集合为限定结构的 jsonb。除待填或清除字段外 NOT NULL，状态用 CHECK，状态转换只经函数。表、索引和函数归 nexloop_owner。ENABLE + FORCE RLS，owner 策略 USING 与 WITH CHECK 同验 tenant_id=current_setting('eios.tenant_id',true) 和 real。撤销 PUBLIC 和所有应用角色表权，禁止直接 SELECT/DML。新建和改写函数均 SECURITY DEFINER，固定 `SET search_path=pg_catalog,pg_temp SET row_security=on`，全限定对象名，撤销 PUBLIC 和遗留 EXECUTE。未列出授权的函数、旧内核、触发器函数仅 owner 可调用。每个外部入口先验 session_user、签名、有效期及认证上下文，事务内设定租户。客户端、模型和自设 GUC 均不能赋权。

**守卫清单**（路径在 tests/，括号内为源码行或迁移）。以下“扩”表示该片随实现修改测试，“跑”表示保留原断言。

- B–E 扩 `test_tenant_fk_pg.py`（225–240）、`test_db_boundary.py`（8–40），逐表断言已验证直接 FK、跨租户失败、FORCE、ACL 和函数设置。扩 `test_consumer_erasure_coverage_pg.py`（23–59、71–75）、`test_erasure_whole_database_pg.py`（1–26），把下列逐表处置做成精确清单，核实真实 UPDATE/DELETE 和清后扫描，不能只 SELECT、增加 KNOWN_GAPS 或豁免。C 起扩 `test_member_erasure_coverage_pg.py`（11–20），只有 runtime.audit 按 STAFF_KEPT 的 _ACT、IDENTITY_KEPT 的 _STAFF 登记。ontology.decision 由 0352 成员擦除直接 UPDATE、来源擦除直接 DELETE，不能再列为保留例外（两个守卫分别见 81–88、126–136 行）。许可只引决定。跑 `test_erasure_coverage_pg.py`、`test_erasure_coverage_references_pg.py`、`test_erasure_propagation_pg.py`、`test_erasure_keyed_ids_pg.py`。
- B–E 各表在创建片同时登记 0262 的 control.nexloop_real_effect_tables(table_name,guarded,reason)，false，逐表注明用途及“real 专用内部 PostgreSQL 状态，无外发”，另有强制 real CHECK。扩 `test_nx041_stand_ins_pg.py`（71–78、274–313）验证声明、无新增 stand-in，扩 `test_nx041_sim_roles_pg.py`（61、300、322）断言零新增可执行项。跑 `test_nx041_sim_process_group_pg.py`、`test_nx041_sim_worlds_pg.py`、`test_nx041_world_check_pg.py`。不改 0264 模拟进程组、0288 影子事件复制，不给模拟进程真实凭据。
- 每次重定义在 `test_function_copy_guard.py` REGISTRY（58、327、869–875）按最终迁移后缀、实际函数名及上个有效体登记最小差异，含 rename 后的名称、固定 search_path。D 登记两端邻域、擦除步骤，E 登记 link/unlink，C/E/F 若扩治理分派则各登记分派差异。新函数不伪造复制记录。跑 `test_published_migrations.py`（15–23）。
- C/E/F 扩 `test_system_catalog_pg.py`（28–42、102–105、144–163、268–287）的 COVERAGE、构建及发布对照，随片同步系统目录、两份 capabilities 清单和工作台配置。动态租户绑定单测，禁止新增直接定义写方豁免。扩 `test_nx067_ceiling_guard_pg.py`（5–10、70–94）覆盖空上限、降权和重新授权。浏览器走 workbench_action_for、browser_authority_fact_snapshot、goal_governed_action 的现有上限检查。新 SQL 直接读 grants 的仅 C 的 `authz.nexloop_li_recheck_member(text,text,text,text)`（租户、世界、成员、资源），在 REGISTRY 按完整签名登记为真人复验，显式调用 control.nexloop_workbench_action_permitted 检查工作台 Action，另测 owner-only ACL，不给 API 直调内部助手。其余复用助手，不给不读 grants 的函数加空登记。

下文测试简写均为精确节点。U、P、K 分别表示 `tests/test_link_instances.py`、`tests/test_link_instances_pg.py`、`tests/test_link_instances_contract.py` 内的 `test_<名称>`，W 为 `apps/web/test/workbench-link-instances.test.ts` 中同名用例。P 必须使用真实 PostgreSQL，竞态用独立连接和提交屏障。无新增面的一片不增加该类测试或占位实现。

## A　冻结契约与方向语义

无迁移、权限、路由、worker 或页面改动。只交付纯判定、契约和生成物。基于 0066、0412 和 0472，正名原序，唯一逆名交换 source/target 后存正名，歧义拒绝。类型相同仍按 ID 区分。

在 `packages/contracts/` 新增以下 `.schema.json`，封闭额外字段，分别在 examples/ 配同名前缀的 valid、invalid 样例并重生成。输入严禁 actor、tenant、world、scope、任意 metadata、原文和签名。响应引用用不透明 ID。摘要用排序键、紧凑 UTF-8 JSON，跨 Python/SQL 固定测试向量，禁止对 jsonb 展示文本直接代替规范编码。

|文件前缀|字段与正反样例|
|---|---|
|link-instance-proposal|proposal_id、version、state、relation{name,version,digest}、source/target{type,id,revision,resolution_ref}、evidence_refs、evidence_digest、conflicts、valid_until。逆名归正 vs 缺端、反向冒充正向|
|link-instance-evidence|仅授权详情含 claim_id、source_message_id、source_sequence、speaker、source_content_hash、span_start/end、quote、valid_time、statement_key_digest、两端解析引用。中文带 emoji 连续切片 vs 越界、拼接|
|link-instance-review|proposal_id、expected_version、evidence_digest、decision、reason_code、confirm_reverse、expected_generation。批准、拒绝、复核、撤链及缺原因、旧版、伪造身份反例。服务端回传 decision_id、permit_ref、expires_at，不返回可执行票据|
|link-instance-result|intent_id、operation、state、receipt_id、generation_id、relation_id、reason_code，按状态限制字段。created、existing、unknown、quarantined、unlinked 示例，unknown 冒充成功无效|
|link-instance-error|code、correlation_id，封闭枚举 disabled、forbidden、ambiguous、evidence_invalid、expired、superseded、stale、direction_conflict、cardinality_conflict、payload_conflict、permit_invalid、unknown、erasing。无引文和自由错误文本|
|link-instance-policy|relation_name、expected_revision、mode(off/propose/execute)，只读响应另含 revision、binding_digest、backlog_counts。逐级开启 vs 任意 Action 注入|

测试 U kinds_and_modality（0066 八种、agent、条件、暂定、请求、否定、更正）、unicode_span、inverse_and_ambiguity、canonical_digests。K closed_examples、state_matrix、origin_roundtrip（0472 完整定义、旧系统缺字段、篡改摘要）。跑 `test_contract_generation.py`（11–31）、`test_contracts.py`、`test_generated_contracts_import.py`、`test_published_contracts.py`、`test_relation_actions.py`。不改变旧契约。

## B　只接新增 Claim，建立依赖

迁移 **next free**，后缀 `li_evidence`。不开配置、审核、正式写和 HTTP。以下表含 K 和通用约束。

|表|其余列、键和索引|NX-029 处置|
|---|---|---|
|control.policy|relation_name PK、mode 默认 off、revision、relation_version、schema_digest、link_resource、link_digest、unlink_resource、unlink_digest、enabled_at、changed_at。两 resource 不同，分别 FK 0016 绑定，关系版本按 tenant_id/name/version FK ontology.relation_type_versions|仅目录配置，无个人字段，保留|
|runtime.inbox|claim_id、relation_name、policy_revision、consumer_id、message_id、state、fence、lease_until、attempts、available_at。PK(claim_id,relation_name)，索引(state,available_at)、(consumer_id)、(message_id)，FK 0066 Claim|取消租约并删|
|ontology.proposal|proposal_id、version、relation_name、relation_version、schema_digest、policy_revision、source_type、source_id、source_revision、target_type、target_id、target_revision、evidence_digest、valid_until、state、created_at。PK(proposal_id,version)，活动态 pending/frozen/approved/running/unknown 对正名和有序类型及 ID 部分唯一，另按两端各建反查索引，禁止同对象自环|整版及子项清理|
|ontology.evidence|proposal_id、version、claim_id、statement_key_digest、consumer_id、source_message_id、source_sequence、speaker、source_content_hash、span_start、span_end、valid_from、valid_until、source_resolution_ref、target_resolution_ref、kind(support/conflict)。PK(proposal_id,version,claim_id)，FK proposal 和 0066 Claim，CHECK 非空区间与起止时间，索引分别以 consumer_id、source_message_id、claim_id、statement_key_digest 开头并带 proposal_id/version|删引用，失效先冻结整版，不留 quote|

- 新增 owner 内部 ontology.capture（0066 表 AFTER INSERT）、ontology.invalidate（Claim 的 resolution_state、corrects_claim_id、quote、value 变化及 0414 supersessions 插入后）、ontology.verify_evidence、runtime.erase_sources。擦除触发器在 control.nexloop_consumer_erasures 新请求和消息清空时先标禁用，清理按下游到上游。B 即覆盖已有四表，C–E 用子项清理触发器补齐。B 仅记录待清状态，C 起先撤销审核权限和许可，D 起先隔离正式边。先锁依赖并记录处置，未完成不可删掉最后一条反查线索。
- authz.take、authz.propose、authz.finish 仅 nexloop_domain_worker EXECUTE，另验受限匹配服务及当前读取范围。capture 在来源事务按当时有效配置各入一条，缺配置不入正证，关闭后仍投已有依赖的否定、更正、冲突核查。租约带 fence，写结果与完成同事务，提交才 ACK。独立轮询，不依赖 `nexloop_eios/claim_match_worker.py:73–84` 的 settled 分支或类型发布回流，不改原 resolution_state，禁止生成 verified_fact。发布、开关重开均不扫描旧消息。模型只提引用，事务外运行，失去租约丢弃结果。
- 限本人 user_statement、consumer、affirmed、asserted、无条件且当前明确有效。preference、constraint、intent、need_problem、commitment 不作正证，hypothesis 不入队，correction 只触发复核。按当前授权目录重验 0472 发布来源、版本、双绑定及风险；排除系统派生、归属、授权和带属性类型。唯一可读的同租户 real 正式对象，按 0015 的 nexloop_revision 固定修订。第一人称只用服务端会话映射。重名、模糊相似、待合并、缺端、自环均停止。
- 提议、批准、执行均重新锁读全部依赖，按 0066 从 runtime.nexloop_conversation_messages 的 actor、顺序、内容哈希和原文逐字验零基字符区间 [start,end)，SQL 从 start+1 取 end-start 个字符。至少一段独自明确支持双端、关系和方向，真人再看原话。任何一条缺失、不可读、时间含糊或变化都拒绝。截止取陈述、消息和 0129 claim_quote 最早期限，按当前策略再收紧。存解析引用，不存显示名或原文。
- 按 0412 statement key 去重（0413 读出）。0412 的键包含规范化 Claim.value，只在受权事务内比较，存储、索引与响应仅用其租户隔离的带密钥摘要，保留所有副本依赖，摘要对去重后排序的完整证据描述和解析引用计算，副本只补索引，不增版。追踪原 ID、corrects_claim_id 和 0414 corrected_claim_id/correction_claim_id。新独立证据使旧版失效再增版，拒绝过的同对同摘要不重排。同期否定、互斥或反向陈述冻结并展示可读冲突，不按票数和时间覆盖。无直接引用的否定按授权解析的正名、双端及基数互斥范围反查，未判清先隔离可能受影响范围，不把相似消息直接标为更正。捕获时就在同一事务设待核标志（inbox.state=pending_conflict），读和执行按消费者、已解析端点及关系范围检查，无法缩小范围时暂挡该租户该类型，禁止等匹配器跑完才遮蔽。更正生效作废整版，独立新陈述另审。

扩 `test_claim_store_pg.py:235–247,344–349` 的迁移后缀白名单，唯一新增项及说明如下。后片只调用核验助手，不直接引用 Claim 表，不加 Python 例外。

> `'_li_evidence.sql'` — ADR-051：仅登记新增 Claim 定位、受权逐字复验证据、跟踪否定/更正/重复副本及擦除失效。只返回受权证据或核验结果，不写正式值、不改变 Claim 状态、不投影到 Context/Role。

测试 U explicit_current_only、unique_endpoints、single_span_both_ends。P incremental_no_replay、catalog_and_binding_gate、source_tamper_matrix、same_type_and_self_loop、duplicate_and_reject_replay（拒绝态夹具）、negative_and_correction、tenant_acl_and_erase、lease_fence。跑 `test_claim_matching_pg.py`、`test_claim_match_reflow_pg.py`、`test_relation_type_candidates_pg.py`。

## C　逐条审核和一次性许可

迁移 **next free**，后缀 `li_review`。仅组装审核能力和页面，生产仍 off，无建链执行者。所有版本均 FK B 的 (proposal_id,version)。

- ontology.decision(K,decision_id PK,proposal_id,version,operation,decision,reason_code,principal_id,subject_id,evidence_digest,confirm_reverse,expected_generation,decided_at,expires_at)，UQ(proposal_id,version,operation)，拒绝须原因码，索引(principal_id,decided_at)。审核内容只追加，复核另起版本。成员擦除时 subject_id 清空，撤销未消费许可，principal_id 仅按审计规则留存。扩 control.nexloop_workbench_member_erase 的处置及复制守卫（成员函数清单见 `test_member_erasure_coverage_pg.py:14–16`）。来源擦除先脱敏记审计再删决定。
- control.permit(K,permit_id PK,decision_id FK UQ,proposal_id,version,operation,policy_revision,evidence_digest,ordered_endpoints,relation_ref,action_ref,reviewer_ref,authority_revision,expected_generation,expires_at,key_id,signature,state,consumed_at,intent_id)，UQ(intent_id)，索引(state,expires_at)。reviewer_ref 引不可变决定，签名展开真人 principal/subject，端点含类型、ID、修订，两个 ref 各含名称、版本和摘要。签名再含 K、许可 ID、授权修订指纹和所有冻结项。issued 仅能到 consumed/revoked/expired，消费时间与状态一致。撤权、改版、策略变化均失效。来源擦除撤销并删。
- runtime.audit(K,event_id PK,proposal_id,version,operation,principal_id,event_code,at)，索引(proposal_id,version,at)。仅匿名业务流水号、操作者和原因码，无来源、对象 ID、签名或载荷。来源清除后保留不可回连的规定审计，不设阻碍清除的父 FK。
- authz.review_read 只给 nexloop_api。新增 owner 内部 control.review、authz.recheck_member、control.issue_permit、control.revoke_permit、runtime.audit_event、ontology.erase_review（proposal 清理前触发）。工作台写入口由 nexloop_api 经现有受治理分派调用。权限 `ontology.relation.review` 必须显式授予 real 真人成员。查列表、详情和决定均验当前证据和两端读取范围（ADR-025/035），批准还验对应 Action execute、关系 create、双端 edit，撤链改验 delete。角色、Schema 审核权、评分均无替代效力。批准锁版本并复验后签发短期许可，永不调用 link。成员或授权版本变动使原批准不可复用，包括撤后恢复。
- 新增 GET `/api/v1/workbench/link-instances` 和 GET `/api/v1/workbench/link-instances/{proposal_id}`，分别映射 backend.workbench:link_instances、link_instance，workbench_session、no-store。复用 POST `/api/v1/workbench/actions/{operation}`，新增 review_link_instance → ontology.relation.review。所有 POST 要工作台会话、CSRF、Idempotency-Key，显式确认，禁机器、服务令牌和消费者入口。工作台按方向展示端点、修订、逐条现场引文、期限、冲突和拒绝码，按权限隐藏，撤权立即清详情和缓存，过期提示重审。禁止本地持久化和遥测原文。
- 路由基数取 `deploy/authorization/api-routes.v1.json`、`test_api_route_inventory.py:57,79,147,163–176`、`test_api_route_inventory_pg.py:79–96`。扩清单、handler、backend 白名单、OPERATIONS、CAPABILITIES 和两项测试。C 总数/test 115→117、stage 114→116、port 91→93、G5 99/98→101/100，operations 96→97。复用 proposal_id 探针。后片只增操作，无新增路径或非 cookie realm，离线能力解释数维持 9。扩 `test_workbench_actions_http.py` 逐操作负例。

测试 P human_review_matrix、both_endpoint_permissions、ceiling_and_revoke_restore、permit_bound_fields、approval_only_zero_links、reject_replay、member_erase。K review_actor_injection。W ordered_evidence、revoked_clears_detail、reject_reason、stale_review。

## D　先交付读守卫、隔离和擦除

迁移 **next free**，后缀 `li_visibility`。只交读保护与清除，生产无实例写入、无新 API。以合成已创建批次验证。

- ontology.relations 新增可空 li_generation uuid，无默认值，非空部分唯一 (tenant_id,world,li_generation)，既有独立边、派生边为 NULL。新增 ontology.backing(K,generation_id PK,relation_id,proposal_id,version,status,valid_until,created_at,ended_at)，FK proposal，UQ(proposal_id,version)，同 relation_id 未结束部分唯一，索引(status,valid_until)。状态 live/quarantined/ended。独立边不写 backing。旧批次仅作历史，禁止改写原批次 ID。来源清除先锁并按代清边，再删 backing 和依赖，不允许把失效边改成 NULL。
- owner 内部 ontology.visible、ontology.quarantine、ontology.end_generation（relations AFTER DELETE）、runtime.erase_generation、runtime.sweep。仅 nexloop_domain_worker 可 EXECUTE authz.maintain，限定清扫服务，只能批量到期、隔离和提交 NX-029 待办，不能自行 DELETE 正式边。B 的失效函数通过 evidence/提议状态触发器联动 backing、许可和待办。定时器按截止索引分批处理，读守卫不依赖定时器。
- visible 对 NULL 代沿原授权路径，非空代精确匹配 K、relation_id、generation_id、当前背书和完整证据。读时按数据库当前时间再算最早期限，验原始消息、陈述、更正链、冲突、删除水位、来源消费者和双端擦除状态（0132、0138、0358）。任何未知、断链或不可用均隐藏。使用当前读者双端权限，证据另验来源权。不要给普通邻居读者引文。对失效批次先隔离，锁定冲突仍计入物理基数。
- 在 0226 的双向扫描（0246 改名 authz.nexloop_workbench_read_before_object_fields，0359 外层按关系聚合结果过滤属性组）和 0440 authz.nexloop_machine_neighbors 的两方向 WHERE 加守卫，先过滤再计数、排序、分页。覆盖 `eios/adapters/postgres/ontology_store.py:1005,1016,1109–1114,1163,1583` 的对象附边、子图和 list_relations。NexLoop 业务读取只能经授权 SQL，底层通用读方无法提供授权时排除非空代，不能给应用开放底表。维护、擦除和基数检查仍看物理行。按 SQL 函数体与 Python 查询建立读写者清单，新增引用未分类即失败。检索、缓存命中、Context 组装、规划与执行前重读依赖，旧快照不能授权。首批不向这些包投放新边或候选。0092 Claim 只作证据，`nexloop_eios/role_context_pack.py:18–34` 不增加字段。
- 反查路径为来源 consumer_id / message / claim / statement_key_digest → evidence → proposal 版本 → decision → permit → E 的 intent/receipt，另由 proposal → backing → 本代 Link。来源人可以是第三人。端点走正反索引和 0358 的对象并集。扩 runtime.nexloop_erasure_step，在清空引用前冻结目标，按本代执行 NX-029 强制清除，旧独立边只去本次关联（端点本身擦除仍遵守 0358）。删除水位先于恢复开放、重放和队列续租，保留例外不恢复可见性。取消审核、许可、任务，清搜索、缓存、派生包及引文，失败保持隔离告警并阻止完成。到期清引用前把待撤批次保存在 backing，失效版本不再用于读。独立有效新证据须单独重审，锁内将同代背书换到新版本并留审计，不能借 existing 认领其他边。更正替换必须先独立核准撤旧，再审新。

测试 P before_sweep_and_retention_hold、third_party_source_erase、endpoint_erase_both_sides、duplicate_0414_and_pending_correction、neighbors_counts_and_subgraph、retrieval_cache_plan_dispatch、restore_watermark、independent_edge_survives、context_role_no_projection。W quarantined_hidden。扩 `test_relation_neighbors_pg.py`、`test_relation_purge_union_pg.py`、`test_context_v6_pg.py`、`test_role_context_v6_pg.py`。跑 `test_relation_read_union_pg.py`、`test_relation_erased_values_pg.py`、`test_relation_types_p2_pg.py`。

## E　数据库强制许可，写入与对账

迁移 **next free**，后缀 `li_write`。开关仍无启用入口。新增两表，均 FK proposal，反查索引 (proposal_id,version)，不保存原文、明文请求或端点副本。

- runtime.intent(K,intent_id PK,proposal_id,version,operation,action_name,action_version,request_digest,permit_id FK UQ,state,fence,attempts,lease_until,next_check_at,last_code)，UQ(proposal_id,version,operation)，索引(state,next_check_at)。状态 ready/running/unknown/frozen/terminal/cancelled。
- runtime.receipt(K,receipt_id PK,intent_id FK UQ,proposal_id,version,result,relation_id,generation_id,recorded_at)，索引(relation_id,generation_id)，created 的 generation_id 非空且部分唯一，existing 不发新代。只追加，撤链独立回执。runtime.erase_execution 在清理许可前锁定并隔离旧执行者，按原键完成对账，删回执和意图，保留无原文终态及最小 tombstone。结果未明不得放开读取或丢失待核记录。
- 仅 nexloop_configurator EXECUTE control.bind。可信清单指定租户和已发布关系、两个独立的活动 Action 及其版本、摘要。走可信 Action 发布流程，校验 0016、0319 的 capability、范围和风险，使用已发布定义写 0016 绑定和 off 策略，不授人权、不改 0472。配置轮换使用新 resource_id，旧版本只读，先停用并使旧许可失效。首次纳管拒绝来源不清的存量绑定，先盘点，不接管独立边。
- 仅 nexloop_action_worker EXECUTE authz.reserve、authz.apply、authz.reconcile，且须受限 real 执行服务。owner 内部 control.consume、ontology.write_guard、runtime.erase_execution、control.request_reconcile。复用 C 的 POST，增加 reconcile_link_instance → ontology.relation.reconcile，operations 97→98。对已写入实例，C 的 review_link_instance 可另起复核或撤链版本。真人查阅须 review 和当前可见范围，对账操作另验 reconcile 权，只请求核查。详情展示 unknown、创建批次、已撤销、冻结码和最后核查时间，无强制重发按钮。扩 C 的操作清单、HTTP 测试及目录守卫。
- **防旁路**。将 0016、0319 原写体转 owner-only 内核，原签名包装器仅保留原三角色 EXECUTE 和非受控语义。以数据库实际绑定、请求正名及当前目录按租户判定，tenant_review 在本流程无配置或 off 均拒绝新建，不能通过另一个 resource_id、旧版定义或删配置退出控制。配置与所有入口共享关系锁，锁内再判。受控写只经 apply → 内核。relations BEFORE INSERT/UPDATE/DELETE 的 write_guard 验本事务锁定的消费记录与代。为此 control.permit 增加 consumed_xid xid8、result_generation uuid，按 (consumed_xid,result_generation) 部分唯一，核对当前事务号、操作、精确有序对和签名，不信自设 GUC。禁止更新洗掉标记，删除仅允许同代人工撤销或已锁定的 NX-029 目标。已有独立边沿原独立权限路径，本流程无删除权。底层 `ontology_store.py:1882,1973–2038` 不能绕过触发器。系统派生 0321、0363 仍走原路径。

### 一次提交和未知结果

1. 对冻结版本以规范数组 [tenant,world,operation,proposal_id,version] 的 SHA-256 作稳定 intent_id。审核签发时即冻结键，reserve 幂等写 intent。换进程、重启不换键。服务身份固定，换主体须遵守 0016 principal 核验，不能冒用原主体。规范请求摘要绑定 request_id=intent_id、正名、双端和空 metadata，另签许可及完整冻结项。相同键异载荷、Action 替换一律拒绝。沿用 `nexloop_eios/relation_actions.py:25–64` 的 GovernedRelationLinker、GovernedRelationUnlinker、govern_published_action 和 0007/0016 的 runtime.nexloop_action_claims 主键 (tenant_id,world,action_name,intent_id)，另加业务许可，approval_mode=none 不算已审。
2. apply 在单个短事务内复验服务签名、Action claim/租约和 fence，按一致次序锁权限事实、租户、0016 的租户/世界/正名事务 advisory lock、策略、来源与提议、许可、按类型和 ID 排序的对象。内核复用同批锁，冲突、擦除、改配置与撤链同序，锁竞争失败先回滚再核对。复核真人当前成员、上限、review、证据读、两端读、Action execute、create 和双端 edit，再独立验服务自身 Action、create、双端 edit、读取范围及 change_scope。精确比较 origin、完整签名定义、版本和摘要，只接受活动 low、none、空 policy_refs、postgres、空属性范围。检查端点存在、世界、类型版本与 nexloop_revision，重验 B 全证据及 C 签名、期限和批准版本。任何失配零写入。
3. 先按 0016 有向唯一键查同对，同版本且 metadata={} 记 existing，只记证据关联，绝不认领或改写。不同版本或载荷送审。反向同类型边须真人对该反向批次显式确认双向且基数允许。one_to_one 双侧限一，one_to_many 限每目标一个源，many_to_one 限每源一个目标，many_to_many 两侧不限。锁内再查，冲突回审不自动翻转。新建分配随机 generation_id，消费一次许可，执行 0016 写、绑定 backing、唯一 receipt、Action terminal、intent 终态及审计，同事务提交后 ACK，任一步失败整体回滚。撤链用独立版本、许可、意图及 0319，改查双方主体的 delete 和双端 edit，比较实际代。普通争议先隔离，拒绝凭失效正证重建。撤链审核使用仍可读的失效事件、创建回执及当前端点，不恢复过期 quote。强制擦除只走 D。
4. 断连、超时或 running 租约失联转 unknown，先查原键 Action 终态、消费、回执、backing、实际代和后续撤销。当前 Python 终态捷径（`nexloop_eios/relation_actions.py:41–44`）受控分支也必须对账。已成功只补投递回执，后来撤销仍返回原结果，不复建。缺少应当原子存在的数据库记录视为矛盾，冻结告警。只有取回同一组锁、核实未提交、旧租约过期并递增 fence 隔离旧执行者后，才允许原键重验全部条件，最多再试一次。无法证明一律冻结转人工。撤后确需重建须新提议、新批准、新意图和新代。

测试 U stable_intent_and_payload、reconciliation_matrix。P old_entry_other_action_and_direct_write、wrong_risk_scope_origin、human_service_revocation_matrix、stale_revision_and_expiry、reverse_confirm_and_existing、four_cardinalities_parallel、same_pair_concurrent_delivery、atomic_failure_each_step、disconnect_after_commit、unknown_no_second_write、fenced_retry_same_key、correction_races_apply、unlink_rebuild_old_generation、reapprove_independent_source、erase_execution_residue。W unknown_query_only、reverse_confirmation。扩 `test_relation_actions.py`、`test_relation_unlink_pg.py`，跑 `test_relation_types_p1_pg.py`、`test_relation_derive_one_pg.py`。

## F　开放按租户、关系逐级启用的入口

迁移 **next free**，后缀 `li_rollout`。无新表。control.policy 增加 changed_by_decision uuid（指向同 K 的 runtime.audit.event_id，初始化可空），owner 内部 control.set_policy 和 control.policy_guard（BEFORE UPDATE，禁止越级和旧 revision 覆盖）。到本片才接通模式变更、真实 worker 调度与工作台入口。**合入仍全部关闭**。

- 仅认证 real 租户 owner 经 C 的受治理 POST 执行 set_link_instance_policy → ontology.relation.configure，operations 98→99。另验实际 Action 权和上限。nexloop_api 仅执行治理入口，配置员不能开关，审核员不能自授。配置、双绑定、检查结果和积压通过 C 列表的 owner 专属策略区读取，空列表亦可管理。无新增 GET，更新 C 的清单及守卫。写预期 revision、操作者、原因码和变更审计，按关系锁递增 revision。禁止客户端选择租户、世界或执行身份。
- 先在隔离环境走合成 real 全链路，验收通过后逐租户逐正名 off → propose（只收之后新增的提议，可读不可批）→ execute（再次确认，逐条审核、执行）。升级时存量待审须重验并生成当前策略版本，不能沿用旧批准。关闭或降级立即拒绝新批准和新建链，off 同时停止新提议，取消未执行许可。已提交结果继续对账，失效隔离、撤销、擦除与告警不停。策略异常默认拒绝。按租户和类型观测冲突、撤审、失效到隔离及清理的延迟、unknown 数和最老年龄，无原文指标。看到越权、漏隔离或对账矛盾立即关该组，禁止回滚掉读守卫。
- 0264 模拟进程和 0288 影子事件从捕获、领取、模型、审核、配置到执行均无路径。模拟角色即使带真实摘要也不得调用，real 服务带 sim、shadow、test、NULL 或伪造 real 均拒绝。验证任务、许可、Action claim、外发、真实边和模拟账本增量均为零，且无真实凭据加载。测试环境用合成 real，不开放 test 世界。

测试 P owner_policy_cas_and_default_off、tenant_relation_isolation、propose_only_and_shutdown_drain、sim_shadow_no_path、publication_to_directed_link、negative_zero_writes、system_derived_unchanged。全链从 0472 发布、独立可信绑定、模式切换、新消息与 Claim、真人批准、受限服务到 0016 读回，逐段断言条数和方向，禁止直接插入业务前置行。W owner_modes、propose_only、shutdown_reconcile。跑 A–E 全部守卫及 `test_nx041_stand_ins_pg.py` 全文件。

## ADR-051 决定和验收追踪

表中节点沿用上文的文件和命名约定。上线前以同一候选的完整 CI 和隔离 PG 结果为准，未通过不得开放写入。

|条目|切片|最低验收节点|
|---|---|---|
|§2.1 增量、种类、目录、唯一端点|A/B|U kinds_and_modality、unique_endpoints，P incremental_no_replay、catalog_and_binding_gate|
|§2.2 连续原话、三次复核、反证|A/B/C/E|U unicode_span、single_span_both_ends，P source_tamper_matrix、negative_and_correction、permit_bound_fields、stale_revision_and_expiry|
|§2.2 失效、隔离、擦除、撤销|B/D/E|P before_sweep_and_retention_hold、third_party_source_erase、endpoint_erase_both_sides、independent_edge_survives、erase_execution_residue|
|§2.3 真人和服务分权、禁止旁路|C/E|P human_review_matrix、both_endpoint_permissions、human_service_revocation_matrix、old_entry_other_action_and_direct_write、atomic_failure_each_step|
|§2.4 方向、同对、基数|A/E|U inverse_and_ambiguity，P reverse_confirm_and_existing、four_cardinalities_parallel、same_pair_concurrent_delivery|
|§2.4 稳定键和未知结果|E|U stable_intent_and_payload，P disconnect_after_commit、unknown_no_second_write、fenced_retry_same_key|
|§2.5 世界、AT-064 和包边界|B/D/F|P sim_shadow_no_path、context_role_no_projection、retrieval_cache_plan_dispatch，test_claim_store_pg.py:235|
|§4 默认关闭、灰度及关停|F|P owner_policy_cas_and_default_off、tenant_relation_isolation、propose_only_and_shutdown_drain，W owner_modes|
|§4 迁移、隔离、最小权限、去重和写守卫|B–F|P tenant_acl_and_erase、duplicate_and_reject_replay、permit_bound_fields、old_entry_other_action_and_direct_write，逐表 FK/ACL 守卫|
|§4 契约、origin、证据页、撤权和对账|A/C/E|K closed_examples、state_matrix、origin_roundtrip，W ordered_evidence、revoked_clears_detail、unknown_query_only|
|§4 验收，全部种类、中文、否定、更正、到期和逆名|A/B/D|U kinds_and_modality、unicode_span、inverse_and_ambiguity，K closed_examples，P negative_and_correction、before_sweep_and_retention_hold|
|§4 验收，真实 PG 正向与零写入|C/E/F|P publication_to_directed_link、approval_only_zero_links、negative_zero_writes（仅发布、仅批、任一端缺权、伪世界、无许可、撤权、过期逐项断言）、wrong_risk_scope_origin|
|§4 验收，并发、重复和断连|E|P four_cardinalities_parallel、same_pair_concurrent_delivery、disconnect_after_commit、unknown_no_second_write|
|§4 传播，副本、竞态、清扫前、第三人及双端|D/E|P duplicate_0414_and_pending_correction、correction_races_apply、before_sweep_and_retention_hold、third_party_source_erase、endpoint_erase_both_sides|
|§4 传播，撤后重建、恢复、旧批准、残留及独立边|C/D/E|P ceiling_and_revoke_restore、unlink_rebuild_old_generation、restore_watermark、neighbors_counts_and_subgraph、erase_execution_residue、independent_edge_survives|
|§4 传播，既有安全边界和派生回归|D/F|P context_role_no_projection、sim_shadow_no_path、system_derived_unchanged，0092、0321、0363 对应回归见 D/E|

## 负责人确认的两个参数

1. 批准后排队可能超时。业务许可最长 15 分钟，取证据和授权截止的更早值，超时重审。0016 短命令签名期限独立保留，不随之延长。
2. 热门关系会争用同一把锁。仅在已证明未提交且旧执行者已隔离时允许原键再试 1 次，unknown 持续 5 分钟告警，不能证明未提交时始终不重试。
