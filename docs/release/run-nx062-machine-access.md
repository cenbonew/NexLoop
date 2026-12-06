# NX-062 机器接入：stage 启用、pepper 备份与恢复演练

- **适用**：NX-062 M2b（受治理的生命周期 Action）和 M3（`/machine/v1` 与 machine_key realm）。执行：调度员；判定：L6。M5 之前，机器密钥只能读一个空的能力列表，没有任何读写能力（`docs/implementation/NX-062-M2b-machine-lifecycle.md`）。
- **公开文本**：主机只写角色名（APP_HOST、DATA_HOST、管理机），不写地址。本文的命令不打印任何密钥或 pepper 的值。

## 1. 部署步骤（按顺序）

1. 备份：按惯例执行 `sudo -n systemctl start nexloop-pg-diff.service`，确认成功后再迁移。
2. 迁移：本批的 NX-062 迁移（组批时会重新编号）。
3. 新 Action 必须先 publish：`stage_secrets.py publish` 先 dry-run，确认计划里有 6 个 `nexloop.machine_client.*` / `nexloop.machine_key.*`，然后正式执行。没发布之前，工作台调用会返回 404。
4. 工作台角色清单 v54：重新配置（owner 拥有 104 个 Action）。
5. pepper 文件：
   - 新生成的密钥树由 `generate` 写出 `app/secrets/api/machine-key-peppers`（版本 1）。
   - 已有的密钥树用下面的命令补加（不打印值，不覆盖已有文件），再按现有流程安装到 APP_HOST：0600，属于 api，路径对应 compose 里的 `api_machine_key_peppers`。

     ```bash
     python scripts/deploy/stage_secrets.py machine-key-peppers --out <树>
     ```

6. 速率策略：以 configurator 身份发布 `deploy/configuration/machine-rate-limits.v1.json`。**不发布就是关闭**：所有机器请求返回 503 `rate_policy_missing`，告警 `machine_rate_policy_missing` 触发。

   ```bash
   python -m nexloop_eios.machine_access publish-rate-policy --policy deploy/configuration/machine-rate-limits.v1.json --database-url-file <configurator DSN 文件>
   ```

7. 迁移 0466 后按现有 `apply_rules` 流程应用 v42。`machine_key_denials` 只统计本租户已知前缀的拒绝，检查客户端的轮换、有效期和启停状态。`machine_unknown_prefix_denials` 统计全部署未匹配前缀的拒绝，排查前缀扫描或客户端误配置。两条规则均在超过 50 次时告警，24 小时口径取 UTC 当日与前一日的计数。部署计数在各租户的 real 快照中相同，跨租户查看时不要相加。
8. Gateway：新的 `Caddyfile.template` 增加了 `/machine/*`，转发时删除身份类与转发类请求头。整个网关没有访问日志（C9），所以 URI 不会被记录。
9. 重启 api-1、api-2 和 gateway。先跑 deploy gate，通过后再 promote，两步不要连在一起执行。
10. 验收（test world 的合成主体）：负责人在工作台登记 `s6c-machine`，签发一把 world 为 test、scope 为允许表内能力的密钥。
    - 无凭据、cookie、其他 Bearer：返回 401。
    - 这把密钥：返回 200，结果是 `{"capabilities": []}`。
    - 带任何查询串：返回 400。
    - 超过每分钟上限：返回 429。
    - 吊销后：返回 401。
    - 指标块 `machine_access` 的计数与上面的调用一致。

## 2. pepper 的私有备份

- pepper 只在 APP_HOST 的 api secret 里，不进 PG，不进 Runtime，也不进普通的数据备份。**pepper 丢失，所有机器密钥都失效**，只能重新签发，签发出去的密钥无法恢复。
- 备份位置：管理机钥匙串，条目 `nexloop/stage/machine-key-peppers`，账户 `nexloop`。这和审计链封印密钥是同一条私有备份路径（`docs/release/run-nx059-stage-verify.md` P3）。
- pepper 文件有多行（每个版本一行），所以以 base64 单行的形式存入钥匙串。值经 `security -i` 的标准输入写入，不出现在任何命令的参数里（与 `run-s6-stage-prep.md` 同一做法）：

  ```bash
  P=$(ssh <APP_HOST 管理入口> 'sudo -n base64 -w0 <NEXLOOP_ROOT>/secrets/api/machine-key-peppers'); printf 'add-generic-password -U -s %s -a nexloop -w %s\n' nexloop/stage/machine-key-peppers "$P" | security -i >/dev/null 2>&1 || echo "keychain: add failed" >&2; unset P
  ```

- 在 `~/.nexloop/vault-index.md` 登记一行，只写条目名和用途，不写值。
- 恢复时写到 0600 的文件里（演练见 §3）：

  ```bash
  umask 077; security find-generic-password -a nexloop -s nexloop/stage/machine-key-peppers -w | base64 -d > <pepper 文件>
  ```

  核对是否存在（不加 `-w`，不显示值）：

  ```bash
  security find-generic-password -a nexloop -s nexloop/stage/machine-key-peppers >/dev/null && echo present
  ```

- 每次轮换（`stage_secrets.py machine-key-peppers --out <树> --rotate` 追加下一版本，旧版本保留）之后，都要立即重新写入钥匙串，并重启 api-1 和 api-2。
- 撤下旧版本：先确认没有任何有效密钥还在用它。

  ```sql
  select count(*) from authz.nexloop_machine_keys where pepper_version=<v> and status='active' and expires_at>clock_timestamp()
  ```

  结果为 0 时才能从文件中删掉那一行，然后同样重新写入钥匙串并重启。

## 3. 恢复演练条目（纳入 AT-072 本机恢复演练的下一轮）

| # | 步骤 | 期望 |
|---|---|---|
| P-1 | 演练前，在源端签发一把 test world 的合成机器密钥，记下 prefix（不记明文；明文只保存在演练用的私有文件里，0600） | 签发成功 |
| P-2 | 按 AT-072 恢复数据库到演练目录 | `authz.nexloop_machine_keys` 中有这把密钥的行，库里只有摘要 |
| P-3 | **不放** pepper 文件就启动演练 API | `/machine/v1/capabilities` 带这把密钥返回 503 `unavailable`，失败关闭 |
| P-4 | 把钥匙串里的 pepper 写到演练 API 的 pepper 文件（0600），重启 | 同一把密钥返回 200，结果是 `{"capabilities": []}` |
| P-5 | 用错误的 pepper（随机生成的同版本值）启动 | 返回 401，并计入 denied |
| P-6 | 清理：删除演练用的 pepper 文件和明文文件，在源端吊销这把合成密钥 | 吊销后源端返回 401 |

演练记录写进演练报告，需要包含：执行人、判定人、时间（取自 `date`）、各步的状态码。

## 4. M5：机器写入与对象备注（B 类，本单只准备，不执行）

- **适用**：NX-062 M5a（机器授权事实、审批排除）、M5b（prepare / commit / 查询与 0124 机器分支）、M5c（对象备注、写入路由、工作台入口）。执行：调度员；判定：L6。
- **迁移**：本批 NX-062 M5 的三个迁移（0441 机器授权、0442 机器写入、0443 对象备注；组批时会重新编号）。和以前一样，先备份再迁移。

### 4.1 部署步骤（按顺序）

1. 备份：`sudo -n systemctl start nexloop-pg-diff.service`，确认成功后再迁移。
2. 迁移。
3. **新 Action 先 publish**：`stage_secrets.py publish` 先 dry-run，确认计划里有 `nexloop.object.add_note`（business-actions v59、capabilities v12），然后正式执行。没发布之前：工作台的“保存备注”返回 404，机器 commit 返回 403 `not_permitted`（找不到 Action 定义）。
4. 工作台角色清单 v56：重新配置（owner 拥有 107 个 Action，operator 14 个；reviewer 只能读备注）。
5. 机器备注上限：以 configurator 身份发布。**不发布就是关闭**：所有机器备注返回 429 `note_limit_policy_missing`，人写的备注不受影响。

   ```bash
   python -m nexloop_eios.machine_access publish-note-limits --policy deploy/configuration/machine-note-limits.v1.json --database-url-file <configurator DSN 文件>
   ```

6. 重启 api-1、api-2。先跑 deploy gate，通过后再 promote，两步不要连在一起执行。
7. 路由清单 v17 已包含三条机器写入路由和备注读取路由。Gateway 不需要改：`/machine/*` 已经转发，转发时删除身份头，也不记 URI。

### 4.2 M5 分项验收

负责人已批准以下两项验收口径。stage 机器密钥签发和写入须另获批准后执行。两项分别留存真实回执，均通过后才可判定 M5 演练通过。生产工作台继续只展示 real world。

**第一份证据：stage test world 的机器生命周期**

1. 使用合成机器主体 `s6c-machine`、同租户的合成 Commitment 和无个人信息的备注。登记或核对主体，授予仅限 Commitment 的 `object.add_note`，签发 world 为 test、scope 为 `object.add_note` 的临时密钥。
2. 用该密钥调用 `POST /machine/v1/prepare`，核对 200 和 `prepare_digest`。以同一 intent 和摘要调用 `POST /machine/v1/commit`，核对 200 和 `committed`。通过 `GET /machine/v1/intents/<intent>` 读回终态。
3. 原样重放 commit，核对首次结果及 `replayed=true`。同一 intent 改参数再 commit 应返回 409。另用新 intent 执行 prepare，超过 10 分钟再首次 commit，应返回 410。
4. 收回授权，使用仍有效的密钥和新 intent 调用 prepare，应返回 403。吊销临时密钥并核对吊销状态。留存脱敏的状态码、意图终态及撤销回执，核对审计事件 `machine.intent.prepare`、`machine.intent.commit`、`object.note.add` 均不含备注正文。

**第二份证据：隔离环境中的真实浏览器读写**

在隔离环境使用真实后端、持久化存储和合成身份。先由机器通过受治理入口给合成 Commitment 添加备注，再由 owner 用真实浏览器打开隔离环境中的同一对象。核对页面从后端读到机器备注，作者显示为“机器客户端 s6c-machine 的备注 · 未核实陈述”，正文按纯文本显示。由 owner 在该页新增并保存一条人工备注，重新打开页面，从后端读回同一对象上的两条备注，分别核对正文和作者。留存可关联至该合成对象的浏览器观察及持久化读回回执。此项在隔离环境独立制备数据，无需生产工作台访问 stage test 对象。

### 4.3 隐私说明（给负责人）

- 备注是**未核实陈述**：不会写进对象属性，不作为证据，不进入 agent 的提示，不出现在机器读取的结果里，也不包含在消费者导出和 NX-054 导出包里。
- 正文里**不要写姓名、电话等个人信息**，工作台输入框和机器能力说明都有这句提示。
- 擦除规则：
  - 消费者擦除：挂在该消费者对象上的备注，以及正文里写了该消费者 ID 的备注，正文都会改写为“[已擦除]”。
  - 成员擦除：改写该成员写的备注。
  - 对象删除（例如保留期到期）：备注随对象一起删除。
- **无法擦除的情况**：正文里写了某人的姓名或电话，而备注所在的对象没有关联到该消费者、正文也没有写出消费者 ID 时，消费者擦除识别不出这条备注，只有等对象删除才会消失。这是已知限制。

## 5. 负责人在 Mac 上执行机器接入 Action

把下面四个 JSON 分别保存为本人所有的 0600 文件。准备私有的用户名文件和 stage CA 文件。每次运行选择一个配置，用钥匙串把密码通过标准输入交给 CLI。

```bash
security find-generic-password -s '<KEYCHAIN_SERVICE>' -a '<KEYCHAIN_ACCOUNT>' -w |
  python3 scripts/deploy/machine_access_owner.py --password-stdin \
    --origin https://stage.example.test --ca-file '<STAGE_CA_FILE>' \
    --username-file '<OWNER_USERNAME_FILE>' --config '<CONFIG_FILE>'
```

1. 授权读取 Commitment。

   ```json
   {"operation":"grant_machine_capability","body":{"client_id":"example-client","capability":"object.get","object_types":["Commitment"]}}
   ```

2. 签发有效期为 7 天的 test world 密钥。运行时加 `--key-out '<NEW_KEY_FILE>'`，路径须尚未存在。CLI 将明文写入该 0600 文件，标准输出只包含密钥元数据和 HTTP 状态。

   ```json
   {"operation":"issue_machine_key","reason":"试用窗口 A","body":{"client_id":"example-client","world":"test","scope":["object.get"],"expires_in_days":7}}
   ```

3. 收回能力授权。

   ```json
   {"operation":"revoke_machine_grant","body":{"client_id":"example-client","capability":"object.get","reason":"试用结束"}}
   ```

4. 吊销密钥。用签发回执中的 `key_id` 替换示例 UUID。

   ```json
   {"operation":"revoke_machine_key","body":{"key_id":"00000000-0000-4000-8000-000000000001","reason":"试用结束"}}
   ```

已有机器主体可直接执行上述步骤。确需登记或重新启用时，分别使用 `register_machine_client`（`client_id`、`display_name`、`purpose`）或 `activate_machine_client`（`client_id`、`reason`），并显式加 `--allow-register`。

试用窗口结束时，负责人可使用 `deactivate_machine_client`（`client_id`、`reason`）停用机器主体，并显式加 `--allow-register`。

可选的顶层 `reason` 只参与生成幂等键。相同配置重跑时复用原意图，Action 请求体仍使用 `body` 中的字段。遇到 `unknown` 或签发重放冲突时，停止重试并先对账。签发成功但明文写入失败时，CLI 返回 `issued_secret_lost` 和 `key_id`，并以非零状态退出。遇到 `issued_secret_lost` 或带有 `key_id` 的 `issuance_unverified`，先用回执里的 `key_id` 吊销该密钥，再用不同的顶层 `reason` 发起新的签发意图。若 `issuance_unverified` 的 `key_id` 为 `null`，停止重试并先对账。
