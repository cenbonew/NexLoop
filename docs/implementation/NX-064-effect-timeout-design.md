# NX-064 设计：效应请求时限（Host 2 s）在高负载下超时的产品处理与按 p99 定值

- 状态：**设计稿 v2，L6 PASS；已实现**（见 §6）。执行人：L4。判定人：L6。v1（d89d0645）条件 PASS，同意方案 C；v2 补入条件 C1–C5，以及兜底 Run 预算的验收。基于 main 2bad63f9。
- 关联：ADR-022 §4（2 s 工具时限、不放宽）；ADR-028（结果不明确时同载荷再试一次）；ADR-029b §3a（`effect_timeout_ms` 可配置 1000–5000，按 p99 定值另写 ADR）；`docs/implementation/ci-flake-audit.md` 候选 1；AT-060（guard 按操作的时延样本）。
- 本文只读代码与文档，不连主机。下文的命令是给执行人的只读命令，主机只写角色名。

## 1. 现状：时限在哪里、对谁生效、超时后各对象的状态

### 1.1 定义与生效范围

| 位置 | 内容 | 生效对象 |
|---|---|---|
| `apps/agent-host/src/runtime-effect-tools.ts:96-98` | `EFFECT_TIMEOUT_MS=2000`，`EFFECT_TIMEOUT_MIN_MS=1000`，`EFFECT_TIMEOUT_MAX_MS=5000` | Host 的效应客户端 |
| 同文件 `:100-104` `effectTimeoutMs()` | 不填用 2000；填了必须是 1000–5000 的整数，否则 Host 拒绝启动 | 同上 |
| 同文件 `:188` | `RuntimeEffectClient` 构造时定下 `timeoutMs` | 同一 Host 进程内全部效应请求 |
| 同文件 `:283`（`once`） | `AbortSignal.timeout(timeoutMs)` 加 `request.setTimeout(timeoutMs)`：**每一次** HTTPS 请求一个时限 | `nexloop.service.request`（submit）、`nexloop.enterprise.deliver`（submit）和二者的 find |
| `apps/agent-host/src/runtime-host.ts:107,160,402` | 运行配置键 `effect_timeout_ms`，校验后传给效应客户端 | 只在 Host 端；guard 端没有对应时限 |
| `apps/agent-host/src/runtime-host.ts:21` | `GUARD_TIMEOUT_MS=2000`（授权调用 start/model/tool/outcome） | **不在 NX-064 范围**：这是 ADR-022 的授权时限，不随 `effect_timeout_ms` 变 |
| `packages/eios-core/src/nexloop_eios/observability.py:30` | `GUARD_DEADLINE_MS=2000`：guard 样本里 `timeouts` 按这个常量计数 | 只影响观测；配置了 `effect_timeout_ms` 时口径会和实际时限不一致（见 §5 第 4 条） |

激励工具（`runtime-effect-tools.ts:372,390`，端点 `/internal/v1/runtime/incentives/issue`）写死 `2000`，没有接 `effect_timeout_ms`，超时后直接报 `incentive_unavailable`，不再试。**纳入本单（C5）**，见 §3 第 7 条。

### 1.2 超时后的路径（`runtime-effect-tools.ts:225-240, 283`）

1. 第一次请求超过时限：`request.destroy()` 触发 `error`，记为 `runtime_effect_ambiguous`（结果不明确）。
2. 如果 Run 的 `not_after` 还晚于“现在 + 时限”，用**完全相同的请求体**再发一次（ADR-028）。guard 按 0040 的唯一键（Run 的 consumer、goal、step、slot）推导意图：载荷相同，返回的就是同一个 intent，不会再预留额度，也不会产生第二个效应；载荷不同则冲突（409）。所以这一次是**按 0040 键的幂等重发，等价于查询或首次创建**：第一次已经落库时，它查到那个 intent；第一次没有落库时，由它首次创建。它不是盲目重试。
3. 第二次仍不明确：Host 在 stderr 写一行诊断 `{event:'runtime_effect_unavailable', run_id, operation, effect_timeout_ms, elapsed_ms}`，工具抛出 `runtime_effect_unavailable`。
4. `runtime_effect_unavailable` **不在** `RECOVERABLE_TOOL_CODES` 里（`pi-runtime-adapter.ts:15`），所以 Run 以 `runtime_tool_error` 失败，调度端记为 `runtime_failed`（`runtime_dispatch.py:62,344`）。

### 1.3 超时后三个对象的状态

| 对象 | 状态 |
|---|---|
| **Run** | `runtime_failed`（failure_code `runtime_tool_error`，failure_tool 为该工具）。模型拿不到 intent_id，这次 Run 之后的步骤（例如 plan outcome）都不再执行。 |
| **intent** | **不确定，但最多一个**。Host 放弃等待并不会取消 guard 端的处理：guard 线程会把事务做完。所以可能出现两种情况：（a）intent 已按 0040 落库，为 `accepted`；（b）guard 事务没有提交，没有 intent。两次请求最多对应一个 intent。 |
| **对外效果** | 情况（a）：action worker 照常派发，发送前按当前权限复查（AGENTS.md）。客户会收到回复，或者企业会收到单子，尽管 Run 已经失败。未知的外部结果按 0152 先查询、对账，不重发。情况（b）：没有对外效果。 |

兜底：

- **回复**（`nexloop.service.request`）：适用 ADR-023 §2.7 的回复保障。
  - 消息绑定的回复已经 `provider_accepted` 或 `delivered` 时，算已答复，不会起兜底 Run（`0109` 第 364、374 行）。
  - 否则，到 `start_after_seconds`（v1 为 300 s）后起**最多一个**兜底 Run。兜底 Run 同样受这个时限约束，再失败就升级给负责人。
- **企业单**（`nexloop.enterprise.deliver`）：没有自动兜底。intent 若已落库，就走它自己的状态机；若没有落库，则没有单子。只能在 Run 失败的诊断中看到这次失败。

**结论**：现在的行为满足“未知结果先查询、不盲目重试”和“不产生第二个效应”。产品上的代价有三点：

1. 有效的回复已经发出，Run 却记为失败，错误计数虚高；
2. 没有落库时，客户要等 5 分钟才收到兜底回复；
3. 企业单没有兜底，只留下一次 Run 失败。

## 2. 现有 p50 / p95 / p99 数据从哪里取

| 来源 | 口径 | 只读取法 | 局限 |
|---|---|---|---|
| **stage：guard 按操作样本**（AT-060，kind `guard_op`，service `effect_submit` / `effect_find`；`runtime.nexloop_process_samples`，分钟样本保留 7 天） | guard 端处理时间。每个进程每分钟一条，带对数直方图 `h_<i>`，相对误差不超过 4.9%，可以跨进程合并 | 见下方 SQL（经 DATA_HOST 上的只读连接 `ro`） | 不含 Host 到 guard 的 TLS、排队和网络时间。所以 Host 实际看到的时间 ≥ 这里的值 |
| **stage：Host 诊断行** | Host 端时间，只在**失败**时写 | APP_HOST：`docker logs --since 168h <agent-host 容器> 2>&1 \| grep -c '"event":"runtime_effect_unavailable"'`；只看数字字段：`… \| grep '"event":"runtime_effect_unavailable"' \| python3 -c '…'` 取 `elapsed_ms` | 成功的请求没有记录，算不出分位数，只能数超时次数 |
| **CI** | 失败轮次日志里的 `runtime_effect_unavailable` 诊断行 | CI 主机：失败轮次的测试日志 `grep runtime_effect_unavailable` | 只有失败样本；全并行阶段的负载每轮不同 |
| **bench：NX-031 负载矩阵**（`scripts/load/`，结果里的 `process_samples.jsonl` 含 `guard_op`；`report.py` 的“守卫按操作分项”表） | 受控并发下 guard 各操作的 p95 和 max | CI 主机：已有轮次的 `process_samples.jsonl`；用 `report.py` 的 `guard_operations` 重新汇总 | 现在的表只给 p95 和 max，没有 p99；直方图在样本里，可以离线补算 |
| **ADR-029b §2 的本机降速测量** | guard 端 submit：正常负载 0.23–0.26 s，降速 1.20–1.43 s；find 偶尔 2.0–2.2 s | 文档 | 只有一次手工测量，不能代替 stage 的分布 |

stage 上 `effect_submit` 的分位数（7 天，跨进程合并直方图，取桶的几何中点，单位 ms）：

```sql
-- DATA_HOST, read-only connection (`ro "<sql>"` as in the run sheets)
with h as (
  select substr(e.key,3)::int i, sum(e.value::bigint) n
  from runtime.nexloop_process_samples s, jsonb_each_text(s.sample) e
  where s.kind='guard_op' and s.service='effect_submit' and s.window_start>now()-interval '7 days' and e.key like 'h\_%'
  group by 1),
c as (select i, sum(n) over (order by i) cum, sum(n) over () tot from h)
select q, round(power(1.1, min(i)-0.5)) as ms, max(tot) as calls
from c, unnest(array[0.5,0.95,0.99]) q where cum >= q*tot group by q order by q;
```

- 把 service 换成 `effect_find`，就是 find 的分位数。
- 按小时看最差窗口：同样的直方图按 `date_trunc('hour', window_start)` 分组。
- 超过 2 s 的次数：`select sum((sample->>'timeouts')::int) from runtime.nexloop_process_samples where kind='guard_op' and service='effect_submit' and window_start>now()-interval '7 days'`。
- Host 当前用的时限（APP_HOST，只看键）：`jq -r '.effect_timeout_ms // "default 2000"' <agent-host.runtime-config.json>`。

## 3. 方案选项

| | A. 按 p99 加余量定一个值 | B. 按负载自适应 | C. 可配置加上限（现状）+ 按数据定值 + 观测 |
|---|---|---|---|
| 做法 | 用 stage 测得的 Host 端 p99 乘以余量（例如 1.5），作为代码里的新默认值 | Host 按近期时延或在途数动态放宽时限 | 保留默认 2000 和 1000–5000 上限；每个部署按自己测得的 p99 写 `effect_timeout_ms`；补齐观测和告警 |
| 好处 | 简单，一个数 | 负载尖峰时少失败 | 已有实现（ADR-029b）；值随部署走，可回退；不改代码默认值，也就不放宽 ADR-022 |
| 风险 | 一个默认值套所有部署，硬件不同时偏紧或偏松；改代码默认值等于放宽 ADR-022 §4，需要新 ADR | 时限变得不可预测，同一请求在不同时刻的判定不同；负载越高，时限越长，在途越多，形成正反馈；难以测试和复现；会掩盖性能回退 | 需要人看数据定值；值偏大时，Run 在一次工具调用上最多耗时 2×时限（再试一次）；值写错时 Host 拒绝启动，这是已有行为 |
| 结论 | 不单独采用 | **不采用** | **推荐**（L6 同意） |

### 推荐：C，具体内容

1. **定值规则**（写入运行单，不进代码）：
   - `effect_timeout_ms = clamp(ceil(p99_host × 1.5 / 100) × 100, 2000, 5000)`。
   - `p99_host` 取 stage 7 天里 Host 端的 p99。没有 Host 端数据时，用 guard 端 p99 加 300 ms 估算 TLS 和排队时间，**证据里写明“估算（guard p99 + 300 ms）”**。
   - **样本不足不定值（C4）**：§2 的 SQL 没有返回行，或者 `calls < 1000` 时，不写 `effect_timeout_ms`，保持默认 2000，并在证据里标“未测”（附 calls 数）。下一轮测量再判断。
   - 结果低于 2000 时不收紧，保持 2000（ADR-022 的下限语义）；高于 5000 时**不**提高上限，转为性能问题（ADR-029b 的信封预刷新或 guard 拓扑），另行处理。
2. **补 Host 端时延直方图**（小改动）：效应客户端在每次请求结束时（无论成功还是失败）按操作记一条，用与 AT-060 相同的对数分桶，进 Host 的进程样本（kind `host`）。这样 p99 才是 Host 实际看到的时间，不只是 guard 处理时间。只有数字。
3. **观测口径对齐**：guard 样本的 `timeouts` 现在按常量 2000 计数（`observability.py:30`）。效应操作改为按两档计数：超过 2000，以及超过一个告警阈值（例如 0.8 × 部署时限，由告警规则给值）。guard 端拿不到 Host 的配置，不读它。
4. **告警（C2、C3）**：数据只取进程样本，**不读 docker logs**（告警读不到日志，读不到时会静默通过）。
   - 数据源：第 2 条新增的 Host 端计数，记在 kind `host` 的进程样本里（stage 上 service `agent-host` 已有 10058 个窗口），按操作分别记 `calls`、`ambiguous`（第一次不明确）、`unavailable`（再试后仍不明确）；guard 端 `guard_op` 的 `effect_submit`、`effect_find` 样本。
   - **三项分别判断**：`effect_submit`（guard_op）、`effect_find`（guard_op）、`host`（Host 端计数）。任何一项在窗口内没有样本，就报“无数据”，不算通过。
   - 回复与 find：7 天内超过 2000 的比例 > 1%，或者 Host 端 `unavailable` > 0，报警告。
   - **`nexloop.enterprise.deliver` 单独报负责人**：只要出现一次 `unavailable`，就单独发给负责人一条，附 run_id（Host 样本按操作记 run_id 列表，最多 16 个，只有 id）。通知里写明两种可能：
     - (a) **单子已下，但客户没被告知**：guard 事务已经提交，intent 落库，企业照常收到单子；Run 已经失败，模型没有拿到结果，没有告诉客户单子已下，客户可能以为没下成；
     - (b) **没有单子**：guard 事务没有提交。

     通知请负责人到 intent 列表按 run_id 核对是哪一种。**只通知，不自动补单**：补单会把情况 (a) 变成两张单。
5. **产品行为不改**：超时后仍是“同载荷再试一次，仍不明确则 Run 失败”。下面两种做法都不采用：
   - 把 `runtime_effect_unavailable` 加入可恢复码，让模型再调一次：模型拿不到 intent_id，第二次 submit 的载荷可能不同，会触发 409 冲突或产生另一个意图，违背“先查询”。
   - 超时后给模型一个“checking”结果：Host 不知道 intent 是否存在，这个结果对客户来说可能是错的。

   回复已有兜底 Run。企业单的失败，由第 4 条单独发给负责人的通知暴露出来。
6. **激励工具纳入本单（C5）**：
   - 接上 `effect_timeout_ms`：`issueIncentive` 改用 `this.timeoutMs`，不再写死 2000。
   - 超时后采用同样的规则：先判为不明确，用**同一请求体只再发一次**，仍不明确才报 `incentive_unavailable`。
   - 前提已核对，**成立**：Run 入口 `authz.nexloop_run_incentive_command`（0145:237，之后没有迁移改过）的 intent 键由服务端定为 `'incentive-run:'||run_id||':'||incentive_offering_id`；`runtime.nexloop_incentive_accept`（0145:136-141）遇到同键，参数相同时返回已存的 intent（`replayed:true`），参数不同时报 NXB02（Host 收到 `incentive_payload_conflict`）。所以同一 Run、同一 offering 的重发，等价于查询或首次创建，和 0040 式的键效果相同。
   - 和 0040 的差别要写进 ADR-029c：键里没有 step 和 slot，同一 Run 对同一 offering 只能发一次；比较的参数不含 `notification_text`，同键、只有通知文字不同的重发按重放处理。这两点对“只再发一次、请求体相同”的规则没有影响。
7. **ADR**：第 1 条（按 p99 定值的规则）和第 2、3 条（观测口径）写成 ADR-029c（或新号），作为 ADR-029b §3a 末尾“以后另写 ADR”的落点。不改 ADR-022 §4 的默认值。

## 4. 测试计划

1. **确定性复现（每个 PR 都跑，不依赖负载）**：
   - Host 单元测试：假 guard 在固定延迟后才应答，延迟分别为时限 −200 ms、+200 ms，以及第一次慢、第二次快。分别断言：成功；两次请求、同一请求体、诊断行、`runtime_effect_unavailable`；第二次返回同一个 intent。
   - `effect-timeout-config.test.ts` 已经覆盖其中一部分（1 s、3 s 的实际限时和诊断行），这里补上“第二次返回同一个 intent，不新增”的断言。
2. **PG 回归**：guard 端注入延迟（测试用的 hook，只在 deterministic-test profile 生效）。第一次 submit 已经提交、Host 已经放弃时，断言：
   - 只有一个 intent；
   - Run 为 `runtime_failed`；
   - action worker 派发一次，消息算已答复，不起兜底 Run。

   另一组：第一次没有提交时，断言到期后起一个兜底 Run。

   **第三组（C1）**：第一次的事务还没提交、仍持有锁时，第二次请求到达（guard 注入延迟停在提交之前，第二次在这期间发出）。断言：
   - 第二次要么返回同一个 intent，要么仍然不明确；
   - 无论哪种，**绝不出现第二个 intent**，额度也**不重复预留**（预留行数和金额不变）。

   激励工具同样补三组：已落库、未落库、第一次仍持锁。断言 `incentive_issues` 只有一行、预算只预留一次。

   不用 `taskpolicy` 或 CPU 抢占来制造负载：这样造出的负载不稳定。
3. **高负载回归（不进每个 PR，挂在 NX-031 矩阵上）**：
   - 在负载矩阵里加一格“效应路径”：按部署并发跑真实 Pi 的回复 Run，从 `process_samples.jsonl` 的 `guard_op` 直方图补算 `effect_submit` 的 p99，再加上新的 Host 端直方图。
   - 门槛：p99 × 1.5 不超过部署时限。
   - 这是度量门禁，在 CI 主机按需或每晚跑，不放进全并行阶段。
4. **HEAVY_TESTS 里的用例能不能挪回全并行阶段**：**暂时不能**。
   - 全并行阶段的负载每轮不同，这个用例只给出“通过或失败”，不给分位数。挪回来只会重现偶发，证明不了任何事。
   - 挪回的条件：第 2 条的 Host 端直方图上线后，在 CI 主机上全并行跑 20 轮，这个用例所在 worker 的 `effect_submit` 最大值 < 0.8 × 时限，并且 20 轮全部通过。达到之前，它留在低并行阶段：时限和断言不变（ci-flake-audit 候选 1 的建议）。
   - 不在测试配置里把 `effect_timeout_ms` 调大：那会放宽被测的时限。

### 验收

1. §4 第 1、2 条的用例，包括 C1 的“第一次仍持锁”这一组和激励工具的三组，全部通过；变异检查：去掉“只再发一次”的次数限制，或者让第二次换一个请求体，至少有一个用例失败。
2. 告警三项（`effect_submit`、`effect_find`、`host`）各自的“无数据”反向用例：空样本报“无数据”，不报通过。enterprise.deliver 出现一次 unavailable，就生成一条带 run_id 的负责人通知，并且不产生任何新 intent。
3. **兜底 Run 预算**：时限取上限 5000 时，一次工具调用最多 2 × 5000 ms = 10 s，仍在兜底 Run 的 `active_timeout_seconds`（v1 为 60 s）之内。并且回复保障策略的装载检查 `start_after_seconds + 兜底 Run 最长时长 < reply_window_seconds` 不受影响（测试：用上限时限装载 v1 策略，仍被接受）。
4. 定值规则按 C4：样本不足时证据标“未测”，用估算时证据标“估算”。

## 5. 待定与遗留

1. **stage 只读结果**（调度员执行 §2 的 SQL，最近 7 天，查询日 2026-11-02）：
   - `effect_submit`：calls 25，p50 ≈ 1102 ms，p95 ≈ 1334 ms，p99 ≈ 1334 ms；
   - `effect_find`：0 行，无数据；
   - kind `host`（service `agent-host`）：10058 个样本窗口，可作为 §3 第 4 条的数据源；
   - `guard_op` 的其他 service：inspect 72、model 43、model_result 26、start 47、tool 38、outcome 1。

   按 C4，样本不足（25 < 1000），**不定值，保持 2000，标“未测”**。

   需要注意：在这样低的负载下，guard 端的 p50 已经约 1.1 s，离 2 s 的余量不大；加上 Host 到 guard 的时间以后，余量更小。负载上来时，超时会先在这里出现。
2. guard 样本的 `timeouts` 口径（常量 2000）在部署配置了别的时限后会失真：见 §3 第 3 条。

## 6. 实现记录（2026-11-02，ADR-029c）

按设计 v2 实现。与设计措辞不同、或者按实测改了断言的地方：

1. **Host 端样本分两种 kind**：合计计数 `effect_calls`、`effect_ambiguous`、`effect_unavailable` 进 kind `host`，这就是 C3 说的“kind=host 的进程样本”。按操作的计数和直方图进新 kind `host_op`（service 为操作名），因为 kind `host` 每个窗口只有一条，没有按操作区分的维度。
2. **enterprise 通知的 run_id 来自失败 Run 的任务结果**（`runtime.jobs.result` 的 `failure_tool` 和 `failure_detail`），不来自 Host 样本：进程样本的 SQL 只接受数字，不能放 run_id。
3. **超过 2 s 的计数用 guard 已有的 `timeouts`**（≥ 2000 ms）。§3 第 3 条里“0.8 × 部署时限”的第二档没有做：guard 拿不到 Host 的配置。Host 端的直方图（`host_op` 的 `h_<i>`）可以按任意阈值离线计算。
4. **第一次仍持锁时（C1）的实测结果**：
   - 效应路径：重发在 Run 的 advisory 锁上等待，第一次提交后拿到同一个 intent；
   - 激励：重发以 `unique_violation` 失败（L6 的预判），guard 回 403 `incentive_unavailable`，Host 不再发。

   两种情况都只有一条 intent。测试按实测结果断言。
5. 激励工具：503、连接错误、超时都判为不明确，只再发一次；冲突立即结束。
6. **L6 条件 2 发现的已有缺陷**：用真实的 enterprise 工具跑一次失败 Run（`apps/agent-host/test/enterprise-unavailable-failure.test.ts`），发现 `failure_detail` 记成的是 `tool_error`，不是 `runtime_effect_unavailable`。原因是 pi-durable 把工具抛出的错误包装成 `<harness>\n[error] <code>\n</harness>`，Host 只认整段文字就是错误码的情况。这样一来，0405 的 enterprise 告警永远不会触发。现在 `pi-runtime-adapter.ts` 的 `toolCode` 也会识别这种包装。另外两种情况要分清：
   - 工具抛出的不是带错误码的 `RuntimeError`（例如普通的 `Error`）时，`pi-runtime-adapter.ts` 里包装工具的那一段，会在 pi-durable 包装之前把它换成 `RuntimeError('runtime_tool_unavailable')`。所以记录里是 `runtime_tool_unavailable`，这和 `toolCode` 无关；
   - `tool_error` 只在 `toolCode` 从工具结果的文字里找不到任何错误码时出现，例如返回的 isError 结果不是 `{code}` JSON。

   两种情况都不会带出任何文字。三方用的字面值由 `tests/test_effect_request_metrics_pg.py` 钉住。部署单：`docs/release/run-nx064-effect-request-metrics.md`。

### ADR-049 步骤 0 · guard 分段剖析

Stage 默认关闭剖析。在私有 Compose env 文件中设置 `NEXLOOP_EFFECT_PROFILE=1`，仅重建 `runtime-worker`，真实 guard 进程即可从环境读取开关。采样结束后改回 `0`，再次仅重建该服务。

在 guard 进程启动前设置 `NEXLOOP_EFFECT_PROFILE=1`；默认关闭。每次效应请求由 `_FreshGuard` 重新认证并进入
`RuntimeActivationPort.effect_tool` 时，运维日志产生一条 `effect_submit_profile`
或 `effect_find_profile` 消息，参数校验失败且操作未知时标作 `effect_invalid_profile`。
样本表和 Host 门槛仍沿用原口径。按环境分别保存日志并执行：

```sh
PYTHONPATH=packages/eios-core/src python scripts/acceptance/nx064_effect_profile.py guard.log
```

输出中每个阶段一行数据。成功 submit 参与时延统计，失败请求单独计数。
`count` 是到达该阶段的成功样本数，`p50_ms` 为中位数，`p99_bucket` 和
`p99_upper_ms` 沿用 NX-064 直方图边界（溢出桶上界为 null）。
`share_pct` 以成功请求各阶段累计墙钟时间之和为分母，
`sql_per_request` 和 `connection_setup_ms_per_request` 为对应阶段的均值。
没有成功样本时表为空，退出码为 2。

`authenticate` 包含 guard 读取当前凭据与认证（直接调用已认证端口时无此阶段），
`validate` 从工具入口开始，`connect` 涵盖首次取连接及开启事务，
`resolve` 涵盖角色核验、hint、resolve 与 Run 身份，`run_lock` 为 Run 锁，
`guard_before` 涵盖首轮证明、信封、执行锁与 authorize，`intent` 涵盖写入或查询，
`guard_after` 涵盖末轮证明、执行锁与 authorize，`receipt` 检查回执，`commit` 涵盖事务提交。
失败时的事务清理计入当时的阶段，回滚后写入范围拒绝记录单列为 `record_denial`。

`sql_count` 计入客户端 execute、取连接探活与驱动发出的事务命令，含失败尝试。
SQL 函数内部的派生次数须另测。请求通过池复用空闲连接；物理建连由池工作线程完成。
`connection_setup_ms` 单列该物理连接在请求期间建立、首次交给本请求时的重叠耗时；
池中原有连接计零。它是归因字段，不能与阶段墙钟相加。后台未交付的连接尝试、
HTTP 请求解析及 Host 发起的 TLS 握手均在此计时范围之外。

`guard_after_refusals` 汇总全部 submit，包括回滚的请求。能由服务端明确区分的拒绝按
证明到期、目录摘要变化、事实摘要变化、租约或 Run 时限到期计数。共用一条 SQL 拒绝消息的
租约或绑定失败归入 `lease_or_binding_denied`，其他不明确的拒绝归入 `other`。
数据库连接错误与锁超时计作请求失败。此表用于定位开销，门槛判定仍使用 Host 样本。

### Development machine（开发机）采样

`tests/test_nx064_request_profile_pg.py` 使用真实 PostgreSQL 的目录与消息夹具，
为三个独立 Run 分别采集首次 submit。入口为已认证的 worker，计时从 `validate` 开始。
在项目虚拟环境中，从仓库根目录运行：

```sh
export LC_ALL=C.UTF-8 PYTHONPATH=$PWD/packages/eios-core/src NEXLOOP_EFFECT_PROFILE=1
set -o pipefail
python -m pytest -x -q -s tests/test_nx064_request_profile_pg.py | tee /tmp/c37-effect-profile.log
python scripts/acceptance/nx064_effect_profile.py /tmp/c37-effect-profile.log
```

#### Development machine，三个独立 Run（n=3）

三个 Run 的首次 submit 均已提交。每个 Run 的 SQL 条数逐阶段相同。总耗时先按请求求和，再取中位数及范围。

| 阶段 | 墙钟中位数 ms | 墙钟最小–最大 ms | 客户端 SQL 中位数［最小–最大］ |
|---|---:|---:|---:|
| validate | 0.0581 | 0.0532–0.0590 | 0［0–0］ |
| connect | 0.0657 | 0.0596–0.0733 | 2［2–2］ |
| resolve | 10.8484 | 10.6472–11.7329 | 9［9–9］ |
| run_lock | 0.0672 | 0.0528–0.0850 | 1［1–1］ |
| guard_before | 59.3954 | 57.1123–60.6088 | 17［17–17］ |
| intent | 113.7481 | 112.8960–115.1442 | 55［55–55］ |
| guard_after | 8.9869 | 8.9014–9.1109 | 5［5–5］ |
| receipt | 0.0041 | 0.0041–0.0044 | 0［0–0］ |
| commit | 0.5834 | 0.5600–0.6316 | 1［1–1］ |
| 合计 | 193.0786 | 191.1387–197.2766 | 90［90–90］ |

每请求各阶段的 Python 调用次数如下。三次请求均只含一个 Action 版本。

| 计数项 | guard_before | intent | guard_after |
|---|---:|---:|---:|
| `_run_proofs` | 1 | 0 | 1 |
| `nexloop_read_action_bundle`，`nexloop.service.request:1` | 1 | 1 | 1 |
| `_context_catalog_envelope` 取信封 | 1 | 0 | 0 |
| `catalog_envelope_from_hint` / 内层 `_catalog_envelope` 实际构造（各自） | 0 | 1 | 0 |

创建 activation 时的 start 授权已预热 Run 的目录信封。三个请求的
`guard_after_refusals` 在 proof_expired、directory_hash_changed、fact_digest_changed、
lease_or_run_expired、lease_or_binding_denied 和 other 六个原因上均为 0。
stage 环境的阶段数字和 SQL 函数内部的派生次数尚未测量。

#### 步骤 1 的开关与验证

`NEXLOOP_EFFECT_RUN_INPUT_REUSE=1` 捕获本次首轮守卫成功构造的 Action 定义和 Run
EXECUTE 证明。intent 按 Action 版本取用，末次守卫按 Run 允许列表逐个取用；剩余寿命
不足 5 秒时走原构造路径。若已验证的策略 AST 含 trusted_time，两个阶段均走原路径，
重新读取定义和构造证明。该开关默认关闭，仅适用于 submit。目录项因下述 SQL 复查缺口撤回；
设置原候选开关 `NEXLOOP_EFFECT_INTENT_CATALOG_REUSE` 也会执行原有目录读取，含显式范围。
前后守卫、preflight 和 intent SQL 仍执行。

启用复用的 intent 和末次守卫各有自己的保存点。复用输入遭 SQL 拒绝时先回滚该次
尝试，再用原路径执行一次。SQL 提交结果不明、连接故障或死锁不能据此重发请求。
请求内累计的数字按 `action_definition`、`run_proof` 输出；
启用步骤 0 时在 profile 的 `reuse`，否则为 `effect_reuse_counts`。字段包括
`reuse_hits`、`reuse_misses`、`short_lifetime_rebuilds`、`fallback_targets`、
`reuse_refused_then_rebuilt`、`rebuilt_allowed`。计数为零的字段可省略。
出现关闭时拒绝、开启时放行的样本，按 ADR-049 §7.5 立即关闭对应开关。

开发机 run2 的候选实现历史实测。无显式范围，两臂均返回 200。目录及组合两行记录撤回前的实现，当前版本只保留符合条件的 Run 复用。

| 开启项 | intent 关→开 | guard_after 关→开 | 正常提交重放总数 关→开 | 首写夹具总数 关→开 | 业务净省 |
|---|---:|---:|---:|---:|---:|
| Run | 55→54 | 5→4 | 90→88 | 91→88 | 2 |
| 目录 | 55→10 | 5→5 | 90→45 | 91→45 | 45 |
| 两项 | 55→7 | 5→4 | 90→41 | 91→41 | 49 |

首写对照的关闭臂强制回滚，为开启臂留下相同的初始状态。其收尾实测 2 条，正常提交为 1 条。
psycopg 在外层 ROLLBACK 后清空已准备语句的缓存，有已准备语句时再发 DEALLOCATE ALL。
首写原始差 3、46、50 各包含一次夹具清理。对照测试单独记录收尾命令，并逐阶段验证差值。
Run 项去掉 intent 的定义读取 3 条和末次守卫的证明构造 3 条；每个启用复用的阶段支付一对
SAVEPOINT / RELEASE。两项同时启用时共用 intent 的保存点。

##### 无显式范围的 intent 目录读取逐项核对

三份 profile 均将 47 条归到 `catalog_envelope_from_hint`，其中 44 条归到嵌套的
`_catalog_envelope`。下表按该夹具的 configured READ 路径和驱动调用拆开这 47 条。
其中只有 3 条是读取身份或事实的 SELECT；其余 44 条用于事务和保存点。复用新增 intent
保存点的两条命令，净省 45。源码与采样的 helper 总数相符，本轮日志没有记录逐条 SQL 文本。复跑的 `NX064_BASELINE.catalog_statements` 按语句类别独立计数，校验三条 SELECT、三对 BEGIN/COMMIT 和十九对 SAVEPOINT/RELEASE。连接角色已在本请求中核验，这 47 条中没有额外的角色查询。

| 构造位置 | 消失的客户端命令（每请求） | 同一写事务中的复查 |
|---|---|---|
| `_catalog_source → _identity` | BEGIN、一次 `nexloop_service_identity_snapshot` SELECT、COMMIT，共 3 条 | 0453 的 `nexloop_effect_catalog_hint` / `nexloop_effect_catalog_metadata_v0401` 从活跃 Run 取 Source，重新取身份。0178 的 `nexloop_service_catalog_scope` 再用该摘要调用 `nexloop_service_identity_snapshot`，核对 real world、非 Run、service 身份并取得租户和主体。 |
| ServiceOffering 的对象及 12 个属性 | 一次只读 REPEATABLE READ 的 BEGIN、一条合并 SELECT、13 对 SAVEPOINT / RELEASE、COMMIT，共 29 条 | 0178 的 `nexloop_service_catalog_scope` 检查对象 ID 和精确字段集。0191 的 `nexloop_read_object` 验对象 READ 签名、锁当前对象、匹配每个字段自己的 PROPERTY READ，并再次断言 OBJECT READ。 |
| ConsumerServiceOffering 的对象及 5 个属性 | 同样的 BEGIN、一条合并 SELECT、6 对 SAVEPOINT / RELEASE、COMMIT，共 15 条 | 同一组 0178 / 0191 函数逐一验证绑定对象及其字段。0178 的 `nexloop_assert_service_offering` 还核对 Consumer、Source、offering、绑定版本、有效期及请求范围。 |

两条合并 SELECT 各包含 `nexloop_service_identity_snapshot`、`clock_timestamp()` 和
`nexloop_load_authority_facts`（0192）。加载器按缺少的键批取快照。对每个对象或属性，
授权输入包括 subject、membership、actor、authentication、application、subject_authority、
revision、resource_graph、grants、scope、controls、policies；已在请求内取得的身份事实可复用。
0178 要求 offering 字段为 active、allowed_discounts、allowed_guarantees、content_kind、
currency、delivery_action、eligibility、evidence_kind、price_amount、service_code、title、
valid_until；绑定字段为 active、consumer_id、offering_id、offering_revision、source_principal。

两个对象共 19 份 READ 权威输入。0191 对每个对应目标调用 `nexloop_assert_read_authority`。
该夹具走 configured 分支，其实际核对函数体是 0192 的
`nexloop_assert_read_authority_inner_before_erasure_v0142`：锁凭据，比对当前
tenant、principal、credential、world、directory_hash、目标及操作；0033 的
`nexloop_fact_coverage` 检查事实种类；随后按 kind/key 锁行，经
`nexloop_load_authority_fact_snapshot_with_identity` 重算并逐一比对 record_hash。
SQL 在入口和尾部用数据库时钟检查证明期限，尾部重取身份和租户版本。0107 的语句内
memo 仅在相同断言和可见快照等条件满足时接受本语句的先前检查，命中仍核对时钟和目录摘要。

复用还省去 Python 对两个对象 READ 信封及外层目录信封的重新序列化和签名。
0178 验外层 HMAC、有效 key 和 payload 摘要，0191 验两个内层 HMAC。
写事务的入口是 0461 的 `nexloop_effect_intent_command`；0053 函数体
（0063 改名 `nexloop_effect_intent_command_before_roles_v0062`）使用当前 hint
执行目录检查、比对 supply 和 Consumer，并在写入后再次执行目录检查。一旦拒绝，写入随事务回滚。
独立短事务的 `preflight_scope` 在这个样本中仍为 3 条，它与上述写事务内的核对分别执行。

**停止结论。** 两条合并 SELECT 中的 `clock_timestamp()` 还提供 Python 策略求值的
`trusted_now`。`policy/evaluator.py` 的 `TrustedTimeRef` 可与时间字面量比较；
`intersection.py` 根据事实有效期和决定寿命计算到期时间，未将策略表达式中的任意
时间边界纳入该期限。0192 复查事实摘要和证明期限，不重算该表达式。因此，即使策略事实
完全相同，越过策略时间边界也可能改变新求值结果。该夹具使用 world 策略，三次成功
样本没有覆盖这个边界。目录项整体撤回，恢复两个投影各自的新时钟和逐目标决策；
上表的 45 条节省不可用于当前版本。Run 输入在捕获处排除含该操作数的规范策略，
未捕获的目标重新走各阶段的原路径。

#### ADR-049 §7.3 辅助函数复核（步骤 1）

下表各函数均不直接读联系限制表，均不写入 Run 证明或目录 READ 证明所覆盖的授权事实。
“时间”列区分读取签名里的到期边界和接受 Python 对新鲜度的判定。

| authz 函数（省略 nexloop_ 前缀） | 现行函数体 | 核对的输入、时间与写入 |
|---|---|---|
| assert_effect_plan | 0178 | 锁台账、上下文、Goal、PlanStep 和 EffectControl，比当前版本，用数据库时钟检查期限。只读与加锁。 |
| role_formal_current | 0179 | 锁 Run 绑定、Context 和计划，匹配正式事实引用，再交 context_formal_current 核验签名 READ。没有 Python 构造时间。 |
| role_run_current | 0064 → 0063 | 与数据库绑定及 Role 定义版本逐项比较，检查签名 READ 的到期边界，用数据库时钟复查绑定期限。 |
| role_policy_current | 0081 | 校验策略签名和 READ，锁策略绑定，比较绑定内容，用数据库时钟复查期限。 |
| effect_scope_successor_proof | 0449 替换 0446 | 读取现行定义、继任版本和发布证据，可写 effect_scope_proofs；该行不属于复用的证明摘要。没有 Python 时间。 |
| effect_catalog_metadata_v0401 | 0453 | 由当前 Run、Source、计划和绑定选择供给，用数据库时钟判定有效期。可经计划检查取得行锁。 |
| lock_credential | 0034 | 锁 Run 和 Source 凭据，核对目标允许列表，再取当前身份快照。没有 Python 时间。 |
| fact_coverage | 0033 | 只比身份类别和证明里事实种类的完整集合，不访问表或时钟。 |

另核对 read_action_bundle（0275）的定义与 schema 读取、0034/0045/0107 的 Action 断言、
0312 的 Run 证明循环，以及 0178 的 service_catalog_scope 对 READ 的首尾复查。
SQL 使用签名到期时刻作为限制，并用自己的时钟与当前行判定。现有迁移未发现通过
动态 SQL 重写上表函数体；0098 动态调整 search_path，0442 读取另一个函数的定义做校验。
