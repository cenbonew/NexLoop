# ADR-047｜Schema 发布后，工作台角色授权跟随后继版本；前驱 Action 在发布之后作为独立受治理步骤有条件停用

- **状态**：已接受（负责人 2026-12-01）。D1–D6 全部按推荐采纳：
  - D6(b)：修订 2026-11-09 的 3A 排期，先实现 §2.1；
  - D2(b)：停用放在发布之后，作为独立步骤。

  §2.1 已实现；§2.3 仍等 NX-038/039/040 收尾后才能启用。
- **依据**：
  - 任务 NX-066。原交付物口径是“发布与授权跟随在同一治理决定内”，按 D2(b) 由调度员另行修订 planning。
  - 草稿：`docs/planning-drafts/nx040-predecessor-retire-adr-draft-20261109.md`（L7）。
  - 任务 B 设计：`docs/planning-drafts/b-effect-action-follows-schema-version-20261111.md`。负责人对 B1、H1 (a)、H2 的决定，出处是迁移 0451 头注释“owner 2026-11-11 B1, H1 (a), H2”；B1 的契约落地见提交 `2c4ef863`。
  - 迁移：0430（D23 一对一替换）、0432（发布后继共存）、0446（A′）、0449（`effect_successor_admissible`）、0451（准入表）、0453（M2.1）。
  - 关联 ADR：ADR-046（A′ 过渡规则）。规则沿用 NX-068 N2，即 FOLLOWABLE 逐条声明。
  - 实现：`packages/eios-core/src/nexloop_eios/workbench_roles.py`（`WORKBENCH_FOLLOWABLE`、`resolve_follow`、`with_follow`、`followed`）；`deploy/authorization/workbench-roles.v1.json`（`follow_latest_version`）。
  - 测试：`tests/test_workbench_roles_follow.py`、`tests/test_workbench_roles_follow_pg.py`、`tests/test_workbench_roles_follow_stage_pg.py`。
- **修订**：NX-040 设计 §5“发布不写授权、不写 active”保持不变。停用是发布之后的另一个受治理决定，见 §2.3。

## 1. 背景

- **版本并存在累积**。F3 每发布一次 Consumer 新版本，都会为所有绑定 Consumer 的 Action 生成后继 `:N`。0432 是急修：工作台选“调用方持有授权的最高 active 版本”，service-grants 经 lineage 跟随。这种并存不会自己结束，每发布一次 active 定义就翻一倍。现场数字“stage R73：98 个 Action 同时有 `:1` 和 `:2`”出自上述 L7 草稿和 0432 头注释，ADR 没有另行核实。
- **调用方没有统一的跟随方式**（main `c1816572` 的状态）：

  | 调用方 | 怎么拿到 `:N` 的授权 | 状态 |
  |---|---|---|
  | service-grants | 声明 `follow_latest_version`，register 派生 | 已有，FOLLOWABLE 共 3 条 |
  | 效应 Action（relay、reply、enterprise） | 任务 B：准入，加上 FOLLOWABLE（B5） | M1、M2.1、Host v7/v8 已合入，准入冻结；B5、M2.3、后端 v8、Role 补项未做 |
  | Role reevaluation | 配置里写死 `effect_action` | 缺口：没有按 Consumer 选版本 |
  | 工作台 roles | 只有精确版本的授权 | 本 ADR §2.1 实现 |
  | 配置清单 | 写死版本 | 未处理 |

- **现成的停用机制只有 0430**（configurator 的 manifest 一对一替换，只在 world real 生效）。F3 的后继版本不在它的范围内。

## 2. 决定

### 2.1 工作台角色跟随（已实现）

- **声明**：工作台角色清单顶层的 `follow_latest_version` 逐条列出可以跟随的 Action（D1 (b)），要求：
  - 每条都必须在 `workbench_roles.WORKBENCH_FOLLOWABLE` 这个封闭集合里，并且至少出现在一个角色中；
  - 列表必须排序、去重；
  - 部署清单的声明必须**等于**封闭集合，测试断言两者相等（NX-068 N2 口径）。
- **首批 6 条**：Budget.set、Contact.release、Control.set、Goal.propose、Goal.publish、Metric.approve，版本都是 `:1`。它们在 `system_catalog.ACTIONS` 中只绑定 Consumer，测试也锁定这一点。扩大名单要同时改清单和代码，按授权变更审查。
- **派生规则**：apply 时经 technical configurator 读取 `control.nexloop_service_grant_action_lineage`，为每个声明的 `:k` 逐个检查后继 `:k+1`、`:k+2`……，每一步都必须同时满足：
  - 是纯 schema 重绑定。与 service-grants 共用 `_rebinding_reason`：由人工发布（review decision，或权限摘要前后相等的 F3 发布）；capability、governance、定义除版本外都相等。
  - 只移动 Consumer 的版本，否则判为 `successor_scope_other_type`。
- **加入范围**：通过检查的后继加入**每一个持有 `:k` 的角色**。owner-only 的 Action 只在 owner 角色里，所以它的后继也只会进 owner。
- **拒绝**：任何一步不满足，整次运行以 `follow_latest_refused` 拒绝，在写入任何东西之前退出。
- **有效版本**（L6 W1 修订）：角色模板按角色清单版本带 sha256 发布（0335），同一版本内容不同会报 `manifest_conflict`；`roles_version` 又被 0116/0387 限制在 1000000 以内。因此跟随后的角色使用单层编码 `follow_version`：
  - **公式**：`N × 1000 + 100 + 10k + s`。N 是 `manifest_version`；s 是 ADR-045 stage 清单的版本（合并后的角色以 `N × 1000 + s` 进来，s 限 1–9）；k 是派生出的（角色，后继）对数（0–89）。超出范围就拒绝，不写任何东西。
  - **为什么不叠乘**：最初的实现（63a1b5c0）是先 `N × 1000 + s`，再 `× 1000 + k`。这样 stage 上会得到 57001000 以上，超过 1000000，会被数据库约束拒绝。本修订把两者放进同一个千位槽，不再叠乘。
  - **只升不降**：所有偏移都小于 1000，所以 N 增大一定更高。普通角色（N）和只合并了 stage 的角色（`N × 1000 + s`）一定低于任何跟随角色。stage 叠加在跟随之上时版本上升，k 增大时也上升。
  - **失败关闭**：已经应用过跟随角色的库上，去掉跟随声明、去掉 stage 清单，或者某个后继被停用导致 k 变小，下一次 apply 都会被 0287 以“版本回退”拒绝，授权**不会**被静默撤回。需要撤回时，先把 `manifest_version` 抬高。测试见 `tests/test_workbench_roles_follow_stage_pg.py`。
  - **stage 版本不许下降**（L6 W4）：编码里 k 在高位、s 在低位，所以 s 下降而 k 上升时（例如 k=1、s=9 得 119，变成 k=2、s=1 得 121），总版本仍然上升，0287 不会拒绝，stage 授权会被悄悄撤回。为此 `apply_members` 在写入之前，读取上一次发布的角色版本（`control.nexloop_workbench_template_revision`）。在同一个 N 内，如果 s 下降，就以 `stage_manifest_lowered` 拒绝，什么都不写；N 提高时重新计算。测试见 `tests/test_workbench_roles_follow.py` 和 `tests/test_workbench_roles_follow_stage_pg.py`。
  - **容量**：k 最多 89。首批 6 条都在 owner 角色里，每次 Consumer 发布最多增加 6 对。接近上限时需要另立决定，例如提高 `roles_version` 的上限，这需要迁移。
- **只读预览**（L6 W3）：`workbench_roles --preview` 经 configurator 读 lineage，打印每个角色将新增的 `:N`、有效版本和被拒的后继，不写任何东西。部署单（OPERATIONS §8a.11 第 3 步、run-assembly §2）要求每次 apply 之前先预览，由负责人确认后再 apply。
- **撤销**：`revoke_member` 和 `apply_revocations` 用的是有效角色，所以撤销会清空所有版本的授权集合。
- **不改的东西**：0432 的选择规则保留，作为跟随生效之前的兼容层。§2.1 不碰发布事务，也不停用任何定义。

### 2.2 效应 Action 的跟随：引用任务 B

效应 Action 的跟随就是任务 B（准入、bind 时选定版本、B5），本 ADR 不重复设计，只把它列为 §2.3 的前置条件。任务 B 的 M4 删除 A′ 时，在 ADR-046 上追加状态行，与本 ADR 互相引用。

### 2.3 有条件停用前驱（D2 (b)，等 NX-038/039/040 收尾）

- **形式**：停用是发布之后的独立受治理步骤，由新增的 owner Action `nexloop.action_definition.retire:1` 和 `nexloop.action_definition.reactivate:1` 承担（名称实现时定）。写法仿照 0435 的 `nexloop.machine_client.deactivate` / `activate`：同一个 handler 先做前置判定，再改 active，并写修订。c1816572 上没有可以复用的 Action：0430 只在 configurator 写 manifest 时生效；`nexloop_retire_effect_action_admission` 退役的是准入行，而且不是 EIOS Action。
- **前置判定**：一个纯函数判定 `:k` 能否停用，必须同时满足以下全部条件；任何一条不满足就拒绝，且不写任何东西。
  1. **授权已全部跟随到最新的 active 后继**，只跟到中间版本不算完成。数据源：
     - 工作台 roles 和 service-grants：`authz.nexloop_authority_facts`（fact_kind grants）；
     - Role：RoleDefinition 的 `ceiling_ref` 所指对象的 `properties.action_resources`（0081 签发时检查 `allowed_resources ⊆ action_resources`）。
  2. **效应 Action 已准入**：如果 `:k` 是效应 Action，`:N` 已准入（任务 B M3），并且 A′ 已删除或仍能兜底。
  3. **没有进行中的引用（D3 (a)）**：没有未过期的 effect context、在途 intent 或已签发 Run 的 `allowed_resources` 引用 `:k`，否则拒绝，等它们过期。判定只针对 `:k`；其他版本的引用不影响 `:k` 的判定。
  4. **没有配置写死 `:k`（D4 (a)）**：写死版本的配置清单必须已改为按 stable_name 读取，或已出新版本清单。
- **顺序**：从旧到新逐个停用。最新的 active 版本永远不能停用。
- **停用会让工作台的有效版本回退**（L6 W2）：停用一个后继之后，工作台角色不再派生它，k 变小，§2.1 的有效版本随之回退，下一次 apply 会被拒绝。因此停用步骤必须同时提升角色清单的 `manifest_version`，并在同一次部署里先预览、再 apply。§2.3 实施时补测试：停用后不抬版本，apply 被拒；抬版本后 apply 成功，被停用版本的授权被撤销。
- **执行与回退**：只改 `active`，已发布的定义保持不可变（0008）。每次写一条修订，记录谁、何时、哪次发布、判定摘要。回退由 reactivate 承担。
- **已经存在的并存对**：不写批量修复迁移，因为迁移读不到授权的实时状态。用同一个步骤逐个处理，先跑 dry-run，列出可停用和被拒绝的项及原因。
- **新增 Action 的影响**：
  - 调高 `tests/test_stage_register_pg.py` 中的计数；
  - 两个 Action 要进入 catalog manifest，经 `stage_secrets publish` 发布，否则调用返回 404；
  - publish 和 register 的 dry-run 会列出这两个 Action 和新的 owner 授权；
  - 授权只给 owner，不进 FOLLOWABLE。

## 3. 理由与代价

- **理由**：停用之所以危险，是因为调用方跟随得不齐。先让每一类调用方都有跟随方式，再把停用写成“跟随已全部完成”的判定，就同时守住了“发布不写授权”和“最终不留并存”两个目标。判定和停用逐个执行，所以可以逐个回退。
- **代价**：
  - 工作台 apply 多一次 lineage 读取，以及一个只升不降的有效版本；
  - 停用判定要遍历四类授权事实；
  - 在 §2.3 启用之前，并存仍然存在，靠 0432 保证正确。

否决的替代：
- 在 F3 发布事务内停用前驱（草稿原方案 c）：发布事务看不到工作台和 Role 是否已经跟随，任何一个调用方漏跟随就会立刻失去执行权（负责人 2026-12-01，D2）。
- 永不停用：active 定义随发布次数一直翻倍（2026-12-01，D2）。
- 用迁移批量停用：迁移读不到授权的实时状态，会绕开判定（2026-12-01）。
- 任何工作台条目都能声明 follow，或按类型整体跟随：扩权面无法逐条审查（2026-12-01，D1）。

## 4. 影响

- **§2.1 上线**：下一次工作台 apply 之前先跑 `--preview`，由负责人确认。之后有效版本变为 `N × 1000 + 100 + 10k + s`（stage 上 s = 1）。没有后继时 k = 0，授权内容不变，只是版本上升。撤掉声明、去掉 stage 清单或停用后继时，必须先抬高 `manifest_version`。
- **§2.3 的前置任务**：
  - 任务 B 余项：Role 签发补项、后端 effects 接受精确 resource、Python pack 构建函数出 v8、M2.3、B5、M3、M4；
  - NX-040 正式发布、回退、观察（R8/R10）；
  - stage 上 ≥ 7 天没有出现 `effect Consumer outside Action`；
  - 并存对停用的 dry-run 存档。
- **测试与守卫**：
  - §2.1：封闭集合与清单声明相等；后继只进持有基版本的角色；各种拒绝原因；有效版本只升不降；撤销覆盖所有版本；真实 F3 发布后的 PG 派生。
  - §2.3（实现时）：四个前置条件逐条做变异测试，被拒绝时不写任何东西，回退后恢复执行；迁移守卫照批次清单跑全。
- **文档**：NX-040 设计 §5 追加说明，写明停用是独立步骤。ADR-046 在任务 B M4 时追加状态行。
