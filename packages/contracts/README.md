# NexLoop v1 目标契约

这些 JSON Schema 与合成示例是交接规格，不是已实现的 OpenAPI，也不是上游接口。Codex应生成类型与契约测试，并让 FastAPI、TypeScript RuntimeAdapter 和 EIOS bridge 共用一份语义定义。

| 文件 | 用途 |
|---|---|
| event-envelope.schema.json | 服务端正规化后的事件；不是无鉴权public body |
| action-intent.schema.json | 待核验的业务意图；不是执行许可 |
| ontology-mutation.schema.json | 有证据的实例变更提案；不含DDL/Schema改写 |
| context-manifest.schema.json | 每次实际模型请求的来源、版本与工件清单 |
| run-command.schema.json | 内部RuntimeAdapter启动命令；凭据只传reference |
| evolution-candidate.schema.json | 冻结的候选演进与评估输入；不能自携发布许可 |
| candidate-definition.schema.json | ADR-019：未匹配到 Schema/实例的候选定义（类型/属性/词表值/别名/实例），只能暂存、粘合或进人工审核 |
| review-decision.schema.json | ADR-019：人类审核决定（approve/merge_into/reject），reviewer 由服务端会话解析，审核是受治理人类 Action |
| claim.schema.json | NX-019：从已持久化消息提取的带原文证据 Claim（候选知识，非正式对象）；提取器永不产出 verified_fact，隐性推断只能是 hypothesis |
| context-pack-v6.schema.json | NX-023：Context pack v6。消息 Run 携带冻结的 v2 核心（bindings、user_statement、formal_facts、current_constraints、supply），带可选 relationship_context 段时为 v4 核心（当前陈述只收已解决的用户陈述，hypothesis 只作证据），绑定时由 SQL 重新推导；Role Run 携带冻结的 v3/v5 核心（role 段、服务触发作为 current_event），加策略、目标与控制快照、正式状态、未确认执行、带标签证据、语义、预算报告与显式 insufficient；每个条目带来源 revision、规范内容 hash 与读取时的当前 READ 决策，SQL 逐条对源行复核；正式区不收 Claim，真实世界不收 hypothesis；不含浮点数；v2–v5 冻结，旧 Run 继续用原协议 |
| workbench-world-model.schema.json | 企业世界模型 W1：工作台只读视图 `GET /api/v1/workbench/world-model`，即租户已发布模型的元数据（对象类型及属性、关系类型、事件类型、Action、Function、实例计数）。不含实例内容；负责人限制组的属性只给名字和 withheld；没有写入对应物 |
| workbench-world-model-v2.schema.json | 世界模型中文注释（负责人 2026-10-29）：同一接口的 v2 返回体。每个标识加 `gloss` 与 `gloss_source`（manual / machine / null；manual 的空串表示人工清空、只显示英文），关系另有 `inverse_gloss` 与 `inverse_gloss_source`，快照加 `glossary`（`manifest_version`、栏目名 `sections`）。只是显示元数据，不是业务事实；v1 保留不变 |
| workbench-pending.schema.json | K4（负责人 2026-11-01）：工作台首页“待我处理”只读视图 `GET /api/v1/workbench/pending`。六类固定类别（问题、审批、补救、回复升级、接管到期、待审核候选定义，不含告警确认），每类计数、最老等待秒数与最老一项引用；按服务端推导的当前角色可处理的事项过滤，问题的 `audience` 只影响排序；最多 20 条问题摘要；全零时 `all_clear`。`run-outcome` 1.1 的 `question` 是其来源，1.0 不变 |
| consumer-port-event.schema.json | NX-041 S7：消费者端口事件。孪生（NX-042）在模拟世界中产生入站事件的唯一入口；孪生只给合成 Consumer、事件种类、模拟内容和自身的版本、种子、步数，世界时间、事件 ID、序号由服务端给出；只接受已登记的 sim/shadow 世界，全部为 simulation 数据，不是事实，也不触发任何 Action |
| context-pack-sim.schema.json | NX-041 S7b：模拟世界中 Run 的 Context。v6 只适用于 real（bindings.world_id 固定为 real），模拟世界用自己的包、自己的装配入口；来源只有合成 Consumer 的生成画像与人设（S3）和孪生经消费者端口写入的事件（S7）。条目沿用 v6 的条目形状，每条都标 source simulated，不是事实；不读取任何 real 的会话、Claim、对象或记忆 |
| consumer-twin.schema.json | NX-042 T1：消费者孪生的一个版本——明确写出的假设（只是假设，不是事实）、决策层参数（每个行为都是区间，不给单个概率，D4）与生成器版本；不含任何真实内容（D5），长期保留、不随模拟世界删除；负责人经受治理 Action 发布（D7），版本号、摘要、校准（报告引用与状态）和状态（published / retired，只追加）由服务端冻结；没有通过校准报告的版本为“未校准”，NX-043 不能选用 |
| strategy-version.schema.json | NX-043 X1：实验比较的策略版本——只有低风险杠杆（D1）：跟进时机、在已发布的人设版本之间选择、非营销外联目的开关；价格、优惠、营销同意一律不是杠杆；负责人经受治理 Action 发布，版本号与状态（published / retired，只追加）由服务端冻结；策略不决定真实派发 |
| experiment-registration.schema.json | NX-043 X1：实验的预登记（D3）——假设（只是假设）、候选与对照策略版本、筛选用的孪生版本、主要指标、护栏、样本量、成熟窗口、预算、结束时间与分配种子，全部必填，登记后冻结；护栏与成熟窗口留空的成员取 D4、D6 默认值，填写的只能更严；候选组不超过 20 人、对照组不少于候选组（D2）；首批没有优惠预算（D1、D5）；开始时再查一次，选用的孪生必须当前已校准（D9）；不能打开任何一层真实派发 |
| twin-sample.schema.json | NX-042 T2：模拟世界中种子化群体抽样的一个孪生实例——每个行为给出区间与名义覆盖率（不给单一概率，D4）和在区间内抽出的一次模拟结果（抽到的概率不输出）；同一种子与孪生版本逐字节一致；一律为模拟输出（origin twin、data_mode simulation），带孪生版本与校准状态，未校准的孪生可以运行但输出标明“未校准”，NX-043 不能选用（D7）；永远不是事实、用户陈述或 Claim |
| twin-calibration-report.schema.json | NX-042 T5：一个孪生版本的冻结校准报告——只用 real 的聚合指标（T4：real 世界、real 人设、每组至少 30 个消费者，只有计数和比率），1–3 个互不重叠、都在版本发布之后的校准窗口，各自按时间与参考窗口切分并按消费者分组，报告列出每个窗口贡献的单元数；每个（行为，窗口，分组）单元给出区间、观察比率、是否覆盖和 Brier；覆盖率对照名义值（80% 区间为 70%–90%，D3）；结论 passed / failed / insufficient_sample（少于 16 个单元，不下结论）/ not_calibratable（没有真实聚合数据的行为、或只有一个可校准行为，保持未校准，D4）；小于 30 的排除计数记为“<30”；同一版本用过的窗口不能再用，报告记录尝试序号和最近 3 次结论，最近 3 次里有 failed 就不可选用（K=3）；只有 passed / failed 追加校准事件，passed 才可被 NX-043 选用（D7）；写入后不可修改 |
| machine-capabilities.schema.json | NX-062 M3：`GET /machine/v1/capabilities` 的返回体，即一把机器密钥当前能调用的能力：密钥 scope ∩ 当前机器能力允许表 ∩ 机器主体当前授权，由 SQL 在每次请求时计算。这是 MCP 与 SDK 工具清单的唯一来源；kind read 是一次调用，write 是 prepare 加 commit（M5）。M5 之前对所有密钥都是空列表；租户、world、actor 只由服务端从密钥推出，不出现在返回体里 |
| machine-error.schema.json | NX-062 M3：machine_key realm（`/machine/v1/*`）的统一拒绝体。只给固定错误码，从不回显请求值、密钥、摘要或内部标识；只有 429 与 503 可重试，429 另带 `Retry-After`。错误码：unauthenticated、query_not_allowed、rate_limited、rate_policy_missing、unavailable、busy；依赖不可用、业务或控制检查拒绝且无更具体响应时返回 503 unavailable。兜底时，链底为 ValueError、KeyError、TypeError、AttributeError（含子类），且任一包装类型或其基类名以 Unavailable 结尾，也归入该 503。未处理的程序或 SQL 缺陷（如数据库函数缺失）返回 500 internal_error，不可重试 |
| machine-read-object.schema.json | NX-062 M4a：`POST /machine/v1/read` 的 object.get 返回体，即密钥所在 world 中的一个对象。只返回元数据，以及读取动词投影中为该类型登记的属性，投影在 SQL 内执行；不返回正文、消息引用、外部订单号、联系方式和内部执行主体。首批只开放 Commitment 与 CommercialRecord |
| machine-read-object-list.schema.json | NX-062 M4a：object.list 返回体，每页最多 50 条，按对象 ID 排序，`next_after` 是下一页游标；看不到的对象直接略过、不计数，不返回总数，也不返回隐藏数（L6 N2）；属性规则同上 |
| machine-read-object-neighbors.schema.json | NX-062 M4b：object.neighbors 返回体，即一个可见对象的一跳邻居，经受治理关系与登记的引用属性连接。只给类型和 ID；邻居的类型必须已授权且可见；每组最多 20 个，`more` 表示还有没有更多可见邻居；看不到的一律不计数（L6 N2） |
| machine-read-commitment-list.schema.json | NX-062 M4b：commitment.list 返回体，即可见的承诺（open、ended 或 all），每页 50 条。只给 ID、revision、登记时间和登记属性；不给承诺原话、客户姓名、事件、证据引用和异常文本；不返回总数 |
| machine-write-request.schema.json | NX-062 M5c：POST /machine/v1/prepare 与 /commit 的请求体（capability、intent_id、params，commit 另带 prepare_digest）。commit 时重传完整参数，服务端只存摘要并重算；参数只能是能力登记的键，出现身份字段返回 422 |
| machine-prepare.schema.json | NX-062 M5c：prepare 返回体：prepare 摘要（在 SQL 里绑定租户、客户端、world、能力、意图和规范化参数）、10 分钟有效期、规范化参数；服务端不存参数 |
| machine-intent.schema.json | NX-062 M5c：写入意图的状态，即 commit 的返回（待审批时 202）和 GET /machine/v1/intents/{id} 的返回。phase 为 prepare、pending_approval、committed、refused；已结束的意图对同一 commit 返回首次结果，即使已过 prepare 有效期；只含结果码和 ID |

## Schema之外必须实现的语义检查

JSON Schema验证不是授权。tenant/actor/world从已认证服务端上下文绑定，并和body一致性核对；不允许调用者任选租户。`mode=real`必须`world_id=real`，其他模式必须独立世界；shadow虽读取经授权的真实快照，派生产物仍写shadow世界。

所有ref必须在本租户/世界下解析并校验Property权限。datetime区间必须有序；not_after必须当前有效；请求deadline取预算和凭据有效期的较小值。digest由服务端按明确的canonical JSON规则重算，不信任客户端传入。参数由已注册Action特定Schema二次验证。

幂等ID只能由稳定业务意图派生，不由每次模型tool_call_id派生。同ID换payload返回409。`expected_versions`缺少必需资源时拒绝；示例不是完整运行permit。

对象创建使用服务端分配/验证的stable ref。已验证事实必须有可核对证据，不能因为`epistemic_kind=verified_fact`而提升可信度。`set_property`不可绕开特定类型/属性Action规则；Schema新增/删除与权限变化不在实例mutation中。

演进design/validation case集合不得重叠，近重复和同一客户的相关案例须按策略分组；候选版本不得覆盖parent；`accepted_for_release`不代表已经发布。Publisher在独立身份下生成许可并调用EIOS，不修改此文件让候选获取权限。

## 示例与检查

`examples/*.valid.json`全部是合成test场景，不包含真实消费者、真实密钥或可用生产URL。占位hash只是格式样例。运行`python tools/validate_handoff.py`仅验证交接包结构；部署前还必须实现语义、权限和真实PG契约测试。

## ADR-019 附加语义检查

`candidate-definition` 永远不能被直接应用；`status=published` 只能由 `review-decision.approve` 经 EIOS schema 注册链产生。`review-decision.reviewer_ref` 必须是已认证的人类主体且持有 `ontology.schema.review` 权限，服务端重算并忽略客户端传入值。`merge_into` 的 `merge_target_ref` 必须与候选 `kind` 同类且同租户。`reject` 不得携带 `publication`。模拟/shadow 世界的候选不进入 real 审核队列。
