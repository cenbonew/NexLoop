# ADR-049｜效应请求（effect_submit）的派发时复查：授权派生在一次请求内只做一次；跨请求复用只允许由 PostgreSQL 在派发事务内全量复核

- **状态**：已接受（Accepted）。负责人 2026-12-08 接受，§5 六项按调度员建议答复（见 §5.1）。原为提议稿；2026-12-08 起草。只有设计，没有实现，没有跑任何测试。
  - 2026-12-08 修订（评审意见 1–4）：§3.2 改为逐层核对 SQL 后的结论；§1.2 更正包装链的现行函数体所在迁移；§4.1 补四类输入；§4.3 改告警口径；“未核实”清单相应缩减。
  - 2026-12-08 再修订（评审通过第二稿）：“未核实”一节改写为 §7 实现前置条件（每条带闸门）和 §8 已知未测。方案的分步顺序没有变。
- **依据**：
  - 任务 NX-064（效应请求时限）。门槛脚本 `scripts/acceptance/nx064_p99_gate.py`，设计 `docs/implementation/NX-064-effect-timeout-design.md`，ADR-029c。
  - 先例：ADR-028（效应工具路径的前后两次 guard）、ADR-029 / 029a / 029b（信封复用，SQL 每次照常复核）、ADR-031（一次读取内对象级派生只做一次，尾部再派生一次并比对）、ADR-032（一次检查内身份只解析一次）、迁移 0096 / 0107（语句内授权断言 memo，带总开关）。
  - 直接先例（relay `context_prepare`，已在 main）：592b0731、ae7e6481、6be5da54，说明见 `docs/implementation/nx064-relay-reuse.md`。做法是“派生一次，每个目标的检查照旧”，并带逐目标回退和回退计数。
  - 2026-12-05 的只读性能排查（私有证据，不入库；本文只引用其中的结论，不引用主机信息）。
  - 代码基线：main 913a03ce。下文的文件和函数均按此提交。

## 1. 背景

### 1.1 门槛

- 门槛取 Host 端直方图（kind `host_op`）：p99 所在桶的上界 × 1.5 ≤ 2000 ms，即上界 ≤ 1333 ms；样本不少于 1000；样本不足记 `insufficient`，不算通过。
- 没有 Host 端数据时脚本改读 guard 端直方图（`guard_op`）并加 300 ms 估算，此时 guard 端 p99 上界要 ≤ 1033 ms。
- 1000 个样本和 2000 ms 时限都不降低。要过门槛，这条路径大约要快一倍。

### 1.2 派发时复查的实际路径（按代码核对）

一次 `effect_submit` 的调用顺序：

1. **Host → guard**：`/internal/v1/runtime/effects/submit`（`runtime_control.py`，效应端点分支）。guard 每个请求都重新读取凭据并认证（`runtime_worker.py` 的 `_FreshGuard.service`），再进 `Backend._invoke`。`_invoke` 打开一个 `authority_request_scope`（`backend.py`），所以 O1 请求内 memo 对这条路径已经生效（同一请求内同一查询的解析结果复用，上限 5 秒）。
2. **`RuntimeActivationPort.effect_tool` → `_effect_tool`**（`runtime_activation.py`）。先打开 `request_envelope_scope`，然后在**一个事务**里依次做：
   - `resolve`：`authz.nexloop_runtime_activation_hint`，签名后调 `authz.nexloop_runtime_activation_command`（verb `resolve`），再用 `_identity` 取 Run 身份。
   - `run_lock`：`pg_advisory_xact_lock('nexloop-role-effect:' || run_id)`。
   - `guard_before`：在 `run_envelope_scope`（ADR-029b，只对 relationship、context_formal、catalog 三类信封）内构造并签名一次完整的 `authorize`。构造时要准备：
     - Run 的 Action 证明 `_run_proofs`：对 Run 凭据允许的每个 Action，先读一次定义（`PostgresActionDefinitionReader.get` → `authz.nexloop_read_action_bundle`），再解析一次 EXECUTE 授权（`_proof`）；
     - Context 读取证明 `_context_read_proof`；
     - 目录信封 `_context_catalog_envelope`、角色信封 `role_envelope_for_run`（连带 `formal_reads_for_role`、`policy_envelope_for_role`）、关系信封 `_context_relationship_envelopes`、正式事实信封 `_context_formal_envelopes`。

     这些构造函数各自从连接池另取连接，各自用 `_identity` 取一次 Source 身份。然后取执行锁 `_execution_lock`，在事务连接上执行 `authorize`。
   - `intent`：`EffectIntentPort._execute_in_transaction`（`effect_intents.py`）。它再读一次 Action 定义，再解析一次 EXECUTE 授权，调 `authz.nexloop_effect_catalog_hint`，再取角色、正式事实、策略信封，**直接调用** `catalog_envelope_from_hint` 构造目录信封（没有经过 `scoped_envelope`），调 `preflight_scope`（另一个短事务里的 `authz.nexloop_service_catalog_scope`），最后执行 `authz.nexloop_effect_intent_command`。
   - `guard_after`：再算一次 `_run_proofs`，签名 `authorize`（`final_recheck=true`），取执行锁并执行。按 ADR-028 和迁移 0173，这一次只复查激活核心（凭据、Run 证明、Source 授权、租约与 fencing、绑定、`not_after`）和 Context 工件是否仍可用，不带 Context 信封。
3. **SQL 侧**（逐层核对的结果见 §3.2；函数体以“最后一次定义它的迁移”为准，检索不区分大小写）：
   - `authz.nexloop_runtime_activation_command`：最外层是 0456 的车道包装（只处理 `register`），其下是 0176 的函数体。0176 对 `final_recheck` 直接调 `…_v0051`（0107），再到 `…_v0038`（0038）和核心 `…_v0037`（0312）。也就是说 **`guard_after` 不经过任何 Context 包装层**。`guard_before` 的完整 `authorize` 则从 0176 进入 `…_before_inspect_scope_v0360`（0398），再经 0092、0085、0075、0064、0063、0053、0052 各层到同一个核心。
   - `authz.nexloop_effect_intent_command`：0461（签名后才取 Run 锁，并调 0085 的角色策略 `claims_current` / `claims_tail`）→ `…_before_role_policy_v0081`（0110）→ `…_before_outbound_v0077`（0075 的函数体）→ `…_before_formal_current_v0065`（0064）→ `…_before_role_ttl_v0063`（0063）→ `…_before_roles_v0062`（0053，目录信封在这一层校验）→ `…_v0052` → `…_v0041` → `…_v0040`（三者的现行函数体都在 0453）。
   - Action 授权断言：`authz.nexloop_assert_action_authority`（0107 的语句内 memo）→ `…_before_action_memo_v0106`（0045，浏览器令牌分支）→ `authz.nexloop_nonbrowser_assert_action_authority_v0044`（0034 的函数体）。
   - 语句内 memo 已存在（0096、0107）：`assert_read_authority` 和 `assert_action_authority` 在**同一语句、同一可见快照、没有新取 advisory 锁、本事务没有写过授权输入表**时，对完全相同的断言复用上一次的“允许”结果，命中时仍重算全部时钟条件和 `directory_hash`。它的键含 `statement_timestamp()` 和 `pg_current_snapshot()`，所以不跨语句。relay Source 派生类的读取断言**不在** memo 的准入范围内（0107 的注释写明只准 configured、`type-property-v1`、`accepted-message-v1`）。
4. **不在这 1.3 秒里的派发检查**：真正对外派发前，效应 worker 调 `authz.nexloop_assert_intent_dispatch_controls`（`goal_controls.py`；0097、0109、0153）。它核对 intent 写入时捕获的控制快照（暂停、目标版本、之后发生的相关控制事件），并调 `control.nexloop_contact_assert_intent` 直接读 `control.nexloop_contact_restrictions`。这一步是异步的，不计入 `effect_submit` 的耗时。**本 ADR 不动它。** 它核对的控制快照是在 intent 写入时由 SQL 触发器取的（§3.2 第 3 点），与 Python 侧的输入无关。
5. **准入事务不读联系限制**。逐层读过 §1.2 第 3 点列出的 intent 命令各层，以及准入会写到的表上的触发器（`nx026_commitment_intent`、`nx022_capture_effect_controls`、`nx026_commitment_submission`，0097、0111），都没有读 `control.nexloop_contact_restrictions`。联系限制只在两处生效：来信入库时的保护触发器（0109），和上面第 4 点的派发前检查。2026-12-05 的排查把“联系约束”列在准入步骤里，这一处不准确：该处没有给出代码位置，准入里实际读的是效应上下文的控制项（`allow_effect`、预算、有效期，见 0453 的 `…_v0040`），不是联系限制。

### 1.3 现有的版本号

派生读到的输入里，只有两类有租户级版本号：

- **租户授权版本** `control.nexloop_tenants.authority_revision`。`authz.nexloop_authority_facts` 和 `authz.nexloop_service_credentials` 的任何增删改都由触发器把它加 1（0004）；受信配置、派生规则登记等也显式加 1（0050、0084、0142、0211、0381 等）。`directory_hash` 是凭据行加上租户版本和租户状态的 SHA-256（0034），每个签名证明都带着它，SQL 每次断言时重算并比对。
- **控制版本头** `control.nexloop_control_heads(tenant_id, world).revision`（0068）。暂停、恢复、预算、目标版本、联系限制的建立和解除都经 `control.nexloop_nx022_bump` 推进它。

业务对象行（EffectControl、Role、角色链接、PlanStep、Consumer、目录对象、RelationshipAssessment）、Run 凭据、激活与租约、Context 工件、角色策略计数，都**不受这两个版本号覆盖**。

### 1.4 哪些是测量，哪些是推断

| 项 | 性质 | 来源 |
|---|---|---|
| stage 上 guard 端 `effect_submit`：p50 ≈ 1102 ms，p95 ≈ p99 ≈ 1334 ms（25 次调用，7 天，查询日 2026-11-02） | 测量 | NX-064 设计 §5 |
| 2026-12-05 的一轮：p50 落在 1334 ms 桶，p99 落在 1862–2048 ms 桶 | 测量（由该次排查报告，本文没有重新读取样本） | 私有证据 |
| 超时请求在 2000 ms 被中止，所以直方图右侧被截断，真实 p99 可能更高 | 推断 | 同上 |
| 开发机 guard 端 submit：常载 0.23–0.26 s，降速时 1.20–1.43 s | 测量（一次手工测量） | ADR-029b §2 |
| relay `context_prepare` 的客户端 SQL：240 → 238 → 143 条 | 测量（开发机） | 592b0731、ae7e6481 的提交说明 |
| 路径里没有同步的外部调用，耗时全部在平台自身 | 按代码核对 | `effect_intents.py` 模块说明；本文 §1.2 |
| SQL 不信任 Python 侧给出的任何“构造时间”，控制快照完全在 SQL 内取得，准入不读联系限制 | 按 SQL 逐层核对 | 本文 §3.2、§1.2 第 5 点 |
| 1.3 秒在 `resolve` / `guard_before` / `intent` / `guard_after` 之间怎么分 | **没有测量** | — |
| 一次 `effect_submit` 的客户端 SQL 条数、SQL 内部完整派生次数 | **没有测量** | — |
| stage 空闲时 1.1 s 而开发机 0.25 s，差别主要来自 APP_HOST 到 DATA_HOST 的往返次数乘以单次往返时延，再加取连接 | **推断** | 两组数字的对比，没有直接证据 |
| §2.2 列出的重复项各占多少毫秒 | **推断**（只按代码数出重复，没有计时） | 本文 |

结论：**方向可以定，但各步的收益要等步骤 0 的剖析才有数字。** 本文不承诺某一步单独能达到 2 倍。

## 2. 决定（提议）

分步做，前一步过了门槛就停，后一步不做。

### 2.1 步骤 0：先剖析（不改授权语义）

- 给 `_effect_tool` 的各阶段（`_effect_tool` 里已有只在失败时使用的 `stage` 变量）记录成功请求的墙钟耗时和客户端 SQL 条数；SQL 内部的完整派生次数用开发机上的计数替身测（方法同 `tests/test_load_chain_pg.py` 的逐调用方 SQL 剖析）。
- 开发机一组，stage 一组。stage 上只加数字型的运维诊断字段，不含任何标识符。
- 另外单独计数：`guard_after` 的拒绝次数，并区分原因（证明到期、`directory_hash` 变化、事实摘要变化、租约或 Run 到期）。这是为了量出“复用的输入在 intent 写入之后必然被拒绝”这种情况是否存在。按 §3.2 的核对，`guard_after` 带的证明只覆盖授权事实，intent 写入不改这些行，所以预期为 0；如果实测不为 0，对应项目就是“安全但没有收益”，从步骤 1 里删掉。
- 产出：一张“阶段 × 耗时 × 往返数”的表，写进 `docs/implementation/`。步骤 1 的项目按这张表排序，表里不占时间的项目不做。

### 2.2 步骤 1：方案 A，一次请求内派生一次，每个目标的检查不变（推荐先做）

范围严格限定在一次 `effect_tool` 调用（一个 `request_envelope_scope`，一个派发事务）之内，请求结束即丢弃。候选项来自代码阅读，以步骤 0 为准：

1. **Source 身份一次**。`_context_read_proof`、`_context_relationship_envelopes_now`、`_context_formal_envelopes_now`、`catalog_envelope_from_hint`（guard 和 intent 各一次）现在各自取连接、各自 `_identity`。改成一次请求内对同一个 Source 摘要只取一次，之后传递。后续每个授权单元打开时照旧比对 `directory_hash`（`PostgresAuthorityProvider.open_unit_of_work`），不一致即 `stale`。
2. **Action 定义与 Run 证明一次**。`_run_proofs` 在 `guard_before` 和 `guard_after` 各算一次，`intent` 又读一次效应 Action 的定义。改成一次请求内每个 Action 版本只读一次定义、只构造一次证明输入。SQL 在每条命令里照旧用当前状态核对证明里的事实摘要、`directory_hash`、过期时间，并锁定当前有效的定义。
   - 这一项会去掉 `guard_after` 之前 Python 侧对每个 Action 定义的重读（`authz.nexloop_read_action_bundle`）。去掉后，“定义在 `guard_before` 与 `guard_after` 之间被停用”仍会被拒绝，依据是：`control.nexloop_action_definitions` 上的任何增删改都由触发器 `action_definition_authority_revision` 推进租户授权版本（0008），`directory_hash` 随之变化，`guard_after` 里每个 Run 证明的断言都会拒绝（0034 的函数体）。对外错误码相同，内部诊断的阶段标签会从“构造”变成“SQL 拒绝”，等价测试只比对外结果和写入。
   - 复用的证明带着构造时的 `expires_at`（构造时刻加 20 秒，`signing.py` 的 `SIGNED_COMMAND_TTL`）。SQL 要求它晚于当前时刻、且不超过当前时刻加 25 秒。所以复用只会让剩余寿命变短。剩余寿命不足 5 秒时不复用，重新构造。
3. **目录信封在 `intent` 阶段复用**。调用方没有传 `request_scope` 时，`intent` 的目录信封内容与 `guard_before` 的相同，改走 `scoped_envelope`。传了 `request_scope` 时信封内容不同，只复用其下的对象与属性授权（按 ae7e6481 的 `projection_authorities` 方式：一次授权单元，逐目标检查，逐目标回退）。
4. **角色、正式事实、策略信封**已经走 `scoped_envelope`，请求内只算一次，不改。

不变的部分：
- 前后两次 guard 都保留，`guard_after` 仍在 intent 写入之后、同一事务内由 SQL 全量复查激活核心。
- SQL 函数一个字不改，因此不需要迁移。
- 锁的顺序不变：Run 级 advisory 锁 → 执行锁 → 行锁。
- 任何一项复用失败（异常、缺失、SQL 拒绝），该目标回到现在的单独路径重做一次，并计数（同 6be5da54 的 `fallback_targets`）。重做仍被拒绝才是拒绝。

### 2.3 步骤 2：方案 D，SQL 侧一条语句内同一对象的派生只做一次（步骤 1 不够时做）

- 对象：`authorize` 语句校验多个信封时，对同一个 Source、同一个对象重复执行的 relay Source 对象级派生。
- 做法照 ADR-031 / 0191：一次调用内对象级派生做一次，属性部分逐属性照做，**调用结束前再完整派生一次并要求与第一次相等**，不等就拒绝。
- 或者把 relay Source 派生类断言纳入 0096 memo 的准入范围。前提是它读到的每张表都在 0096 的失效触发器覆盖之内，并有覆盖测试证明；有一张表不在覆盖内就不纳入。
- 只新增迁移，已发布的迁移不改。旧函数体保留为仅属主可调用的 `…_before_…_v04xx`，供等价测试和回滚。沿用 0096 的总开关（会话 GUC 只能关，不能开）。

### 2.4 步骤 3：方案 B1，跨请求复用已签名的证明与信封，SQL 照常全量复核（步骤 2 仍不够时做）

- 复用的是 **Python 侧构造出来的已签名输入**，不是 SQL 的判定结果。ADR-029 / 029b 已经在同一个 Run 内这样做，本步把范围扩到同一个 Source 的不同 Run。
- 键：租户、world、Source 凭据摘要、Source 的 `directory_hash`、签名密钥 `key_id`、目标（类型、对象 id、字段集合）和操作。信封类型另加其内容摘要。
- 有效期：只到信封内最早的 `expires_at` 之前 5 秒（现有 `RUN_ENVELOPE_MARGIN`）。**不设独立的时间 TTL。**
- 使用规则与 ADR-029 相同：SQL 对复用的信封和新信封一视同仁地按当前状态全量复核；被拒绝就丢弃该键下的条目，用全新构造的输入重做一次；只缓存成功构造的结果，不缓存拒绝。
- 存放：guard 进程内存，有上限，按最近使用淘汰。**不放 Valkey**（理由见 §3.3）。
- 签名密钥轮换：进程的签名密钥 `key_id` 变化，或 SQL 第一次以“密钥不在有效集合内”拒绝时，**清空整个缓存**，不逐条走“拒绝后重做”。
- 收益上限：Run 证明和命令外层声明的寿命只有 20 秒，SQL 也不接受超过 25 秒的到期时间，所以这两类输入跨请求复用的窗口很短。B1 的收益主要来自信封里的读取证明，其寿命由各自的授权判定决定。步骤 0 之后要先算出实际可复用的比例，再决定做不做。

### 2.5 现在不做：方案 B2，SQL 侧跨请求的判定 memo

即“命中时 SQL 跳过完整派生，只核对版本号”。理由见 §3.4。将来要做，须另立 ADR，并先满足 §3.4 列出的前提。

## 3. 理由与代价

### 3.1 四个方案的对比

| | A 请求内复用 | B 跨请求（B1 输入复用 / B2 判定 memo） | C 时间 TTL | D SQL 侧集合化 |
|---|---|---|---|---|
| **正确性论证** | 只少构造，不少检查。SQL 每条命令照旧按当前状态核对事实摘要、`directory_hash`、过期时间和信封内容。和现在相比，Python 侧输入最多“旧”一个请求的时长，而这些输入现在在 `guard_before` 与 `guard_after` 之间本来就隔着同样长的时间 | B1：同 A，复核方一个字不改，陈旧输入只会导致拒绝后重做，不会导致放行。B2：正确性取决于“每一个输入都被键里的某个版本号覆盖”，漏一个就是漏检 | 不成立：TTL 窗口内撤权、改角色、加联系限制、删除更正都看不到 | 同一语句内对同一对象的派生结果相同；尾部再派生一次并比对，语句执行中途的变化会被发现并拒绝 |
| **什么使它失效** | 请求结束；任一目标 SQL 拒绝 | B1：`directory_hash` 变（任何授权事实或凭据变更）、证明到期、SQL 拒绝。B2：键内任一版本号变 | 只有到期 | 语句结束；本事务写了授权输入表；尾部比对不等 |
| **存储不可用时** | 无外部存储。内存里没有就按现在的路径做 | B1：进程内存，无外部存储；进程重启后为空，走现在的路径。B2：memo 表不可用时走完整检查（同 0096 的 `read_memo_ready`） | — | 无存储 |
| **预期耗时影响** | 减少客户端往返和取连接。relay 先例是 238 → 143 条。本路径的数字待步骤 0 | B1：同一 Source 的后续 Run 省掉大部分构造往返；SQL 侧校验耗时不变。B2：最大，但不采用 | 最大 | 减少 SQL 内部重复派生；往返数不变 |
| **影响面** | 只有 `runtime_activation.py`、`effect_intents.py`、`service_offerings.py` 的效应路径；不动 SQL | B1：guard 进程内存和同样三个文件。B2：授权核心的全部断言函数 | 全部授权判定 | 授权核心 SQL（需迁移、等价测试、回滚体） |
| **结论** | 推荐，先做 | B1 作为第三步备选；B2 现在不做 | 否决 | 第二步 |

### 3.2 为什么 A 和 B1 在结构上安全（按 SQL 逐层核对）

结论先说：**在读过的两条链上，SQL 不把 Python 侧给出的任何字段当作“新鲜”的依据；派发检查用的控制快照完全在 SQL 内取得。两条都成立，方案 A 不需要调整。** 下面是每一层的依据。

**1. `guard_after` 会复用的 Run 证明**（`authorize`，`final_recheck=true`）

| 层 | 迁移与函数 | 对证明做了什么 |
|---|---|---|
| 车道包装 | 0456 `authz.nexloop_runtime_activation_command` | 只处理 `register`，其余原样下传 |
| 终检分支 | 0176 同名函数体 | 声明或载荷里带任何 Context 信封即拒绝；要求执行标记已存在；调 `…_v0051`；之后直接查 Context 工件仍可用（状态、摘要、保留期按当前时钟） |
| 执行锁 | 0107 `…_v0051` | 取执行锁；锁等待之后重跑完整核心；对 Run 绑定行和执行标记取 `FOR SHARE` 并比对；返回前**再跑一次**核心 |
| 输入绑定 | 0038 `…_v0038` | 对 `authorize` 只是转调核心 |
| 核心 | 0312 `…_v0037` | 用当前有效密钥验 HMAC；外层声明的 `expires_at` 必须晚于当前时刻且不超过当前时刻加 25 秒；激活、任务、Run 绑定、Run 凭据各行取 `FOR SHARE` 并按当前值比对（租约、fencing、`owner_epoch`、命令摘要、`not_after`、Run 凭据状态与到期）；`run_proofs` 的个数必须等于 Run 凭据允许的资源数，逐个要求 `expires_at` 在同样的 25 秒窗口内、资源在允许清单内且不重复，逐个调 `authz.nexloop_assert_action_authority`；函数末尾对派发方声明和每个 Run 证明**再断言一遍** |
| 断言 | 0107 memo 包装 → 0045 → 0034 的函数体（现名 `authz.nexloop_nonbrowser_assert_action_authority_v0044`） | 锁凭据；取当前身份快照；声明里的租户、凭据、主体、world、`directory_hash` 必须等于当前值；事实覆盖必须完整（`authz.nexloop_fact_coverage`，0033）；对每条事实行取 `FOR SHARE`，用当前行重算记录摘要并与证明里的比对；对租户行取 `FOR SHARE`；最后再取一次身份快照，再比一次 `directory_hash` 和到期时间 |

证明里由 Python 给出的时间字段只有 `expires_at`。SQL 只把它当上限用：必须晚于当前时刻，且不能超过当前时刻加 25 秒。没有“签发时间”“构造时间”一类字段，SQL 也不从它推断任何状态。授权是否成立完全取决于断言时刻的身份快照、事实行和 `directory_hash`。

**2. `intent` 阶段会复用的目录信封**

| 层 | 迁移与函数 | 对信封做了什么 |
|---|---|---|
| 外层 | 0461 `authz.nexloop_effect_intent_command` | 带角色信封时先验 HMAC 和到期，再取 Run 锁；调 0085 的 `authz.nexloop_role_policy_claims_current`（策略绑定行 `FOR SHARE`；`effect_units` 用 `runtime.nexloop_effect_submissions` 的**当前计数**判定，不取自任何证明）和 `…_claims_tail`（写入后再数一次） |
| 回复绑定 | 0110 `…_before_role_policy_v0081` | 兜底 Run 只许提交绑定的回复；写出站消息行。不读目录信封 |
| 角色正式事实 | 0075 的函数体（`…_before_outbound_v0077`） | 写入前后各算一次 `authz.nexloop_role_formal_current`，不等即拒绝 |
| 角色期限 | 0064（`…_before_formal_current_v0065`） | 写入后核对各证明的到期 |
| 角色绑定 | 0063（`…_before_role_ttl_v0063`） | Role Run 必须带角色信封，按当前状态核对 |
| **目录** | 0053（`…_before_roles_v0062`） | SQL 自己从 Run 的绑定行求出 `hint`（`authz.nexloop_effect_catalog_hint`，0453：验 HMAC、25 秒窗口、Action 授权断言前后各一次）；调 `authz.nexloop_service_catalog_scope` 校验信封；要求信封得出的供给与 `hint` 的供给相等、Consumer 相等；写入后**整套再做一遍**（内层命令、目录校验、Action 授权断言、到期） |
| 目录校验 | 0178 `authz.nexloop_service_catalog_scope` | 验信封的 HMAC（当前有效密钥）和载荷摘要；取 Source 的当前身份；对信封里的两个读取证明各调 `authz.nexloop_read_object`；调 `authz.nexloop_assert_service_offering`（0178：对供给和绑定对象行取 `FOR SHARE`，比对当前 revision、绑定属性、`valid_until` 与当前时钟）；返回前把两个读取和供给断言**再做一遍** |
| 读取断言（relay Source） | 0142 `authz.nexloop_assert_relay_source_read` | 锁凭据；当前身份；`directory_hash` 相等；`expires_at` 晚于当前时刻；**在 SQL 里重新派生**（`authz.nexloop_relay_source_derivation`），把规则摘要、Consumer、登记 revision、类型、限制摘要与证明里的逐项比对；`expires_at` 不得晚于规则的 `valid_until`。进入前先查该 Consumer 是否正在擦除（`runtime.nexloop_assert_not_erasing`，0132） |
| 内层 | 0453 `…_v0052`、`…_v0041`、`…_v0040` | 每层各自验 HMAC 和 25 秒窗口，Action 授权断言前后各一次；`runtime_refs` 必须等于 SQL 从 Run 的效应上下文读到的值；声明里的 `definition`、`capability` 必须与当前有效的已发布行**逐字段相等**；效应上下文、Consumer、定义各行加锁并按当前值比对 |

目录信封的外层声明里**没有任何时间字段**。信封里两个读取证明各有 `expires_at`，同样只作上限。供给内容、revision、Consumer 都由 SQL 从当前行重新读出，再与信封比对。

**3. 派发检查用的控制快照**

- 写入点：0453 `…_v0040` 插入 `runtime.nexloop_effect_submissions` 时，触发器 `nx022_capture_effect_controls` 执行 `runtime.nexloop_nx022_capture_effect_controls`（0097，之后没有被重新定义过）。
- 快照的每一项都取自 SQL 内的行：`control_revision` 是触发时刻 `control.nexloop_control_heads` 的当前值；`scopes` 来自 intent 行的 `consumer_id` 和 `action_name`（两者由 `…_v0040` 从效应上下文和允许名单得出），以及 `authz.nexloop_role_run_bindings` 的角色；`goals` 来自 `control.nexloop_run_goal_bindings`。
- 没有任何一项取自 Python 传入的声明或载荷。Python 传入的 `runtime_refs` 只用于和 SQL 读到的效应上下文比对相等（0453 `…_v0052`），不写进快照。
- 所以复用旧输入**不会**把派发检查的基线提前：基线永远是 intent 写入那一刻 SQL 读到的控制版本头。之后发生的控制事件由 `authz.nexloop_assert_intent_dispatch_controls`（0097、0109、0153）在派发前发现。
- 另注：intent 行自己还有一列 `control_revision`，取自效应上下文（绑定时写入）。这是现有行为，与本 ADR 无关，本 ADR 不改。

**4. intent 写入会不会让 `guard_after` 复用的输入必然被拒**

`guard_after` 只带 Run 证明，证明的摘要只覆盖授权事实行。intent 写入改的是 intent、outbox、提交记录、效应上下文的 `reserved_units`、共享预算台账、目录绑定、出站消息、承诺证据，都不是授权事实，也不推进租户授权版本。所以在读过的函数体里不存在“复用的证明覆盖了刚被 intent 改掉的行”的情况。`effect_units` 和预算都是 SQL 按当前行现算的，不在任何证明的摘要里。步骤 0 仍然单独计数来确认（§2.1）。

**5. 由此得到的结论**

只要 SQL 一侧不变，陈旧的输入只有两个结果：仍与当前状态一致，于是放行，这与全新构造的结果相同；或者不一致、已到期、密钥已停用，于是拒绝，然后回退重做。**在上面读过的各层里，没有“陈旧输入被放行而全新输入会被拒绝”的路径。**（2026-12-08 补注：这个结论只对规则不含 `TrustedTimeRef` 时间谓词的策略成立，边界见 §9。） 这个结论的边界是：`guard_before` 经过的 Context 包装层（0398、0092、0094、0085、0075、0064、0063、0053、0052）和读取断言的其余派生分支没有逐行读。步骤 1 的第 1、3 项涉及 `guard_before` 的输入，补读并经独立评审通过之前不得实现（§7 第 1 条）；第 2 项（`guard_after` 的 Run 证明）和目录信封在 `intent` 的复用，依据已经齐全。等价测试（§4.2）对全部项目取证。

### 3.3 为什么不用 Valkey

- 合同规定 Valkey 可丢弃、PostgreSQL 拥有业务状态。授权判定的依据不能放在 Valkey。
- B1 复用的是已签名信封，放进 Valkey 并不会让伪造变容易（有 HMAC，SQL 也会复核），但会把授权申请材料暴露给多一个存储，并引入“存储不可用时怎么办”的分支。进程内存没有这个分支。
- guard 是多进程（ADR-024），进程内存意味着各进程各自预热。这是接受的代价；步骤 0 之后如果数字显示跨进程共享才够，再单独提出，届时必须写明：只存已签名输入，读不到或读失败一律走未缓存路径，绝不因读不到而放行。

### 3.4 为什么 B2 现在不做

1. **输入没有被版本号覆盖全。** §1.3 列出的业务对象行、Run 凭据、租约、工件可用性、角色策略计数都不在两个版本头之内。要让“陈旧条目不可能命中”，必须先给每个输入找到版本来源，并写一个覆盖测试：派生链读到的每张表，要么在键里，要么在失效触发器里，缺一张测试就失败（0096 对语句内 memo 已有同类做法）。
2. **事务内验证需要锁。** 只读版本号而不加锁，另一个事务可以在验证之后、本事务提交之前提交撤权。未缓存路径靠完整检查对底层行加的共享锁和 `guard_after` 挡住这种并发（0162 的说明写明授权读取对租户行取 `FOR SHARE`，与配置写入的 `FOR NO KEY UPDATE` 互斥）。B2 跳过完整检查后，必须自己对键里的每个版本行取同等效力的锁；没有版本行的输入则仍要锁底层行，这又回到了完整检查。租户行上的锁在 NX-052 已经出过争用问题（0162），再加一类持锁方要先评估。
3. **时钟条件不属于任何版本号。** `valid_until`、`expires_at`、`retention_until`、Run 凭据 300 秒寿命，命中时必须逐条重算。条件一多，命中路径就接近完整检查。
4. **影响面是全部授权断言。** 收益最大，出错的后果也最大。在 A、D 的实测结果出来之前，没有理由先承担它。

### 3.5 否决的替代

- **C 时间 TTL 缓存**：否决。合同要求当前的权限和联系约束在派发时执行，而不只在规划时。TTL 窗口内的撤权、成员或角色变更、联系限制、更正与删除都会被漏掉，窗口再短也是“概率低”而不是“不可能”。（现有 O1 请求内 memo 的 5 秒上限是请求内的上限，不是跨请求 TTL；本 ADR 不改它，也不以它为先例。）
- **去掉或弱化 `guard_after`**：否决。它是锁等待之后的派发时复查（ADR-028）。
- **调高时限或降低样本数**：否决，任务明确不允许。
- **`effect_bind` 与 `context_prepare` 并行、每客户复用 Goal/PlanStep**：属于 relay 侧，不在本 ADR。

## 4. 影响

### 4.1 派生的每个输入，以及它如何被覆盖

| 输入 | A / B1 下由谁保证 | D 下由谁保证 |
|---|---|---|
| 租户、world、调用主体 | 来自服务端认证的 session，进键；`_assert_query_binding` 照旧 | 语句内不变 |
| 派发方服务凭据（状态、到期、world） | guard 每请求重新认证；`directory_hash` 含凭据行，SQL 每次断言重算 | 同左 |
| 租户状态与授权版本 | `directory_hash`；B1 的键含它 | 同左 |
| 授权事实（subject、membership、actor、authentication、application、subject_authority、resource_graph、grants、scope、controls、policies、revision） | 任何写入推进授权版本，`directory_hash` 即变；证明带逐条记录摘要，SQL 复核 | 0096 失效触发器 |
| Run 凭据（有效、到期、作废、Source 的 `directory_hash`） | 不缓存；每条命令由 SQL 的身份快照判定 | 不缓存 |
| 激活、租约、fencing、绑定、`not_after`、执行标记 | 不缓存；前后两次 guard 由 SQL 判定 | 不涉及 |
| Action 定义与 capability（已发布、当前有效、摘要、效应 Action 允许名单、后继证明） | 版本内容不可变；有效性由命令事务内 SQL 锁定并比对 | 同左 |
| relay Source 派生：规则、登记、指向该 Source 的绑定、对象存在、对象 schema 版本、负责人限制的属性组、限制摘要 | SQL 校验信封时按当前状态重新派生（不变） | 语句内一次，加尾部再派生并比对 |
| 正式事实：EffectControl（`allow_effect`、`budget_units`、`executor_principal`、`valid_until`）、Role、角色链接、PlanStep | SQL 校验信封时读当前行并比对；时钟条件每次重算 | 同上 |
| 关系评估（含更正、取代、删除） | 同上 | 同上 |
| 目录：供给、绑定、Consumer、供给版本、请求范围 | 同上；`intent` 命令尾部再核对（`preflight_scope` 的注释写明正结果不是派发许可） | 同上 |
| Context 工件（可用、摘要、保留期） | `guard_after` 直接查（0173），不缓存 | 不涉及 |
| 角色策略与 `effect_units` 计数 | 不缓存；0085 在 Run 锁下读写 | 不涉及 |
| 控制版本头、暂停、目标版本、联系限制 | 不在 `effect_submit` 内；效应 worker 派发前照旧检查（§1.2 第 4 点） | 同左 |
| 签名密钥 | `key_id` 进键；SQL 按当前有效密钥验 HMAC | 同左 |
| 时钟（所有到期与有效期） | 不进键；每次由 SQL 重算；B1 条目只活到最早到期前 5 秒 | 命中时全部重算（0096 规则） |
| 全局运行开关 `REAL_DISPATCH_ENABLED` | 不在 `effect_submit` 路径上。它是**派发 worker 进程**的配置，作为事务内设置传给 SQL，由派发前检查判定（0153）；租户和 Action 两级开关是表行，改动会推进控制版本头。`runtime_activation.py` 和 `effect_intents.py` 都不读它，任何缓存也不读它 | 同左 |
| 全局运行开关 `REMEDIATION_ENABLED` | 不在 `effect_submit` 路径上。它只决定后台服务是否提出补救意图（`remediation.py`、`background_services.py`） | 同左 |
| 其他开关：车道模式（0456）、语句内 memo 总开关（0096）、合成故障开关（ADR-045）、恢复期间的派发围栏（0147） | 车道模式只影响 `register`；memo 开关只能关，关掉即走完整检查；故障开关只影响 `start` / `resume`；恢复围栏在派发前检查里。都在 SQL 侧按当前值判定，不进任何键 | 同左 |
| Source 主体本身被停用或擦除 | 凭据停用或删除、主体与成员关系事实变更，都经 0004 的触发器推进租户授权版本，`directory_hash` 即变；每次断言先取身份快照，凭据已吊销或到期时快照本身报错（0142 的注释）；成员擦除显式推进授权版本（0352）。B1 的键含 Source 的 `directory_hash`，变了就不命中；即使命中，SQL 断言也会拒绝 | 同左 |
| Consumer 正在擦除 | 每次读取断言在 SQL 里查（`runtime.nexloop_assert_not_erasing`，0132、0142），不进键 | 同左 |
| 签名密钥轮换 | A：请求内不跨越进程的密钥变更；SQL 按 `key_id` 只认当前有效的密钥，停用后一律拒绝。B1：`key_id` 变化或第一次因密钥被拒时清空整个缓存，不逐条重做 | 同左 |
| intent 写入改动的计数与策略行（`effect_units` 的提交计数、效应上下文 `reserved_units`、共享预算台账） | 不在任何证明的摘要里，SQL 按当前行现算（§3.2 第 4 点）。如果实测发现某类复用输入在 intent 写入后必然被 `guard_after` 拒绝，那一类是“安全但没有收益”，步骤 0 单独计数，步骤 1 不做 | 不涉及 |

### 4.2 等价测试

原则：同一份数据库状态、同一个请求，分别走“复用开”和“复用关”，要求**判定、对外错误码、SQLSTATE、回执字段、写入的行**完全相同。旧路径保留为参照（A / B1 用开关，D 用保留的旧函数体）。

变更用例，每个都做三种时机：请求之前；`guard_before` 与 `intent` 之间；`intent` 与 `guard_after` 之间（用另一个会话持锁制造等待）：

1. 撤销 Run 的 Source 对效应 Action 的 EXECUTE 授权；撤销派发方的队列 Action 授权。
2. 成员关系或角色变更：membership 失效，角色链接停用，角色链接 `valid_until` 到期。
3. 联系约束：对该 Consumer 建立联系限制、解除联系限制，三种时机都做。准入事务不读联系限制（§1.2 第 5 点），所以这里断言三点：准入结果在开与关之间相同；写入的控制快照里的 `control_revision` 在开与关之间相同，并且等于 intent 写入时刻的控制版本头（限制在写入之前建立的，快照已包含它；在写入之后建立的，由派发前检查按现有规则处理，包括“绑定到来信的回复在受限期间仍可发出”这条现有例外）；效应 worker 的派发检查结果在开与关之间相同。
4. EffectControl：`allow_effect` 改为 false，预算耗尽，`valid_until` 到期。
5. 删除与更正：关系评估被更正或取代；Consumer 被擦除；信封引用的对象被删除。
6. 租户与 world 切换：两个租户里 id 相同的对象，同一进程先后处理，不得互相命中；real 与模拟 world 同理。
7. 凭据：服务凭据吊销或轮换；Run 凭据作废或到期。
8. Action：效应 Action 版本停用，后继版本发布（ADR-046 的路径）。
9. 派发中的并发变更：第二个会话在构造完成之后、SQL 执行之前提交变更；要求结果与“复用关”一致，并且绝不出现“关时拒绝、开时放行”。
10. 回退：让某个目标的复用抛错，要求走单独路径、结果相同、回退计数加 1。
11. 未配置时不静默通过：目录未发布或配置为空时，命中数为 0 的统计必须显示为“无数据”，不得算成通过。

另加：
- 随机交错测试：固定种子，随机排列上述变更与请求，逐步比对开与关。
- 往返计数测试：用记录连接断言一次请求内 Source 身份、每个 Action 定义各只读一次（同 `tests/test_batch_authorities.py` 的记录连接用法）。
- 步骤 2 的覆盖测试：派生链读到的每张表都在失效触发器或尾部比对之内。
- 按仓库规则：迁移类改动另跑 `db_boundary`、`tenant_fk`、`system_catalog`、擦除覆盖等守卫测试；不得有 skip 或 xfail。

### 4.3 计数与指标

- `reuse_hits` / `reuse_misses`（按类别：source_identity、action_definition、run_proof、catalog_envelope）。
- `fallback_targets`：复用失败后走单独路径的目标数（沿用 6be5da54 的命名）。
- `reuse_refused_then_rebuilt`：复用的输入被 SQL 拒绝后用全新输入重做的次数，以及其中重做后放行的次数。对 A 和 B1，这种情况**偶尔出现是正常的**：证明在两次使用之间到期，或者期间确有授权变更。告警条件是“重做后放行”的比例**持续高于基线**，不是“不为 0”。基线取上线后第一周在 stage 的实测值，写进运行单；持续高于基线说明某类输入的键或寿命估计不对，要查，但不代表有漏检（放行与否仍由 SQL 判定）。
- 各阶段耗时与往返数（步骤 0 的字段，长期保留）。
- 告警按“没有样本就是无数据，不是通过”的规则；回退比例持续偏高时提示，但不影响判定。

### 4.4 回滚

- 步骤 1 和步骤 3：配置开关，默认关；关掉即回到现在的路径，不涉及数据。stage 先开，过门槛后再定默认值。
- 步骤 2：0096 的总开关可立即停用 memo；函数体回滚靠一个新迁移把保留的旧函数体换回。已发布的迁移不改。
- 任何一步出现“关时拒绝、开时放行”的证据，立即关闭并按安全事件处理，不等复现。

### 4.5 不在本 ADR 范围内

- 时间 TTL 缓存；SQL 侧跨请求判定 memo（B2）；把授权依据放进 Valkey。
- 效应 worker 派发前的控制快照与联系限制检查。
- 前后两次 guard 的存在与检查范围；持久化先于 ACK 的顺序；结果不明时先查询对账、不盲目重试的规则。
- 时限 2000 ms、样本数 1000、门槛公式。
- relay 侧（认领等待、`context_prepare`、Goal/PlanStep 复用）。
- Host 到 guard 的连接保活（每请求新建 TLS）。它与授权无关，但门槛量的是 Host 端时间，所以它计入门槛；建议作为 NX-064 下的独立小项处理，见待定问题 4。
- 第二个 harness、新的外部依赖。

## 5. 待负责人决定

1. 是否同意分步顺序：步骤 0 剖析 → A → D → B1，过门槛即停；B2 现在不做。
2. 步骤 0 在 stage 上记录各阶段耗时，需要扩充 guard 样本允许的数字键（一个新迁移），还是只写运维日志、不入样本表？
3. A 的第 2 项会让 `guard_after` 复用 intent 写入之前构造的 Run 证明输入（SQL 仍按当前状态全量复查）。按关键词检索，ADR-028 的文字没有提到证明输入的构造时间，是否需要在 ADR-028 上加一句补注？
4. Host 到 guard 的连接保活是否可以作为独立小项与本 ADR 并行做，并计入同一次门槛测量？如果要分清各自的贡献，测量要多跑一轮。
5. 如果 A 加 D 之后仍不过门槛，是否接受 B1（同一 Source 跨 Run 复用已签名输入，进程内存，不设独立 TTL）？还是到那时再回来讨论 B2 的前提工作？
6. 门槛样本的来源：stage 实测，还是 CI 主机上的负载矩阵（稳态加长的变体，或多轮样本拼接）？本 ADR 的验证计划按 NX-064 现有运行单，不另定。

### 5.1 负责人答复（2026-12-08T10:18:12Z 记录；负责人原话“接受 ADR-049，六个问题按你的建议答”，以下为调度员的建议即答复）

1. 同意。顺序为步骤 0 → A → D → B1，过门槛即停；B2 现在不做。
2. 只写运维日志，不扩样本表、不加迁移。日志只记阶段名、耗时、SQL 条数和 §4.3 的计数，不记请求内容与标识。以后要长期留存再另提迁移。
3. 需要。在 ADR-028 末尾加一句补注，指向本 ADR：证明输入可以在 intent 写入之前构造，SQL 仍按当前状态全量复查。补注与步骤 1 第 2 项同一批合入。
4. 可以并行做，作为独立小项，单独提交、单独评审。不为区分贡献加跑一轮门槛：步骤 0 的剖析把建连耗时单列，按剖析数据归因。
5. A 加 D 仍不过门槛时，先把实测数据交负责人，再开始 B1；不自动进入 B1，也不回头做 B2。
6. 门槛判定用 NX-064 现有运行单的负载矩阵变体（稳态加长或门槛格重复拼接），1000 个样本与 2000 ms 不变；stage 实测只作佐证，不单独作为通过依据。车道运行前把时间和影响列给负责人。

## 6. 验证计划

1. **基线**：步骤 0 的剖析表（开发机与 stage 各一份），以及改动前的一次门槛输出。
2. **每一步合入前**：§4.2 的等价测试全部通过；往返计数测试给出改动前后的数字。
3. **门槛**（每一步在 stage 生效后各跑一次，口径不变）：
   - `scripts/acceptance/nx064_p99_gate.py --samples <样本文件> --limit-ms 2000 --operation effect_submit`，Host 端直方图。
   - 通过条件：样本 ≥ 1000，p99 所在桶的上界 ≤ 1333 ms（即上界 × 1.5 ≤ 2000 ms）。
   - `insufficient` 不算通过。只有 guard 端数据时按脚本加 300 ms 估算，并在证据里注明是估算。
   - 2000 ms 时限和 1000 个样本不变。
4. **同时报告**：p50、p99 桶上界、超时次数、§4.3 的计数（命中、回退、拒绝后重做）。回退比例或“拒绝后重做并放行”的比例高于基线时，说明原因后才能记通过。
5. **证据**：谁执行、谁判定分开写；时间取自 `date`；结果记入 NX-064 的任务证据。

## 7. 实现前置条件

每一条都是闸门：条件没有满足，对应的项目不得开始实现。

1. **步骤 1 第 1 项（Source 身份一次）和第 3 项（`guard_before` 相关输入的复用）开工之前**，先逐行读完：
   - `guard_before` 经过的 Context 包装层：`authz.nexloop_runtime_activation_command_before_inspect_scope_v0360`（0398）及其下的 0092、0094、0085、0075、0064、0063、0053、0052 各层；
   - `authz.nexloop_assert_read_authority` 的其余分支（0381 到 0077 的各层包装；目前只读了 0107 的 memo 包装、0142 的 relay Source 分支和 0034 的 configured 函数体），以及 `authz.nexloop_read_object` 的现行函数体（0191）。

   阅读结论按 §3.2 的格式写出（逐层：迁移、函数、对输入做了什么、是否信任 Python 给出的时间或新鲜度字段），交独立评审。**评审通过之前，这两项不得实现。** 结论如果是“某一层信任了 Python 侧的字段”，对应项目按 §3.2 的口径调整或删除，并回到本 ADR 修订。
   - **可以先做的**：步骤 1 第 2 项（`guard_after` 复用 Run 证明输入、Action 定义只读一次）和目录信封在 `intent` 阶段的复用。两者的依据在 §3.2 已经读全。
2. **“剩余寿命不足 5 秒就重新构造”这条规则用到读取证明之前**，先确定读取证明的寿命怎么定（对象读取证明的 `expires_at` 由哪段代码给出、上限是多少、SQL 侧接受的窗口是多少）。确定之前，这条规则只用于已经核对过的 Run 证明和命令声明（构造时刻加 20 秒，SQL 接受不超过 25 秒）；读取证明在确定之前每次请求重新构造，不跨阶段复用其寿命假设。B1 的可复用窗口同样以这个结论为前提。
3. **只用文本检索覆盖过的辅助函数**，由实现相关项目的 PR 在描述里逐个列出阅读结论：`authz.nexloop_assert_effect_plan`（0178）、`authz.nexloop_role_formal_current`、`authz.nexloop_role_run_current`、`authz.nexloop_role_policy_current`、`authz.nexloop_effect_scope_successor_proof`（0446）、`authz.nexloop_effect_catalog_metadata_v0401`（0453）、`authz.nexloop_lock_credential`、`authz.nexloop_fact_coverage`。每个函数写明：读了哪个迁移里的函数体；是否读联系限制表；是否使用 Python 传入的时间或新鲜度字段；是否写入某个复用输入的摘要所覆盖的行。同一 PR 还要确认没有迁移用动态 SQL 改写过相关函数体（本文按 `create [or replace] function` 最后一次出现认定现行函数体，动态改写检索不到）。
4. **§4.2 的等价测试对每一个项目都是必须的**，不因为该项目的依据已经读全而免除。目录信封在 `intent` 阶段的复用另加一个用例：没有 `request_scope` 时，比对 `guard_before` 与 `intent` 两次的签名文本确实相同（目前这是按 `catalog_envelope_from_hint` 的默认范围推断的）。
5. **“复用关时拒绝、复用开时放行”一律按安全事件处理**：无论出现在测试、CI 还是 stage，立即关闭对应开关，不等复现，查清原因并修订本 ADR 之后才能重新打开（同 §4.4）。

## 8. 已知未测

以下各项只是记录，不构成闸门：

- 各阶段的耗时占比、客户端 SQL 条数、stage 与开发机差距的原因：未测量。这正是步骤 0 要做的事（§2.1、§1.4）。
- Consumer 擦除是否推进租户授权版本：只看到成员擦除（0352）有显式推进。A、B1、D 不依赖这一点（SQL 每次查是否正在擦除，并复核对象行）；只有暂缓的 B2 依赖。
- 2026-12-05 排查里“p50 落在 1334 ms 桶、p99 落在 1862–2048 ms 桶”两个数字，本文没有重新读取样本。

## 9. 补注（2026-12-08，步骤 1 实现时发现）：策略中的时间谓词不受 SQL 复核

- **事实**。授权判定里策略表达式的唯一评估点在 Python 侧（`intersection._evaluate_payload` 调用 `evaluate_policy`），其中 `TrustedTimeRef` 谓词按评估时刻的可信时间计算。判定的 `expires_at` 取事实的权威到期时间，不受策略时间谓词约束。SQL 一侧（0312 到 0034 的断言链、0192 的 READ 断言）复核签名、事实摘要、`directory_hash`、策略摘要和到期时间，**不重算策略谓词**。
- **后果**。对规则含 `TrustedTimeRef` 的策略，复用一份较早构造的证明或信封，等于跳过一次只在 Python 侧做的检查：策略截止点落在构造时刻与使用时刻之间、而证明仍在有效期内时，全新构造会被拒绝，复用会被放行。§3.1 方案 A 一列“只少构造，不少检查”和 §3.2 末尾“没有陈旧输入被放行而全新输入会被拒绝的路径”，在这类策略下都不成立。
- **边界（对 A 和 B1 都生效）**。只有当参与判定的每条规则的规范 AST 都不含 `trusted_time` 时，才允许复用；否则该目标走原路径，逐次重新评估。判断不出来时按“不复用”处理。
- **对各步骤的影响**。
  - 步骤 1 第 2 项（Run 证明输入与 Action 定义）：按上述边界实现，开关 `NEXLOOP_EFFECT_RUN_INPUT_REUSE`，默认关。
  - 步骤 1 第 3 项的 `intent` 部分（目录信封复用）：已实现并测量（开发机上 `intent` 的客户端 SQL 由 55 条降到 10 条），随后**撤回**。重新启用的前提二选一：沿用同一排除规则并重新过 §4.2 的等价测试；或者 SQL 一侧能评估该时间谓词。
  - 步骤 3（B1，跨请求复用）：陈旧窗口可长达证明寿命（不超过 25 秒），影响比 A 大。开工前必须满足同样的二选一前提，并回到本 ADR 修订。
- **开关**。上述开关保持默认关；stage 不开启，直到本补注随实现一起合入并通过门禁。
- 数据与逐语句核对见 `docs/implementation/NX-064-effect-timeout-design.md`。
