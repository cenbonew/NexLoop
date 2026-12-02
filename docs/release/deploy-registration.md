# 部署登记：写入、核验与受限读取

**依据**：

- 设计 r2：`DEPLOY-REGISTRATION-DESIGN`，L6 条件 D1–D7，原件为私有材料。
- 负责人 2026-12-01 的决定：
  - D1：原发布保管人是负责人本人，签名身份是 `nexloop-release`，调度只负责触发；
  - D7：在部署 3461b1b3 之前合入。

**代码**：

- `scripts/release/registration.py`
- `scripts/release/archive.py`：`register`、`check-registration`、`show-registration`
- `scripts/deploy/stage_release.py`：`register` 步骤
- `nexloop_eios.identity_readback`

**本功能不做的事**：不新增表、Action 或迁移；不授予任何权限，派发时的权限仍由 EIOS/PG 判定。

## 1. 记录与存放

- **位置**：`<RELEASE_ROOT>/registrations/`。
- **每条记录的三个文件**：
  - `<seq>-<kind>-<release_id>.json`：canonical JSON；
  - 同名 `.json.sig`：ssh-keygen 签名，namespace 为 `nexloop-deploy-registration`；
  - 同名 `.tenant-readback.json`：服务端身份读回的原件。
- **写入方式**：`O_CREAT|O_EXCL` 排他创建，fsync 后设为只读，永不改写。
- **哈希链**：每条记录的 `previous_registration_sha256` 是上一条记录的 sha256，所有记录串成一条链。
- **记录种类**：
  - `deployment`：一次部署；
  - `revocation`：撤回，引用被撤回的记录；
  - `correction`：更正，带完整的新字段，从本条生效时刻起替代原记录。
  - 撤回和更正都不能把生效时刻提前到被引用记录之前，也不能早于同专道已有的登记，即不能补写已经过去的窗口。
- **外部锚点（D2）**：
  - 锚点 1：每写一条记录，在 `deployments.json` 追加一条锚点项，含 `registration_id`、`registration_sha256`、`kind`、`release_id`。锚点项没有 `deployed_at`，保留策略等读部署记录的逻辑会跳过它。
  - 锚点 2：stage_release 的 `register` 日志行里，`facts.registration` 记同样的 id 和 sha256。
- **禁止写入**：地址、主机名、用户名、凭据、DSN。命中任何一项，整条拒写，不留文件。
- **必备角色（D4）**：`message-relay`、`message-relay-2`、`agent-host`、`reply-guarantor`。它们不得写进 `not_deployed`；缺任何一个，核验时判缺项。

## 2. 写入（stage_release `register` 步骤，紧跟 promote）

1. 在专道 relay 容器里运行 `python -m nexloop_eios.identity_readback`。它用容器自有的服务凭据做服务端认证，只输出 `tenant_id`、`subject_principal_id`、`world`、`read_at`。输出的 `tenant_id` 必须等于私有配置里的 `vars.tenant_id`，配置值只用来比对；不等就停，不写登记。
2. `running` 命令输出当场的现行投影：`running`、`claimants`、`run_profile_sha256`。
   - 命令：`scripts/deploy/registration_snapshot.py`（只读：docker inspect、签名 manifest 和 run profile 文件字节）。
   - `running`：两个 Compose 项目中所有 running 容器，image ID 必须在签名 manifest 中，否则拒绝。
   - `claimants`：挂载 lane run profile 的容器，加上 `--executor-service`（agent-host），再加上 `--queue-claimant-service` 显式名单。名单按现场只读读回的队列值确定，代码里不写死任何队列；名单里的服务没有 running 容器时拒绝。
   - 四个必备角色缺任何一个都会拒绝，拒绝发生在 register 之前。
3. 在发布宿主上以 release 用户运行 `archive.py register --input -`。输入经 stdin 传入，不进 argv；日志只记输入的 sha256。返回的 `registration_id` 和 `registration_sha256` 写进本步日志行，即锚点 2。
4. 入口登记文件 `registration_entry` 由负责人批准，内容是专道名和队列、`not_deployed`、`read_entry`、`readers`。

失败处理：
- register 失败时停在这一步，**不回滚 promote**；本次部署判为“登记缺失”。
- promote 没有成功，就不运行 register。
- rollback 是一次新的 promote，会写一条新的 deployment 记录，旧记录不动。

**信任根变更**：`deploy/release/allowed_signers` 在同一把发布公钥上增加 namespace `nexloop-deploy-registration`。发布宿主上的包外信任根要同步这一行。

## 3. A 的核验与读取

```
archive.py check-registration --root R --allowed-signers F --deploy-log <stage_release 日志> \
    --current <现行投影 JSON> --tenant <id> --lane <name> --at <UTC>
```

- **全部通过**：退出码 0，`problems` 为空。
- **有问题**：退出码 1，列出全部问题。主要几类：
  - 签名：`registration_signature`、`manifest_signature`，namespace 用错也会落在这两项；
  - 哈希链：`chain_broken`；
  - 锚点：`anchor_deployments_mismatch`、`anchor_log_mismatch`，尾部被截断时出现在这里；
  - 未给日志：`anchor_log_not_checked`；
  - 读回原件：`tenant_readback`；
  - 缺必备角色：`missing_*_role`；
  - 入口与读者：`read_entry_*`、`reader_*`；
  - 生效记录：`no_registration_in_effect`；
  - 同一时刻有两条有效记录：`two_registrations_in_effect_at_the_same_time`；
  - 与现行状态不符（D3）：`registration_differs_from_current`。

受限入口的输出端：

```
archive.py show-registration --root R --tenant <id> --lane <name> --at <UTC> --reader <name>
```

- 只返回当时生效的那条记录，按该 reader 的 `fields` 裁剪。
- reader 不在记录的 `readers` 里就拒绝。
- 入口应配成单条 argv 的强制命令（例如 sudoers 只准这一条），不经 ssh 读任意文件。
- 已落成：`deploy/release/show-registration.sudoers.template`，说明见 [show-registration-sudoers.md](show-registration-sudoers.md)。其中 `--allowed-signers` 先验证每条登记的签名，`--at now` 取当前 UTC 秒。

## 4. 越级条款（D6，照抄 INTAKE-CHECKLIST §2 第 7 条）

- 本登记只支持段 A 的接线判定。
- 它不放行 B，不签 D、E，也不签 AT-023 或 AT-024。
- 它不能证明零外发、零费用或采样权限。
