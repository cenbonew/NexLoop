# 备份仓库探针：仓库卷可用空间与 WAL 归档失败（部署说明草稿）

状态：**草稿，未部署**。本文只说明在哪台主机、由哪个 timer 运行这两项检查，以及上线步骤；实际部署由负责人或调度另行批准和执行。

依据：2026-12-02 事故。APP_HOST 上 pgBackRest repo1 所在的独立卷（LUKS 映像）写满后，WAL 归档连续失败 1475 次，差异备份也失败，期间没有任何告警。

相关文件：

- 探针 `scripts/deploy/backup_repo_probe.py`；
- 配置示例 `deploy/examples/backup-repo-probe.example.json`；
- unit 示例 `deploy/stage/systemd/nexloop-backup-repo-probe.{service,timer}.example`；
- 告警规则 `deploy/configuration/alert-rules.v40.json`（在 v39 基础上新增 `timer_stale_backup_repo_probe`）；
- 测试 `tests/test_backup_repo_probe.py`、`tests/test_backup_repo_probe_pg.py`。

## 1. 两项检查

| 检查 | 读什么 | 什么情况报 |
|---|---|---|
| 仓库卷可用空间 | 对配置中每个仓库路径调用 `os.statvfs`：可用字节取 `f_bavail`（非 root 写入者实际可用的空间），可用比例按卷大小计算 | 可用比例 < `min_free_ratio`（默认 0.15）**或**可用字节 < `min_free_bytes`（默认 10 GiB）。严格小于才报，正好等于阈值不报。另外，`require_mount`（默认 true）时，路径不是挂载点也报：LUKS 卷没打开时，挂载目录落在根文件系统上，那里的可用空间说明不了仓库的情况。路径不存在或不可读也报 |
| WAL 归档 | 用只读 DSN 读 `pg_stat_archiver`。登录角色不需要超级用户，所有角色都能读这个视图；会话设置 `default_transaction_read_only=on` | ① `failed_count` 比上一轮增加了 `failed_delta_min`（默认 1）或更多。上一轮的计数存在 state 文件里；计数变小或 `stats_reset` 变化时重新建立基线，第一轮只建基线。② 归档处于失败状态（`last_failed_time` 晚于 `last_archived_time`，或者从未成功归档），且距最近一次成功已超过 `failing_minutes`（默认 10）分钟。从未成功归档时从 `stats_reset` 起算；两者都没有时直接报 |

**未配置不算通过**（覆盖度为 0 必须判失败）：

- 配置里缺 `volumes`、`volumes` 为空，或者缺 `archiver` 段、`archiver.dsn_file`，一律拒绝：退出码 2，journal 写一行 `<3>nexloop-backup-repo-probe not_configured …`。
- 配置齐全但实际什么都没采到，也算发现：一个卷都读不到时报 `blind`，`pg_stat_archiver` 读不到时报 `archiver_unreadable`。

**输出**：stdout 一行 JSON，只含名称、数字和标志，不含 DSN 或路径。每条发现在 journal 写一行优先级为 err 的记录。有发现时退出码为 1。

## 2. 在哪台主机、由哪个 timer 运行

| 项 | 值 |
|---|---|
| 主机 | **APP_HOST**（repo1 卷挂载在这台主机上，statvfs 只能在本机读） |
| unit | `nexloop-backup-repo-probe.service`（oneshot，root；只为读取 0600 的配置和 DSN 文件，以及对仓库属主的挂载点做 statvfs；能力限于 `CAP_DAC_READ_SEARCH`，不执行任何外部命令） |
| timer | `nexloop-backup-repo-probe.timer`，每 5 分钟一次（`*:00/5:40`，错开 host-health 每分钟第 15 秒的 tick） |
| 程序位置 | 由 host-health 安装器随探针一起放入 `/opt/nexloop/host-health/<release sha>/backup_repo_probe.py`，与它共用同一个只装 psycopg 的 venv（`scripts/deploy/host_health_install.py` 已改为同时写入这个文件） |
| 配置 | `/etc/nexloop/backup-repo-probe.json`，0600 root；卷路径只写在这份配置里，不写进代码或公开文本 |
| 归档读取身份 | 现有非超级用户只读登录角色（例如 `nexloop_metrics`，alert-notify 已从 APP_HOST 用它读库），DSN 放在 0600 文件中 |
| 状态 | `/var/lib/nexloop-backup-repo-probe/state.json`（StateDirectory，0700） |

## 3. 告警怎样送到人

探针有发现时以退出码 1 结束，这一轮定时运行算失败。之后沿现有链路送出，不新增通道：

1. APP_HOST 的 host-health 配置中增加 timer 项 `backup-repo-probe`（`deploy/examples/host-health.app-host.example.json` 和 `host-health-install.app-host.example.json` 都已加入）；
2. host-health 记录这次失败的定时运行，评估器触发 `timer_scheduled_failure`（warning，selector `*`）；只要问题还在，每轮都失败，没有成功的定时运行，15 分钟后 `timer_stale_backup_repo_probe`（v40，三个周期）也会触发；从未成功运行过时同样判失败；
3. `nexloop-alert-notify`（APP_HOST，每 15 分钟一次）把触发的告警发到群机器人；
4. 不经 PG 的本地通道：`journalctl -p err -u nexloop-backup-repo-probe`。

注意：v39 里已经有 `wal_archive_failing` 和 `wal_archive_lag` 两条规则（读 `backup.*` 指标，来自 0146 的备份快照）。这次事故中它们为什么没有送到人，本地无法判断：可能是快照 `status` 为 unavailable、规则没有发布到 real world，也可能是通知没有发出。需要另做一次只读核对，见 §5。这次的探针不依赖那条链路。

## 4. 上线步骤（B 类，需负责人确认；本草稿不执行）

1. 用新的 release 重新运行 host-health 安装器（APP_HOST），确认 `/opt/nexloop/host-health/current/backup_repo_probe.py` 存在。
2. 写入 `/etc/nexloop/backup-repo-probe.json`（0600 root）和 DSN 文件（0600 root；从 Keychain 管道写入，不在命令行出现）。卷路径填 repo1 的实际挂载点。
3. 运行一次 `… backup_repo_probe.py --config /etc/nexloop/backup-repo-probe.json --dry-run`。预期退出码 0、`findings` 为空、`volumes[0].mounted` 为 true、`archiver.observed` 为 true。dry run 不写 state 文件。
4. 复制 unit 和 timer 示例，`systemctl daemon-reload`，然后 `systemctl enable --now nexloop-backup-repo-probe.timer`。
5. 在 APP_HOST 的 `/etc/nexloop/host-health.json` 的 `timers` 中加入 `{"name": "backup-repo-probe", "timer": "nexloop-backup-repo-probe.timer", "service": "nexloop-backup-repo-probe.service"}`，等下一个 host-health tick。
6. 发布 alert-rules v40：`alert_rules_apply.py --manifest deploy/configuration/alert-rules.v40.json`，先加 `--check`。顺序不能反过来：v40 的 `timer_stale_backup_repo_probe` 生效时，如果还没有主机报告这个 timer，`timer_not_reported` 会触发。
7. 读回：
   - `journalctl -u nexloop-backup-repo-probe` 中有一次成功的定时运行；
   - 告警页面上没有 `timer_stale_backup_repo_probe`；
   - `timer_not_reported` 为 0。

阈值说明：卷已扩容到 99G，15% 约为 14.9G，比 10G 的下限更严，以比例为准。卷再扩容后，10G 的下限会先起作用。两个值都可以在配置中调整。

## 5. 限制与后续

- 探针在 APP_HOST 本机运行，**APP_HOST 整机宕机时这两项检查本身也停了**。这种情况只能由 `timer_stale_backup_repo_probe` 和 `host_probe_stale` 报出，前提是 PG 和评估器所在的 DATA_HOST 还在运行。
- 如果 repo2 或演练卷也需要监控，在 `volumes` 中加项即可，代码不用改。
- 需要一次只读核对，查明 v39 中 `wal_archive_failing` 和 `wal_archive_lag` 在 12-02 为什么没有送到人：核对备份快照的 status、规则发布情况和 alert-notify 的 journal。本分支不涉及这项核对。
- 本地没有 `systemd-analyze`，`tests/test_stage_systemd_units.py` 中的 verify 步骤被跳过（这是既有情况），unit 示例只经过了静态检查。
