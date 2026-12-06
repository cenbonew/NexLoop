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
