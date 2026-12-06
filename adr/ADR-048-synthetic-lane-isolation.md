# ADR-048｜合成 persona 的 Run 进专用队列，由独立领取者在零费档和默认拒绝出口下运行

- **状态**：已接受（负责人 2026-12-03 批准："按推荐，批准 ADR-048"）。2026-12-02 由 L4 起草，方案经 L6 审过。
  - 2026-12-07 修订 §2.1 末句（负责人："ADR-048 按建议改文字，不补实现"）：文字改为与在役代码一致，行为不变。
- **依据**：
  - 任务 NX-038（S6 演进验收，AT-048 段 B 的合成采样）。
  - ADR-045（合成模型故障开关）；ADR-020 §3（服务主体的最小 Action/队列授权）；ADR-023（回复保证与 reply_unknown 对账）。
  - 代码基线：在役发布 3461b1b3 与 main beb6f1ee。下文引用的文件在两者间没有差异。

## 1. 背景

AT-048 段 B 要在 real 世界里用合成顾客（persona `simulated_agent` / `synthetic`）采样，前提是这些 Run 与真实车道隔离、零费、零外发。同代只读核对时停在了契约缺口，原因有四：

1. **队列不排他**。所有 Run 都进 `operations`。队列由调用方决定：
   - `context_runtime_bridge.py:92`、`conversation_runtime_bridge.py:92`、`role_activation.py:12`、`plan_reevaluation.py:242` 用默认值 `'operations'`；
   - `message_relay.py:374/382`、`reply_fallback.py:118` 用 relay run profile 的 `queue` 键。

   SQL 照收不核。库里没有"车道"实体。
2. **领取者不排他**。`NexLoop.queue.operations:1` 同时用于 accept（入队）和 lease（领取），所以 runtime_worker、message_relay、role_queue 都持有同一 Action。role_queue 只为 Role Run 入队（`plan_reevaluation.py:234`），实际上成了同权的领取主体。
3. **零费没有保证**。以下三处都写死了 `runtime_profile: deepseek-flash`：
   - reply-guarantee v1–v3 的兜底 Run；
   - plan-reevaluation v1/v2；
   - relay run profile。

   即使在役 Agent Host 是 deterministic-test 档，合成会话仍可能起计费 Run。
4. **出口不是默认拒绝**。`app-host.nft.template` 的 forward 基链 policy 是 accept，只靠逐网段的 `ct state new drop` 兜底，未列出的网段可以新建连接。input 链、IPv6、Docker 内置 DNS 的上游转发、host 网络模式都不在覆盖内。

另外，同代核对的"固定发送、原意图查询、内部升级"三项 Action 当时没有定位，本 ADR 一并写定（§2.5）。

## 2. 决定

### 2.1 专用队列，车道由 SQL 判定
- 新增队列 `synthetic`，对应 capability 与 Action `NexLoop.queue.synthetic:1`。
- 新增 SQL 函数 `authz.nexloop_lane_queue(tenant, world, consumer)`：persona 为 `simulated_agent` 或 `synthetic` 时返回 `synthetic`，否则返回 `operations`。persona 只取 `control.nexloop_consumer_personas`，该表由治理 Action 或合成生成写入，客户端写不了。
- **consumer 不从 Python 传入**。各 accept/bind 包装函数在 SQL 内从已绑定的行取 consumer：
  - 入站消息与兜底取 MessageAssignment 或原入站消息；
  - Role Run 与复评 Run 取 plan。

  `nexloop_lane_queue` 只由这些包装函数在内部调用，对 public 和各服务角色 revoke。
- **查不到 persona 行时回落到 `operations`，即回落到真实车道。** 漏配 persona 的合成会话会进真实车道，因此采样卡保留停止项："首轮入站后其 job 在 `synthetic`，否则停止"。
- 车道在 enqueue 时判定一次，并记在 job 上（连同所用 persona 的 revision）。之后重试、租约过期、重启都不改队列。persona 在入队后改变，不迁移已入队任务。复评是新 Run，按当时的 persona 判定。
- 合成队列没有在役领取者时，任务停在 pending 并告警（`synthetic_queue_stalled`），**不回落到 operations**。
- 调用方传入的队列值在过渡期只用于核对。部署层开关 `NEXLOOP_LANE_QUEUE_ENFORCE`：
  - `check`：不一致只记事件；
  - `enforce`：按 SQL 判定入队，传入值不一致即拒绝。

  run profile 的 `queue` 键保留，relay 加载 profile 时仍要求它（2026-12-07 修订）。车道提示不是 `synthetic` 时沿用它，包括 `check` 模式（提示恒为 operations）、`enforce` 下的真实 Consumer、取不到提示这三种情况：
  调用方先按 `authz.nexloop_lane_queue_hint` 选队列，合成车道同时改用 `deterministic-test`（`lane_queue.lane_choice`）；
  登记时 SQL 按 Run 的绑定行重新判定车道，`enforce` 下队列与车道不一致即拒绝。
  原文是“`queue` 键在 `enforce` 下拒绝加载”，这一条没有实现，也不再要求实现。

### 2.2 领取者排他
- 新表 `control.nexloop_queue_claimants`（tenant, world, queue, principal, 登记与撤销记录）。lease 要同时满足三条：
  - 持有队列 Action；
  - 在登记里；
  - 未撤销。

  Action 授权只是必要条件。
- 登记和撤销只经 security definer 函数（固定 search_path，只授配置员角色），不直接 insert；表对 public 与全部服务角色 revoke。
- `synthetic` 只登记新主体 `synthetic_runtime_worker`，它有自己的凭据，service-grants 新版本只授它 `NexLoop.queue.synthetic:1` 与 run-outcome 同类授权。
- message_relay 与 role_queue 持有 `NexLoop.queue.synthetic:1` 只为 accept。它们不在登记里，因此不能 lease。role_queue 不再是同权领取主体。runtime_worker（operations 的领取者）也不能 lease `synthetic`。
- operations 上现有的多主体授权本 ADR 不收窄。后续可对 operations 同样启用登记（先 `check`），另立任务。

### 2.3 车道级零费不变量
- enqueue 时（accept/bind 包装内），SQL 对 `queue='synthetic'` 且 `runtime_profile<>'deterministic-test'` 的 Run 一律拒绝，零写入。
- 覆盖四类 Run：入站消息、Role、复评、回复兜底。
- 档位按 job 已记录的车道核对，不重新计算车道。
- lease 层再核一次"job 车道为 synthetic ⇒ 档位为 deterministic-test"，作为纵深防御。
- 零费不依赖 run profile、复评策略或回复策略写对。推荐同时发布 reply-guarantee v4，按车道选兜底档（synthetic 用 deterministic-test），使合成车道的兜底路径可用，而不是被拒。
- 合成车道有自己的 Agent Host 实例，运行配置为 `runtime_profile: deterministic-test`，不含 `model_configuration_file`、`model_tariff_file`，不挂模型 key。在役 Agent Host 不改。

### 2.4 出口默认拒绝
- 合成车道的两个服务（synthetic runtime worker、synthetic Agent Host）放在独立网络上，网段与网桥名都固定，由部署变量给出。
- APP_HOST 的 NexLoop nft 表新增 regular chain `synth_lane`：先写显式放行，最后一条是无条件 `counter drop`。
- 对车道源地址的跳转加在两处：
  - forward 基链，紧随 `ct direction reply accept` 之后；
  - **input** 基链。车道访问 APP_HOST 本机端口（网关等）走 input，不经 forward。
- forward 基链的 policy 不改。它作用于整机的全部转发流量，不只属于本车道。
- 只放行两类目的地：
  - DATA_HOST 的 PostgreSQL 端口；
  - 车道内部 worker 与 Host 之间的端口。

  不放行：模型 provider、企业端点、参考端点、互联网、APP_HOST 网关端口、Valkey。
- **IPv6**：车道网络关闭 IPv6，nft 另按网桥加同等的 IPv6 drop（forward 与 input）。
- **DNS**：车道内外部解析不可用，以部署后的探测为准：一次性容器在车道网络上解析外部域名必须失败，否则为部署停止项。具体手段在批 5 实测前确定，本 ADR 不预定。
- **host 网络**：output 跳转对 host 网络模式不起作用，改由 compose 测试禁止车道服务使用 `network_mode: host`，以及指向车道外服务的 `network_mode: service:*`。
- **部署前停止项**：只读核对 APP_HOST 的 br_netfilter 状态（决定同网桥流量是否经过 forward）。结果未知，或与模板假设不符，则不应用规则、不上线车道服务。
- **验证**：
  - 渲染校验（`nft -c`）；
  - 部署后读链结构：末条无条件 drop、放行条数、input/forward 跳转、IPv6 drop；
  - 一次性容器主动探测：到模型 provider、企业端点、网关端口、IPv6、外部 DNS 都不通，到 DATA_HOST PG 通；
  - `post_deploy_check` 的 inventory 基线：现有服务不变，只多出车道两服务。

### 2.5 第 5 项 Action 清单
语义取自 `contact_restrictions.py:157-169`：

| 语义 | 资源 | 种类 |
|---|---|---|
| 固定意图 POST 投递 | `eios:action:nexloop.service.request:1`（`effect_execution.py:31`，EFFECT_ACTIONS 见 `effect_contexts.py:29`） | 业务 Action |
| 同 intent GET 查询 | `eios:action:nexloop.service.query:1`（`effect_execution.py:41`） | 业务 Action |
| 查询触发与对账 | `eios:action:nexloop.service.receipt_reconcile:1`（`effect_execution.py:42`）；回复侧的 `reconcile` verb 在 `authz.nexloop_reply_command` 中 | 业务 Action |
| reply_unknown 内部升级 | 签名端口 `nexloop.reply.guarantee:1`（service-grants 授 reply_guarantor；`escalate` verb 见 `contact_restrictions.py:123`） | 服务端口，不在 action_definitions 里 |
| 企业投递（一并读回，只记录，不作判据） | `eios:action:nexloop.enterprise.deliver:1` | 业务 Action |

以上都不在 `api-routes.v1.json` 的 HTTP routes 中。核对时：业务 Action 读 `active`；端口读其授权事实是否存在。

### 2.6 批次与 PR 规则
| 批 | 内容 | 走法 |
|---|---|---|
| 1 | 本 ADR | main 队列 |
| 2 + 3 | 迁移（只新增文件）：车道函数、job 车道与 persona revision、claimants 及其 definer 函数、各包装函数、零费不变量；队列 capability 与目录配置；service-grants 与 stage-principals 新版本；Python 调用点改造、run profile 加载器、过渡开关 | **一个** Schema PR；批 3 不得单独先合；新 Action 在同一提交内更新 `test_stage_register_pg` 的计数 |
| 4 | reply-guarantee v4（配置与迁移） | 单独一个 Schema PR |
| 5 | compose 车道两服务与网络、运行配置示例、nft 模板、告警规则 | 单独一个部署配置 PR，走 ack-policy |
| 6 | 运行单：发布、br_netfilter 停止项、nft 应用、`check`→`enforce` 切换、回滚 | main 队列 |

- 迁移合并前对 main 和最新已发布基准（最新 release tag；在役发布若更新，也比对）检查只新增文件。
- 新表与新函数跑全套守护（db_boundary、tenant_fk、system_catalog、copy guard、erasure coverage、definer search_path、catalog head）。
- 第 2–5 批同一 release 发布。部署顺序：迁移 → 授权 apply 与 claimants 登记 → compose → nft → `check` 观察 → `enforce`。
- 切到 `enforce` 且不一致事件为零之前，AT-048 段 B 的同代核对不重签。

## 3. 理由与代价

- 车道由 SQL 按服务端 persona 判定：队列选择从调用方配置变成服务端事实。客户端、run profile 或 Python 默认值都无法把合成会话放进真实车道，反之亦然。
- 代价：persona 缺行时回落到真实车道。选择回落而不是拒绝，是为了不让真实顾客因 persona 缺失而无法服务。采样侧用"首轮 job 在 synthetic"停止项兜住。
- 登记表与 Action 授权分离：不必拆分既有的队列 Action，也不必重排 accept 路径的授权，就能让领取排他。
- 零费放在 SQL 不变量上：三处策略文件写死计费档，逐一改配置容易遗漏，enqueue 拒绝一处就能覆盖全部 Run 类型。
- 专用链加末条 drop、不改基链 policy：只影响车道网段，回滚是删一张链和几条跳转。
- 代价：多两个常驻服务，连接预算相应增加；部署前须核对 br_netfilter 并做探测。

否决的替代：
- 复用在役 Agent Host 并临时改为 deterministic-test 档——会影响 real 流量，同代核对规则不允许临时改配置（2026-12-02 L6）。
- 把 forward 基链 policy 改为 drop——作用于整机转发，回滚面过大（2026-12-02 L6）。
- 由 Python 传入 consumer 再判定车道——调用方的值不是服务端事实（2026-12-02 L6）。
- 只靠 reply-guarantee v4 保证零费——不覆盖复评与 relay run profile（2026-12-02 L6）。

## 4. 影响

- **迁移**：新增一个迁移文件（临时编号，由调度合并时重编号），已发布迁移不动。
- **授权与配置**：
  - service-grants 新版本：新主体 `synthetic_runtime_worker`；message_relay、role_queue 增加 synthetic 队列的 accept 用途；
  - stage-principals 同步；
  - capabilities、system-actions、system-catalog-names、world-model-glossary 新增 `NexLoop.queue.synthetic`；
  - reply-guarantee v4。
- **部署**：
  - compose 新增两服务与车道网络；
  - nft 模板新增 `synth_lane` 及跳转、IPv6 drop；
  - 新部署变量（车道网段、网桥名、`NEXLOOP_LANE_QUEUE_ENFORCE`）；
  - 告警规则 `synthetic_queue_stalled`。
- **验收**：AT-048 段 B 执行卡改为按本 ADR 核对：
  - 车道判定与 enforce；
  - claimants 恰为 synthetic runtime worker 一个主体；
  - `synth_lane` 链结构；
  - §2.5 的 Action 读回；
  - 车道 Agent Host 的运行配置；
  - 零费不变量在役。

  段 A 的登记是否因领取者全集变化而重读，由验收方另定。
- **不变**：operations 车道的队列、授权、在役 Agent Host、forward 基链 policy。
