# 登录限速的键（L6 C11，调度员 2026-10-22）

## 问题

浏览器登录的限速键只用 `request.client.host`，每次尝试都会扣一次。stage 的网关（Caddy）先删掉 `X-Forwarded-For`，再反向代理到回环上的 API，所以经网关的所有登录，来源都是同一个回环地址：**整个租户共用一个限速桶**。任意一个来源的大量尝试，都会让所有成员和 owner 收到 429，可以被滥用成全租户的登录拒绝服务。

顾客 WebChat 登录（`/api/v1/auth/login`）和工作台登录（`/api/v1/workbench/auth/login`）用的是同一个 `browser_http.router`，两者都受影响，这次一起修了。代码里没有别的地方用 `request.client` 做限速或审计。

## 修复

1. **来源地址只采信受信代理覆盖写入的头**：
   - 网关用 `header_up X-NexLoop-Client-IP {remote_host}` 覆盖写入这个头，客户端自带的同名头会被替换；`X-Forwarded-For` 仍然删掉。
   - API 只有在请求来自 `--trusted-proxy-peer` 配置的地址（stage 是 `127.0.0.1`，网关和 API 在同一个网络命名空间）时，才采信这个头，而且这个头必须恰好有一个、取值必须是规范的 IP。头缺失、有多个、取值不规范，或者请求不是来自受信代理，都返回 503，不会改用别的值。
   - 不配置受信代理时，和改动前一样只看 socket 对端（伪造不了），所有转发头都忽略。
   - 解析器取自上游 NEX-EIOS 冻结提交的 `src/eios/api/identity_client_ip.py`，vendored 到 `packages/eios-core/src/eios/identity/client_ip.py`。头名改成 `X-NexLoop-Client-IP`，provenance 记在 `PROVENANCE.json`（ADR-006）。
2. **新增按用户名限速的维度**，与按来源地址的维度并存：
   - 两个维度都用租户的 `local_login` 策略和同一张计数表，靠摘要的域区分：来源地址用 `ip:<地址>`，用户名用 `user:<sha256(规范化用户名)>`。规范化方法是 NFKC、去掉首尾空白、case-fold。表里只存 HMAC 摘要。不需要迁移。
   - 每次尝试两个维度各扣一次，任一超限即返回 429，并带上 `Retry-After`。地址维度先扣，请求体格式不对也照样扣；用户名维度在请求体合法之后才扣。
   - **失败计数与成功登录**：和原有策略一样，成功登录也计入次数，不会重置任何一个桶。
   - **已知取舍**：攻击者可以从多个来源反复尝试同一个用户名，把这个账户在窗口期内锁住。这是按用户名限速的固有代价，影响范围只到这一个账户，其他用户不受影响；窗口结束后自动恢复。

## 对今晚登录高峰复测（负载车道 C4-peak）的影响

- 压测车道**不经过网关**：驱动给每个顾客绑定一个不同的回环源地址（`scripts/load/driver.py` 的 `source_address`），直接连 API。所以修复前后都是按 socket 对端分桶，每个顾客一个桶，压测的来源地址口径没有变化。
- 新增的用户名维度下，每个顾客在 `login_all` 中只登录一次，不会触发。
- 结论：这次修复**不影响**复测的口径和结果。反过来，修复前那个“经网关后全租户共用一个桶”的问题，压测车道本来就测不到；它只出现在 stage 上经网关的真实登录。

## 部署

- `deploy/stage/config/Caddyfile.template`：新增 `header_up X-NexLoop-Client-IP {remote_host}`。
- `deploy/stage/compose.app.example.yaml`：两个 API 进程都加上 `--trusted-proxy-peer 127.0.0.1`。
- API 和网关要一起上线。只上 API、网关还是旧版时，经网关的登录会因为缺少这个头而返回 503。

## 用户名维度调整（迁移 0465，2026-12-06）

审查发现：上面“已知取舍”里的按用户名桶由所有来源共用，别人从任意地址连续输错几次，就能让这个账户在窗口期内登不上。负责人确认的设计：保留按用户名限速，但成功登录后重置；主要按“用户名 + 来源地址”限速，另外保留一个更宽松的仅按用户名的上限。

- **来源地址桶**（`ip:<地址>`，动作 `local_login`）：不变。仍然先扣、请求体不合法也扣，**成功登录不会清零**，否则攻击者用自己的账户登录一次就能重新打开这个来源。
- **用户名 + 来源地址桶**（动作 `local_login:name_source`）：上限是租户 `local_login` 策略上限的一半（向上取整），窗口相同。stage 的 20 次/60 秒对应 10 次/60 秒。
- **仅用户名桶**（动作 `local_login:name`）：上限是策略上限的 5 倍（最多 1000000），窗口相同。stage 对应 100 次/60 秒。用来限制从大量来源对同一账户的喷洒。
- 两个用户名桶都在会话签发之后清零（`control.nexloop_clear_browser_login_rate`，只能清这两个动作，清不了来源地址桶）；清零失败只记日志，不影响这次登录。
- 两个用户名桶用新函数 `control.nexloop_consume_browser_login_rate`，从 `local_login` 策略推导上限，部署不需要新增策略行。旧的 `user:` 桶不再使用，原有计数会随窗口过期。
- 仍然存在的限制：账户本身的失败锁定（冻结的 EIOS 0053 语义，连续 5 次密码错误锁 15/30/60 分钟，不分来源）不在这次改动范围内（已由下面的 0469 改为按账户 + 来源）。
- **已知行为**：`local_login` 上限不超过 10 时，同一窗口内同一用户名从同一来源第 6 次登录会先收到限速的 429，即使密码正确。要在连续 5 次输错后测到锁定的 401，策略上限最小为 11（SQL 整数除法 `(11 + 1) / 2 = 6`）；stage 的 20 已满足。

## 账户锁定改为按账户 + 来源（迁移 0469，2026-12-08）

负责人 2026-12-06 确认：锁定不取消，改为按“账户 + 来源地址”锁定，另加一个宽松得多的账户整体上限。允许为此改动冻结的内核锁定代码并新增迁移。

- **按来源锁定**：同一账户从同一来源连续 5 次密码错误，锁定这个来源对这个账户的登录 15 / 30 / 60 分钟（每个来源各自逐级升高）。锁定期间这个来源用正确密码也返回 401（密码不做真实校验，只做一次假校验，和原来一样）。其他来源不受影响。
- **来源的键**：与限速相同的来源（`ip:<地址>`，经网关时取受信的 `X-NexLoop-Client-IP`），用限速密钥做 HMAC，域为 `account-source:`。表 `control.nexloop_browser_account_source_lockouts` 只存 32 字节摘要。没有来源的调用（`context-strategy-setup` 命令行）共用一个空摘要桶。
- **成功登录**：密码和成员资格都通过后，删除这个来源的记录（`control.nexloop_clear_browser_account_source_lockout`）；账户字段照旧在有失败记录时清零。成员资格被拒时不清除。
- **账户整体上限**：15 分钟窗口内累计 50 次计数失败（表 `control.nexloop_browser_account_failure_windows`），账户本身锁定 15 / 30 / 60 分钟（仍写在账户的 `locked_until` / `lockout_level`，所有已有的锁定检查不变）。已被锁定的来源的失败不计数，所以一个来源每个锁定周期最多贡献 5 次，要触发整体锁定至少需要 10 个来源。成功登录不清空窗口。
- **账户字段含义变化**：`failed_attempts` 现在表示最近一次失败的那个来源的连续失败次数（0..4），不再是账户整体计数；每次失败仍然 `revision` 加一并写一条带结果快照的失败事件，所以 `control.nexloop_verify_browser_account_failure` 不变。
- **密码重置 / 修改**：来源记录带着当时的 `session_epoch`，账户 `session_epoch` 加一（运维重置、改密码）后旧记录不再生效。
- 7 个参数的旧函数 `control.nexloop_record_browser_account_failure` 已删除，新函数多一个 `p_source bytea` 参数；只有 `nexloop_identity` 可以执行这三个函数。
- 内核改动（vendored `eios/identity/local_accounts.py`）：可选的 `source_lockout` 端口，默认 `None` 保持冻结行为；提供端口时必须同时提供 `failure_result_verifier`。provenance 记在 `PROVENANCE.json` 和 `UPSTREAM_IDENTITY_TESTS.json`。

