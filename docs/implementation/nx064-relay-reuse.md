# NX-064 / AT-060 单条入站消息的 route 合约读取

基线提交为 `2cd0701b9832`。AT-060 低负载单元的 5 秒门槛仍待实测。

## 测量结果与边界

基准使用 `test_load_chain_pg.py` 中的 v6 负载链测试。固定种子 31、两个已登记消费者、run profile、登记派生的 Source READ 和 `recent_plus_required`。计时从第一条消息进入 `run_once` 到返回 `queued`，排除造数和 CLI 身份认证。逐步记录墙钟耗时和 psycopg 客户端执行的 SQL 次数，包含语义读取线程，排除隐式事务控制和数据库函数内部语句。第二条消息继续走同一 relay，验证两个实际 v6 绑定。单条样本用于定位成本，整格 p95 需独立测量。

| 实测项 | 基线 | 改动后 |
|---|---|---|
| 单条消息总耗时、逐步耗时、客户端 SQL 数 | 无样本 | 无样本 |
| 原因 | PostgreSQL 18 在 initdb 创建共享内存时收到 EPERM | 相同 |

另有一个独立的端口单元测试，使用替身计数。在普通五动词路径上，基线代码对每个动词调用一次合约读取器。改动后每条消息调用一次，五次命令证明构造及五次命令执行均保留。减少四次读取器调用不等于减少四条 SQL，也不能换算为毫秒。

## 合约、撤权和提交顺序

- 仅保存已校验并序列化的 `nexloop.conversation.route:1` definition 和 capability。保存位置属于一次 `_run_once` 调用，空轮询、下一条消息和错误后的重试各自重新读取。独立调用、yield 和 handoff 保持独立读取。
- 每个动词仍用当前 session 重新求 EXECUTE 权限、事实摘要和期限，按该动词的参数摘要单独签名。迁移 0141 的 claim_next 和 0453 的普通动词在命令事务内验证权限、锁定活动定义并逐项比较这两个合约字段。引用的对象 schema 版本受 0009 的不可变更新规则保护，增删变更推进租户权限版本。0034 的根身份目录哈希包含该版本，刷新证明时会核对目录哈希。复用合约数据不会授权使用已撤销的权限或旧目录。
- 保留独立提交。认领必须先留下可恢复的租约，issue 前后的凭据文件和数据库有各自的恢复点。Context 仍在绑定事务中执行 bind、finalize、再次 bind。队列持久化完成后才 ACK，随后释放租约。CLI 仍在每轮读取配置并认证。Goal、PlanStep 和外部效果派发继续使用现有实现。

## 剩余成本与测量优先级

当前分支没有实测排名。以下顺序用于安排下一次测量，历史读数来自不同实验。

1. **Context 准备。** 历史负载链将其列为最大部分。ADR-031/032 的独立历史测量中，Context 中位数约 425 ms，每条消息仍有 184–187 次 relay Source 派生。后者是数据库函数调用数。现分支已有 ADR-029a 信封复用，早期报告的约 384 条 SQL 不能沿用。
2. **派发前的授权和绑定。** 历史 C4-low 的尾部集中在 Context 和 runtime_accept。旧格的 effect_bind p50 约 240 ms，message_bind 约 164–198 ms。Context runtime bridge 使用另一份签名协议，其 message、bind、authorize、ack 仍各读 route 合约。
3. **Goal、PlanStep、Assignment 与剩余 route 命令。** 旧格中三种创建各约 70 ms。当前五个普通 route 动词仍各有一次权限求值、签名和命令事务。它们各自在实际消息中所占比例待测。

历史数据见 [Context 剖析](context-prepare-profile.md)、[ADR-031/032 实测 §4–5](ADR-031-read-derivation-once.md) 和 [NX-052 §11.5](NX-052-implementation.md)。

## 进一步改变 SQL 派生时需要决定的事项

1. **确定增量。** 已批准的 ADR-031 和迁移 0191 已在一次对象读取中提取对象级派生。ADR-032 和 0192 已在特定只读检查中复用身份。先在当前分支区分客户端 SQL、数据库内部完整派生、属性校验、尾部重新派生及写路径检查，再指出待改函数与实际占比。
2. **列明共同输入。** 对同一调用者、租户、world、对象类型、对象 ID 和版本，逐项说明哪些登记、绑定、Source 规则只取决于对象。每个属性仍须独立核对声明、schema、允许字段、属性组限制、配置授权优先级和期限。写路径单列。
3. **指定可见性边界。** 现行边界是一次 SQL 对象读取调用。同一事务内另一读取也重新派生。任何扩大都须说明隔离级别、锁行和锁顺序、首尾比对，以及并发撤销、目录变化、擦除和超时的拒绝行为。
4. **证明撤销及时生效。** 读取阶段的派生在返回时失效。派发按当前主体、权限、联系方式限制和业务版本重新判定。用两连接控制撤销在读取前、读取期间、写后复查前和派发前提交，核对拒绝、回滚和待处理消息状态。
5. **定出验收与回退条件。** 在同一输入上比较允许和拒绝结果、可见字段、证据及绑定结果。单列撤权反例和失败恢复。相同机器、数据规模与并发下比较每步 SQL 次数和耗时，并重复 C4-low 同一消费者突发场景，分别报告处理耗时、排队耗时及 idle_dispatch p95。

现行决策见 [ADR-029a](../../adr/ADR-029a-relay-context-envelope-reuse.md)、[ADR-031](../../adr/ADR-031-read-derivation-once-per-object.md) 和 [ADR-032](../../adr/ADR-032-identity-once-per-read-check.md)。

## 本地执行记录

使用已有项目虚拟环境。所有 pytest 命令均设置以下环境，最多使用三个 worker。

```sh
export LC_ALL=C.UTF-8 PYTHONPATH=$PWD/packages/eios-core/src
```

**基线与候选。** 第一次在产品代码改动前运行以下节点，PG 18 的 initdb 在 shmget 处返回 EPERM。基准整理后，用相同的最终测试文件分别加载 HEAD 和当前实现再跑，结果相同。各次都在 fixture 启动时中止，均未产生性能样本。

```sh
pytest -q -s tests/test_load_chain_pg.py::test_the_load_relay_binds_message_runs_with_context_v6_when_given_the_strategy
```

最终基准复验 HEAD 时，以下命令仅在该 Python 进程内加载原模块。

```sh
python - <<'PY'
import subprocess, pytest
from nexloop_eios import message_relay
path = 'packages/eios-core/src/nexloop_eios/message_relay.py'
exec(compile(subprocess.check_output(['git','show','HEAD:'+path]),path,'exec'), message_relay.__dict__)
raise SystemExit(pytest.main(['-q','-s','tests/test_load_chain_pg.py::test_the_load_relay_binds_message_runs_with_context_v6_when_given_the_strategy']))
PY
```

**针对性回归。** 第一条实跑 4 passed，覆盖端口计数、每动词签名和诊断行为。第二条为 1 passed、22 个 PG fixture setup error，包括现有崩溃恢复窗口、发行与队列测试，以及新增的跨消息撤权和写后复查测试。这些集成断言均未执行。

```sh
pytest -q tests/test_message_relay.py::test_route_port_reads_one_contract_per_attempt_and_signs_each_verb tests/test_context_refusal_diagnostics.py
pytest -q -n 3 tests/test_message_relay.py tests/test_relay_multi_consumer_pg.py::test_route_grant_revoked_between_messages tests/test_context_envelope_reuse_pg.py::test_one_post_write_recheck_for_a_queued_v6_message
```

**相关文件回归。** 按三个符号匹配测试文件，用临时 pytest collection hook 将节点按 fixture closure 是否含 pg 输出到两个临时清单。首次按仓库默认 marker 收集 857 项，另有一项浏览器测试被仓库默认规则排除。运行当时的 255 项非显式 pg 节点得 251 passed、3 failed、1 error。最终命令包含浏览器 marker 和全部新增测试，收集 861 项，其中 605 项显式依赖 pg，其余 256 项全部执行。结果为 252 passed、3 failed、1 error，未使用 skip 或 xfail。

```sh
cat > /tmp/nx064_collect.py <<'PY'
import os
def pytest_collection_finish(session):
    from pathlib import Path
    for kind in ('pg','other'):
        nodes=[i.nodeid for i in session.items if ('pg' in i.fixturenames)==(kind=='pg')]
        Path('/tmp/nx064-'+kind+'.txt').write_text('\n'.join(nodes)+'\n')
PY
python -c 'import sys,pytest;sys.path.append("/tmp");sys.exit(pytest.main(sys.argv[1:]))' -p nx064_collect --collect-only -q -m 'real_browser or not real_browser' $(git grep -lE 'message_relay|context_artifacts|runtime_accept' -- 'tests/test_*.py')
pytest -q -n 3 -m 'real_browser or not real_browser' @/tmp/nx064-other.txt
```

四项环境阻断分别为 stage Compose TLS 无法绑定本地套接字、stage 客户端证书测试无法初始化 PG、Agent Host 启动测试缺少本工作树构建产物、role tail 动态请求 PG fixture 时初始化失败。显式 PG 节点只尝试了上述基准和针对性回归。未执行完整 C4-low 或任何实际环境验证。

**静态检查。** 两条命令均通过。

```sh
ruff check packages/eios-core/src/nexloop_eios/message_relay.py tests/test_context_envelope_reuse_pg.py tests/test_context_refusal_diagnostics.py tests/test_load_chain_pg.py tests/test_message_relay.py tests/test_relay_multi_consumer_pg.py
git diff --check
```

## 调度复测（2026-12-06，沙箱外，本机 PostgreSQL 18，单条消息，各 3 次）

| | 总耗时 ms | 客户端 SQL 条数 | context_prepare ms / SQL |
|---|---|---|---|
| 基线（main） | 611.8 / 620.3 / 620.9 | 493 | 307–313 / 240 |
| 候选 | 583.4 / 583.2 / 573.2 | 461 | 300–305 / 240 |

单条消息少 32 条 SQL，总耗时约少 6%。`context_prepare` 占一半（240 条 SQL），本改动不触及它。本机数值不等于负载车道上的数值（车道约 2.9 s/条）；按同样比例，这项改动不足以让同一消费者连发时的空闲派发回到 5 秒内，下一步仍是 `context_prepare`。

## Task 19 · context_prepare（基线 ad4dfc55d164）

| 单条消息 | 上轮 PostgreSQL 18 实测（12 月 6 日） | 本轮基线 | 本轮候选 |
|---|---:|---|---|
| 完整 relay 客户端 SQL | 461 | not measured | not measured |
| context_prepare 客户端 SQL | 240 | not measured | not measured |
| context_prepare 耗时 | 300–305 ms | not measured | not measured |
| C4-low idle dispatch p95 | 当次单条测试未测 | not measured | not measured |

基线和候选的 PG fixture 均在 initdb 的 shmget 处收到 EPERM。上一轮只记录了步骤总数。下面按调用方定位这 240 条的来源；表中的调用次数由普通、首次成功的 v6 路径给出，只有标为“记录连接”的行有本轮计数。各行包含嵌套调用，不能相加还原 240。

| 调用方 | 每条消息的读取或写入单位 | SQL 条数、相同语句和参数的重复情况 |
|---|---|---|
| lane_queue_hint | 1 次 lane 查询，位于 effect_bind 和 context_prepare 两个计时标记之间 | PG 明细 not measured |
| _snapshot / _read_catalog / _read_envelope | 绑定的对象与 5 个属性、服务的对象与 12 个属性，各做一批配置权限解析；2 次 read_signed 读取投影 | 19 个不同目标；配置授权失败时仍逐目标解析并检查派生。PG 明细 not measured |
| resolve_authorities / open_unit_of_work（上述两批的开场，记录连接） | 同一个 Source、同一个 world，分别开启两个 REPEATABLE READ READ ONLY 事务 | 基线 6 条：角色 2、身份与时钟 2、预取 2。前两种各有 1 次完全相同的重复；预取键不同。候选 4 条：角色 2、身份与时钟及预取 2，只有角色查询重复 1 次 |
| _snapshot / _envelope / _run_proofs | 认证 Run，读取 bind Action；按 Run 的 allowed_resources 读取各 Action 合约并构建逐资源证明；快照命令 1 次 | 资源、权限和有效期需要分别判定。PG 明细 not measured |
| StrategyRegistry.get / collect / _operator_persona | 策略、open work、Consumer、控制快照、persona；每个可读会话各 1 次 claims 和 turns 视图。本条消息传入 1 个会话 | turns 已集合读取；后续逐 turn 过滤及逐 claim 组装在 Python 中新增 **0** 条 SQL。来源证明、投影和角色查询的实际条数与重复数 not measured |
| put_artifact / _claim_request / _finalize / v6_call | 工件持久化；一次 reserve、两次 bind，中间一次 finalize；claim 与 finalize 分别取数据库时钟 | 时钟即使 SQL 和参数相同也必须重取。两次 bind 均执行，每次还会签名；实际同参重复数 not measured |

**采样口径。** 单条 PG 基准按 psycopg Cursor.execute 入口计数，包含进入该步骤的工作线程。输出 context_sql_by_caller（发出 SQL 的函数、行号、所属调用阶段、总条数、全步骤内相同语句和参数再次出现的次数）和 identical_call_groups（每组完全相同调用的来源分布）。参数在测试进程中用连接自己的 psycopg 适配器渲染并取摘要，只输出位置与计数。重复仅表示调用相同，独立事务、时钟读取和写后复查各有其语义。开启此明细的耗时包含采样开销，计时比较须使用相同探针。

**改动及安全依据。** 多目标服务授权原先在事务开场读取身份和可信时间，随即在同一事务预取这些目标的事实。现在将两者放入原有的开场 SELECT。REPEATABLE READ 固定了这两次读取本来看到的行版本；每一批仍按当前连接验证受限角色，逐目标核对 query 的主体、租户与 world。0091 的批量函数对每个键执行原有单事实读取。Python 核对返回的 live identity 后才接纳预取结果，保留每个目标自己的 savepoint、证据 hash、到期判定、缺失和错误处理及逐目标回退。下一批和下一条消息均重新进入其原有事务。此改动位于服务批量解析的公共入口，其他使用该入口的对象投影也会使用这条合并语句。没有新增跨事务复用，没有迁移。工件写入、两次 bind 和 runtime_accept → ack → release 仍由原有路径执行。

**门槛与反例。** 固定负载的 SQL 上限设为 **238**，依据是上轮的 240 条减去两个目录投影各自独立的一次预取。这是待 PG 验证的回归门槛。记录连接以两个真实投影的目标列表运行解析器，返回缺失的事实，基线记录 6 条、候选 4 条；该实验覆盖批次开场和缺失事实路径。PG 批量对照测试继续逐项比较允许、拒绝、错误、证据 hash 和到期时间，并直接数出身份和预取出现在同一句。新增跨消息反例使同一消费者的第一条消息入队，随后更改服务标题并推进服务版本、保留旧绑定，在第二条消息上要求具体的 offering_revision_conflict，且工件绑定和队列任务都只能有一条。已有的成员停用、单目标撤权和写后复查也在本轮 PG 测试清单中。

**本轮验证。** 使用已有虚拟环境的解释器（下文记作 $PY），每个 pytest 会话均未使用 worker。仅对照命令在其进程内载入基线模块。

```sh
export LC_ALL=C.UTF-8 PYTHONPATH=$PWD/packages/eios-core/src PYTHONDONTWRITEBYTECODE=1
"$PY" -m pytest -q -s tests/test_load_chain_pg.py::test_the_load_relay_binds_message_runs_with_context_v6_when_given_the_strategy
"$PY" -m pytest -q --tb=line tests/test_load_chain_pg.py::test_the_load_relay_binds_message_runs_with_context_v6_when_given_the_strategy tests/test_load_chain_pg.py::test_next_message_refuses_a_changed_offering_revision tests/test_batch_authorities.py tests/test_context_envelope_reuse_pg.py::test_one_post_write_recheck_for_a_queued_v6_message
"$PY" -m pytest -q tests/test_context_refusal_diagnostics.py tests/test_context_pack_v6.py tests/test_context_envelope_reuse_pg.py::test_expiry_reads_every_nested_expiry_and_keeps_nothing_without_one
"$PY" -m pytest -q -s tests/test_batch_authorities.py::test_catalog_batch_openings_with_a_recording_connection
ruff check packages/eios-core/src/nexloop_eios/authorization.py tests/test_batch_authorities.py tests/test_load_chain_pg.py
git diff --check
```

第一条在产品改动前首次执行，1 个 PG setup error。第二条首次为 13 个 PG setup error，加入记录连接测试后为 1 passed、13 个相同的 PG setup error。第三条 36 passed；第四条 1 passed。静态检查通过。

基线对照实际分别对记录连接节点和 PG 基准使用以下进程内加载方法（NODE 分别为上面的第四条和第一条命令中的节点）。

```python
import subprocess, pytest
from nexloop_eios import authorization
path = 'packages/eios-core/src/nexloop_eios/authorization.py'
exec(compile(subprocess.check_output(['git', 'show', 'HEAD:' + path]), path, 'exec'), authorization.__dict__)
raise SystemExit(pytest.main(['-q', '-s', '--tb=line', NODE]))
```

记录连接基线如期在新断言处失败，输出 6 条；候选输出 4 条且通过。带新探针的 PG 基线同样在 initdb 阶段失败。整条消息的 SQL 明细、候选实际耗时、同消费者突发 p95 和 AT-060 结论均待可启动 PG 的隔离环境复验。更大幅度的候选仍是目录的逐属性授权回退；早先批量化配置判定曾改变结果，批量预取派生依据的旧实验也没有可辨别的耗时收益。继续扩大复用范围前，需要当前分支的逐函数样本与独立的可见性论证。

**调度复核实测（12 月 7 日，开发机 PostgreSQL 18，候选代码）。** 清掉孤儿共享内存段后同一组命令可运行：`tests/test_load_chain_pg.py` 6 passed；批量授权、nx049 往返、PostgreSQL authority、请求内 memo 等依赖该入口的测试共 49 passed，另四个依赖文件 64 passed（`-n 3`）。单条消息实测 `context_prepare` **238 条、384 ms**（单次、带探针，耗时不可与上轮直接比较），整条消息 459 条。上限断言正好等于实测值。

逐调用方分布表明上文“19 个目标分两批判权”的代码路径推断不成立：`_read_catalog` 之下 `open_unit_of_work` 被调用 **21 次**，每次都带一次连接可用性检查和一次角色核对（各 42 条，语句与参数完全相同），另有 `property_access_basis` 19 条，合计约 126 条，占该步骤一半以上；`collect` 约 38 条、`_snapshot` 约 31 条。因此本次改动只省下 2 条，AT-060 维持 failed；下一步是让目录投影的属性读取真正共用一个授权单元（每个目标仍独立判权、有效期和证据不变），而不是缓存角色核对结果。

## Task 20 · 目录投影共用授权单元（基线 592b0731）

**原因。** `_read_catalog` 为绑定和服务分别通过 `_read_envelope` 构造证明。原来的 `authorities` 只保留批量配置授权中明确允许的结果。登记派生的 Source 需要逐目标派生，因此 19 个目标又各自调用 `_authority`，重开配置授权单元，再由 `property_access_basis` 各借一次连接。这样，两次批量开场加上 19 次单项开场共 21 次。最后两次 `read_signed` 各自借连接执行数据库端签名和当前状态复核。

**连接与事务。** 绑定的 6 个目标和服务的 13 个目标各借一次连接。每个投影通过现有批量解析器的公共实现预取事实，在同一个 REPEATABLE READ READ ONLY 单元内逐项解析，各有自己的 savepoint 和证据列表。配置允许的目标直接生成原格式证明。明确拒绝或缺少配置事实时，逐目标读取原 SQL 派生依据。该函数内部会取 FOR SHARE 行锁，因此必须在只读单元结束、连接恢复原事务设置后执行。每个依据查询独立提交或回滚，原 SQL 继续检查配置优先级、身份、登记和属性限制。只有 relay-source-v1 使用这条派生快捷路径，逐目标调用原证明构造器计算期限并保留规则和限制摘要。随后 read_signed 独立借连接复核签名及当前状态。

单项解析或依据读取出错时，释放批次连接后才执行该目标的原单项授权。整个批次开场或退出失败时，所有目标回退。没有新增跨连接、消息或尝试的缓存。每次投影借用仍走连接池检查，在只读单元开场校验应用角色、实时身份并读取可信时间。保留消息末尾的 runtime_accept → ack → release 顺序断言。

| 单条消息 / 调用方 | Task 19 调度 PG 18 实测 | Task 20 记录连接对照或推算 | Task 20 PG 18 实测 |
|---|---|---|---|
| _read_catalog 两个投影的授权单元 | 21 | 旧 21 → 新 2，记录连接 | not measured |
| _read_catalog 连接可用性 / 角色核对 | 42 / 42 | 预计 4 / 4。记录连接实际覆盖证明构造借用 40 → 2 次、角色核对 40 → 2 次，另有两次 read_signed | not measured |
| _read_catalog 派生依据 | 19 | 旧 19 → 新 19，逐目标记录 | not measured |
| collect | 约 38 条。连接与角色检查 13 / 13、单元 5、依据 4 | 沿用原路径 | not measured |
| _snapshot（单列部分） | 约 31 条。连接与角色检查 11 / 10、单元 5 | 沿用原路径 | not measured |
| context_prepare | 238 条、384 ms，单次带探针 | 结构预算 143 条，238 − 38 次连接检查 − 38 次角色核对 − 19 次授权开场 | not measured |
| 整条消息 / C4-low idle dispatch p95 | 459 条 / 单条消息未测 p95 | 未推算 | not measured |

collect 的 Consumer 来源读取、对象值和决策引用属于多个独立操作。_snapshot 另含 Run 身份、Action 合约与命令事务。这两处均未扩大复用范围。负载测试继续打印完整逐调用方分布；143 是收紧后的待验上限。需要调度在同一探针和输入下确认实数，耗时与 AT-060 仍需分别测量。

**验证。** 记录连接测试直接对照旧入口和新入口，并注入批次开场故障、单项目标配置读取故障及派生依据故障，检查其余目标和回退的连接序列。PG 反例在已有登记目录中限制 title、加入未声明的 missing_field，并保留其他可读属性；用固定的客户端签名时刻对照完整证明（含到期时间及证据摘要）、每项拒绝和整个投影的失败。数据库时钟仍由 SQL 读取。

从本工作树使用已有解释器（下文记作 PY），所有测试均为单进程。首次基线命令 1 个 setup error，initdb 的 shmget 返回 EPERM。最终针对性组合中，全部 15 个 PG 用例均遇到相同的 setup error，PG 断言未执行。记录连接 5 passed，独立的 Context 回归 36 passed。未运行全套或 C4-low。

```sh
export LC_ALL=C.UTF-8 PYTHONPATH=$PWD/packages/eios-core/src PYTHONDONTWRITEBYTECODE=1
"$PY" -m pytest -q -s --tb=short tests/test_load_chain_pg.py::test_the_load_relay_binds_message_runs_with_context_v6_when_given_the_strategy
"$PY" -m pytest -q tests/test_batch_authorities.py -k 'recording or connections_and_per_target or open_failure or unavailable_target'
"$PY" -m pytest -q --tb=line tests/test_batch_authorities.py tests/test_read_derivation_once_pg.py tests/test_load_chain_pg.py::test_the_load_relay_binds_message_runs_with_context_v6_when_given_the_strategy tests/test_load_chain_pg.py::test_next_message_refuses_a_changed_offering_revision tests/test_context_envelope_reuse_pg.py::test_one_post_write_recheck_for_a_queued_v6_message
"$PY" -m pytest -q tests/test_context_refusal_diagnostics.py tests/test_context_pack_v6.py tests/test_context_envelope_reuse_pg.py::test_expiry_reads_every_nested_expiry_and_keeps_nothing_without_one
ruff check packages/eios-core/src/nexloop_eios/{authorization,object_reads,property_access,service_offerings}.py tests/{test_batch_authorities,test_read_derivation_once_pg,test_load_chain_pg}.py
git diff --check
```

**调度复核实测（12 月 7 日，开发机 PostgreSQL 18，Task 20 候选）。** 单条消息 `context_prepare` **143 条、284 ms**（Task 19 为 238 条、384 ms；均为单次、带探针），整条消息 364 条（原 459）。上限断言 143 等于实测值。直接相关 7 个测试文件 55 passed；涉及对象读取、属性依据、服务目录和授权入口的 110 个测试文件 **910 passed**（`-n 3`，约 20 分钟，无 skip/xfail）。C4-low 突发负载和 idle dispatch p95 未测，AT-060 维持 failed，待部署后在负载矩阵上复测。

## Task 21 · get() 目录投影对照

PG 测试以两种目录对象的完整字段分别调用新旧 get() 路径。配置允许和 relay-source-v1 派生允许时，两份签名均交给数据库验证，再比较返回对象及签名载荷中除各项 expires_at 外的全部字段，并要求新路径逐目标回退次数为零。无权且无派生时，要求两条路径抛出相同类型的授权异常。进程内计数器在实际调用单目标回退前递增。本轮六例均在 initdb 的 shmget 处遇到 EPERM，PG 对照结果为 not measured。

**调度复核实测（12 月 7 日，Task 21）。** 开发机 PostgreSQL 18 上六个新旧路径对照用例 6 passed；连同引用对象读取模块的测试共 17 个文件 **171 passed**（`-n 3`，无 skip/xfail）。

## 单条 relay 消息按调用点和租户规模剖析

在能启动 PostgreSQL 18 的测试机，从仓库根目录用同一解释器串行运行两档。每次 pytest 都使用自己的临时集群。可在循环中加入第三档，例如 16。设置 `PY` 为项目已有测试解释器，若 PG 不在 fixture 默认位置，再指定 `NEXLOOP_TEST_PG_BIN`。

```sh
export PYTHONPATH=packages/eios-core/src
node=tests/test_load_chain_pg.py::test_the_load_relay_binds_message_runs_with_context_v6_when_given_the_strategy
capture=$(mktemp)
for customers in 2 8; do
  NEXLOOP_RELAY_PROFILE_CUSTOMERS=$customers "$PY" -m pytest -n 3 -rP "$node" >> "$capture" || { cat "$capture"; exit 1; }
done
"$PY" scripts/relay_profile.py "$capture"
```

每档只计第一条入队消息。前两个客户的合成输入固定，其他客户按固定种子装载。表中的 `enrolled` 是本次装载后返回 active 的客户数，`pre-existing objects` 是处理前该租户 real 世界的 `ontology.objects` 实际行数，包含装配对象。第二条消息用于原有 v6 回归，位于两个统计窗口之外。未设置规模变量时，原节点仍按两个客户运行并打印客户端明细。

- 捕获文件内的 `sql_timings[step].by_caller` 按累计 execute 墙钟耗时降序列出 SQL 条数和毫秒数。`slowest` 按单次 execute 耗时列出该步骤最慢的五次调用，同一位置可以重复。位置来自项目代码栈，同一位置发出的不同 SQL 归在一起。`context_sql_by_caller`、`identical_call_groups`、`steps_by_time`、`client_sql`、`total_ms` 仍按原口径输出。探针只输出位置、函数签名与度量。
- 显式指定规模时，fixture 只给临时数据库中新建的 API 角色会话配置 `track_functions=all`。消息前后逐一让 relay 池内的连接提交待上报统计，从独立的 autocommit 管理连接读取 `pg_stat_user_functions`，按函数签名作差。准备数据、认证、刷新和读取统计均在消息计时之外。表中最后一列是整条消息的函数自身耗时合计，在三个步骤行中重复显示。`function_times` 列出调用次数、含子调用的 `total_ms` 和排除被跟踪子调用的 `self_ms`。嵌套函数的 total 有重叠。
- 先在各档对照 SQL 条数、各调用点的累计和单次耗时，再看整条消息的函数 self 排名。若相近条数下少数调用点和派生函数随规模变慢，可据此定位下一次验证。若各处平均每次 execute 耗时接近，则观察到的开销分布较均匀。execute 墙钟包含客户端适配、传输、数据库执行与等待。函数统计覆盖可跟踪的用户函数，内联 SQL 函数、普通 SQL 执行和部分内部触发器缺少独立计时。两种读数相减无法得到纯网络时延，也无法将某个函数的整条消息累计值归给单一调用点。
- 步骤墙钟还包括 Python 工作、取结果及探针记账。SQL 条数沿用显式 Cursor.execute 口径。耗时只打印，`context_prepare` 的结构预算仍为 ≤143 条。每档为单条样本。**开发机上的探针不能解释 CI 主机上的倍数差**，跨机判断需要 CI 主机在同一版本、规模和探针下的样本。

实测对照表待调度在沙箱外运行后回填。
