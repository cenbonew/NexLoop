# deploy/stage/systemd：主机侧 unit 示例

这里都是示例。把文件复制到 `/etc/systemd/system/` 并去掉 `.example` 后缀，然后执行 `systemctl daemon-reload` 和 `systemctl enable --now <timer>`。这些都属于 B 类，由负责人逐条确认。

unit 文件里不写任何秘密：私有值都是 `EnvironmentFile=` 中的路径。环境文件为 0600，属主 root，属组为执行身份。`RequiresMountsFor=` 写的是 NX-035 第 1 步建立的 LUKS 挂载点，卷未挂载时 unit 不会启动。

示例里的路径（`/srv/nexloop/...`、`/srv/nexloop-backup/...`、`/opt/nexloop/backup-venv`）只是文档用值，必须与负责人私有 env 中的挂载点和安装位置一致。

## 备份（NX-035 部署运行手册第 5.1 步，计划与 `deploy/configuration/backup.v1.json` 一致）

| unit | 主机 | 身份 | 计划 | 内容 |
|---|---|---|---|---|
| `nexloop-pg-full` | DATA_HOST | `nexloop-backup` | 每周日 02:00 | `nexloop-backup pg --kind pg_full`，先 repo1 后 repo2 |
| `nexloop-pg-diff` | DATA_HOST | `nexloop-backup` | 周一至周六 02:00 | `nexloop-backup pg --kind pg_diff`，先 repo1 后 repo2 |
| `nexloop-journal` | DATA_HOST | `nexloop-backup` | 每分钟 | `nexloop-backup journal` |
| `nexloop-journal-restic@repo1` / `@repo2` | DATA_HOST | `nexloop-backup` | repo1 每 5 分钟，repo2 每 15 分钟 | 恢复日志目录 → restic；`/etc/nexloop/restic-<实例>.env` 中放 `RESTIC_REPOSITORY_FILE` 与 `RESTIC_PASSWORD_FILE`（都是路径，restic 自己读取），repo2 另放 AWS 键 |
| `nexloop-restic-maint` | DATA_HOST | `nexloop-backup` | 每天 03:30 | `forget --retry-lock 10m --group-by host,tags --keep-within 14d --keep-monthly 1 --prune`（按 tag 分组，文件快照才会被清理；每条 forget 之前有 `restic_future_guard.py`，有未来时间的快照就停下并告警）与 `check`；周日加做 `check --read-data-subset 1/10`。管 repo1 和恢复日志的 repo2 |
| `nexloop-rest-server` | DATA_HOST | `nexloop-backup` | 常驻 | repo1 的 rest-server：`--append-only`、TLS（stage CA 签发，SAN 为 DATA_HOST_ADDR）、htpasswd 一个用户、`--max-size`；`--path` 只含绑定进来的 `restic/`；启动前加载、停止后删除只放行 APP_HOST 的 nft 表。由 `scripts/deploy/rest_server_data_host.sh` 安装，需负责人本人确认（[文件备份说明](../../../docs/implementation/NX-035-file-backup.md) §6.5） |
| `nexloop-file-backup` | APP_HOST | `nexloop-file-backup` | 每 15 分钟 | `--kind artifact` 与 `--kind runtime`，repo1 与 repo2 各一次（unit 入口 `file_backup_run.py`）。负责人 2026-10-26 定为现在启用（D1–D6）：由 `scripts/deploy/file_backup_install.sh` 安装（填入 `@PYTHON@`、`@RESTIC@`、`@MDWE@`），只有 `CAP_DAC_READ_SEARCH`，`/srv/nexloop` 只露出两个数据目录和 `secrets/backup`，启用前在 unit 自己的沙箱里自检（[文件备份说明](../../../docs/implementation/NX-035-file-backup.md) §6） |
| `nexloop-file-backup-maint` | APP_HOST | `nexloop-file-backup` | 每天 04:07（两轮文件备份之间） | 文件 repo2 的维护：`forget --retry-lock 10m --group-by host,tags --keep-within 14d --keep-monthly 1 --prune`、`check`，周日加 `check --read-data-subset 1/10`；入口 `file_backup_maint.py` 支持 S3 和指定 CA、预设仓库 ID 的 HTTPS NAS；NAS 身份校验通过后才进入维护。沙箱与文件备份相同但更严：没有能力，逐个只读绑定 repo2 文件（NAS 另含 CA）。随 `file_backup_install.sh` 安装（[文件备份说明](../../../docs/implementation/NX-035-file-backup.md) §6.4） |

- **执行者**：`nexloop-backup` 来自只给备份身份用的 Python 虚拟环境，从发布 commit 的源码安装 `packages/eios-core`，安装的版本记入证据（M13/M14）。`nexloop-file-backup` 用 host-health venv 的解释器（它有 psycopg），运行安装器从发布 commit 复制到 `/opt/nexloop/file-backup/<sha>/` 的四个模块。
- **pgBackRest**：在 `nexloop/postgres` 镜像内运行，命令前缀写在 `pgbackrest-command.json` 中（`docker exec … pgbackrest`）。因此 `nexloop-backup` 身份需要能访问 docker；docker 组等同 root 权限，这是已知风险，要在证据中记录。

## pgBackRest TLS 服务器（M8，负责人定案：TLS 服务器模式）

| 文件 | 内容 |
|---|---|
| `nexloop-pgbackrest-server.service.example` | APP_HOST 上以 `nexloop-pgbackrest`（repo1 属主）运行 `pgbackrest server`；pgBackRest 为 PGDG 2.59.3 的 deb（已验签，见 `versions.lock.json`） |
| `pgbackrest-server.conf.example` | `tls-server-address` 为 APP_HOST 地址，端口为 `PGBACKREST_TLS_PORT`；证书由 NexLoop CA 签发；`tls-server-auth` 只放行 DATA_HOST 客户端证书的 CN（`pgbackrest-data-client`），只允许访问 stanza `nexloop` |

防火墙：`deploy/stage/firewall/app-host.nft.template` 的 input 链只接受来自 DATA_HOST、目标为 `__PGBACKREST_TLS_PORT__` 的连接，其他来源访问这个端口一律丢弃。新参数 `PGBACKREST_TLS_PORT` 已加入 `stage.env.example` 和渲染白名单。

### APP_HOST 预留 TLS 端口

默认端口 58432 位于 Linux 常见的临时端口范围 32768–60999。服务重启期间，同一地址的出站连接可能自动取得这个端口，使 pgBackRest 无法重新监听，中断 DATA_HOST 的备份推送和 WAL 归档。预留只限制内核自动选端口，应用仍可显式绑定。

1. 在 APP_HOST 记录 `cat /proc/sys/net/ipv4/ip_local_reserved_ports` 的原值（包括空列表），并备份已有的同名配置文件。查看其他 sysctl 配置中对该键的赋值，确保开机时最终生效的是合并后的列表。
2. 在仓库根目录用私有 stage env 渲染到新文件。下例的 `STAGE_ENV` 指向该 env 文件。该键每次写入都替换整份列表。安装前编辑渲染结果，将已有保留项（包括范围）与仓库端口合并为逗号分隔的列表；若已有范围覆盖端口，保留该范围即可。

   ```sh
   python3 scripts/deploy/render.py --env "$STAGE_ENV" --template deploy/stage/sysctl/90-nexloop-reserved-ports.conf.template --out 90-nexloop-reserved-ports.conf
   # 核对并合并列表后，在 APP_HOST 安装
   sudo install -m 0644 90-nexloop-reserved-ports.conf /etc/sysctl.d/90-nexloop-reserved-ports.conf
   sudo sysctl -p /etc/sysctl.d/90-nexloop-reserved-ports.conf
   ```

3. 将私有 stage env 中实际的 `PGBACKREST_TLS_PORT` 导出到环境。用 `cat /proc/sys/net/ipv4/ip_local_reserved_ports` 核对原保留项和 TLS 端口均已覆盖，再用 `sudo ss -ltnp "sport = :${PGBACKREST_TLS_PORT}"` 确认 pgBackRest 正在 APP_HOST 的预期地址监听。从仓库根目录运行独立只读检查 `python3 -m pytest -q tests/host_checks/backup_port_check.py`。它读取当前内核范围和保留列表，读失败会报错。
4. 回滚时恢复原配置文件（本次新增则删除），用 `sudo sysctl -w "net.ipv4.ip_local_reserved_ports=$previous"` 恢复运行值，其中 `previous` 为第一步记录的列表。若其间另有端口变更，先将这些变更合并到回滚值和持久配置中。再次回读并确认服务监听。

DATA_HOST 容器内的 `pgbackrest.conf` 相应写：

- `repo1-host-type=tls`、`repo1-host`、`repo1-host-port`；
- `repo1-host-cert-file`、`repo1-host-key-file`：客户端证书的 CN 为 `pgbackrest-data-client`；
- `repo1-host-ca-file`。

`repo1-cipher-*` 仍由客户端设置，服务器端不持有仓库口令。

**撤销**：`systemctl disable --now <unit>`，删除 unit 文件，再执行 `systemctl daemon-reload`。仓库内容不动。

## 防火墙表持久化（G-NFT-PERSIST）

| 文件 | 内容 |
|---|---|
| `nexloop-nft.service.example` | 两台主机各一份。oneshot，在 `docker.service` 之前从根文件系统加载 `inet nexloop_stage`，并且是 `docker.service` 的 RequiredBy：加载失败时 Docker 不启动。`reload` 原子替换这张表，`stop` 只删除这张表 |

- **加载文件**：`render.py --nft-transaction <渲染后的规则> --out <host>.nft` 生成。它是一个事务：`table`、`delete table`、`include`。
- **文件位置**：两个文件都在 `$NEXLOOP_ROOT/config/firewall/`，root 0600，不放在 LUKS 卷上。
- **不得同时启用** `nftables.service`：它默认的配置文件以 `flush ruleset` 开头。
- 安装与核对见 [run-42 §6a](../../../docs/release/run-42-20261015.md)。
